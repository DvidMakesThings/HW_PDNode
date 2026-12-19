#!/usr/bin/env python3

import sys

from UTFW.core import (
    MeasurementBuffer,
    STE,
    LTE,
    Act,
    run_test_with_teardown,
    get_hwconfig,
    TestAction,
    build_step_meta,
    set_step_got,
)
from UTFW.modules import nop as NOP
from UTFW.modules import userInput as UI
from UTFW.instr.PDU_PDNode import pdnode_mini as PDU
from UTFW.instr.PSU_MP711130 import mp711130 as PSU1
from UTFW.instr.PDU_PDNode.console_access import _console
from UTFW.instr.PDU_PDNode.commands.console import ConsoleError

_hw = get_hwconfig()

# ==========================================================================
# TEST PARAMETERS
# ==========================================================================

CON = _hw.PDNODE_CONSOLE
PASSWORD = _hw.WEB_PASSWORD_CURRENT or _hw.WEB_PASSWORD

# IT-T05 to IT-T12: tests of the sequence that need no operator, per requirement
TESTS_T05 = ["tca", "mcp"]
TESTS_T06 = ["mux", "adc", "ina"]
TESTS_T07 = ["pac", "mpq"]
TESTS_T08 = ["eeprom", "xspi"]
TESTS_T09 = ["phy"]
TESTS_T10 = ["canterm", "cansupply"]
TESTS_T11 = ["cdc"]
TESTS_T12 = ["gpio"]
HELP_TOKENS = ["info", "auth <password>", "test <name>|all", "meas", "exit", "tests:", "tca", "wdg"]
TEST_ALL_TIMEOUT_S = 180

def _exit_test_firmware(name, console, reset_wait_s, **kwargs):
    """Ask the console which firmware runs; send exit only to the test firmware."""
    meta = build_step_meta(command="console test: info, exit if firmware=test")

    def execute():
        con = _console(console)
        try:
            info = con.command("info", "\r\n", "test", 3.0)["text"]
        except ConsoleError:
            info = ""
        if "firmware=test" not in info:
            set_step_got(meta, "application running, no exit")
            return "application"
        answer = con.command("exit", "\r\n", "test", 5.0, True, reset_wait_s)["text"]
        if "OK restarting the application" not in answer:
            raise RuntimeError(f"exit not confirmed: {answer!r}")
        set_step_got(meta, "test firmware exited")
        return "exited"

    return TestAction(name, execute, metadata=meta, **kwargs)


GPIO_LED = 1  # BSP_SIG_PHY_LINK_LED, harmless output
GPIO_INVALID = 9  # first input signal, not drivable
PHY_ID1 = "0x0022"  # KSZ8081 PHY identifier 1

INFO_REGEX = r"^OK firmware=test version=\S+ hardware=\S+ reset_cause=0x[0-9A-F]{2} authorised="

# ==========================================================================
# MEASUREMENT BUFFER (auto-populated, do not modify)
# ==========================================================================

buf = MeasurementBuffer()


class tc_hardware_test_console:
    """PDNode-Mini Integration Tests - Hardware-Test Console.

    Test objective:
        Start the hardware-test firmware with testmode, run every hardware
        test and the register, measurement and output commands of its
        console, and return to the application.

        NOTE: Needs the hardware-test image, flag HW_TEST_FIRMWARE, a web
        password on the board and a dedicated test board: the writing tests
        and register writes are authorised with the password.  The CAN
        test needs a second node that acknowledges, the msc test and the
        heartbeat check an operator.  A test run that stops in the test
        firmware leaves the board there: a reset or power cycle starts the
        application again.

    Major steps:
         1  Start the hardware-test firmware
         2  IT-T01: help and info
         3  IT-T02: authorisation and refusals
         4  IT-T03: I2C switch reset, expander initialised
         5  IT-T04: the sequence tests end with a summary
         6  IT-T05: switch and expander
         7  IT-T06: multiplexer, ADC and current sense
         8  IT-T07: power monitor and PD controllers
         9  IT-T08: EEPROM and external flash, read only
        10  IT-T09: PHY
        11  IT-T10: CAN termination and supply
        12  IT-T11: serial access
        13  IT-T12: signals and power good
        14  IT-T09, IT-T11, IT-T12: tests with an operator, only with an
            operator at the test bench
        15  IT-T13: writing tests after authorisation
        16  IT-T14: watchdog
        17  IT-T15 to IT-T17: register commands
        18  IT-T18: supply measurement
        19  IT-T19: output commands
        20  IT-T20: exit to the application

    Expected results:
        - Step 1: test firmware answers after the restart
        - Step 2, 3: command list, identification, authorisation state,
          unauthorised writes refused
        - Step 4 to 15: OK, RESULT PASS for every test, SUMMARY with the 17
          sequence tests and no failure, writing tests PASS
        - Step 16: watchdog reset, test firmware again, reset cause reported
        - Step 17 to 19: register values, samples with OK, outputs set,
          invalid targets refused
        - Step 20: application with the configured start-up states

    Verifies:
        IT-T01, IT-T02, IT-T03, IT-T04, IT-T05, IT-T06, IT-T07, IT-T08,
        IT-T09, IT-T10, IT-T11, IT-T12, IT-T13, IT-T14, IT-T15, IT-T16,
        IT-T17, IT-T18, IT-T19, IT-T20, IT-U14

    Test setup:
        Management USB-C to the test PC, console port PDNODE_CONSOLE.
        Ethernet for the check after the return.  Second CAN node
        acknowledging Classic and FD frames for test can.

    Run:
        py -3.13 tc_hardware_test_console.py --hwcfg ..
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
                PDU.disable_all_outputs(
                    name="All outputs and CAN supply off",
                    visa_resource=_hw.PDNODE_IP,
                    include_can_supply=True,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.read_param(
                    name="Web password set for testmode",
                    visa_resource=_hw.PDNODE_IP,
                    param="auth.password_set",
                    expected=1,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.console_wait_ready(
                    name="Application console answers",
                    visa_resource=CON,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.disconnect_pdu(
                    name="Release the web connection",
                    visa_resource=_hw.PDNODE_IP,
                ),
                name="Preconditions: outputs off, password set, console ready",
            ),
        ]

    def setup(self):
        v = LTE.var()
        return [
            # =============================================================
            # STEP 1: Start the hardware-test firmware
            # Verifies: IT-U14
            # =============================================================
            STE(
                PDU.console_command(
                    name="IT-U14: testmode with valid credentials",
                    visa_resource=CON,
                    command="testmode " + _hw.TESTMODE_ACTIVATION + " " + PASSWORD,
                    expected_contains="starting the test firmware",
                    expect_reset=True,
                    reset_wait_s=_hw.BOOT_WAIT_S,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.console_wait_ready(
                    name="IT-U14: hardware-test console answers",
                    visa_resource=CON,
                    mode="test",
                    timeout_s=_hw.BOOT_WAIT_S,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                name="Start the hardware-test firmware",
            ),
            # =============================================================
            # STEP 2: IT-T01: help and info
            # Verifies: IT-T01
            # =============================================================
            STE(
                PDU.console_command(
                    name="IT-T01: help lists commands and test names",
                    visa_resource=CON,
                    command="help",
                    mode="test",
                    expected_contains=HELP_TOKENS,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.console_command(
                    name="IT-T01: info identifies the test firmware, not authorised",
                    visa_resource=CON,
                    command="info",
                    mode="test",
                    expected_regex=INFO_REGEX + "0$",
                    store_to=buf["T01_INFO"],
                    stop_on_failure=_hw.REQ_STOP,
                ),
                name="IT-T01: help and info",
            ),
            # =============================================================
            # STEP 3: IT-T02: authorisation and refusals
            # Verifies: IT-T02
            # =============================================================
            STE(
                PDU.console_command(
                    name="IT-T02: wrong password refused",
                    visa_resource=CON,
                    command="auth wrong-password-1",
                    mode="test",
                    expected_contains="ERROR wrong password",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.console_command(
                    name="IT-T02: register write refused without authorisation",
                    visa_resource=CON,
                    command="reg mpq 1 wr 0x00 0x00",
                    mode="test",
                    expected_contains="ERROR not authorised",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.console_command(
                    name="IT-T02: EEPROM write test refused without authorisation",
                    visa_resource=CON,
                    command="test eeprom-write",
                    mode="test",
                    expected_contains="RESULT eeprom-write ERROR not authorised",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.console_command(
                    name="IT-T02: flash write test refused without authorisation",
                    visa_resource=CON,
                    command="test xspi-write",
                    mode="test",
                    expected_contains="RESULT xspi-write ERROR not authorised",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                NOP.NOP(
                    name="IT-T02: password attempts blocked for 2000 ms after the wrong one",
                    duration_ms=2500,
                ),
                PDU.console_command(
                    name="IT-T02: correct password authorises",
                    visa_resource=CON,
                    command="auth " + PASSWORD,
                    mode="test",
                    expected_contains="OK",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.console_command(
                    name="IT-T02: info reports authorised",
                    visa_resource=CON,
                    command="info",
                    mode="test",
                    expected_regex=INFO_REGEX + "1$",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.console_command(
                    name="IT-T02: missing password clears the authorisation",
                    visa_resource=CON,
                    command="auth",
                    mode="test",
                    expected_contains="ERROR",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.console_command(
                    name="IT-T02: info reports not authorised again",
                    visa_resource=CON,
                    command="info",
                    mode="test",
                    expected_regex=INFO_REGEX + "0$",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                name="IT-T02: authorisation and refusals",
            ),
            # =============================================================
            # STEP 4: IT-T03: I2C switch reset, expander initialised
            # Verifies: IT-T03
            # =============================================================
            PDU.console_command(
                name="IT-T03: I2C switch reset, expander initialised",
                visa_resource=CON,
                command="init",
                mode="test",
                expected_contains="OK",
                not_contains="ERROR",
                stop_on_failure=_hw.REQ_STOP,
            ),
            # =============================================================
            # STEP 5: IT-T04: the sequence tests end with a summary
            # Verifies: IT-T04
            # =============================================================
            PDU.console_command(
                name="IT-T04: the sequence tests end with a summary",
                visa_resource=CON,
                command="test all",
                mode="test",
                expected_regex=r"^SUMMARY passed=\d+ failed=\d+$",
                not_contains=["RESULT eeprom-write", "RESULT xspi-write", "RESULT wdg"],
                timeout_s=TEST_ALL_TIMEOUT_S,
                store_to=buf["T04_TEST_ALL"],
                stop_on_failure=_hw.REQ_STOP,
            ),
            # =============================================================
            # STEP 6: IT-T05: switch and expander
            # Verifies: IT-T05, IT-T06, IT-T07, IT-T08, IT-T09, IT-T10,
            # IT-T11, IT-T12
            # =============================================================
            LTE(
                Act(
                    PDU.console_command,
                    name="IT-T05: test {v}",
                    visa_resource=CON,
                    command="test {v}",
                    mode="test",
                    expected_contains="RESULT {v} PASS",
                    timeout_s=30,
                    store_to=buf.key("T_RESULT_{v}"),
                ),
                over=TESTS_T05,
                name="IT-T05: switch and expander",
                stop_on_failure=_hw.REQ_STOP,
            ),
            # =============================================================
            # STEP 7: IT-T06: multiplexer, ADC and current sense
            # Verifies: IT-T06
            # =============================================================
            LTE(
                Act(
                    PDU.console_command,
                    name="IT-T06: test {v}",
                    visa_resource=CON,
                    command="test {v}",
                    mode="test",
                    expected_contains="RESULT {v} PASS",
                    timeout_s=30,
                    store_to=buf.key("T_RESULT_{v}"),
                ),
                over=TESTS_T06,
                name="IT-T06: multiplexer, ADC and current sense",
                stop_on_failure=_hw.REQ_STOP,
            ),
            # =============================================================
            # STEP 8: IT-T07: power monitor and PD controllers
            # Verifies: IT-T07
            # =============================================================
            LTE(
                Act(
                    PDU.console_command,
                    name="IT-T07: test {v}",
                    visa_resource=CON,
                    command="test {v}",
                    mode="test",
                    expected_contains="RESULT {v} PASS",
                    timeout_s=30,
                    store_to=buf.key("T_RESULT_{v}"),
                ),
                over=TESTS_T07,
                name="IT-T07: power monitor and PD controllers",
                stop_on_failure=_hw.REQ_STOP,
            ),
            # =============================================================
            # STEP 9: IT-T08: EEPROM and external flash, read only
            # Verifies: IT-T08
            # =============================================================
            LTE(
                Act(
                    PDU.console_command,
                    name="IT-T08: test {v}",
                    visa_resource=CON,
                    command="test {v}",
                    mode="test",
                    expected_contains="RESULT {v} PASS",
                    timeout_s=30,
                    store_to=buf.key("T_RESULT_{v}"),
                ),
                over=TESTS_T08,
                name="IT-T08: EEPROM and external flash, read only",
                stop_on_failure=_hw.REQ_STOP,
            ),
            # =============================================================
            # STEP 10: IT-T09: PHY
            # Verifies: IT-T09
            # =============================================================
            LTE(
                Act(
                    PDU.console_command,
                    name="IT-T09: test {v}",
                    visa_resource=CON,
                    command="test {v}",
                    mode="test",
                    expected_contains="RESULT {v} PASS",
                    timeout_s=30,
                    store_to=buf.key("T_RESULT_{v}"),
                ),
                over=TESTS_T09,
                name="IT-T09: PHY",
                stop_on_failure=_hw.REQ_STOP,
            ),
            # =============================================================
            # STEP 11: IT-T10: CAN termination and supply
            # Verifies: IT-T10
            # =============================================================
            LTE(
                Act(
                    PDU.console_command,
                    name="IT-T10: test {v}",
                    visa_resource=CON,
                    command="test {v}",
                    mode="test",
                    expected_contains="RESULT {v} PASS",
                    timeout_s=30,
                    store_to=buf.key("T_RESULT_{v}"),
                ),
                over=TESTS_T10,
                name="IT-T10: CAN termination and supply",
                stop_on_failure=_hw.REQ_STOP,
            ),
            # =============================================================
            # STEP 12: IT-T11: serial access
            # Verifies: IT-T11
            # =============================================================
            LTE(
                Act(
                    PDU.console_command,
                    name="IT-T11: test {v}",
                    visa_resource=CON,
                    command="test {v}",
                    mode="test",
                    expected_contains="RESULT {v} PASS",
                    timeout_s=30,
                    store_to=buf.key("T_RESULT_{v}"),
                ),
                over=TESTS_T11,
                name="IT-T11: serial access",
                stop_on_failure=_hw.REQ_STOP,
            ),
            # =============================================================
            # STEP 13: IT-T12: signals and power good
            # Verifies: IT-T12
            # =============================================================
            LTE(
                Act(
                    PDU.console_command,
                    name="IT-T12: test {v}",
                    visa_resource=CON,
                    command="test {v}",
                    mode="test",
                    expected_contains="RESULT {v} PASS",
                    timeout_s=30,
                    store_to=buf.key("T_RESULT_{v}"),
                ),
                over=TESTS_T12,
                name="IT-T12: signals and power good",
                stop_on_failure=_hw.REQ_STOP,
            ),
            # =============================================================
            # STEP 14: IT-T09, IT-T11, IT-T12: tests with an operator
            # Verifies: IT-T09, IT-T11, IT-T12
            # =============================================================
            STE(
                PDU.console_command(
                    name="IT-T09: test can with an acknowledging node",
                    visa_resource=CON,
                    command="test can",
                    mode="test",
                    expected_contains="RESULT can PASS",
                    timeout_s=30,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.console_command(
                    name="IT-T12: test tim2",
                    visa_resource=CON,
                    command="test tim2",
                    mode="test",
                    expected_contains="RESULT tim2",
                    timeout_s=30,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                UI.wait_for_key(
                    name="IT-T12: heartbeat brightness steps seen",
                    instructions="""
                        1. Watch the heartbeat LED now.
                        2. Expected: off, half bright, full bright (1 second each), then off.
                        3. Press Y if it did that, N if not.
                    """,
                    key="y",
                    abort_key="n",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.console_close(
                    name="IT-T11: release the console port",
                    visa_resource=CON,
                ),
                UI.wait_for_key(
                    name="IT-T11: stick mounted, management USB back",
                    instructions="""
                        1. Unplug the USB-C cable from the PDNode management port.
                        2. Insert the FAT USB stick into the front USB-A port.
                        3. Wait 5 seconds.
                        4. Plug the USB-C cable into the management port again.
                        5. Press Enter.
                    """,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.console_wait_ready(
                    name="IT-T11: test console back",
                    visa_resource=CON,
                    mode="test",
                    timeout_s=30,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.console_command(
                    name="IT-T11: test msc reports the remembered mount",
                    visa_resource=CON,
                    command="test msc",
                    mode="test",
                    expected_contains="RESULT msc PASS",
                    timeout_s=30,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.console_command(
                    name="IT-T04: all 17 sequence tests pass with peer node and stick",
                    visa_resource=CON,
                    command="test all",
                    mode="test",
                    expected_regex=r"^SUMMARY passed=17 failed=0$",
                    timeout_s=TEST_ALL_TIMEOUT_S,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                name="IT-T09, IT-T11, IT-T12: tests with an operator",
                run_if=_hw.OPERATOR_STEPS,
                skip_reason=(
                    "No operator is present at the test bench to carry out "
                    "the manual actions of this step."
                ),
            ),
            # =============================================================
            # STEP 15: IT-T13: writing tests after authorisation
            # Verifies: IT-T13
            # =============================================================
            STE(
                PDU.console_command(
                    name="IT-T13: authorise",
                    visa_resource=CON,
                    command="auth " + PASSWORD,
                    mode="test",
                    expected_contains="OK",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.console_command(
                    name="IT-T13: EEPROM test region written, read back, erased",
                    visa_resource=CON,
                    command="test eeprom-write",
                    mode="test",
                    expected_contains="RESULT eeprom-write PASS",
                    timeout_s=30,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.console_command(
                    name="IT-T13: flash test sector written, read back, erased",
                    visa_resource=CON,
                    command="test xspi-write",
                    mode="test",
                    expected_contains="RESULT xspi-write PASS",
                    timeout_s=30,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.console_command(
                    name="IT-T13: production data intact, EEPROM header readable",
                    visa_resource=CON,
                    command="test eeprom",
                    mode="test",
                    expected_contains="RESULT eeprom PASS",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                name="IT-T13: writing tests after authorisation",
            ),
            # =============================================================
            # STEP 16: IT-T14: watchdog
            # Verifies: IT-T14
            # =============================================================
            STE(
                PDU.console_command(
                    name="IT-T14: test wdg resets the MCU",
                    visa_resource=CON,
                    command="test wdg",
                    mode="test",
                    expect_reset=True,
                    reset_wait_s=_hw.BOOT_WAIT_S,
                    timeout_s=20,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.console_wait_ready(
                    name="IT-T14: test firmware again after the watchdog",
                    visa_resource=CON,
                    mode="test",
                    timeout_s=_hw.BOOT_WAIT_S,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.console_command(
                    name="IT-T14: second call reports the watchdog reset",
                    visa_resource=CON,
                    command="test wdg",
                    mode="test",
                    expected_contains="RESULT wdg PASS",
                    timeout_s=20,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                name="IT-T14: watchdog",
            ),
            # =============================================================
            # STEP 17: IT-T15 to IT-T17: register commands
            # Verifies: IT-T15, IT-T16, IT-T17
            # =============================================================
            STE(
                PDU.console_command(
                    name="IT-T15: PD1 on for the register access",
                    visa_resource=CON,
                    command="out pd 1 1",
                    mode="test",
                    expected_contains="OK",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.console_command(
                    name="IT-T15: read an MPQ4242 register",
                    visa_resource=CON,
                    command="reg mpq 1 rd 0x00",
                    mode="test",
                    expected_regex=r"^OK reg=0x00 value=0x[0-9A-F]{2}$",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.console_command(
                    name="IT-T15: invalid port refused",
                    visa_resource=CON,
                    command="reg mpq 9 rd 0x00",
                    mode="test",
                    expected_contains="ERROR port, register or value",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.console_command(
                    name="IT-T15: PD1 off",
                    visa_resource=CON,
                    command="out pd 1 0",
                    mode="test",
                    expected_contains="OK",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.console_command(
                    name="IT-T16: PAC1720 register",
                    visa_resource=CON,
                    command="reg pac rd 0xFD",
                    mode="test",
                    expected_regex=r"^OK reg=0xFD value=0x[0-9A-F]{2}$",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.console_command(
                    name="IT-T16: PHY initialised by test phy",
                    visa_resource=CON,
                    command="test phy",
                    mode="test",
                    expected_contains="RESULT phy PASS",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.console_command(
                    name="IT-T16: 16-bit PHY identifier register",
                    visa_resource=CON,
                    command="reg phy rd 2",
                    mode="test",
                    expected_contains="OK reg=2 value=" + PHY_ID1,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.console_command(
                    name="IT-T17: read expander bank A",
                    visa_resource=CON,
                    command="reg mcp rd a",
                    mode="test",
                    expected_regex=r"^OK pins=0x[0-9A-F]{2}$",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.console_command(
                    name="IT-T17: read expander bank B",
                    visa_resource=CON,
                    command="reg mcp rd b",
                    mode="test",
                    expected_regex=r"^OK pins=0x[0-9A-F]{2}$",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.console_command(
                    name="IT-T17: authorise for the expander write",
                    visa_resource=CON,
                    command="auth " + PASSWORD,
                    mode="test",
                    expected_contains="OK",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.console_command(
                    name="IT-T17: masked expander write changes no output",
                    visa_resource=CON,
                    command="reg mcp wr a 0x00 0x00",
                    mode="test",
                    expected_contains="OK",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.console_command(
                    name="IT-T17: select I2C switch channel 0",
                    visa_resource=CON,
                    command="reg tca 0x01",
                    mode="test",
                    expected_contains="OK",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                name="IT-T15 to IT-T17: register commands",
            ),
            # =============================================================
            # STEP 18: IT-T18: supply measurement
            # Verifies: IT-T18
            # =============================================================
            STE(
                PDU.console_command(
                    name="IT-T18: one sample by default",
                    visa_resource=CON,
                    command="meas",
                    mode="test",
                    expected_regex=r"^meas valid=1 vin_mv=\d+ .* pgood=1$",
                    expected_contains="OK",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.console_command(
                    name="IT-T18: three samples 200 ms apart",
                    visa_resource=CON,
                    command="meas 3 200",
                    mode="test",
                    expected_regex=r"^meas .*\n^meas .*\n^meas .*\n^OK$",
                    timeout_s=5,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                name="IT-T18: supply measurement",
            ),
            # =============================================================
            # STEP 19: IT-T19: output commands
            # Verifies: IT-T19
            # =============================================================
            STE(
                PDU.console_command(
                    name="IT-T19: link LED output on",
                    visa_resource=CON,
                    command="out gpio " + str(GPIO_LED) + " 1",
                    mode="test",
                    expected_contains="OK",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.console_command(
                    name="IT-T19: link LED output off",
                    visa_resource=CON,
                    command="out gpio " + str(GPIO_LED) + " 0",
                    mode="test",
                    expected_contains="OK",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.console_command(
                    name="IT-T19: input signal refused as output",
                    visa_resource=CON,
                    command="out gpio " + str(GPIO_INVALID) + " 1",
                    mode="test",
                    expected_contains="ERROR usage",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.console_command(
                    name="IT-T19: invalid PD port refused",
                    visa_resource=CON,
                    command="out pd 9 1",
                    mode="test",
                    expected_contains="ERROR usage",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.console_command(
                    name="IT-T19: heartbeat duty 500 per mille",
                    visa_resource=CON,
                    command="out hb 500",
                    mode="test",
                    expected_contains="OK",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.console_command(
                    name="IT-T19: heartbeat duty above 1000 refused",
                    visa_resource=CON,
                    command="out hb 1001",
                    mode="test",
                    expected_contains="ERROR usage",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.console_command(
                    name="IT-T19: heartbeat off",
                    visa_resource=CON,
                    command="out hb 0",
                    mode="test",
                    expected_contains="OK",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                name="IT-T19: output commands",
            ),
            # =============================================================
            # STEP 20: IT-T20: exit to the application
            # Verifies: IT-T20
            # =============================================================
            STE(
                PDU.console_command(
                    name="IT-T20: exit, outputs safe, restart",
                    visa_resource=CON,
                    command="exit",
                    mode="test",
                    expected_contains="OK restarting the application",
                    expect_reset=True,
                    reset_wait_s=_hw.BOOT_WAIT_S,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.console_wait_ready(
                    name="IT-T20: application console answers",
                    visa_resource=CON,
                    timeout_s=_hw.BOOT_WAIT_S,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.wait_ready(
                    name="IT-T20: application on the web API",
                    visa_resource=_hw.PDNODE_IP,
                    timeout_s=_hw.BOOT_WAIT_S,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.verify_outputs(
                    name="IT-T20: configured start-up states, all off",
                    visa_resource=_hw.PDNODE_IP,
                    timeout_s=6,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                name="IT-T20: exit to the application",
            ),
        ]

    def post(self):
        return []

    def teardown(self):
        return [
            STE(
                _exit_test_firmware(
                    name="Exit the test firmware if it runs",
                    console=CON,
                    reset_wait_s=_hw.BOOT_WAIT_S,
                    stop_on_failure=False,
                ),
                NOP.NOP(name="Application start", duration_ms=5000),
                PDU.console_close(
                    name="Close console",
                    visa_resource=CON,
                ),
                PDU.disable_all_outputs(
                    name="All outputs off",
                    visa_resource=_hw.PDNODE_IP,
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
        test_class_instance=tc_hardware_test_console(),
        test_name="tc_hardware_test_console",
        reports_dir="report_tc_hardware_test_console",
    )


if __name__ == "__main__":
    sys.exit(main())
