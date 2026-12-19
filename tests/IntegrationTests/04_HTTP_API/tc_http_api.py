#!/usr/bin/env python3

import sys

from UTFW.core import (
    MeasurementBuffer,
    TestAction,
    STE,
    LTE,
    Act,
    run_test_with_teardown,
    get_hwconfig,
)
from UTFW.modules import nop as NOP
from UTFW.modules import userInput as UI
from UTFW.instr.PDU_PDNode import pdnode_mini as PDU
from UTFW.instr.PSU_MP711130 import mp711130 as PSU1

_hw = get_hwconfig()

# ==========================================================================
# TEST PARAMETERS
# ==========================================================================

# IT-H02: connections opened and closed to watch the heap and buffer counters
REPEATED_CONNECTIONS = list(range(1, 21))

# IT-H09, IT-H10: selection of the requirement
SELECTION = "in.voltage,current;pd.contract_*"

# IT-H13: devices of the register read-out
REGISTER_DEVICES = ["pd1", "pd2", "pd3", "pd4", "pac", "phy"]

# IT-H15: request header above and request body above the 1460-byte buffer
OVERSIZED_HEADER = {"X-Fill": "A" * 1600}
OVERSIZED_BODY = "sys.label=" + "A" * 1600

THROTTLE_WAIT_MS = _hw.AUTH_THROTTLE_WAIT_MS
SESSION_IDLE_MS = 905000  # sessions end after 900 s without a request
PD_OFF_MS = 1000  # CFG_PD_RESTART_OFF_MS, shorter than the 5 s failed-write retry


def pd2_profile_ready(case):
    # pd.state only confirms the enable pin. The controller and profile
    # status are published together after the first successful poll.
    return [
        PDU.wait_param(
            name=f"{case}: PD2 controller responding",
            visa_resource=_hw.PDNODE_IP,
            param="pd.comm_ok.2",
            expected=1,
            timeout_s=3,
            stop_on_failure=_hw.REQ_STOP,
        ),
        PDU.read_param(
            name=f"{case}: PD2 profile ready (factory 0 or applied 1)",
            visa_resource=_hw.PDNODE_IP,
            param="pd.profile_state.2",
            expected_param="pd.profile_mode.2",
            stop_on_failure=_hw.REQ_STOP,
        ),
    ]


def profile_fault_count(case, *, baseline=False):
    # Bit 16 is counter 17. Compare within each cycle because IT-H08 can reboot.
    return PDU.read_param(
        name=f"{case}: " + ("record pd_profile counter" if baseline else "no new pd_profile fault"),
        visa_resource=_hw.PDNODE_IP,
        param="sys.fault_count.17",
        expect_change=None if baseline else "same",
        stop_on_failure=_hw.REQ_STOP,
    )

# ==========================================================================
# MEASUREMENT BUFFER (auto-populated, do not modify)
# ==========================================================================

buf = MeasurementBuffer()


class tc_http_api:
    """PDNode-Mini Integration Tests - Ethernet, HTTP API and Monitoring.

    Test objective:
        Verify the web server of the PDNode-Mini on TCP port 80: network
        settings and link handling, the gzip-compressed page, the password
        protection with login, logout and password change, the JSON API
        for parameters, descriptions, multi-writes, event log and register
        read-out, the Prometheus endpoint and the error answers of the
        server.

        NOTE: Network settings, password and protection changes are
        credential and configuration changes: IT-H01 and IT-H04 to IT-H08
        run only on a dedicated test board.  The board keeps the password
        WEB_PASSWORD afterwards: set WEB_PASSWORD_CURRENT to it for the next
        run.  The protection is switched off at the end.  IT-H02 needs an
        operator.

    Major steps:
         1  IT-H01: network settings with restart, mDNS on and off, only
            on a dedicated test board
         2  IT-H02: Ethernet link lost and back, only with an operator
            at the test bench
         3  IT-H02: repeated connections
         4  IT-H02: network heap and packet-buffer counters
         5  IT-H03: page with gzip, ETag and port controls
         6  IT-H04 to IT-H08: password protection, login, logout,
            password change, protection switch, only on a dedicated test
            board
         7  IT-H09: parameter descriptions with and without selection
         8  IT-H10: parameter values with the same selection
         9  IT-H11: multi-write with a valid and with an invalid pair
        10  IT-H12: event log
        11  IT-H13: record I2C error count before the register dump
        12  IT-H13: register read-out of every device
        13  IT-H13: unknown device
        14  IT-H14: Prometheus endpoint on and off
        15  IT-H15: error answers of the server

    Expected results:
        - Step 1: restart required, active values as set, name resolved
          with mDNS on, not resolved with mDNS off
        - Step 2 to 4: link, speed, duplex and MAC after the replug, HTTP and
          SNMP resume, no heap or buffer errors
        - Step 5: 200 with gzip, 304 for the ETag, 406 without gzip, port
          switched through the API, PD2 profile ready without new faults
        - Step 6: 401 without login, 401 then 429 for wrong passwords,
          session cookie, logout ends the session, 400 / 403 for invalid
          password changes, protection state kept over a restart
        - Step 7, 8: unique names and ids, selected entries only, null in
          place for unavailable values
        - Step 9: PD2 profile ready without new faults, pairs applied in
          order, 400 naming the rejected pair
        - Step 10 to 13: log oldest first, registers per device, 400 for an
          unknown device
        - Step 14: identity, health flags, base units, 404 while off
        - Step 15: 404, 405, 431 and 413, next request answered while
          another connection is idle

    Verifies:
        IT-H01, IT-H02, IT-H03, IT-H04, IT-H05, IT-H06, IT-H07, IT-H08,
        IT-H09, IT-H10, IT-H11, IT-H12, IT-H13, IT-H14, IT-H15

    Test setup:
        PDNode on Ethernet, mDNS resolution on the test PC, management USB
        console for the log comparison.

    Run:
        py -3.13 tc_http_api.py --hwcfg ..
    """

    def __init__(self):
        self.restore_on_teardown = True

    def pre(self):
        return [
            STE(
                PSU1.connect(
                    name="Connect PSU",
                    visa_resource=_hw.PSU_VISA_RESOURCE,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                    run_if=_hw.FIXTURE_PSU,
                    skip_reason=(
                        "The board is not supplied by the controllable bench "
                        "power supply."
                    ),
                ),
                PSU1.set_voltage(
                    name="PSU at the nominal supply voltage",
                    visa_resource=_hw.PSU_VISA_RESOURCE,
                    channel=_hw.PSU_CHANNEL,
                    voltage=_hw.SUPPLY_NOMINAL_V,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                    run_if=_hw.FIXTURE_PSU,
                    skip_reason=(
                        "The board is not supplied by the controllable bench "
                        "power supply."
                    ),
                ),
                PSU1.set_current(
                    name="PSU current limit",
                    visa_resource=_hw.PSU_VISA_RESOURCE,
                    channel=_hw.PSU_CHANNEL,
                    current=_hw.SUPPLY_CURRENT_LIMIT_A,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                    run_if=_hw.FIXTURE_PSU,
                    skip_reason=(
                        "The board is not supplied by the controllable bench "
                        "power supply."
                    ),
                ),
                PSU1.enable_output(
                    name="PSU output on",
                    visa_resource=_hw.PSU_VISA_RESOURCE,
                    channel=_hw.PSU_CHANNEL,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                    run_if=_hw.FIXTURE_PSU,
                    skip_reason=(
                        "The board is not supplied by the controllable bench "
                        "power supply."
                    ),
                ),
                PDU.wait_ready(
                    name="PDNode ready after power-on",
                    visa_resource=_hw.PDNODE_IP,
                    timeout_s=_hw.BOOT_WAIT_S,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                    run_if=_hw.FIXTURE_PSU,
                    skip_reason=(
                        "The board is not supplied by the controllable bench "
                        "power supply."
                    ),
                ),
                PDU.connect(
                    name="Connect PDNode web API",
                    visa_resource=_hw.PDNODE_IP,
                    snmp_community_ro=_hw.SNMP_COMMUNITY_RO,
                    snmp_community_rw=_hw.SNMP_COMMUNITY_RW,
                    password=_hw.WEB_PASSWORD_CURRENT,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.read_auth_state(
                    name="Password protection off",
                    visa_resource=_hw.PDNODE_IP,
                    expected_enabled=False,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.disable_all_outputs(
                    name="All outputs off",
                    visa_resource=_hw.PDNODE_IP,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                name="Preconditions: PDNode on the web API, protection off, outputs off",
            ),
        ]

    def setup(self):
        v = LTE.var()
        return [
            # =============================================================
            # STEP 1: IT-H01: network settings with restart, mDNS on and off
            # Verifies: IT-H01
            # Dedicated test board only: three restarts
            # =============================================================
            STE(
                PDU.configure_network(
                    name="IT-H01: static address, host name, mDNS on",
                    visa_resource=_hw.PDNODE_IP,
                    dhcp=False,
                    ip=_hw.PDNODE_IP,
                    mask=_hw.NET_MASK,
                    gateway=_hw.NET_GATEWAY,
                    dns=_hw.NET_DNS,
                    hostname=_hw.PDNODE_HOSTNAME,
                    mdns=True,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.read_param(
                    name="IT-H01: restart required",
                    visa_resource=_hw.PDNODE_IP,
                    param="sys.restart_required",
                    expected=1,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.reset(
                    name="IT-H01: restart with the network settings",
                    visa_resource=_hw.PDNODE_IP,
                    wait_ready_s=_hw.BOOT_WAIT_S,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.read_param(
                    name="IT-H01: active address",
                    visa_resource=_hw.PDNODE_IP,
                    param="net.active_ip",
                    expected=_hw.PDNODE_IP,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="IT-H01: active netmask",
                    visa_resource=_hw.PDNODE_IP,
                    param="net.active_mask",
                    expected=_hw.NET_MASK,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="IT-H01: active gateway",
                    visa_resource=_hw.PDNODE_IP,
                    param="net.active_gateway",
                    expected=_hw.NET_GATEWAY,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="IT-H01: restart no longer required",
                    visa_resource=_hw.PDNODE_IP,
                    param="sys.restart_required",
                    expected=0,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.check_mdns(
                    name="IT-H01: Mini answers fresh host and HTTP service queries",
                    visa_resource=_hw.PDNODE_IP,
                    hostname=_hw.PDNODE_HOSTNAME,
                    enabled=True,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.configure_network(
                    name="IT-H01: mDNS off",
                    visa_resource=_hw.PDNODE_IP,
                    mdns=False,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.reset(
                    name="IT-H01: restart with mDNS off",
                    visa_resource=_hw.PDNODE_IP,
                    wait_ready_s=_hw.BOOT_WAIT_S,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.read_param(
                    name="IT-H01: mDNS disabled after restart",
                    visa_resource=_hw.PDNODE_IP,
                    param="net.mdns",
                    expected=0,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.check_mdns(
                    name="IT-H01: no host or HTTP service answer with mDNS disabled",
                    visa_resource=_hw.PDNODE_IP,
                    hostname=_hw.PDNODE_HOSTNAME,
                    enabled=False,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="IT-H01: HTTP still reachable at the static address",
                    visa_resource=_hw.PDNODE_IP,
                    param="net.active_ip",
                    expected=_hw.PDNODE_IP,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.configure_network(
                    name="IT-H01: restore mDNS with DHCP disabled",
                    visa_resource=_hw.PDNODE_IP,
                    dhcp=False,
                    mdns=True,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.reset(
                    name="IT-H01: restart with the board network settings",
                    visa_resource=_hw.PDNODE_IP,
                    wait_ready_s=_hw.BOOT_WAIT_S,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.check_mdns(
                    name="IT-H01: Mini answers again after mDNS is restored",
                    visa_resource=_hw.PDNODE_IP,
                    hostname=_hw.PDNODE_HOSTNAME,
                    enabled=True,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                name="IT-H01: network settings with restart, mDNS on and off",
                run_if=_hw.DEDICATED_TEST_BOARD,
                skip_reason=(
                    "The board under test is not a dedicated test board, so "
                    "steps that restart it or permanently change its "
                    "configuration are not run."
                ),
            ),
            # =============================================================
            # STEP 2: IT-H02: Ethernet link lost and back
            # Verifies: IT-H02
            # =============================================================
            STE(
                UI.wait_for_key(
                    name="IT-H02: Ethernet cable unplugged",
                    instructions="""
                        1. Unplug the Ethernet cable from the PDNode.
                        2. Press Enter.
                    """,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.wait_ready(
                    name="MUST FAIL: IT-H02: no HTTP answer without link",
                    visa_resource=_hw.PDNODE_IP,
                    timeout_s=5,
                    negative_test=True,
                    stop_on_failure=False,
                ),
                UI.wait_for_key(
                    name="IT-H02: Ethernet cable plugged in",
                    instructions="""
                        1. Plug the Ethernet cable into the PDNode again.
                        2. Wait until the link LED is on.
                        3. Press Enter.
                    """,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.wait_ready(
                    name="IT-H02: HTTP resumes",
                    visa_resource=_hw.PDNODE_IP,
                    timeout_s=30,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.read_param(
                    name="IT-H02: link up",
                    visa_resource=_hw.PDNODE_IP,
                    param="net.link",
                    expected=1,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="IT-H02: link speed",
                    visa_resource=_hw.PDNODE_IP,
                    param="net.speed",
                    expected=_hw.NET_SPEED_MBPS,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="IT-H02: full duplex",
                    visa_resource=_hw.PDNODE_IP,
                    param="net.full_duplex",
                    expected=1,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="IT-H02: MAC address unchanged",
                    visa_resource=_hw.PDNODE_IP,
                    param="net.mac",
                    expected=_hw.PDNODE_MAC,
                    stop_on_failure=_hw.REQ_STOP,
                    run_if=_hw.PDNODE_MAC,
                    skip_reason=(
                        "No expected MAC address is given for this board, so "
                        "the MAC address is not compared."
                    ),
                ),
                PDU.snmp_get(
                    name="IT-H02: SNMP resumes",
                    visa_resource=_hw.PDNODE_IP,
                    oid="sysName",
                    expected=_hw.PDNODE_HOSTNAME,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                name="IT-H02: Ethernet link lost and back",
                run_if= _hw.OPERATOR_STEPS,
                skip_reason=(
                    "No operator is present at the test bench to carry out "
                    "the manual actions of this step."
                ),
            ),
            # =============================================================
            # STEP 3: IT-H02: repeated connections
            # Verifies: IT-H02
            # =============================================================
            LTE(
                Act(
                    PDU.http_request,
                    name="IT-H02: connection {v}",
                    visa_resource=_hw.PDNODE_IP,
                    path="/api/params",
                    params={"p": "sys.name"},
                    expected_status=200,
                ),
                over=REPEATED_CONNECTIONS,
                name="IT-H02: repeated connections",
                stop_on_failure=_hw.REQ_STOP,
            ),
            # =============================================================
            # STEP 4: IT-H02: network heap and packet-buffer counters
            # Verifies: IT-H02
            # =============================================================
            STE(
                PDU.read_param(
                    name="IT-H02: no failed LwIP heap allocation",
                    visa_resource=_hw.PDNODE_IP,
                    param="net.heap_errors",
                    expected=0,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="IT-H02: no failed receive buffer allocation",
                    visa_resource=_hw.PDNODE_IP,
                    param="net.pbuf_errors",
                    expected=0,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_params(
                    name="IT-H02: network heap and buffer counters",
                    visa_resource=_hw.PDNODE_IP,
                    params=["net.heap_size", "net.heap_used", "net.heap_max_used",
                            "net.pbuf_count", "net.pbuf_used", "net.pbuf_max_used"],
                    store_to=buf["H02_NET_COUNTERS"],
                    stop_on_failure=_hw.REQ_STOP,
                ),
                name="IT-H02: network heap and packet-buffer counters",
            ),
            # =============================================================
            # STEP 5: IT-H03: page with gzip, ETag and port controls
            # Verifies: IT-H03
            # =============================================================
            STE(
                PDU.http_request(
                    name="IT-H03: page loaded with gzip",
                    visa_resource=_hw.PDNODE_IP,
                    path="/",
                    expected_status=200,
                    expected_header={"Content-Encoding": "gzip"},
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.http_request(
                    name="IT-H03: matching ETag answered with 304",
                    visa_resource=_hw.PDNODE_IP,
                    path="/",
                    etag_check=True,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.http_request(
                    name="IT-H03: script asset loaded with gzip",
                    visa_resource=_hw.PDNODE_IP,
                    path="/app.js",
                    expected_status=200,
                    expected_header={"Content-Encoding": "gzip"},
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.http_request(
                    name="IT-H03: client without gzip gets 406",
                    visa_resource=_hw.PDNODE_IP,
                    path="/",
                    headers={"Accept-Encoding": "identity"},
                    expected_status=406,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                profile_fault_count("IT-H03", baseline=True),
                PDU.http_request(
                    name="IT-H03: port control switches PD2 on",
                    visa_resource=_hw.PDNODE_IP,
                    path="/api/set",
                    method="POST",
                    data={"pd.enable.2": "1"},
                    expected_json={"ok": True},
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.verify_outputs(
                    name="IT-H03: API reads PD2 on",
                    visa_resource=_hw.PDNODE_IP,
                    on_channels=2,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                *pd2_profile_ready("IT-H03"),
                PDU.http_request(
                    name="IT-H03: port control switches PD2 off",
                    visa_resource=_hw.PDNODE_IP,
                    path="/api/set",
                    method="POST",
                    data={"pd.enable.2": "0"},
                    expected_json={"ok": True},
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.verify_outputs(
                    name="IT-H03: API reads all outputs off",
                    visa_resource=_hw.PDNODE_IP,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                NOP.NOP(name="IT-H03: PD2 controller off time", duration_ms=PD_OFF_MS),
                profile_fault_count("IT-H03"),
                name="IT-H03: page with gzip, ETag and port controls",
            ),
            # =============================================================
            # STEP 6: IT-H04 to IT-H08: password protection, login, logout, password change, protection switch
            # Verifies: IT-H04, IT-H05, IT-H06, IT-H07, IT-H08
            # Dedicated test board only: credential change
            # =============================================================
            STE(
                PDU.http_request(
                    name="IT-H04: GET /api/auth without protection",
                    visa_resource=_hw.PDNODE_IP,
                    path="/api/auth",
                    authenticated=False,
                    expected_json={"enabled": False, "authenticated": True},
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.http_request(
                    name="IT-H08: enable without a password returns 400",
                    visa_resource=_hw.PDNODE_IP,
                    path="/api/auth/enable",
                    method="POST",
                    data={"enable": "1"},
                    expected_status=400,
                    stop_on_failure=_hw.REQ_STOP,
                    run_if=_hw.WEB_PASSWORD_CURRENT is None,
                    skip_reason=(
                        "The board already has a web password, so enabling "
                        "password protection without a password cannot be "
                        "tested."
                    ),
                ),
                PDU.set_web_password(
                    name="IT-H07: set the test password",
                    visa_resource=_hw.PDNODE_IP,
                    new_password=_hw.WEB_PASSWORD,
                    current_password=_hw.WEB_PASSWORD_CURRENT,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.http_request(
                    name="IT-H07: new password of 7 characters returns 400",
                    visa_resource=_hw.PDNODE_IP,
                    path="/api/auth/password",
                    method="POST",
                    data={"current": _hw.WEB_PASSWORD, "new": "short-7"},
                    expected_status=400,
                    expected_json={"name": "new"},
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.http_request(
                    name="IT-H07: new password of 64 characters returns 400",
                    visa_resource=_hw.PDNODE_IP,
                    path="/api/auth/password",
                    method="POST",
                    data={"current": _hw.WEB_PASSWORD, "new": "P" * 64},
                    expected_status=400,
                    expected_json={"name": "new"},
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.http_request(
                    name="IT-H07: wrong current password returns 403",
                    visa_resource=_hw.PDNODE_IP,
                    path="/api/auth/password",
                    method="POST",
                    data={"current": "wrong-current-pw", "new": "another-pass-9"},
                    expected_status=403,
                    expected_json={"name": "current"},
                    stop_on_failure=_hw.REQ_STOP,
                ),
                NOP.NOP(name="IT-H07: wait for the login block", duration_ms=THROTTLE_WAIT_MS),
                PDU.set_web_auth(
                    name="IT-H08: protection on",
                    visa_resource=_hw.PDNODE_IP,
                    enable=True,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.http_request(
                    name="IT-H04: protected route without login returns 401",
                    visa_resource=_hw.PDNODE_IP,
                    path="/api/params",
                    params={"p": "sys.name"},
                    authenticated=False,
                    expected_status=401,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.http_request(
                    name="IT-H04: GET /api/auth reports enabled, not authenticated",
                    visa_resource=_hw.PDNODE_IP,
                    path="/api/auth",
                    authenticated=False,
                    expected_json={"enabled": True, "password_set": True, "authenticated": False},
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.http_request(
                    name="IT-H14: protected metrics return 401 with a Basic challenge",
                    visa_resource=_hw.PDNODE_IP,
                    path="/metrics",
                    authenticated=False,
                    expected_status=401,
                    expected_header={"WWW-Authenticate": "Basic"},
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.http_request(
                    name="IT-H04: metrics with the Basic password",
                    visa_resource=_hw.PDNODE_IP,
                    path="/metrics",
                    authenticated=False,
                    basic_password=_hw.WEB_PASSWORD,
                    expected_status=200,
                    expected_contains="pdnode_info",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.web_login(
                    name="IT-H05: wrong password returns 401",
                    visa_resource=_hw.PDNODE_IP,
                    password="wrong-password-1",
                    expected_status=401,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.web_login(
                    name="IT-H05: retry within 2000 ms returns 429",
                    visa_resource=_hw.PDNODE_IP,
                    password="wrong-password-1",
                    expected_status=429,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                NOP.NOP(name="IT-H05: wait for the login block", duration_ms=THROTTLE_WAIT_MS),
                PDU.web_login(
                    name="IT-H05: correct password issues the session cookie",
                    visa_resource=_hw.PDNODE_IP,
                    password=_hw.WEB_PASSWORD,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.http_request(
                    name="IT-H04: GET /api/auth authenticated with the session",
                    visa_resource=_hw.PDNODE_IP,
                    path="/api/auth",
                    expected_json={"enabled": True, "authenticated": True},
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.http_request(
                    name="IT-H04: protected route with the session",
                    visa_resource=_hw.PDNODE_IP,
                    path="/api/params",
                    params={"p": "sys.name"},
                    expected_status=200,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.web_logout(
                    name="IT-H06: logout expires the cookie, the session is refused",
                    visa_resource=_hw.PDNODE_IP,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.web_login(
                    name="IT-H05: login for the idle test",
                    visa_resource=_hw.PDNODE_IP,
                    password=_hw.WEB_PASSWORD,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                    run_if=_hw.LONG_TESTS and _hw.WEB_SESSION_IDLE_TEST,
                    skip_reason=(
                        "The wait of more than 900 s for the web session to "
                        "expire is left out of this test run to keep it "
                        "short."
                    ),
                ),
                NOP.NOP(
                    name="IT-H05: more than 900 s without a request",
                    duration_ms=SESSION_IDLE_MS,
                    run_if=_hw.LONG_TESTS and _hw.WEB_SESSION_IDLE_TEST,
                    skip_reason=(
                        "The wait of more than 900 s for the web session to "
                        "expire is left out of this test run to keep it "
                        "short."
                    ),
                ),
                PDU.http_request(
                    name="IT-H05: idle session no longer grants access",
                    visa_resource=_hw.PDNODE_IP,
                    path="/api/params",
                    params={"p": "sys.name"},
                    expected_status=401,
                    stop_on_failure=_hw.REQ_STOP,
                    run_if=_hw.LONG_TESTS and _hw.WEB_SESSION_IDLE_TEST,
                    skip_reason=(
                        "The wait of more than 900 s for the web session to "
                        "expire is left out of this test run to keep it "
                        "short."
                    ),
                ),
                PDU.web_login(
                    name="IT-H07: login before the password change",
                    visa_resource=_hw.PDNODE_IP,
                    password=_hw.WEB_PASSWORD,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.set_web_password(
                    name="IT-H07: change the password",
                    visa_resource=_hw.PDNODE_IP,
                    new_password=_hw.WEB_PASSWORD_CHANGED,
                    current_password=_hw.WEB_PASSWORD,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.web_login(
                    name="IT-H07: old password refused",
                    visa_resource=_hw.PDNODE_IP,
                    password=_hw.WEB_PASSWORD,
                    expected_status=401,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                NOP.NOP(name="IT-H07: wait for the login block after the old password",
                        duration_ms=THROTTLE_WAIT_MS),
                PDU.web_login(
                    name="IT-H07: new password accepted",
                    visa_resource=_hw.PDNODE_IP,
                    password=_hw.WEB_PASSWORD_CHANGED,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.set_web_password(
                    name="IT-H07: back to the test password",
                    visa_resource=_hw.PDNODE_IP,
                    new_password=_hw.WEB_PASSWORD,
                    current_password=_hw.WEB_PASSWORD_CHANGED,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.web_login(
                    name="IT-H08: login before the restart",
                    visa_resource=_hw.PDNODE_IP,
                    password=_hw.WEB_PASSWORD,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.reset(
                    name="IT-H08: restart with the protection on",
                    visa_resource=_hw.PDNODE_IP,
                    wait_ready_s=_hw.BOOT_WAIT_S,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.read_param(
                    name="IT-H08: auth.enabled kept after the restart",
                    visa_resource=_hw.PDNODE_IP,
                    param="auth.enabled",
                    expected=1,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.wait_param(
                    name="IT-H08: settings save finished after restart",
                    visa_resource=_hw.PDNODE_IP,
                    param="sys.unsaved",
                    expected=0,
                    timeout_s=5,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="IT-H08: I2C error count before the authentication write",
                    visa_resource=_hw.PDNODE_IP,
                    param="sys.i2c_errors",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                NOP.NOP(name="IT-H08: settle before writing protection settings", duration_ms=1000),
                PDU.set_web_auth(
                    name="IT-H08: protection off",
                    visa_resource=_hw.PDNODE_IP,
                    enable=False,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.read_param(
                    name="IT-H08: no new I2C errors during the authentication write",
                    visa_resource=_hw.PDNODE_IP,
                    param="sys.i2c_errors",
                    expect_change="same",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.http_request(
                    name="IT-H08: API open again without login",
                    visa_resource=_hw.PDNODE_IP,
                    path="/api/params",
                    params={"p": "sys.name"},
                    authenticated=False,
                    expected_status=200,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="IT-H08: auth.enabled is 0",
                    visa_resource=_hw.PDNODE_IP,
                    param="auth.enabled",
                    expected=0,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                name="IT-H04 to IT-H08: password protection, login, logout, password change, protection switch",
                run_if=_hw.DEDICATED_TEST_BOARD,
                skip_reason=(
                    "The board under test is not a dedicated test board, so "
                    "steps that restart it or permanently change its "
                    "configuration are not run."
                ),
            ),
            # =============================================================
            # STEP 7: IT-H09: parameter descriptions with and without selection
            # Verifies: IT-H09
            # =============================================================
            STE(
                PDU.read_param_meta(
                    name="IT-H09: all descriptions unique, including actions",
                    visa_resource=_hw.PDNODE_IP,
                    check_driver_table=True,
                    store_to=buf["H09_META"],
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param_meta(
                    name="IT-H09: selected descriptions only, equal to the unfiltered ones",
                    visa_resource=_hw.PDNODE_IP,
                    selection=SELECTION,
                    check_driver_table=True,
                    store_to=buf["H09_META_SELECTED"],
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.http_request(
                    name="IT-H09: actions are described",
                    visa_resource=_hw.PDNODE_IP,
                    path="/api/meta",
                    params={"p": "sys.save,reboot"},
                    expected_contains='"name":"sys.reboot"',
                    stop_on_failure=_hw.REQ_STOP,
                ),
                name="IT-H09: parameter descriptions with and without selection",
            ),
            # =============================================================
            # STEP 8: IT-H10: parameter values with the same selection
            # Verifies: IT-H10
            # =============================================================
            STE(
                PDU.http_request(
                    name="IT-H10: selected values only",
                    visa_resource=_hw.PDNODE_IP,
                    path="/api/params",
                    params={"p": SELECTION},
                    expected_contains='"pd.contract_voltage":[',
                    not_contains='"in.power"',
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.http_request(
                    name="IT-H10: unavailable contract values are null in place",
                    visa_resource=_hw.PDNODE_IP,
                    path="/api/params",
                    params={"p": "pd.contract_voltage"},
                    expected_contains='"pd.contract_voltage":[null,null,null,null]',
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.http_request(
                    name="IT-H10: actions are not readable",
                    visa_resource=_hw.PDNODE_IP,
                    path="/api/params",
                    params={"p": "sys.save,reboot,label"},
                    not_contains='"sys.reboot"',
                    expected_contains='"sys.label"',
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_params(
                    name="IT-H10: scalars single, arrays from instance 1",
                    visa_resource=_hw.PDNODE_IP,
                    params=["in.voltage", "in.current", "pd.contract_voltage.1",
                            "pd.contract_voltage.4", "pd.enable.4"],
                    store_to=buf["H10_VALUES"],
                    stop_on_failure=_hw.REQ_STOP,
                ),
                name="IT-H10: parameter values with the same selection",
            ),
            # =============================================================
            # STEP 9: IT-H11: multi-write with a valid and with an invalid pair
            # Verifies: IT-H11
            # =============================================================
            STE(
                PDU.read_param(
                    name="IT-H11: record settings fault counter",
                    visa_resource=_hw.PDNODE_IP,
                    param="sys.fault_count.9",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                profile_fault_count("IT-H11", baseline=True),
                PDU.enable_output(
                    name="IT-H11: PD2 on before the write",
                    visa_resource=_hw.PDNODE_IP,
                    channel=2,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                *pd2_profile_ready("IT-H11"),
                PDU.http_request(
                    name="IT-H11: sys.label=Rack+3 and pd.enable.2=0",
                    visa_resource=_hw.PDNODE_IP,
                    path="/api/set",
                    method="POST",
                    data="sys.label=Rack+3&pd.enable.2=0",
                    expected_json={"ok": True},
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.expect_value(
                    name="IT-H11: label decoded",
                    visa_resource=_hw.PDNODE_IP,
                    assignment="sys.label=Rack 3",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.verify_outputs(
                    name="IT-H11: PD2 switched off",
                    visa_resource=_hw.PDNODE_IP,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                profile_fault_count("IT-H11"),
                PDU.write_param(
                    name="IT-H11: known name of PD2",
                    visa_resource=_hw.PDNODE_IP,
                    param="pd.name.2",
                    value="IT-H11-known",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.http_request(
                    name="IT-H11: invalid second pair returns 400 naming it",
                    visa_resource=_hw.PDNODE_IP,
                    path="/api/set",
                    method="POST",
                    data="sys.label=IT-H11&pd.enable.9=0&pd.name.2=IT-H11-skipped",
                    expected_status=400,
                    expected_json={"ok": False, "name": "pd.enable.9"},
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.expect_value(
                    name="IT-H11: first change kept",
                    visa_resource=_hw.PDNODE_IP,
                    assignment="sys.label=IT-H11",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.expect_value(
                    name="IT-H11: later pair skipped",
                    visa_resource=_hw.PDNODE_IP,
                    assignment="pd.name.2=IT-H11-known",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.write_params(
                    name="IT-H11: restore label and name",
                    visa_resource=_hw.PDNODE_IP,
                    values=[
                        ("sys.label", _hw.BOARD_LABEL),
                        ("pd.name.2", _hw.BOARD_PD_NAMES[1]),
                    ],
                    stop_on_failure=_hw.REQ_STOP,
                ),
                name="IT-H11: multi-write with a valid and with an invalid pair",
            ),
            # =============================================================
            # STEP 10: IT-H12: event log
            # Verifies: IT-H12
            # =============================================================
            STE(
                PDU.read_event_log(
                    name="IT-H12: event log oldest first",
                    visa_resource=_hw.PDNODE_IP,
                    store_to=buf["H12_LOG"],
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.console_command(
                    name="IT-H12: USB log in the same format",
                    visa_resource=_hw.PDNODE_CONSOLE,
                    command="log",
                    expected_regex=r"^\s*\d+\s+\d+s [IWE] \S",
                    store_to=buf["H12_USB_LOG"],
                    stop_on_failure=_hw.REQ_STOP,
                    run_if=_hw.CONSOLE_CONNECTED,
                    skip_reason=(
                        "The management USB-C console of the board is not "
                        "connected to the test PC."
                    ),
                ),
                name="IT-H12: event log",
            ),
            # =============================================================
            # STEP 11: IT-H13: record I2C error count before the register dump
            # Verifies: IT-H13
            # =============================================================
            PDU.read_param(
                name="IT-H13: record I2C error count before the register dump",
                visa_resource=_hw.PDNODE_IP,
                param="sys.i2c_errors",
                stop_on_failure=_hw.REQ_STOP,
            ),
            # =============================================================
            # STEP 12: IT-H13: register read-out of every device
            # Verifies: IT-H13
            # =============================================================
            LTE(
                Act(
                    PDU.read_registers,
                    name="IT-H13: registers of {v}",
                    visa_resource=_hw.PDNODE_IP,
                    device=v,
                    store_to=buf.key("H13_REGS_{v}"),
                ),
                over=REGISTER_DEVICES,
                name="IT-H13: register read-out of every device",
                stop_on_failure=_hw.REQ_STOP,
            ),
            # =============================================================
            # STEP 13: IT-H13: unknown device
            # Verifies: IT-H13
            # =============================================================
            STE(
                PDU.read_param(
                    name="IT-H13: register dumps cause no I2C errors with PD ports off",
                    visa_resource=_hw.PDNODE_IP,
                    param="sys.i2c_errors",
                    expect_change="same",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.http_request(
                    name="IT-H13: unknown device returns 400",
                    visa_resource=_hw.PDNODE_IP,
                    path="/api/registers",
                    params={"dev": "pd9"},
                    expected_status=400,
                    expected_json={"ok": False, "error": "unknown device"},
                    stop_on_failure=_hw.REQ_STOP,
                ),
                name="IT-H13: unknown device",
            ),
            # =============================================================
            # STEP 14: IT-H14: Prometheus endpoint on and off
            # Verifies: IT-H14
            # =============================================================
            STE(
                PDU.scrape_metrics(
                    name="IT-H14: identity, health flags, gauges and counters",
                    visa_resource=_hw.PDNODE_IP,
                    required_metrics=[
                        "pdnode_info",
                        "pdnode_health_flag",
                        "pdnode_in_voltage_volts",
                        "pdnode_sys_uptime_seconds",
                        "pdnode_can_rx_frames_total",
                    ],
                    store_to=buf["H14_METRICS"],
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_metric(
                    name="IT-H14: counter type",
                    visa_resource=_hw.PDNODE_IP,
                    metric="pdnode_can_rx_frames_total",
                    expected_type="counter",
                    min_val=0,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_metric(
                    name="IT-H14: port label on a per-port gauge",
                    visa_resource=_hw.PDNODE_IP,
                    metric="pdnode_pd_enable",
                    labels={"port": 4},
                    expected_type="gauge",
                    expected=0,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.compare_interfaces(
                    name="IT-H14: mV converted to volts",
                    visa_resource=_hw.PDNODE_IP,
                    param="in.voltage",
                    interfaces=["web", "prometheus"],
                    tolerance=60,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.compare_interfaces(
                    name="IT-H14: mA converted to amperes",
                    visa_resource=_hw.PDNODE_IP,
                    param="usba.current_high.1",
                    interfaces=["web", "prometheus"],
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.compare_interfaces(
                    name="IT-H14: mW converted to watts",
                    visa_resource=_hw.PDNODE_IP,
                    param="pd.profile_max_power.1",
                    interfaces=["web", "prometheus"],
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.compare_interfaces(
                    name="IT-H14: ms converted to seconds",
                    visa_resource=_hw.PDNODE_IP,
                    param="can.status_period",
                    interfaces=["web", "prometheus"],
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_metric(
                    name="IT-H14: secret community not exported",
                    visa_resource=_hw.PDNODE_IP,
                    metric="pdnode_snmp_community_ro",
                    expect_absent=True,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_metric(
                    name="IT-H14: unavailable contract voltage has no sample",
                    visa_resource=_hw.PDNODE_IP,
                    metric="pdnode_pd_contract_voltage_volts",
                    labels={"port": 1},
                    expect_absent=True,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.write_param(
                    name="IT-H14: net.metrics = 0",
                    visa_resource=_hw.PDNODE_IP,
                    param="net.metrics",
                    value=0,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.http_request(
                    name="IT-H14: endpoint off returns 404",
                    visa_resource=_hw.PDNODE_IP,
                    path="/metrics",
                    expected_status=404,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.write_param(
                    name="IT-H14: net.metrics = 1",
                    visa_resource=_hw.PDNODE_IP,
                    param="net.metrics",
                    value=1,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.http_request(
                    name="IT-H14: endpoint on again, text format 0.0.4",
                    visa_resource=_hw.PDNODE_IP,
                    path="/metrics",
                    expected_status=200,
                    expected_header={"Content-Type": "version=0.0.4"},
                    stop_on_failure=_hw.REQ_STOP,
                ),
                name="IT-H14: Prometheus endpoint on and off",
            ),
            # =============================================================
            # STEP 15: IT-H15: error answers of the server
            # Verifies: IT-H15
            # =============================================================
            STE(
                PDU.http_request(
                    name="IT-H15: unknown authorized path returns 404",
                    visa_resource=_hw.PDNODE_IP,
                    path="/api/unknown",
                    expected_status=404,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.http_request(
                    name="IT-H15: unsupported method returns 405",
                    visa_resource=_hw.PDNODE_IP,
                    path="/api/params",
                    method="PUT",
                    expected_status=405,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.http_request(
                    name="IT-H15: oversized header returns 431",
                    visa_resource=_hw.PDNODE_IP,
                    path="/api/params",
                    headers=OVERSIZED_HEADER,
                    expected_status=431,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.http_request(
                    name="IT-H15: POST above the receive buffer returns 413",
                    visa_resource=_hw.PDNODE_IP,
                    path="/api/set",
                    method="POST",
                    data=OVERSIZED_BODY,
                    expected_status=413,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.http_request(
                    name="IT-H15: valid request answered with another idle connection",
                    visa_resource=_hw.PDNODE_IP,
                    path="/api/params",
                    params={"p": "sys.name"},
                    idle_connection=True,
                    expected_status=200,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                name="IT-H15: error answers of the server",
            ),
        ]

    def post(self):
        # UTFW logs teardown exceptions as warnings. Check the delayed EEPROM
        # result here so a failed save fails the test and cleanup still runs.
        # Reaching post means IT-H08 (if enabled), IT-H11 and IT-H14 already
        # restored their settings. Rewriting them would schedule another save.
        self.restore_on_teardown = False
        return [
            STE(
                PDU.wait_param(
                    name="Restored configuration finished saving",
                    visa_resource=_hw.PDNODE_IP,
                    param="sys.unsaved",
                    expected=0,
                    timeout_s=5,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="No new settings fault during HTTP writes",
                    visa_resource=_hw.PDNODE_IP,
                    param="sys.fault_count.9",
                    expect_change="same",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                name="Verify delayed EEPROM write",
            ),
        ]

    def teardown(self):
        def restore_mdns():
            dev = PDU.get_device(_hw.PDNODE_IP)
            if not dev.read("net.mdns"):
                dev.write("net.mdns", 1)
                dev.restart("sys.reboot", wait_ready_s=_hw.BOOT_WAIT_S)

        return [
            STE(
                PDU.disable_all_outputs(
                    name="All outputs off",
                    visa_resource=_hw.PDNODE_IP,
                ),
                PDU.write_params(
                    name="Restore label, PD2 name and metrics endpoint",
                    visa_resource=_hw.PDNODE_IP,
                    values=[
                        ("sys.label", _hw.BOARD_LABEL),
                        ("pd.name.2", _hw.BOARD_PD_NAMES[1]),
                        ("net.metrics", 1),
                    ],
                    run_if=self.restore_on_teardown,
                    skip_reason=(
                        "The settings were already restored at the end of the "
                        "test, writing them again would only cause another "
                        "EEPROM save."
                    ),
                ),
                PDU.set_web_auth(
                    name="Password protection off",
                    visa_resource=_hw.PDNODE_IP,
                    enable=False,
                    run_if=_hw.DEDICATED_TEST_BOARD and self.restore_on_teardown,
                    skip_reason=(
                        "Password protection does not have to be switched "
                        "off: the board is not a dedicated test board, or "
                        "protection was already switched off at the end of "
                        "the test."
                    ),
                ),
                TestAction(
                    "Restore mDNS after an interrupted network check",
                    restore_mdns,
                    run_if=_hw.DEDICATED_TEST_BOARD and self.restore_on_teardown,
                    skip_reason="No interrupted network check to clean up.",
                ),
                PDU.disconnect_pdu(
                    name="Disconnect PDNode",
                    visa_resource=_hw.PDNODE_IP,
                ),
                PDU.console_close(
                    name="Close console",
                    visa_resource=_hw.PDNODE_CONSOLE,
                    run_if=_hw.CONSOLE_CONNECTED,
                    skip_reason=(
                        "The management USB-C console of the board is not "
                        "connected to the test PC."
                    ),
                ),
                PDU.save_config(
                    name="Save the configuration before the supply goes off",
                    visa_resource=_hw.PDNODE_IP,
                    stop_on_failure=False,
                ),
                PSU1.set_voltage(
                    name="PSU at the nominal supply voltage",
                    visa_resource=_hw.PSU_VISA_RESOURCE,
                    channel=_hw.PSU_CHANNEL,
                    voltage=_hw.SUPPLY_NOMINAL_V,
                    run_if=_hw.FIXTURE_PSU,
                    skip_reason=(
                        "The board is not supplied by the controllable bench "
                        "power supply."
                    ),
                ),
                PSU1.disconnect_psu(
                    name="Disconnect PSU",
                    visa_resource=_hw.PSU_VISA_RESOURCE,
                    run_if=_hw.FIXTURE_PSU,
                    skip_reason=(
                        "The board is not supplied by the controllable bench "
                        "power supply."
                    ),
                ),
                name="Testend, Teardown",
            ),
        ]


def main():
    return run_test_with_teardown(
        test_class_instance=tc_http_api(),
        test_name="tc_http_api",
        reports_dir="report_tc_http_api",
    )


if __name__ == "__main__":
    sys.exit(main())
