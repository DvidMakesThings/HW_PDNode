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
from UTFW.modules import userInput as UI
from UTFW.instr.PDU_PDNode import pdnode_mini as PDU
from UTFW.instr.PSU_MP711130 import mp711130 as PSU1

_hw = get_hwconfig()

# ==========================================================================
# TEST PARAMETERS
# ==========================================================================

CON = _hw.PDNODE_CONSOLE
LINE_ENDINGS = ["CR", "LF", "CRLF"]

HELP_TOKENS = [
    "help", "status", "list [prefix]", "get <name>", "set <name> <value>", "log",
    "save", "reboot", "factory", "pdreg <port> <reg>", "passwd <new password>",
    "auth on|off|status", "mfg hwrev <revision>", "testmode <activation string> <password>",
]
STATUS_TOKENS = [
    "sys.fw_version", "in.voltage", "pd.enable.1", "pd.attached.1", "pd.measured_voltage.1",
    "pd.contract_voltage.1", "pd.contract_power.1", "usba.voltage.1", "net.active_ip",
]
REGISTER_COMMANDS = ["regs pd1", "regs pd2", "regs pd3", "regs pd4", "regs pac"]

PARAM_LINE = r"^\S+\s+= -?\d+ mV"
REG_LINE_8 = r"^0x[0-9A-F]{2} = 0x[0-9A-F]{2}$|^0x[0-9A-F]{2} : read failed$"
REG_LINE_16 = r"^0x[0-9A-F]{2} = 0x[0-9A-F]{4}$|^0x[0-9A-F]{2} : read failed$"
LOG_LINE = r"^\s*\d+\s+\d+s [IWE] \S"

CAL_CHANNEL = 1
CAL_GAIN_CHANGE = 1001000  # changed coefficient, restored by the factory calibration

USB_ROLE_WAIT_S = 2  # 200 ms debounce, 50 ms poll, margin

# ==========================================================================
# MEASUREMENT BUFFER (auto-populated, do not modify)
# ==========================================================================

buf = MeasurementBuffer()


class tc_usb_console:
    """PDNode-Mini Integration Tests - Management USB and Serial Commands.

    Test objective:
        Verify the management USB port in device and host role and the
        command line on its serial console: help, status, parameter list,
        get and set, log, save, restart and factory reset, register
        read-out, password and protection, manufacturing commands and the
        start of the hardware-test firmware.

        NOTE: Every command is sent as one line; the echo is checked and the
        answer is read up to the next prompt.  Restart, password and
        protection need a dedicated test board, the factory reset
        FACTORY_RESET_ALLOWED, the manufacturing commands MFG_WRITES_ALLOWED,
        the host role an operator with a memory stick.  The valid testmode
        start needs the hardware-test image.

    Major steps:
         1  Management USB in device role
         2  Management USB in host role with a memory stick, only with a
            USB memory stick and an operator
         3  IT-U01: help and unknown command
         4  IT-U02: status shows system, input, PD, USB-A and network
         5  IT-U03, IT-U04: list and get
         6  IT-U04: CR, LF and CRLF line ends
         7  IT-U05: set, text with spaces, errors
         8  IT-U06: log
         9  IT-U07: save and reboot
        10  IT-U07: factory, only if a factory reset is permitted
        11  IT-U08: pdreg
        12  IT-U09: regs of the PD controllers and the PAC1720
        13  IT-U09: regs phy
        14  IT-U11: auth before a password exists, only on a dedicated
            test board without a web password
        15  IT-U10: passwd, only on a dedicated test board
        16  IT-U11: auth status, on, off, only on a dedicated test board
        17  IT-U12, IT-U13: mfg hwrev and mfg calstore, only if
            manufacturing writes are permitted
        18  IT-U14: testmode

    Expected results:
        - Step 1, 2: usb.role 1 with the host, 2 with the stick, stick
          detected, VBUS and console state, no front fault
        - Step 3 to 8: command list, parameter lines, values with units,
          not available instead of 0, usage and error texts, log oldest
          first
        - Step 9, 10: ok, restart, configuration kept, factory defaults
        - Step 11 to 13: one line per register, 8-bit or 16-bit values
        - Step 14 to 16: password rules, protection follows the console
        - Step 17: revision stored and kept after restart, factory
          calibration restored
        - Step 18: refusals, test firmware started and left

    Verifies:
        IT-U01, IT-U02, IT-U03, IT-U04, IT-U05, IT-U06, IT-U07, IT-U08,
        IT-U09, IT-U10, IT-U11, IT-U12, IT-U13, IT-U14, management USB
        section of PDNode_DMT-HW-PDNM-RQIT-V100

    Test setup:
        Management USB-C of the PDNode to the test PC, console port
        PDNODE_CONSOLE.  Ethernet for the cross-checks.  CAN bus for the
        restore after the factory reset.

    Run:
        py -3.13 tc_usb_console.py --hwcfg ..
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
                    password=_hw.WEB_PASSWORD_CURRENT,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.console_wait_ready(
                    name="Console answers",
                    visa_resource=CON,
                    timeout_s=10,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.disable_all_outputs(
                    name="All outputs off",
                    visa_resource=_hw.PDNODE_IP,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                name="Preconditions: PDNode on web API and console, outputs off",
            ),
        ]

    def setup(self):
        v = LTE.var()
        return [
            # =============================================================
            # STEP 1: Management USB in device role
            # Verifies: management USB section
            # =============================================================
            STE(
                PDU.read_param(
                    name="USB: device role with the host attached",
                    visa_resource=_hw.PDNODE_IP,
                    param="usb.role",
                    expected=1,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="USB: host attached",
                    visa_resource=_hw.PDNODE_IP,
                    param="usb.mgmt_attached",
                    expected=1,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="USB: console open",
                    visa_resource=_hw.PDNODE_IP,
                    param="usb.console",
                    expected=1,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.measure_voltage(
                    name="USB: management VBUS",
                    visa_resource=_hw.PDNODE_IP,
                    channel="MGMT",
                    min_val=4.5,
                    max_val=5.5,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="USB: no front port fault",
                    visa_resource=_hw.PDNODE_IP,
                    param="usb.front_fault",
                    expected=0,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_params(
                    name="USB: memory pool statistics in device role",
                    visa_resource=_hw.PDNODE_IP,
                    params=["usb.pool_free", "usb.pool_min_free", "usb.pool_size"],
                    allow_unavailable=False,
                    store_to=buf["USB_POOL_DEVICE"],
                    stop_on_failure=_hw.REQ_STOP,
                ),
                name="Management USB in device role",
            ),
            # =============================================================
            # STEP 2: Management USB in host role with a memory stick
            # Verifies: management USB section
            # Operator with a memory stick
            # =============================================================
            STE(
                PDU.console_close(
                    name="USB: release the console port",
                    visa_resource=CON,
                ),
                UI.wait_for_key(
                    name="USB: host removed, stick inserted",
                    instructions="""
                        1. Unplug the USB-C cable from the PDNode management port.
                        2. Insert the FAT USB stick into the front USB-A port.
                        3. Press Enter.
                    """,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.wait_param(
                    name="USB: host role without the management host",
                    visa_resource=_hw.PDNODE_IP,
                    param="usb.role",
                    expected=2,
                    timeout_s=USB_ROLE_WAIT_S,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.wait_param(
                    name="USB: memory stick mounted",
                    visa_resource=_hw.PDNODE_IP,
                    param="usb.stick",
                    expected=1,
                    timeout_s=10,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="USB: no front port fault in host role",
                    visa_resource=_hw.PDNODE_IP,
                    param="usb.front_fault",
                    expected=0,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_params(
                    name="USB: memory pool statistics in host role",
                    visa_resource=_hw.PDNODE_IP,
                    params=["usb.pool_free", "usb.pool_min_free", "usb.pool_size"],
                    allow_unavailable=False,
                    store_to=buf["USB_POOL_HOST"],
                    stop_on_failure=_hw.REQ_STOP,
                ),
                UI.wait_for_key(
                    name="USB: stick removed, host attached again",
                    instructions="""
                        1. Remove the USB stick from the front USB-A port.
                        2. Plug the USB-C cable into the PDNode management port again.
                        3. Press Enter.
                    """,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.wait_param(
                    name="USB: device role again",
                    visa_resource=_hw.PDNODE_IP,
                    param="usb.role",
                    expected=1,
                    timeout_s=USB_ROLE_WAIT_S + 3,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.console_wait_ready(
                    name="USB: console answers again",
                    visa_resource=CON,
                    timeout_s=15,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                name="Management USB in host role with a memory stick",
                run_if=_hw.OPERATOR_STEPS and _hw.FIXTURE_USB_STICK,
                skip_reason=(
                    "No USB memory stick is inserted in the front USB-A port, "
                    "or no operator is present at the test bench."
                ),
            ),
            # =============================================================
            # STEP 3: IT-U01: help and unknown command
            # Verifies: IT-U01
            # =============================================================
            STE(
                PDU.console_command(
                    name="IT-U01: help lists commands and syntax",
                    visa_resource=CON,
                    command="help",
                    expected_contains=HELP_TOKENS,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.console_command(
                    name="IT-U01: unknown command directs to help",
                    visa_resource=CON,
                    command="nosuchcommand",
                    expected_contains='unknown command, try "help"',
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.console_command(
                    name="IT-U01: commands are case sensitive",
                    visa_resource=CON,
                    command="HELP",
                    expected_contains='unknown command, try "help"',
                    stop_on_failure=_hw.REQ_STOP,
                ),
                name="IT-U01: help and unknown command",
            ),
            # =============================================================
            # STEP 4: IT-U02: status shows system, input, PD, USB-A and network
            # Verifies: IT-U02
            # =============================================================
            PDU.console_command(
                name="IT-U02: status shows system, input, PD, USB-A and network",
                visa_resource=CON,
                command="status",
                expected_contains=STATUS_TOKENS,
                timeout_s=10,
                store_to=buf["U02_STATUS"],
                stop_on_failure=_hw.REQ_STOP,
            ),
            # =============================================================
            # STEP 5: IT-U03, IT-U04: list and get
            # Verifies: IT-U03, IT-U04
            # =============================================================
            STE(
                PDU.console_command(
                    name="IT-U03: list shows instances, units, rw and actions",
                    visa_resource=CON,
                    command="list",
                    expected_contains=["pd.enable.4", "[rw]", "(action)", " mV"],
                    timeout_s=20,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.console_command(
                    name="IT-U03: list pd. shows only PD parameters",
                    visa_resource=CON,
                    command="list pd.",
                    expected_contains=["pd.enable.1", "pd.restart.1"],
                    not_contains=["usba.", "sys.", "in.voltage"],
                    timeout_s=10,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.console_command(
                    name="IT-U04: get in.voltage prints one value with unit",
                    visa_resource=CON,
                    command="get in.voltage",
                    expected_regex=r"^in\.voltage\s+= \d+ mV$",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.console_command(
                    name="IT-U04: get without instance prints all instances",
                    visa_resource=CON,
                    command="get pd.enable",
                    expected_contains=["pd.enable.1", "pd.enable.2", "pd.enable.3", "pd.enable.4"],
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.console_command(
                    name="IT-U04: get with instance prints one instance",
                    visa_resource=CON,
                    command="get pd.enable.2",
                    expected_regex=r"^pd\.enable\.2\s+= 0\s+\[rw\]$",
                    not_contains="pd.enable.3",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.console_command(
                    name="IT-U04: missing name reports unknown parameter",
                    visa_resource=CON,
                    command="get nosuch.param",
                    expected_contains="unknown parameter",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                name="IT-U03, IT-U04: list and get",
            ),
            # =============================================================
            # STEP 6: IT-U04: CR, LF and CRLF line ends
            # Verifies: IT-U04
            # =============================================================
            LTE(
                Act(
                    PDU.console_command,
                    name="IT-U04: get sys.name ended by {v}",
                    visa_resource=CON,
                    command="get sys.name",
                    expected_contains=_hw.PRODUCT_NAME,
                    line_ending=v,
                ),
                over=LINE_ENDINGS,
                name="IT-U04: CR, LF and CRLF line ends",
                stop_on_failure=_hw.REQ_STOP,
            ),
            # =============================================================
            # STEP 7: IT-U05: set, text with spaces, errors
            # Verifies: IT-U05
            # =============================================================
            STE(
                PDU.console_command(
                    name="IT-U05: set keeps spaces in text",
                    visa_resource=CON,
                    command="set sys.label Rack 3 left",
                    expected_contains="ok",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.expect_value(
                    name="IT-U05: label over the web API",
                    visa_resource=_hw.PDNODE_IP,
                    assignment="sys.label=Rack 3 left",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.console_command(
                    name="IT-U05: out-of-range value reports the parameter error",
                    visa_resource=CON,
                    command="set can.node_id 200",
                    expected_contains="invalid value",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.console_command(
                    name="IT-U05: read-only item reports access denied",
                    visa_resource=CON,
                    command="set sys.uptime 5",
                    expected_contains="access denied",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.console_command(
                    name="IT-U05: missing value returns usage",
                    visa_resource=CON,
                    command="set sys.label",
                    expected_contains="usage: set <name> <value>",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.console_command(
                    name="IT-U05: unknown name returns usage",
                    visa_resource=CON,
                    command="set nosuch.param 1",
                    expected_contains="usage: set <name> <value>",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.write_param(
                    name="IT-U05: restore the label",
                    visa_resource=_hw.PDNODE_IP,
                    param="sys.label",
                    value=_hw.BOARD_LABEL,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                name="IT-U05: set, text with spaces, errors",
            ),
            # =============================================================
            # STEP 8: IT-U06: log
            # Verifies: IT-U06
            # =============================================================
            STE(
                PDU.console_command(
                    name="IT-U06: log with sequence, uptime, severity and message",
                    visa_resource=CON,
                    command="log",
                    expected_regex=LOG_LINE,
                    timeout_s=10,
                    store_to=buf["U06_LOG"],
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_event_log(
                    name="IT-U06: same log oldest first over the web API",
                    visa_resource=_hw.PDNODE_IP,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                name="IT-U06: log",
            ),
            # =============================================================
            # STEP 9: IT-U07: save and reboot
            # Verifies: IT-U07, see IT-B02 to IT-B04
            # =============================================================
            STE(
                PDU.write_param(
                    name="IT-U07: pending change",
                    visa_resource=_hw.PDNODE_IP,
                    param="sys.label",
                    value="IT-U07",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.console_command(
                    name="IT-U07: save stores at once",
                    visa_resource=CON,
                    command="save",
                    expected_contains="ok",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                NOP.NOP(
                    name="IT-U07: wait for 1 seconds",
                    duration_ms=1000
                ),
                PDU.read_param(
                    name="IT-U07: nothing pending after save",
                    visa_resource=_hw.PDNODE_IP,
                    param="sys.unsaved",
                    expected=0,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.console_command(
                    name="IT-U07: reboot restarts the unit",
                    visa_resource=CON,
                    command="reboot",
                    expect_reset=True,
                    reset_wait_s=_hw.BOOT_WAIT_S,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                    run_if=_hw.DEDICATED_TEST_BOARD,
                    skip_reason=(
                        "The board under test is not a dedicated test board, "
                        "so steps that restart it or permanently change its "
                        "configuration are not run."
                    ),
                ),
                PDU.wait_ready(
                    name="IT-U07: web API back after reboot",
                    visa_resource=_hw.PDNODE_IP,
                    timeout_s=_hw.BOOT_WAIT_S,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                    run_if=_hw.DEDICATED_TEST_BOARD,
                    skip_reason=(
                        "The board under test is not a dedicated test board, "
                        "so steps that restart it or permanently change its "
                        "configuration are not run."
                    ),
                ),
                PDU.read_param(
                    name="IT-U07: uptime restarted",
                    visa_resource=_hw.PDNODE_IP,
                    param="sys.uptime",
                    max_val=_hw.BOOT_WAIT_S,
                    stop_on_failure=_hw.REQ_STOP,
                    run_if=_hw.DEDICATED_TEST_BOARD,
                    skip_reason=(
                        "The board under test is not a dedicated test board, "
                        "so steps that restart it or permanently change its "
                        "configuration are not run."
                    ),
                ),
                PDU.expect_value(
                    name="IT-U07: saved label kept",
                    visa_resource=_hw.PDNODE_IP,
                    assignment="sys.label=IT-U07",
                    stop_on_failure=_hw.REQ_STOP,
                    run_if=_hw.DEDICATED_TEST_BOARD,
                    skip_reason=(
                        "The board under test is not a dedicated test board, "
                        "so steps that restart it or permanently change its "
                        "configuration are not run."
                    ),
                ),
                PDU.console_wait_ready(
                    name="IT-U07: console back after reboot",
                    visa_resource=CON,
                    timeout_s=_hw.BOOT_WAIT_S,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                    run_if=_hw.DEDICATED_TEST_BOARD,
                    skip_reason=(
                        "The board under test is not a dedicated test board, "
                        "so steps that restart it or permanently change its "
                        "configuration are not run."
                    ),
                ),
                PDU.write_param(
                    name="IT-U07: restore the label",
                    visa_resource=_hw.PDNODE_IP,
                    param="sys.label",
                    value=_hw.BOARD_LABEL,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                name="IT-U07: save and reboot",
            ),
            # =============================================================
            # STEP 10: IT-U07: factory
            # Verifies: IT-U07
            # =============================================================
            STE(
                PDU.console_command(
                    name="IT-U07: factory resets and restarts",
                    visa_resource=CON,
                    command="factory",
                    expect_reset=True,
                    reset_wait_s=_hw.BOOT_WAIT_S,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.connect(
                    name="IT-U07: unit answers on the default node 1",
                    visa_resource=_hw.PDNODE_CAN_FACTORY,
                    can_bitrate=_hw.CAN_NOMINAL_BITRATE,
                    timeout_ms=_hw.BOOT_WAIT_S * 1000,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.read_param(
                    name="IT-U07: default status period",
                    visa_resource=_hw.PDNODE_CAN_FACTORY,
                    param="can.status_period",
                    expected=1000,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="IT-U07: DHCP disabled after factory reset",
                    visa_resource=_hw.PDNODE_CAN_FACTORY,
                    param="net.dhcp",
                    expected=0,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="IT-U07: static IPv4 address after factory reset",
                    visa_resource=_hw.PDNODE_CAN_FACTORY,
                    param="net.active_ip",
                    expected=_hw.PDNODE_FACTORY_IP,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.write_params(
                    name="IT-U07: restore the board configuration over CAN",
                    visa_resource=_hw.PDNODE_CAN_FACTORY,
                    values=_hw.RESTORE_AFTER_FACTORY,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.reset(
                    name="IT-U07: restart with the board configuration",
                    visa_resource=_hw.PDNODE_CAN_FACTORY,
                    wait_ready_s=_hw.BOOT_WAIT_S,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.disconnect_pdu(
                    name="IT-U07: release the adapter channel",
                    visa_resource=_hw.PDNODE_CAN_FACTORY,
                ),
                PDU.wait_ready(
                    name="IT-U07: web API at the board address",
                    visa_resource=_hw.PDNODE_IP,
                    timeout_s=_hw.BOOT_WAIT_S,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.console_wait_ready(
                    name="IT-U07: console back after factory",
                    visa_resource=CON,
                    timeout_s=_hw.BOOT_WAIT_S,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.disable_all_outputs(
                    name="IT-U07: outputs off after the factory defaults",
                    visa_resource=_hw.PDNODE_IP,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                name="IT-U07: factory",
                run_if=_hw.FACTORY_RESET_ALLOWED,
                skip_reason=(
                    "Resetting this board to its factory defaults is not "
                    "permitted."
                ),
            ),
            # =============================================================
            # STEP 11: IT-U08: pdreg
            # Verifies: IT-U08, IT-U09
            # =============================================================
            STE(
                PDU.enable_output(
                    name="IT-U08: PD1 on, controller powered",
                    visa_resource=_hw.PDNODE_IP,
                    channel=1,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                NOP.NOP(name="IT-U08: controller start", duration_ms=1500),
                PDU.console_command(
                    name="IT-U08: pdreg with a decimal address",
                    visa_resource=CON,
                    command="pdreg 1 0",
                    expected_regex=r"^0x[0-9A-F]{2}$",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.console_command(
                    name="IT-U08: pdreg with a hexadecimal address",
                    visa_resource=CON,
                    command="pdreg 1 0x01",
                    expected_regex=r"^0x[0-9A-F]{2}$",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.console_command(
                    name="IT-U08: pdreg without register returns usage",
                    visa_resource=CON,
                    command="pdreg 1",
                    expected_contains="usage: pdreg <port> <reg>",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.console_command(
                    name="IT-U08: pdreg of an unpowered port reports the read failure",
                    visa_resource=CON,
                    command="pdreg 2 0",
                    expected_regex=r"^0x[0-9A-F]{2}$|^read failed$",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                name="IT-U08: pdreg",
            ),
            # =============================================================
            # STEP 12: IT-U09: regs of the PD controllers and the PAC1720
            # Verifies: IT-U09
            # =============================================================
            LTE(
                Act(
                    PDU.console_command,
                    name="IT-U09: {v} one 8-bit result per register",
                    visa_resource=CON,
                    command=v,
                    expected_regex=REG_LINE_8,
                    not_contains="usage:",
                    timeout_s=10,
                ),
                over=REGISTER_COMMANDS,
                name="IT-U09: regs of the PD controllers and the PAC1720",
                stop_on_failure=_hw.REQ_STOP,
            ),
            # =============================================================
            # STEP 13: IT-U09: regs phy
            # Verifies: IT-U09
            # =============================================================
            STE(
                PDU.console_command(
                    name="IT-U09: regs phy one 16-bit result per register",
                    visa_resource=CON,
                    command="regs phy",
                    expected_regex=REG_LINE_16,
                    not_contains="usage:",
                    timeout_s=10,
                    store_to=buf["U09_PHY"],
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_registers(
                    name="IT-U09: same PHY registers over the web API",
                    visa_resource=_hw.PDNODE_IP,
                    device="phy",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.disable_output(
                    name="IT-U09: PD1 off",
                    visa_resource=_hw.PDNODE_IP,
                    channel=1,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                name="IT-U09: regs phy",
            ),
            # =============================================================
            # STEP 14: IT-U11: auth before a password exists
            # Verifies: IT-U11
            # =============================================================
            STE(
                PDU.console_command(
                    name="IT-U11: auth status without a password",
                    visa_resource=CON,
                    command="auth status",
                    expected_contains="protection off, password not set",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.console_command(
                    name="IT-U11: auth on refused without a password",
                    visa_resource=CON,
                    command="auth on",
                    expected_contains="no password set",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                name="IT-U11: auth before a password exists",
                run_if=_hw.DEDICATED_TEST_BOARD and _hw.WEB_PASSWORD_CURRENT is None,
                skip_reason=(
                    "This step needs a dedicated test board without a web "
                    "password, and the board under test is not such a board."
                ),
            ),
            # =============================================================
            # STEP 15: IT-U10: passwd
            # Verifies: IT-U10
            # Dedicated test board only: credential change
            # =============================================================
            STE(
                PDU.console_command(
                    name="IT-U10: password with a space refused",
                    visa_resource=CON,
                    command="passwd two words",
                    expected_contains="a password with spaces can only be set on the web page",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.console_command(
                    name="IT-U10: password of 7 characters refused",
                    visa_resource=CON,
                    command="passwd short-7",
                    expected_contains="password does not meet the requirements",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.console_command(
                    name="IT-U10: password of 64 characters refused",
                    visa_resource=CON,
                    command="passwd " + "P" * 64,
                    expected_contains="password does not meet the requirements",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.console_command(
                    name="IT-U10: password set without the old one",
                    visa_resource=CON,
                    command="passwd " + _hw.WEB_PASSWORD,
                    expected_contains="ok",
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.web_login(
                    name="IT-U10: login with the new password",
                    visa_resource=_hw.PDNODE_IP,
                    password=_hw.WEB_PASSWORD,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                name="IT-U10: passwd",
                run_if=_hw.DEDICATED_TEST_BOARD,
                skip_reason=(
                    "The board under test is not a dedicated test board, so "
                    "steps that restart it or permanently change its "
                    "configuration are not run."
                ),
            ),
            # =============================================================
            # STEP 16: IT-U11: auth status, on, off
            # Verifies: IT-U11
            # =============================================================
            STE(
                PDU.console_command(
                    name="IT-U11: auth status with a password",
                    visa_resource=CON,
                    command="auth status",
                    expected_contains="protection off, password set",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.console_command(
                    name="IT-U11: auth on",
                    visa_resource=CON,
                    command="auth on",
                    expected_contains="ok",
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.read_auth_state(
                    name="IT-U11: protection on over HTTP",
                    visa_resource=_hw.PDNODE_IP,
                    expected_enabled=True,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.http_request(
                    name="IT-U11: API refused without login",
                    visa_resource=_hw.PDNODE_IP,
                    path="/api/params",
                    params={"p": "sys.name"},
                    authenticated=False,
                    expected_status=401,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.console_command(
                    name="IT-U11: auth off",
                    visa_resource=CON,
                    command="auth off",
                    expected_contains="ok",
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.read_auth_state(
                    name="IT-U11: protection off over HTTP",
                    visa_resource=_hw.PDNODE_IP,
                    expected_enabled=False,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.http_request(
                    name="IT-U11: API open without login",
                    visa_resource=_hw.PDNODE_IP,
                    path="/api/params",
                    params={"p": "sys.name"},
                    authenticated=False,
                    expected_status=200,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                name="IT-U11: auth status, on, off",
                run_if=_hw.DEDICATED_TEST_BOARD,
                skip_reason=(
                    "The board under test is not a dedicated test board, so "
                    "steps that restart it or permanently change its "
                    "configuration are not run."
                ),
            ),
            # =============================================================
            # STEP 17: IT-U12, IT-U13: mfg hwrev and mfg calstore
            # Verifies: IT-U12, IT-U13, see IT-B06
            # Overwrites factory data: MFG_WRITES_ALLOWED only
            # =============================================================
            STE(
                PDU.console_command(
                    name="IT-U12: revision of 8 characters refused",
                    visa_resource=CON,
                    command="mfg hwrev 12345678",
                    expected_contains="failed",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.console_command(
                    name="IT-U12: store the hardware revision",
                    visa_resource=CON,
                    command="mfg hwrev " + _hw.EXPECTED_HW_VERSION,
                    expected_contains="ok",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.console_command(
                    name="IT-U12: restart",
                    visa_resource=CON,
                    command="reboot",
                    expect_reset=True,
                    reset_wait_s=_hw.BOOT_WAIT_S,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.wait_ready(
                    name="IT-U12: web API back",
                    visa_resource=_hw.PDNODE_IP,
                    timeout_s=_hw.BOOT_WAIT_S,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.read_param(
                    name="IT-U12: sys.hw_version after the restart",
                    visa_resource=_hw.PDNODE_IP,
                    param="sys.hw_version",
                    expected=_hw.EXPECTED_HW_VERSION,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.console_wait_ready(
                    name="IT-U12: console back",
                    visa_resource=CON,
                    timeout_s=_hw.BOOT_WAIT_S,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.read_param(
                    name="IT-U13: active gain before calstore",
                    visa_resource=_hw.PDNODE_IP,
                    param="cal.gain." + str(CAL_CHANNEL),
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.wait_param(
                    name="IT-U13: previous settings save finished",
                    visa_resource=_hw.PDNODE_IP,
                    param="sys.unsaved",
                    expected=0,
                    timeout_s=5,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="IT-U13: I2C error count before calstore",
                    visa_resource=_hw.PDNODE_IP,
                    param="sys.i2c_errors",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                NOP.NOP(name="IT-U13: settle after restart before calstore", duration_ms=1000),
                PDU.console_command(
                    name="IT-U13: store the active calibration as factory calibration",
                    visa_resource=CON,
                    command="mfg calstore",
                    expected_contains="ok",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="IT-U13: no new I2C errors during calstore",
                    visa_resource=_hw.PDNODE_IP,
                    param="sys.i2c_errors",
                    expect_change="same",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="IT-U13: settings clean after calstore",
                    visa_resource=_hw.PDNODE_IP,
                    param="sys.unsaved",
                    expected=0,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="IT-U13: factory calibration present after calstore",
                    visa_resource=_hw.PDNODE_IP,
                    param="cal.factory_present",
                    expected=1,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.reset(
                    name="IT-U13: restart to reload the factory record from EEPROM",
                    visa_resource=_hw.PDNODE_IP,
                    wait_ready_s=_hw.BOOT_WAIT_S,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.console_wait_ready(
                    name="IT-U13: console back after calstore restart",
                    visa_resource=CON,
                    timeout_s=_hw.BOOT_WAIT_S,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.read_param(
                    name="IT-U13: factory calibration still present after restart",
                    visa_resource=_hw.PDNODE_IP,
                    param="cal.factory_present",
                    expected=1,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.write_param(
                    name="IT-U13: change one coefficient",
                    visa_resource=_hw.PDNODE_IP,
                    param="cal.gain." + str(CAL_CHANNEL),
                    value=CAL_GAIN_CHANGE,
                    verify=True,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.restore_factory_calibration(
                    name="IT-U13: cal.restore_factory = 1",
                    visa_resource=_hw.PDNODE_IP,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="IT-U13: factory calibration restored the stored gain",
                    visa_resource=_hw.PDNODE_IP,
                    param="cal.gain." + str(CAL_CHANNEL),
                    expect_change="same",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                name="IT-U12, IT-U13: mfg hwrev and mfg calstore",
                run_if=_hw.MFG_WRITES_ALLOWED,
                skip_reason=(
                    "Writing the hardware revision and the calibration data "
                    "of this board is not permitted."
                ),
            ),
            # =============================================================
            # STEP 18: IT-U14: testmode
            # Verifies: IT-U14
            # =============================================================
            STE(
                PDU.console_command(
                    name="IT-U14: wrong activation string returns usage",
                    visa_resource=CON,
                    command="testmode PDNM-WRONG-STRING " + _hw.WEB_PASSWORD,
                    expected_contains="usage: testmode",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.console_command(
                    name="IT-U14: missing password returns usage",
                    visa_resource=CON,
                    command="testmode " + _hw.TESTMODE_ACTIVATION,
                    expected_contains="usage: testmode",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.console_command(
                    name="IT-U14: wrong password refused",
                    visa_resource=CON,
                    command="testmode " + _hw.TESTMODE_ACTIVATION + " wrong-password-1",
                    expected_contains="refused: wrong password",
                    stop_on_failure=_hw.REQ_STOP,
                    run_if=_hw.DEDICATED_TEST_BOARD or _hw.WEB_PASSWORD_CURRENT,
                    skip_reason=(
                        "The board has no web password and is not a dedicated "
                        "test board on which one could be set, so a wrong "
                        "password cannot be tested."
                    ),
                ),
                NOP.NOP(
                    name="IT-U14: wait for the wrong-password block to expire",
                    duration_ms=_hw.AUTH_THROTTLE_WAIT_MS,
                    run_if=_hw.HW_TEST_FIRMWARE and _hw.DEDICATED_TEST_BOARD,
                    skip_reason="The hardware-test firmware will not be started.",
                ),
                PDU.console_command(
                    name="IT-U14: valid credentials start the test firmware",
                    visa_resource=CON,
                    command="testmode " + _hw.TESTMODE_ACTIVATION + " " + _hw.WEB_PASSWORD,
                    expected_contains="starting the test firmware",
                    expect_reset=True,
                    reset_wait_s=_hw.BOOT_WAIT_S,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                    run_if=_hw.HW_TEST_FIRMWARE and _hw.DEDICATED_TEST_BOARD,
                    skip_reason=(
                        "The hardware-test firmware is not programmed on a "
                        "dedicated test board, so the test firmware cannot be "
                        "started."
                    ),
                ),
                PDU.console_wait_ready(
                    name="IT-U14: hardware-test console answers",
                    visa_resource=CON,
                    mode="test",
                    timeout_s=_hw.BOOT_WAIT_S,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                    run_if=_hw.HW_TEST_FIRMWARE and _hw.DEDICATED_TEST_BOARD,
                    skip_reason=(
                        "The hardware-test firmware is not programmed on a "
                        "dedicated test board, so the test firmware cannot be "
                        "started."
                    ),
                ),
                PDU.console_command(
                    name="IT-U14: exit back to the application",
                    visa_resource=CON,
                    command="exit",
                    mode="test",
                    expected_contains="OK restarting the application",
                    expect_reset=True,
                    reset_wait_s=_hw.BOOT_WAIT_S,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                    run_if=_hw.HW_TEST_FIRMWARE and _hw.DEDICATED_TEST_BOARD,
                    skip_reason=(
                        "The hardware-test firmware is not programmed on a "
                        "dedicated test board, so the test firmware cannot be "
                        "started."
                    ),
                ),
                PDU.console_wait_ready(
                    name="IT-U14: application console answers again",
                    visa_resource=CON,
                    timeout_s=_hw.BOOT_WAIT_S,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                    run_if=_hw.HW_TEST_FIRMWARE and _hw.DEDICATED_TEST_BOARD,
                    skip_reason=(
                        "The hardware-test firmware is not programmed on a "
                        "dedicated test board, so the test firmware cannot be "
                        "started."
                    ),
                ),
                # USB can already answer while Ethernet is still starting.
                # Poll a read before teardown sends its first output write.
                PDU.wait_ready(
                    name="IT-U14: application web API answers again",
                    visa_resource=_hw.PDNODE_IP,
                    timeout_s=_hw.BOOT_WAIT_S,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                    run_if=_hw.HW_TEST_FIRMWARE and _hw.DEDICATED_TEST_BOARD,
                    skip_reason="The hardware-test firmware was not started.",
                ),
                name="IT-U14: testmode",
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
                PDU.read_params(
                    name="Capture storage state even if the calibration command failed",
                    visa_resource=_hw.PDNODE_IP,
                    params=["sys.unsaved", "sys.i2c_errors", "cal.factory_present"],
                    run_if=_hw.MFG_WRITES_ALLOWED,
                    skip_reason="Manufacturing writes are disabled.",
                ),
                PDU.write_param(
                    name="Restore the label",
                    visa_resource=_hw.PDNODE_IP,
                    param="sys.label",
                    value=_hw.BOARD_LABEL,
                ),
                PDU.console_command(
                    name="Password protection off",
                    visa_resource=CON,
                    command="auth off",
                    run_if=_hw.DEDICATED_TEST_BOARD,
                    skip_reason=(
                        "The board under test is not a dedicated test board, "
                        "so steps that restart it or permanently change its "
                        "configuration are not run."
                    ),
                ),
                PDU.console_close(
                    name="Close console",
                    visa_resource=CON,
                ),
                PDU.disconnect_pdu(
                    name="Disconnect PDNode",
                    visa_resource=_hw.PDNODE_IP,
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
        test_class_instance=tc_usb_console(),
        test_name="tc_usb_console",
        reports_dir="report_tc_usb_console",
    )


if __name__ == "__main__":
    sys.exit(main())
