#!/usr/bin/env python3

import sys

from UTFW.core import (
    MeasurementBuffer,
    STE,
    LTE,
    Act,
    run_test_with_teardown,
    get_hwconfig,
)
from UTFW.modules import nop as NOP
from UTFW.instr.PDU_PDNode import pdnode_mini as PDU
from UTFW.instr.PSU_MP711130 import mp711130 as PSU1

_hw = get_hwconfig()

# ==========================================================================
# TEST PARAMETERS
# ==========================================================================

# IT-P02: valid values written over one interface and read back over another,
# restored afterwards.  Per-port items check that the other instances keep
# their values.
WRITE_WEB_READ_SNMP = [
    "sys.label=IT-P02 web",
    "pd.name.1=IT-P02-PD1",
    "pd.name.4=IT-P02-PD4",
    "usba.name.2=IT-P02-A2",
    "usba.voltage_high.1=5400",
    "usba.voltage_low.2=4600",
    "usba.alert_enable.1=1",
    "pd.fault_retry_limit.2=4",
    "pd.fault_retry_delay.3=7",
    "usba.fault_retry_delay.1=9",
    "can.status_period=1500",
]
WRITE_SNMP_READ_WEB = [
    "sys.label=IT-P02 snmp",
    "pd.name.2=IT-P02-PD2",
    "usba.current_high.2=650",
    "pd.fault_retry_delay.1=11",
    "can.status_period=1250",
]
WRITE_CAN_READ_WEB = [
    "sys.label=IT-P02 can",
    "pd.name.3=IT-P02-PD3",
    "usba.voltage_low.1=4400",
    "pd.fault_retry_limit.4=6",
    "can.status_period=1200",
]
WRITE_WEB_READ_PROMETHEUS = [
    "usba.voltage_high.2=5450",
    "pd.fault_retry_delay.2=13",
]

# IT-P02: values stored, checked after a restart, then restored
PERSIST_CASES = [
    "sys.label=IT-P02 stored",
    "pd.name.1=IT-P02-STORED",
    "usba.voltage_high.2=5350",
    "can.status_period=1100",
]
RESTORE_CASES = [
    "sys.label=" + _hw.BOARD_LABEL,
    "pd.name.1=" + _hw.BOARD_PD_NAMES[0],
    "usba.voltage_high.2=" + str(_hw.BOARD_USBA_VOLTAGE_HIGH_MV),
    "can.status_period=" + str(_hw.CAN_STATUS_PERIOD_MS),
]

# IT-P03: bad index, read-only item, malformed and out-of-range values
REJECT_WEB = [
    "pd.enable.5=1",
    "usba.enable.3=1",
    "sys.label.2=x",
    "sys.uptime=5",
    "in.voltage=18000",
    "pd.enable.1=abc",
    "can.node_id=200",
    "can.node_id=0",
    "pd.startup.1=3",
    "usba.voltage_high.1=40001",
    "sys.label=ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456",
    "net.ip=300.1.1.1",
]
REJECT_SNMP = [
    "pd.enable.5=1",
    "sys.uptime=5",
    "pd.enable.1=abc",
    "can.node_id=200",
    "pd.startup.1=3",
    "usba.voltage_high.1=40001",
]
REJECT_CAN = [
    "pd.enable.5=1",
    "sys.uptime=5",
    "can.node_id=200",
    "pd.startup.1=3",
    "usba.voltage_high.1=40001",
    "sys.label=ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456",
]

# IT-P04: Boolean actions written with 0 leave the action idle
ACTIONS_ZERO = [
    "sys.save",
    "sys.reboot",
    "sys.factory_reset",
    "sys.clear_fault_history",
    "sys.clear_meas_history",
    "pd.profile_apply.1",
    "pd.profile_copy.1",
    "pd.restart.1",
    "pd.hard_reset.1",
    "pd.fault_clear.1",
    "pd.prot_copy.1",
    "usba.fault_clear.1",
    "cal.restore_factory",
    "pdlib.apply.1",
]

P05_PARAM = "pd.measured_current." + str(_hw.P05_PD_PORT)
P05_METRIC = "pdnode_pd_measured_current_amperes"
P05_CAN_GET = "01 03 25 0" + str(_hw.P05_PD_PORT)

# ==========================================================================
# MEASUREMENT BUFFER (auto-populated, do not modify)
# ==========================================================================

buf = MeasurementBuffer()


class tc_parameter_access:
    """PDNode-Mini Integration Tests - Shared Parameter Access.

    Test objective:
        Verify the parameter registry on every interface: read all values
        with their registered type and unit, write valid values and read
        them back over a second interface, reject invalid writes without a
        change, execute actions only with 1 and report unavailable values
        in the form of each interface.

        NOTE: The parameter names, ids, units, limits, instance counts and
        access flags come from GET /api/meta, checked against the driver
        table in step 1.  Steps 8 to 11, writes kept over a restart, run
        only on a dedicated test board.

    Major steps:
         1  IT-P01: GET /api/meta matches the driver table
         2  IT-P01: read every readable instance over web, SNMP,
            Prometheus and CAN
         3  IT-P01: stable values identical on every interface
         4  IT-P02: write over web, read back over SNMP
         5  IT-P02: write over web, read back over Prometheus
         6  IT-P02: write over SNMP, read back over web
         7  IT-P02: write over CAN, read back over web
         8  IT-P02: write values to be kept, only on a dedicated test
            board
         9  IT-P02: store and restart, only on a dedicated test board
        10  IT-P02: stored values kept after a restart, only on a
            dedicated test board
        11  IT-P02: restore the board configuration, only on a dedicated
            test board
        12  IT-P03: unknown ids rejected on every interface
        13  IT-P03: invalid writes rejected over the web API
        14  IT-P03: invalid writes rejected over SNMP
        15  IT-P03: invalid writes rejected over CAN
        16  IT-P03: error reported per interface
        17  IT-P03: multi-write keeps the pairs before the rejected one
        18  IT-P04: actions written with 0
        19  IT-P04: actions written with 0 stay idle
        20  IT-P04: actions written with 1 execute, slot actions take a
            slot number
        21  IT-P05: unavailable measurement on every interface
        22  IT-P05: value available again after the source returns

    Expected results:
        - Step 1: names, ids and instance counts identical
        - Step 2: every instance decoded, unavailable values reported as
          such, never as 0
        - Step 3: no difference of a stable value between interfaces
        - Step 4 to 11: read-back equals the written value, other instances
          unchanged, values kept after restart
        - Step 12 to 17: each invalid write rejected with its error, rejected
          item unchanged, earlier pairs of a multi-write applied
        - Step 18 to 20: 0 accepted without effect, 1 executes the action
        - Step 21: JSON null, CAN status 6, SNMPv2c noSuchInstance, v1
          noSuchName, no metric sample, CLI not available
        - Step 22: value 0 on every interface with the port off

    Verifies:
        IT-P01, IT-P02, IT-P03, IT-P04, IT-P05

    Test setup:
        PDNode on Ethernet and on the CAN bus, management USB console.
        No loads.  PD port P05_PD_PORT is switched on without a sink in
        step 21.

    Run:
        py -3.13 tc_parameter_access.py --hwcfg ..
    """

    def __init__(self):
        pass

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
                PDU.connect(
                    name="Connect PDNode Classic CAN",
                    visa_resource=_hw.PDNODE_CAN,
                    can_bitrate=_hw.CAN_NOMINAL_BITRATE,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.disable_all_outputs(
                    name="All outputs off",
                    visa_resource=_hw.PDNODE_IP,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                name="Preconditions: PDNode on web API and CAN, outputs off",
            ),
        ]

    def setup(self):
        v = LTE.var()
        return [
            # =============================================================
            # STEP 1: IT-P01: GET /api/meta matches the driver table
            # Verifies: IT-P01
            # =============================================================
            PDU.read_param_meta(
                name="IT-P01: GET /api/meta matches the driver table",
                visa_resource=_hw.PDNODE_IP,
                check_driver_table=True,
                store_to=buf["P01_META"],
                stop_on_failure=_hw.STOP_ON_FAILURE,
            ),
            # =============================================================
            # STEP 2: IT-P01: read every readable instance over web, SNMP, Prometheus and CAN
            # Verifies: IT-P01
            # Pass: every instance decoded with its type, instance 0 for
            # scalars and 1 to count for indexed values
            # =============================================================
            STE(
                PDU.read_params(
                    name="IT-P01: all instances over the web API",
                    visa_resource=_hw.PDNODE_IP,
                    params="all",
                    interface="web",
                    store_to=buf["P01_WEB"],
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_params(
                    name="IT-P01: all MIB instances over SNMP",
                    visa_resource=_hw.PDNODE_IP,
                    params="all",
                    interface="snmp",
                    store_to=buf["P01_SNMP"],
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_params(
                    name="IT-P01: all metrics over Prometheus",
                    visa_resource=_hw.PDNODE_IP,
                    params="all",
                    interface="prometheus",
                    store_to=buf["P01_PROMETHEUS"],
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_params(
                    name="IT-P01: all instances over Classic CAN",
                    visa_resource=_hw.PDNODE_CAN,
                    params="all",
                    store_to=buf["P01_CAN"],
                    stop_on_failure=_hw.REQ_STOP,
                ),
                name="IT-P01: read every readable instance over web, SNMP, Prometheus and CAN",
            ),
            # =============================================================
            # STEP 3: IT-P01: stable values identical on every interface
            # Verifies: IT-P01
            # Pass: values that do not change on their own are identical
            # on all four interfaces, unavailable values agree
            # =============================================================
            PDU.compare_all_interfaces(
                name="IT-P01: stable values identical on every interface",
                visa_resource=_hw.PDNODE_IP,
                interfaces=["web", "snmp", "prometheus"],
                other_resources=[_hw.PDNODE_CAN],
                store_to=buf["P01_COMPARE"],
                stop_on_failure=_hw.REQ_STOP,
            ),
            # =============================================================
            # STEP 4: IT-P02: write over web, read back over SNMP
            # Verifies: IT-P02
            # =============================================================
            LTE(
                Act(
                    PDU.verify_write,
                    name="IT-P02: {v} web to SNMP",
                    visa_resource=_hw.PDNODE_IP,
                    assignment=v,
                    write_interface="web",
                    read_interface="snmp",
                    restore=True,
                ),
                over=WRITE_WEB_READ_SNMP,
                name="IT-P02: write over web, read back over SNMP",
                stop_on_failure=_hw.REQ_STOP,
            ),
            # =============================================================
            # STEP 5: IT-P02: write over web, read back over Prometheus
            # Verifies: IT-P02
            # =============================================================
            LTE(
                Act(
                    PDU.verify_write,
                    name="IT-P02: {v} web to Prometheus",
                    visa_resource=_hw.PDNODE_IP,
                    assignment=v,
                    write_interface="web",
                    read_interface="prometheus",
                    restore=True,
                ),
                over=WRITE_WEB_READ_PROMETHEUS,
                name="IT-P02: write over web, read back over Prometheus",
                stop_on_failure=_hw.REQ_STOP,
            ),
            # =============================================================
            # STEP 6: IT-P02: write over SNMP, read back over web
            # Verifies: IT-P02
            # =============================================================
            LTE(
                Act(
                    PDU.verify_write,
                    name="IT-P02: {v} SNMP to web",
                    visa_resource=_hw.PDNODE_IP,
                    assignment=v,
                    write_interface="snmp",
                    read_interface="web",
                    restore=True,
                ),
                over=WRITE_SNMP_READ_WEB,
                name="IT-P02: write over SNMP, read back over web",
                stop_on_failure=_hw.REQ_STOP,
            ),
            # =============================================================
            # STEP 7: IT-P02: write over CAN, read back over web
            # Verifies: IT-P02
            # =============================================================
            LTE(
                Act(
                    PDU.verify_write,
                    name="IT-P02: {v} CAN to web",
                    visa_resource=_hw.PDNODE_CAN,
                    assignment=v,
                    read_resource=_hw.PDNODE_IP,
                    read_interface="web",
                    restore=True,
                ),
                over=WRITE_CAN_READ_WEB,
                name="IT-P02: write over CAN, read back over web",
                stop_on_failure=_hw.REQ_STOP,
            ),
            # =============================================================
            # STEP 8: IT-P02: write values to be kept
            # Verifies: IT-P02
            # Dedicated test board only
            # =============================================================
            LTE(
                Act(
                    PDU.verify_write,
                    name="IT-P02: store {v}",
                    visa_resource=_hw.PDNODE_IP,
                    assignment=v,
                    read_interface="snmp",
                ),
                over=PERSIST_CASES,
                name="IT-P02: write values to be kept",
                stop_on_failure=_hw.REQ_STOP,
                run_if=_hw.DEDICATED_TEST_BOARD,
                skip_reason=(
                    "The board under test is not a dedicated test board, so "
                    "steps that restart it or permanently change its "
                    "configuration are not run."
                ),
            ),
            # =============================================================
            # STEP 9: IT-P02: store and restart
            # Verifies: IT-P02
            # =============================================================
            STE(
                PDU.save_config(
                    name="IT-P02: store the configuration",
                    visa_resource=_hw.PDNODE_IP,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.reset(
                    name="IT-P02: restart",
                    visa_resource=_hw.PDNODE_IP,
                    wait_ready_s=_hw.BOOT_WAIT_S,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                NOP.NOP(
                    name="IT-P02: wait after restart",
                    duration_ms=5000,
                ),
                name="IT-P02: store and restart",
                run_if=_hw.DEDICATED_TEST_BOARD,
                skip_reason=(
                    "The board under test is not a dedicated test board, so "
                    "steps that restart it or permanently change its "
                    "configuration are not run."
                ),
            ),
            # =============================================================
            # STEP 10: IT-P02: stored values kept after a restart
            # Verifies: IT-P02
            # =============================================================
            LTE(
                Act(
                    PDU.expect_value,
                    name="IT-P02: kept after restart {v}",
                    visa_resource=_hw.PDNODE_IP,
                    assignment=v,
                ),
                over=PERSIST_CASES,
                name="IT-P02: stored values kept after a restart",
                stop_on_failure=_hw.REQ_STOP,
                run_if=_hw.DEDICATED_TEST_BOARD,
                skip_reason=(
                    "The board under test is not a dedicated test board, so "
                    "steps that restart it or permanently change its "
                    "configuration are not run."
                ),
            ),
            # =============================================================
            # STEP 11: IT-P02: restore the board configuration
            # Verifies: IT-P02
            # =============================================================
            LTE(
                Act(
                    PDU.verify_write,
                    name="IT-P02: restore {v}",
                    visa_resource=_hw.PDNODE_IP,
                    assignment=v,
                ),
                over=RESTORE_CASES,
                name="IT-P02: restore the board configuration",
                stop_on_failure=_hw.REQ_STOP,
                run_if=_hw.DEDICATED_TEST_BOARD,
                skip_reason=(
                    "The board under test is not a dedicated test board, so "
                    "steps that restart it or permanently change its "
                    "configuration are not run."
                ),
            ),
            # =============================================================
            # STEP 12: IT-P03: unknown ids rejected on every interface
            # Verifies: IT-P03
            # =============================================================
            STE(
                PDU.http_request(
                    name="IT-P03: web unknown parameter",
                    visa_resource=_hw.PDNODE_IP,
                    path="/api/set",
                    method="POST",
                    data="it.unknown=1",
                    expected_status=400,
                    expected_json={"ok": False, "error": "unknown parameter"},
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.snmp_get(
                    name="IT-P03: SNMP unknown object",
                    visa_resource=_hw.PDNODE_IP,
                    oid=".99.1.0",
                    expect_error="noSuchObject",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.snmp_set(
                    name="IT-P03: SNMP set of an unknown object",
                    visa_resource=_hw.PDNODE_IP,
                    oid=".99.1.0",
                    value=1,
                    value_type="i",
                    expect_error="notWritable",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.can_request(
                    name="IT-P03: CAN GET of group 99",
                    visa_resource=_hw.PDNODE_CAN,
                    data="01 63 01 00",
                    expected_status=1,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.can_request(
                    name="IT-P03: CAN SET of group 99",
                    visa_resource=_hw.PDNODE_CAN,
                    data="02 63 01 00 01 00 00 00",
                    expected_status=1,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                name="IT-P03: unknown ids rejected on every interface",
            ),
            # =============================================================
            # STEP 13: IT-P03: invalid writes rejected over the web API
            # Verifies: IT-P03
            # =============================================================
            LTE(
                Act(
                    PDU.expect_write_rejected,
                    name="IT-P03: web rejects {v}",
                    visa_resource=_hw.PDNODE_IP,
                    assignment=v,
                    interface="web",
                ),
                over=REJECT_WEB,
                name="IT-P03: invalid writes rejected over the web API",
                stop_on_failure=_hw.REQ_STOP,
            ),
            # =============================================================
            # STEP 14: IT-P03: invalid writes rejected over SNMP
            # Verifies: IT-P03
            # =============================================================
            LTE(
                Act(
                    PDU.expect_write_rejected,
                    name="IT-P03: SNMP rejects {v}",
                    visa_resource=_hw.PDNODE_IP,
                    assignment=v,
                    interface="snmp",
                ),
                over=REJECT_SNMP,
                name="IT-P03: invalid writes rejected over SNMP",
                stop_on_failure=_hw.REQ_STOP,
            ),
            # =============================================================
            # STEP 15: IT-P03: invalid writes rejected over CAN
            # Verifies: IT-P03
            # =============================================================
            LTE(
                Act(
                    PDU.expect_write_rejected,
                    name="IT-P03: CAN rejects {v}",
                    visa_resource=_hw.PDNODE_CAN,
                    assignment=v,
                ),
                over=REJECT_CAN,
                name="IT-P03: invalid writes rejected over CAN",
                stop_on_failure=_hw.REQ_STOP,
            ),
            # =============================================================
            # STEP 16: IT-P03: error reported per interface
            # Verifies: IT-P03
            # =============================================================
            STE(
                PDU.expect_write_rejected(
                    name="IT-P03: web bad index reports no such instance",
                    visa_resource=_hw.PDNODE_IP,
                    assignment="pd.enable.5=1",
                    interface="web",
                    expected_error="no such instance",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.expect_write_rejected(
                    name="IT-P03: web read-only item reports access denied",
                    visa_resource=_hw.PDNODE_IP,
                    assignment="sys.uptime=5",
                    interface="web",
                    expected_error="access denied",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.expect_write_rejected(
                    name="IT-P03: web out-of-range value reports invalid value",
                    visa_resource=_hw.PDNODE_IP,
                    assignment="can.node_id=200",
                    interface="web",
                    expected_error="invalid value",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.expect_write_rejected(
                    name="IT-P03: SNMP read-only item reports notWritable",
                    visa_resource=_hw.PDNODE_IP,
                    assignment="sys.uptime=5",
                    interface="snmp",
                    expected_error="notWritable",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.expect_write_rejected(
                    name="IT-P03: SNMP malformed value reports wrongType",
                    visa_resource=_hw.PDNODE_IP,
                    assignment="pd.enable.1=abc",
                    interface="snmp",
                    expected_error="wrongType",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.expect_write_rejected(
                    name="IT-P03: SNMP out-of-range value reports wrongValue",
                    visa_resource=_hw.PDNODE_IP,
                    assignment="can.node_id=200",
                    interface="snmp",
                    expected_error="wrongValue",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.expect_write_rejected(
                    name="IT-P03: CAN bad index reports status 2",
                    visa_resource=_hw.PDNODE_CAN,
                    assignment="pd.enable.5=1",
                    expected_error="status 2",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.expect_write_rejected(
                    name="IT-P03: CAN read-only item reports status 3",
                    visa_resource=_hw.PDNODE_CAN,
                    assignment="sys.uptime=5",
                    expected_error="status 3",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.expect_write_rejected(
                    name="IT-P03: CAN out-of-range value reports status 4",
                    visa_resource=_hw.PDNODE_CAN,
                    assignment="can.node_id=200",
                    expected_error="status 4",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                name="IT-P03: error reported per interface",
            ),
            # =============================================================
            # STEP 17: IT-P03: multi-write keeps the pairs before the rejected one
            # Verifies: IT-P03
            # Pass: HTTP 400 naming the rejected pair, the pair before it
            # applied, the pair after it skipped
            # =============================================================
            STE(
                PDU.write_param(
                    name="IT-P03: known value of pd.name.2",
                    visa_resource=_hw.PDNODE_IP,
                    param="pd.name.2",
                    value="IT-P03-known",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.http_request(
                    name="IT-P03: multi-write with an invalid second pair",
                    visa_resource=_hw.PDNODE_IP,
                    path="/api/set",
                    method="POST",
                    data="sys.label=IT-P03+first&can.node_id=200&pd.name.2=IT-P03-skipped",
                    expected_status=400,
                    expected_json={"ok": False, "name": "can.node_id"},
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.expect_value(
                    name="IT-P03: first pair applied",
                    visa_resource=_hw.PDNODE_IP,
                    assignment="sys.label=IT-P03 first",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.expect_value(
                    name="IT-P03: rejected pair unchanged",
                    visa_resource=_hw.PDNODE_IP,
                    assignment="can.node_id=" + str(_hw.CAN_NODE_ID),
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.expect_value(
                    name="IT-P03: later pair skipped",
                    visa_resource=_hw.PDNODE_IP,
                    assignment="pd.name.2=IT-P03-known",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.write_params(
                    name="IT-P03: restore label and name",
                    visa_resource=_hw.PDNODE_IP,
                    values=[
                        ("sys.label", _hw.BOARD_LABEL),
                        ("pd.name.2", _hw.BOARD_PD_NAMES[1]),
                    ],
                    stop_on_failure=_hw.REQ_STOP,
                ),
                name="IT-P03: multi-write keeps the pairs before the rejected one",
            ),
            # =============================================================
            # STEP 18: IT-P04: actions written with 0
            # Verifies: IT-P04
            # Pass: 0 accepted, the unit keeps running: no restart, no reset
            # =============================================================
            LTE(
                Act(
                    PDU.write_param,
                    name="IT-P04: {v} = 0 accepted",
                    visa_resource=_hw.PDNODE_IP,
                    param=v,
                    value=0,
                ),
                over=ACTIONS_ZERO,
                name="IT-P04: actions written with 0",
                stop_on_failure=_hw.REQ_STOP,
            ),
            # =============================================================
            # STEP 19: IT-P04: actions written with 0 stay idle
            # Verifies: IT-P04
            # =============================================================
            STE(
                NOP.NOP(name="IT-P04: wait for a possible restart", duration_ms=3000),
                PDU.read_param(
                    name="IT-P04: no restart after the 0 writes",
                    visa_resource=_hw.PDNODE_IP,
                    param="sys.uptime",
                    min_val=5,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.expect_value(
                    name="IT-P04: node id unchanged, no factory reset",
                    visa_resource=_hw.PDNODE_IP,
                    assignment="can.node_id=" + str(_hw.CAN_NODE_ID),
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.write_param(
                    name="IT-P04: pending change",
                    visa_resource=_hw.PDNODE_IP,
                    param="sys.label",
                    value="IT-P04",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.write_param(
                    name="IT-P04: sys.save = 0",
                    visa_resource=_hw.PDNODE_IP,
                    param="sys.save",
                    value=0,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="IT-P04: change still pending after sys.save = 0",
                    visa_resource=_hw.PDNODE_IP,
                    param="sys.unsaved",
                    expected=1,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                name="IT-P04: actions written with 0 stay idle",
            ),
            # =============================================================
            # STEP 20: IT-P04: actions written with 1 execute, slot actions take a slot number
            # Verifies: IT-P04
            # Pass: completion verified separately from the acceptance
            # =============================================================
            STE(
                PDU.save_config(
                    name="IT-P04: sys.save = 1 stores the pending change",
                    visa_resource=_hw.PDNODE_IP,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.write_param(
                    name="IT-P04: restore the label",
                    visa_resource=_hw.PDNODE_IP,
                    param="sys.label",
                    value=_hw.BOARD_LABEL,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.clear_fault_history(
                    name="IT-P04: sys.clear_fault_history = 1",
                    visa_resource=_hw.PDNODE_IP,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="IT-P04: no resolved flag left in the history",
                    visa_resource=_hw.PDNODE_IP,
                    param="sys.fault_count.6",
                    max_val=1,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.clear_fault(
                    name="IT-P04: pd.fault_clear.1 = 1",
                    visa_resource=_hw.PDNODE_IP,
                    channel=1,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_fault_state(
                    name="IT-P04: PD1 without fault action",
                    visa_resource=_hw.PDNODE_IP,
                    channel=1,
                    expected_state=0,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.expect_write_rejected(
                    name="IT-P04: fw.install takes a slot number, 0 rejected",
                    visa_resource=_hw.PDNODE_IP,
                    assignment="fw.install=0",
                    interface="web",
                    expected_error="invalid value",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.expect_write_rejected(
                    name="IT-P04: fw.capture slot 5 rejected",
                    visa_resource=_hw.PDNODE_IP,
                    assignment="fw.capture=5",
                    interface="web",
                    expected_error="invalid value",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.capture_firmware(
                    name="IT-P04: fw.capture = 4 copies into the spare slot",
                    visa_resource=_hw.PDNODE_IP,
                    slot=3,
                    stop_on_failure=_hw.REQ_STOP,
                    run_if=_hw.DEDICATED_TEST_BOARD,
                    skip_reason=(
                        "The board under test is not a dedicated test board, "
                        "so steps that restart it or permanently change its "
                        "configuration are not run."
                    ),
                ),
                name="IT-P04: actions written with 1 execute, slot actions take a slot number",
            ),
            # =============================================================
            # STEP 21: IT-P05: unavailable measurement on every interface
            # Verifies: IT-P05
            # The PD output current is not measured on hardware 1.0.0: it
            # is unavailable while the port is on
            # =============================================================
            STE(
                PDU.enable_output(
                    name="IT-P05: PD port on, current source not available",
                    visa_resource=_hw.PDNODE_IP,
                    channel=_hw.P05_PD_PORT,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                NOP.NOP(name="IT-P05: measurement cycles", duration_ms=_hw.MEAS_SETTLE_MS),
                PDU.read_param(
                    name="IT-P05: web API reports null",
                    visa_resource=_hw.PDNODE_IP,
                    param=P05_PARAM,
                    interface="web",
                    expect_unavailable=True,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.can_request(
                    name="IT-P05: CAN reports status 6",
                    visa_resource=_hw.PDNODE_CAN,
                    data=P05_CAN_GET,
                    expected_status=6,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.snmp_get(
                    name="IT-P05: SNMPv2c reports noSuchInstance",
                    visa_resource=_hw.PDNODE_IP,
                    oid=P05_PARAM,
                    expect_error="noSuchInstance",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.snmp_get(
                    name="IT-P05: SNMPv1 reports noSuchName",
                    visa_resource=_hw.PDNODE_IP,
                    oid=P05_PARAM,
                    version="1",
                    expect_error="noSuchName",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_metric(
                    name="IT-P05: no metric sample",
                    visa_resource=_hw.PDNODE_IP,
                    metric=P05_METRIC,
                    labels={"port": _hw.P05_PD_PORT},
                    expect_absent=True,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.console_command(
                    name="IT-P05: CLI reports not available",
                    visa_resource=_hw.PDNODE_CONSOLE,
                    command="get " + P05_PARAM,
                    expected_contains="not available",
                    stop_on_failure=_hw.REQ_STOP,
                    run_if=_hw.CONSOLE_CONNECTED,
                    skip_reason=(
                        "The management USB-C console of the board is not "
                        "connected to the test PC."
                    ),
                ),
                name="IT-P05: unavailable measurement on every interface",
            ),
            # =============================================================
            # STEP 22: IT-P05: value available again after the source returns
            # Verifies: IT-P05
            # Pass: with the port off the value is 0 and present everywhere
            # =============================================================
            STE(
                PDU.disable_output(
                    name="IT-P05: PD port off",
                    visa_resource=_hw.PDNODE_IP,
                    channel=_hw.P05_PD_PORT,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                NOP.NOP(name="IT-P05: measurement cycles after off", duration_ms=_hw.MEAS_SETTLE_MS),
                PDU.compare_interfaces(
                    name="IT-P05: value 0 again on web, SNMP and Prometheus",
                    visa_resource=_hw.PDNODE_IP,
                    param=P05_PARAM,
                    interfaces=["web", "snmp", "prometheus"],
                    other_resources=[_hw.PDNODE_CAN],
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="IT-P05: value is 0 with the port off",
                    visa_resource=_hw.PDNODE_IP,
                    param=P05_PARAM,
                    expected=0,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                name="IT-P05: value available again after the source returns",
            ),
        ]

    def post(self):
        return []

    def teardown(self):
        return [
            STE(
                PDU.disable_all_outputs(
                    name="All outputs off",
                    visa_resource=_hw.PDNODE_IP,
                ),
                PDU.disconnect_pdu(
                    name="Disconnect Classic CAN",
                    visa_resource=_hw.PDNODE_CAN,
                ),
                PDU.disconnect_pdu(
                    name="Disconnect web API",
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
        test_class_instance=tc_parameter_access(),
        test_name="tc_parameter_access",
        reports_dir="report_tc_parameter_access",
    )


if __name__ == "__main__":
    sys.exit(main())
