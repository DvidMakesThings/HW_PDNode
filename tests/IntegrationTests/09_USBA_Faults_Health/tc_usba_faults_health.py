#!/usr/bin/env python3

import sys

from UTFW.core import (
    MeasurementBuffer,
    STE,
    run_test_with_teardown,
    get_hwconfig,
)
from UTFW.modules import nop as NOP
from UTFW.modules import userInput as UI
from UTFW.instr.PDU_PDNode import pdnode_mini as PDU
from UTFW.instr.PSU_MP711130 import mp711130 as PSU1
from UTFW.instr.LOAD_Owon_OEL1515 import owon_oel1515 as ELOAD

_hw = get_hwconfig()

# ==========================================================================
# TEST PARAMETERS
# ==========================================================================

USBA = _hw.ELOAD_USBA_PORT
USBA_N = int(str(USBA)[-1])
A = "." + str(USBA_N)
PD = _hw.PD_SINK_PORT
D = "." + str(PD)

# Health flags at bit number + 1
FLAG_PD_FAULT = 5
FLAG_USBA_FAULT = 6
FLAG_USBA_LIMIT = 20

LIMIT_SETTLE_MS = 1600  # 1000 ms after switching on, then one poll
FAULT_RETRY_DELAY_S = 3
FAULT_RETRY_LIMIT = 2
FAULT_FREE_RESET_MS = 61000

# IT-B18: measurement codes written by the test
MEAS_CODES = {
    "current_sample_time": 4,
    "current_averaging": 2,
    "current_range": 3,
    "voltage_sample_time": 3,
    "voltage_averaging": 1,
}

# ==========================================================================
# MEASUREMENT BUFFER (auto-populated, do not modify)
# ==========================================================================

buf = MeasurementBuffer()


class tc_usba_faults_health:
    """PDNode-Mini Integration Tests - USB-A Monitoring, Faults and Health.

    Test objective:
        Verify the PAC1720 measurement settings and warning limits of the
        rear USB-A ports, the fault events and the fault recovery of the PD
        and USB-A ports, and the health flags with their history.

        NOTE: The voltage and low-current limits are tested without a load.
        Load measurements and the high-current limit need the electronic
        load on ELOAD_USBA_PORT.  The fault cases need the fault-injection
        fixture and an operator.  All limits, measurement codes and recovery
        settings are set back to the board values at the end.

    Major steps:
         1  IT-B18: measurement codes, applied state and full scale
         2  IT-B18: measurement against the load, only with a load on
            the rear USB-A port
         3  IT-B18: incompatible range and limit rejected
         4  IT-B19: voltage limits and low-current limit
         5  IT-B23: health flag, history, cause and clearing
         6  IT-B19: high-current limit with the load, only with a load
            on the rear USB-A port
         7  IT-B20: PD and USB-A fault events, only with the short-
            circuit fixture and an operator
         8  IT-B21: manual recovery, latched fault and clear, only with
            the short-circuit fixture and an operator
         9  IT-B22: automatic recovery with delay and retry limit, only
            with the short-circuit fixture and an operator

    Expected results:
        - Step 1 to 3: codes stored and applied, full scale reported,
          voltage, current and power within tolerance of the load, range
          that cannot hold the limit rejected
        - Step 4, 5: limit status masks 1, 2, 4, 8 after 1000 ms on, events
          counted, alert active, port stays on, no switch fault
        - Step 6: live and history masks, count, cause and times; clearing
          keeps active entries with count 1, clears resolved ones
        - Step 7: event counts and fault details of the affected port
        - Step 8: affected output latched off, others on, clear restores
        - Step 9: retry after the delay, latch after the limit, retry count
          cleared after 60 s without a fault

    Verifies:
        IT-B18, IT-B19, IT-B20, IT-B21, IT-B22, IT-B23

    Test setup:
        PDNode on Ethernet.  Electronic load on ELOAD_USBA_PORT with
        FIXTURE_ELOAD.  Fault-injection fixture on PD_SINK_PORT and
        ELOAD_USBA_PORT with FIXTURE_FAULT_INJECTION and an operator.

    Run:
        py -3.13 tc_usba_faults_health.py --hwcfg ..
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
                NOP.NOP(name="Settle before switching outputs off", duration_ms=1000),
                PDU.disable_all_outputs(
                    name="All outputs off",
                    visa_resource=_hw.PDNODE_IP,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                ELOAD.connect(
                    name="Connect electronic load",
                    visa_resource=_hw.ELOAD_VISA_RESOURCE,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                    run_if=_hw.FIXTURE_ELOAD,
                    skip_reason="No load is connected to the rear USB-A port.",
                ),
                ELOAD.input_off(
                    name="Load input off",
                    visa_resource=_hw.ELOAD_VISA_RESOURCE,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                    run_if=_hw.FIXTURE_ELOAD,
                    skip_reason="No load is connected to the rear USB-A port.",
                ),
                name="Preconditions: PDNode on the web API, outputs and load off",
            ),
        ]

    def setup(self):
        return [
            # =============================================================
            # STEP 1: IT-B18: measurement codes, applied state and full scale
            # Verifies: IT-B18
            # =============================================================
            STE(
                PDU.configure_usba_measurement(
                    name="IT-B18: sample times, averaging and range",
                    visa_resource=_hw.PDNODE_IP,
                    channel=USBA,
                    current_sample_time=MEAS_CODES["current_sample_time"],
                    current_averaging=MEAS_CODES["current_averaging"],
                    current_range=MEAS_CODES["current_range"],
                    voltage_sample_time=MEAS_CODES["voltage_sample_time"],
                    voltage_averaging=MEAS_CODES["voltage_averaging"],
                    store_to=buf["B18_MEAS"],
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.wait_param(
                    name="IT-B18: configuration written and read back",
                    visa_resource=_hw.PDNODE_IP,
                    param="usba.config_applied" + A,
                    expected=1,
                    timeout_s=6,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="IT-B18: full scale of the 80 mV range",
                    visa_resource=_hw.PDNODE_IP,
                    param="usba.full_scale" + A,
                    min_val=3900,
                    max_val=4100,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.expect_value(
                    name="IT-B18: current sample time stored",
                    visa_resource=_hw.PDNODE_IP,
                    assignment="usba.current_sample_time" + A + "=" + str(MEAS_CODES["current_sample_time"]),
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.expect_value(
                    name="IT-B18: voltage averaging stored",
                    visa_resource=_hw.PDNODE_IP,
                    assignment="usba.voltage_averaging" + A + "=" + str(MEAS_CODES["voltage_averaging"]),
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="IT-B18: power monitor answers",
                    visa_resource=_hw.PDNODE_IP,
                    param="usba.monitor_ok",
                    expected=1,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                name="IT-B18: measurement codes, applied state and full scale",
            ),
            # =============================================================
            # STEP 2: IT-B18: measurement against the load
            # Verifies: IT-B18
            # Fixture: electronic load
            # =============================================================
            STE(
                PDU.enable_output(
                    name="IT-B18: load port on",
                    visa_resource=_hw.PDNODE_IP,
                    channel=USBA,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                ELOAD.set_cc_load(
                    name="IT-B18: constant current load",
                    visa_resource=_hw.ELOAD_VISA_RESOURCE,
                    current_a=_hw.ELOAD_CURRENT_A,
                    enable=True,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                NOP.NOP(name="IT-B18: measurement cycles with load", duration_ms=1500),
                PDU.measure_current(
                    name="IT-B18: corrected current against the load",
                    visa_resource=_hw.PDNODE_IP,
                    channel=USBA,
                    expected=_hw.ELOAD_CURRENT_A,
                    tolerance=0.05,
                    store_to=buf["B18_CURRENT"],
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.measure_voltage(
                    name="IT-B18: voltage with load",
                    visa_resource=_hw.PDNODE_IP,
                    channel=USBA,
                    expected=_hw.USBA_NOMINAL_V,
                    tolerance=_hw.USBA_TOLERANCE_V,
                    store_to=buf["B18_VOLTAGE"],
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.measure_power(
                    name="IT-B18: power with load",
                    visa_resource=_hw.PDNODE_IP,
                    channel=USBA,
                    expected=_hw.USBA_NOMINAL_V * _hw.ELOAD_CURRENT_A,
                    tolerance=0.4,
                    store_to=buf["B18_POWER"],
                    stop_on_failure=_hw.REQ_STOP,
                ),
                ELOAD.input_off(
                    name="IT-B18: load off",
                    visa_resource=_hw.ELOAD_VISA_RESOURCE,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.disable_output(
                    name="IT-B18: load port off",
                    visa_resource=_hw.PDNODE_IP,
                    channel=USBA,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                name="IT-B18: measurement against the load",
                run_if=_hw.FIXTURE_ELOAD,
                skip_reason="No load is connected to the rear USB-A port.",
            ),
            # =============================================================
            # STEP 3: IT-B18: incompatible range and limit rejected
            # Verifies: IT-B18
            # 20 mOhm shunt: range 0 holds 500 mA, below the board ceiling.
            # =============================================================
            STE(
                PDU.configure_usba_limits(
                    name="IT-B18: set the lower threshold independently",
                    visa_resource=_hw.PDNODE_IP,
                    channel=USBA,
                    current_low=_hw.BOARD_USBA_CURRENT_LOW_MA / 1000.0,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.configure_usba_limits(
                    name="IT-B18: 800 mA upper limit in the 80 mV range",
                    visa_resource=_hw.PDNODE_IP,
                    channel=USBA,
                    current_high=0.8,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="IT-B18: upper edit preserves the lower threshold",
                    visa_resource=_hw.PDNODE_IP,
                    param="usba.current_low" + A,
                    expected=_hw.BOARD_USBA_CURRENT_LOW_MA,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.expect_write_rejected(
                    name="IT-B18: reject 801 mA above the board ceiling",
                    visa_resource=_hw.PDNODE_IP,
                    assignment="usba.current_high" + A + "=801",
                    interface="web",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.expect_write_rejected(
                    name="IT-B18: reject a lower threshold below -50 mA",
                    visa_resource=_hw.PDNODE_IP,
                    assignment="usba.current_low" + A + "=-51",
                    interface="web",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.expect_write_rejected(
                    name="IT-B18: 10 mV range with the 800 mA limit rejected",
                    visa_resource=_hw.PDNODE_IP,
                    assignment="usba.current_range" + A + "=0",
                    interface="web",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.configure_usba_limits(
                    name="IT-B18: board current limit",
                    visa_resource=_hw.PDNODE_IP,
                    channel=USBA,
                    current_high=_hw.BOARD_USBA_CURRENT_HIGH_MA / 1000.0,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                name="IT-B18: incompatible range and limit rejected",
            ),
            # =============================================================
            # STEP 4: IT-B19: voltage limits and low-current limit
            # Verifies: IT-B19
            # =============================================================
            STE(
                PDU.configure_usba_limits(
                    name="IT-B19: voltage high limit below the output voltage",
                    visa_resource=_hw.PDNODE_IP,
                    channel=USBA,
                    voltage_low=4.5,
                    voltage_high=4.8,
                    current_low=_hw.BOARD_USBA_CURRENT_LOW_MA / 1000.0,
                    alert_enable=3,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="IT-B19: limit events before",
                    visa_resource=_hw.PDNODE_IP,
                    param="usba.limit_events" + A,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.enable_output(
                    name="IT-B19: port on without load",
                    visa_resource=_hw.PDNODE_IP,
                    channel=USBA,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                NOP.NOP(name="IT-B19: 1000 ms after switching on", duration_ms=LIMIT_SETTLE_MS),
                PDU.read_param(
                    name="IT-B19: limit status mask 1, voltage high",
                    visa_resource=_hw.PDNODE_IP,
                    param="usba.limit_status" + A,
                    expected=1,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="IT-B19: limit events counted",
                    visa_resource=_hw.PDNODE_IP,
                    param="usba.limit_events" + A,
                    expect_change="increase",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="IT-B19: monitor alert active",
                    visa_resource=_hw.PDNODE_IP,
                    param="usba.alert",
                    expected=1,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.verify_outputs(
                    name="IT-B19: limit does not switch the port off",
                    visa_resource=_hw.PDNODE_IP,
                    on_channels=USBA,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="IT-B19: no switch fault for a limit indication",
                    visa_resource=_hw.PDNODE_IP,
                    param="usba.fault" + A,
                    expected=0,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.configure_usba_limits(
                    name="IT-B19: voltage low limit above the output voltage",
                    visa_resource=_hw.PDNODE_IP,
                    channel=USBA,
                    voltage_high=5.6,
                    voltage_low=5.4,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                NOP.NOP(name="IT-B19: poll with the low limit", duration_ms=_hw.MEAS_SETTLE_MS),
                PDU.read_param(
                    name="IT-B19: limit status mask 2, voltage low",
                    visa_resource=_hw.PDNODE_IP,
                    param="usba.limit_status" + A,
                    expected=2,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.configure_usba_limits(
                    name="IT-B19: voltage window around the output, low-current limit 100 mA",
                    visa_resource=_hw.PDNODE_IP,
                    channel=USBA,
                    voltage_low=4.5,
                    voltage_high=5.5,
                    current_low=0.1,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="IT-B19: voltage and lower threshold edits preserve the upper threshold",
                    visa_resource=_hw.PDNODE_IP,
                    param="usba.current_high" + A,
                    expected=_hw.BOARD_USBA_CURRENT_HIGH_MA,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.wait_param(
                    name="IT-B19: wait for low-current detection",
                    visa_resource=_hw.PDNODE_IP,
                    param="usba.limit_status" + A,
                    expected=8,
                    timeout_s=4,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_usba_limit_status(
                    name="IT-B19: limit status mask 8, current low",
                    visa_resource=_hw.PDNODE_IP,
                    channel=USBA,
                    expect_ok=False,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="IT-B19: mask is exactly current low",
                    visa_resource=_hw.PDNODE_IP,
                    param="usba.limit_status" + A,
                    expected=8,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                name="IT-B19: voltage limits and low-current limit",
            ),
            # =============================================================
            # STEP 5: IT-B23: health flag, history, cause and clearing
            # Verifies: IT-B23
            # =============================================================
            STE(
                PDU.read_health(
                    name="IT-B23: health flag usba_limit set with its cause",
                    visa_resource=_hw.PDNODE_IP,
                    expected_active=["usba_limit"],
                    store_to=buf["B23_ACTIVE"],
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="IT-B23: cause names the port",
                    visa_resource=_hw.PDNODE_IP,
                    param="sys.fault_detail." + str(FLAG_USBA_LIMIT),
                    expected_contains="USBA",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="IT-B23: set time recorded",
                    visa_resource=_hw.PDNODE_IP,
                    param="sys.fault_set_time." + str(FLAG_USBA_LIMIT),
                    min_val=0,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.clear_fault_history(
                    name="IT-B23: clear the history while the flag is active",
                    visa_resource=_hw.PDNODE_IP,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="IT-B23: active entry counts once",
                    visa_resource=_hw.PDNODE_IP,
                    param="sys.fault_count." + str(FLAG_USBA_LIMIT),
                    expected=1,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="IT-B23: active entry keeps its cause",
                    visa_resource=_hw.PDNODE_IP,
                    param="sys.fault_detail." + str(FLAG_USBA_LIMIT),
                    expected_contains="USBA",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.configure_usba_limits(
                    name="IT-B23: board limits, condition resolved",
                    visa_resource=_hw.PDNODE_IP,
                    channel=USBA,
                    voltage_high=_hw.BOARD_USBA_VOLTAGE_HIGH_MV / 1000.0,
                    voltage_low=_hw.BOARD_USBA_VOLTAGE_LOW_MV / 1000.0,
                    current_low=_hw.BOARD_USBA_CURRENT_LOW_MA / 1000.0,
                    alert_enable=_hw.BOARD_USBA_ALERT_ENABLE,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.disable_output(
                    name="IT-B23: port off",
                    visa_resource=_hw.PDNODE_IP,
                    channel=USBA,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.wait_param(
                    name="IT-B23: live flag cleared",
                    visa_resource=_hw.PDNODE_IP,
                    param="sys.health",
                    max_val=(1 << 19) - 1,
                    timeout_s=4,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="IT-B23: history mask keeps the flag",
                    visa_resource=_hw.PDNODE_IP,
                    param="sys.health_history",
                    min_val=1 << 19,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="IT-B23: clear time recorded",
                    visa_resource=_hw.PDNODE_IP,
                    param="sys.fault_clear_time." + str(FLAG_USBA_LIMIT),
                    min_val=0,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_event_log(
                    name="IT-B23: event log names the flag",
                    visa_resource=_hw.PDNODE_IP,
                    contains="usba_limit",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.clear_fault_history(
                    name="IT-B23: clear the resolved entry",
                    visa_resource=_hw.PDNODE_IP,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="IT-B23: resolved entry count 0",
                    visa_resource=_hw.PDNODE_IP,
                    param="sys.fault_count." + str(FLAG_USBA_LIMIT),
                    expected=0,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="IT-B23: resolved entry without set time",
                    visa_resource=_hw.PDNODE_IP,
                    param="sys.fault_set_time." + str(FLAG_USBA_LIMIT),
                    expect_unavailable=True,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                name="IT-B23: health flag, history, cause and clearing",
            ),
            # =============================================================
            # STEP 6: IT-B19: high-current limit with the load
            # Verifies: IT-B19
            # Fixture: electronic load
            # =============================================================
            STE(
                PDU.configure_usba_limits(
                    name="IT-B19: high-current limit below the load current",
                    visa_resource=_hw.PDNODE_IP,
                    channel=USBA,
                    current_high=_hw.USBA_LIMIT_CURRENT_HIGH_A,
                    alert_enable=3,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.enable_output(
                    name="IT-B19: load port on",
                    visa_resource=_hw.PDNODE_IP,
                    channel=USBA,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                ELOAD.set_cc_load(
                    name="IT-B19: load above the limit",
                    visa_resource=_hw.ELOAD_VISA_RESOURCE,
                    current_a=_hw.ELOAD_CURRENT_A,
                    enable=True,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                NOP.NOP(name="IT-B19: 1000 ms after switching on with load", duration_ms=LIMIT_SETTLE_MS),
                PDU.read_param(
                    name="IT-B19: limit status mask 4, current high",
                    visa_resource=_hw.PDNODE_IP,
                    param="usba.limit_status" + A,
                    expected=4,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="IT-B19: no switch fault with the load",
                    visa_resource=_hw.PDNODE_IP,
                    param="usba.fault" + A,
                    expected=0,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                ELOAD.input_off(
                    name="IT-B19: load off",
                    visa_resource=_hw.ELOAD_VISA_RESOURCE,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.disable_output(
                    name="IT-B19: load port off",
                    visa_resource=_hw.PDNODE_IP,
                    channel=USBA,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.configure_usba_limits(
                    name="IT-B19: board current limit again",
                    visa_resource=_hw.PDNODE_IP,
                    channel=USBA,
                    current_high=_hw.BOARD_USBA_CURRENT_HIGH_MA / 1000.0,
                    alert_enable=_hw.BOARD_USBA_ALERT_ENABLE,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                name="IT-B19: high-current limit with the load",
                run_if=_hw.FIXTURE_ELOAD,
                skip_reason="No load is connected to the rear USB-A port.",
            ),
            # =============================================================
            # STEP 7: IT-B20: PD and USB-A fault events
            # Verifies: IT-B20
            # Fixture: fault injection, operator
            # =============================================================
            STE(
                PDU.configure_fault_recovery(
                    name="IT-B20: PD port automatic recovery",
                    visa_resource=_hw.PDNODE_IP,
                    channel=PD,
                    automatic=True,
                    retry_limit=0,
                    retry_delay_s=FAULT_RETRY_DELAY_S,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.enable_output(
                    name="IT-B20: PD port on",
                    visa_resource=_hw.PDNODE_IP,
                    channel=PD,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.read_param(
                    name="IT-B20: PD fault events before",
                    visa_resource=_hw.PDNODE_IP,
                    param="pd.fault_events" + D,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                UI.wait_for_key(
                    name="IT-B20: PD short applied and removed",
                    instructions=f"""
                        1. Short PD port {_hw.PD_SINK_PORT} with the fault fixture for 1 second.
                        2. Remove the short.
                        3. Press Enter.
                    """,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.read_param(
                    name="IT-B20: PD fault event counted",
                    visa_resource=_hw.PDNODE_IP,
                    param="pd.fault_events" + D,
                    expect_change="increase",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_fault_state(
                    name="IT-B20: PD fault registers, phase, VBUS and time",
                    visa_resource=_hw.PDNODE_IP,
                    channel=PD,
                    store_to=buf["B20_PD_FAULT"],
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="IT-B20: PD fault registers recorded",
                    visa_resource=_hw.PDNODE_IP,
                    param="pd.fault_registers" + D,
                    expected_contains="S1",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="IT-B20: PD fault setpoint recorded",
                    visa_resource=_hw.PDNODE_IP,
                    param="pd.fault_setpoint" + D,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="IT-B20: PD fault in the flag history",
                    visa_resource=_hw.PDNODE_IP,
                    param="sys.fault_count." + str(FLAG_PD_FAULT),
                    min_val=1,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.enable_output(
                    name="IT-B20: USB-A port on",
                    visa_resource=_hw.PDNODE_IP,
                    channel=USBA,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.read_param(
                    name="IT-B20: USB-A fault events before",
                    visa_resource=_hw.PDNODE_IP,
                    param="usba.fault_events" + A,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                UI.wait_for_key(
                    name="IT-B20: USB-A short applied and removed",
                    instructions=f"""
                        1. Short rear USB-A port {_hw.ELOAD_USBA_PORT[-1]} with the fault fixture for 1 second.
                        2. Remove the short.
                        3. Press Enter.
                    """,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.read_param(
                    name="IT-B20: USB-A switch fault counted",
                    visa_resource=_hw.PDNODE_IP,
                    param="usba.fault_events" + A,
                    expect_change="increase",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="IT-B20: USB-A fault in the flag history",
                    visa_resource=_hw.PDNODE_IP,
                    param="sys.fault_count." + str(FLAG_USBA_FAULT),
                    min_val=1,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.disable_all_outputs(
                    name="IT-B20: all outputs off",
                    visa_resource=_hw.PDNODE_IP,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                name="IT-B20: PD and USB-A fault events",
                run_if=_hw.FIXTURE_FAULT_INJECTION and _hw.OPERATOR_STEPS,
                skip_reason=(
                    "No switchable short circuit is connected to the PD and "
                    "USB-A outputs, or no operator is present at the test "
                    "bench."
                ),
            ),
            # =============================================================
            # STEP 8: IT-B21: manual recovery, latched fault and clear
            # Verifies: IT-B21
            # =============================================================
            STE(
                PDU.configure_fault_recovery(
                    name="IT-B21: PD port manual recovery",
                    visa_resource=_hw.PDNODE_IP,
                    channel=PD,
                    automatic=False,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.configure_fault_recovery(
                    name="IT-B21: USB-A port manual recovery",
                    visa_resource=_hw.PDNODE_IP,
                    channel=USBA,
                    automatic=False,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.enable_output(
                    name="IT-B21: PD port on",
                    visa_resource=_hw.PDNODE_IP,
                    channel=PD,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.enable_output(
                    name="IT-B21: USB-A port on",
                    visa_resource=_hw.PDNODE_IP,
                    channel=USBA,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                UI.wait_for_key(
                    name="IT-B21: PD short applied and removed",
                    instructions=f"""
                        1. Short PD port {_hw.PD_SINK_PORT} with the fault fixture for 1 second.
                        2. Remove the short.
                        3. Press Enter.
                    """,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.wait_param(
                    name="IT-B21: PD fault latched",
                    visa_resource=_hw.PDNODE_IP,
                    param="pd.fault_state" + D,
                    expected=2,
                    timeout_s=5,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="IT-B21: only the faulty output off",
                    visa_resource=_hw.PDNODE_IP,
                    param="pd.state" + D,
                    expected=0,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="IT-B21: USB-A output still on",
                    visa_resource=_hw.PDNODE_IP,
                    param="usba.state" + A,
                    expected=1,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.clear_fault(
                    name="IT-B21: pd.fault_clear = 1",
                    visa_resource=_hw.PDNODE_IP,
                    channel=PD,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_fault_state(
                    name="IT-B21: PD fault cleared, retry count reset",
                    visa_resource=_hw.PDNODE_IP,
                    channel=PD,
                    expected_state=0,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.wait_param(
                    name="IT-B21: PD output back to its requested state",
                    visa_resource=_hw.PDNODE_IP,
                    param="pd.state" + D,
                    expected=1,
                    timeout_s=3,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                UI.wait_for_key(
                    name="IT-B21: USB-A short applied and removed",
                    instructions=f"""
                        1. Short rear USB-A port {_hw.ELOAD_USBA_PORT[-1]} with the fault fixture for 1 second.
                        2. Remove the short.
                        3. Press Enter.
                    """,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.wait_param(
                    name="IT-B21: USB-A fault latched",
                    visa_resource=_hw.PDNODE_IP,
                    param="usba.fault_state" + A,
                    expected=2,
                    timeout_s=5,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.clear_fault(
                    name="IT-B21: usba.fault_clear = 1",
                    visa_resource=_hw.PDNODE_IP,
                    channel=USBA,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_fault_state(
                    name="IT-B21: USB-A fault cleared",
                    visa_resource=_hw.PDNODE_IP,
                    channel=USBA,
                    expected_state=0,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.wait_param(
                    name="IT-B21: USB-A output back to its requested state",
                    visa_resource=_hw.PDNODE_IP,
                    param="usba.state" + A,
                    expected=1,
                    timeout_s=3,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.disable_all_outputs(
                    name="IT-B21: all outputs off",
                    visa_resource=_hw.PDNODE_IP,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                name="IT-B21: manual recovery, latched fault and clear",
                run_if=_hw.FIXTURE_FAULT_INJECTION and _hw.OPERATOR_STEPS,
                skip_reason=(
                    "No switchable short circuit is connected to the PD and "
                    "USB-A outputs, or no operator is present at the test "
                    "bench."
                ),
            ),
            # =============================================================
            # STEP 9: IT-B22: automatic recovery with delay and retry limit
            # Verifies: IT-B22
            # =============================================================
            STE(
                PDU.configure_fault_recovery(
                    name="IT-B22: PD automatic recovery, delay and retry limit",
                    visa_resource=_hw.PDNODE_IP,
                    channel=PD,
                    automatic=True,
                    retry_limit=FAULT_RETRY_LIMIT,
                    retry_delay_s=FAULT_RETRY_DELAY_S,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.enable_output(
                    name="IT-B22: PD port on",
                    visa_resource=_hw.PDNODE_IP,
                    channel=PD,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                UI.wait_for_key(
                    name="IT-B22: first PD short applied and removed",
                    instructions=f"""
                        1. Short PD port {_hw.PD_SINK_PORT} with the fault fixture for 1 second.
                        2. Remove the short.
                        3. Press Enter.
                    """,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.wait_param(
                    name="IT-B22: output off, waiting for the retry",
                    visa_resource=_hw.PDNODE_IP,
                    param="pd.fault_state" + D,
                    expected=1,
                    timeout_s=3,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.wait_param(
                    name="IT-B22: output on again after the retry delay",
                    visa_resource=_hw.PDNODE_IP,
                    param="pd.state" + D,
                    expected=1,
                    timeout_s=FAULT_RETRY_DELAY_S + 3,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="IT-B22: one retry counted",
                    visa_resource=_hw.PDNODE_IP,
                    param="pd.fault_retries" + D,
                    expected=1,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                UI.wait_for_key(
                    name="IT-B22: second PD short applied and removed",
                    instructions=f"""
                        1. Short PD port {_hw.PD_SINK_PORT} with the fault fixture for 1 second.
                        2. Remove the short.
                        3. Press Enter.
                    """,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.wait_param(
                    name="IT-B22: second retry",
                    visa_resource=_hw.PDNODE_IP,
                    param="pd.fault_retries" + D,
                    expected=FAULT_RETRY_LIMIT,
                    timeout_s=FAULT_RETRY_DELAY_S + 3,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                UI.wait_for_key(
                    name="IT-B22: third PD short applied and removed",
                    instructions=f"""
                        1. Short PD port {_hw.PD_SINK_PORT} with the fault fixture for 1 second.
                        2. Remove the short.
                        3. Press Enter.
                    """,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.wait_param(
                    name="IT-B22: latched after the retry limit",
                    visa_resource=_hw.PDNODE_IP,
                    param="pd.fault_state" + D,
                    expected=2,
                    timeout_s=5,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.clear_fault(
                    name="IT-B22: clear the latched fault",
                    visa_resource=_hw.PDNODE_IP,
                    channel=PD,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.write_param(
                    name="IT-B22: retry limit 0 means unlimited",
                    visa_resource=_hw.PDNODE_IP,
                    param="pd.fault_retry_limit" + D,
                    value=0,
                    verify=True,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                UI.wait_for_key(
                    name="IT-B22: PD short for the 60 s reset",
                    instructions=f"""
                        1. Short PD port {_hw.PD_SINK_PORT} with the fault fixture for 1 second.
                        2. Remove the short.
                        3. Press Enter.
                    """,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                    run_if=_hw.LONG_TESTS,
                    skip_reason=(
                        "The 60 s wait without a fault is left out of this "
                        "test run to keep it short."
                    ),
                ),
                PDU.wait_param(
                    name="IT-B22: output on again",
                    visa_resource=_hw.PDNODE_IP,
                    param="pd.state" + D,
                    expected=1,
                    timeout_s=FAULT_RETRY_DELAY_S + 3,
                    stop_on_failure=_hw.REQ_STOP,
                    run_if=_hw.LONG_TESTS,
                    skip_reason=(
                        "The 60 s wait without a fault is left out of this "
                        "test run to keep it short."
                    ),
                ),
                NOP.NOP(
                    name="IT-B22: 60 s without a fault",
                    duration_ms=FAULT_FREE_RESET_MS,
                    run_if=_hw.LONG_TESTS,
                    skip_reason=(
                        "The 60 s wait without a fault is left out of this "
                        "test run to keep it short."
                    ),
                ),
                PDU.read_param(
                    name="IT-B22: retry count cleared after 60 s without a fault",
                    visa_resource=_hw.PDNODE_IP,
                    param="pd.fault_retries" + D,
                    expected=0,
                    stop_on_failure=_hw.REQ_STOP,
                    run_if=_hw.LONG_TESTS,
                    skip_reason=(
                        "The 60 s wait without a fault is left out of this "
                        "test run to keep it short."
                    ),
                ),
                PDU.disable_all_outputs(
                    name="IT-B22: all outputs off",
                    visa_resource=_hw.PDNODE_IP,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                name="IT-B22: automatic recovery with delay and retry limit",
                run_if=_hw.FIXTURE_FAULT_INJECTION and _hw.OPERATOR_STEPS,
                skip_reason=(
                    "No switchable short circuit is connected to the PD and "
                    "USB-A outputs, or no operator is present at the test "
                    "bench."
                ),
            ),
        ]

    def post(self):
        return []

    def teardown(self):
        return [
            STE(
                ELOAD.input_off(
                    name="Load input off",
                    visa_resource=_hw.ELOAD_VISA_RESOURCE,
                    run_if=_hw.FIXTURE_ELOAD,
                    skip_reason="No load is connected to the rear USB-A port.",
                ),
                ELOAD.disconnect_load(
                    name="Disconnect electronic load",
                    visa_resource=_hw.ELOAD_VISA_RESOURCE,
                    run_if=_hw.FIXTURE_ELOAD,
                    skip_reason="No load is connected to the rear USB-A port.",
                ),
                PDU.disable_all_outputs(
                    name="All outputs off",
                    visa_resource=_hw.PDNODE_IP,
                ),
                PDU.configure_usba_limits(
                    name="Board limits of the USB-A port",
                    visa_resource=_hw.PDNODE_IP,
                    channel=USBA,
                    voltage_high=_hw.BOARD_USBA_VOLTAGE_HIGH_MV / 1000.0,
                    voltage_low=_hw.BOARD_USBA_VOLTAGE_LOW_MV / 1000.0,
                    current_high=_hw.BOARD_USBA_CURRENT_HIGH_MA / 1000.0,
                    current_low=_hw.BOARD_USBA_CURRENT_LOW_MA / 1000.0,
                    alert_enable=_hw.BOARD_USBA_ALERT_ENABLE,
                ),
                PDU.configure_usba_measurement(
                    name="Board measurement codes of the USB-A port",
                    visa_resource=_hw.PDNODE_IP,
                    channel=USBA,
                    current_sample_time=_hw.BOARD_USBA_CURRENT_SAMPLE_TIME,
                    current_averaging=_hw.BOARD_USBA_CURRENT_AVERAGING,
                    current_range=_hw.BOARD_USBA_CURRENT_RANGE,
                    voltage_sample_time=_hw.BOARD_USBA_VOLTAGE_SAMPLE_TIME,
                    voltage_averaging=_hw.BOARD_USBA_VOLTAGE_AVERAGING,
                ),
                PDU.configure_fault_recovery(
                    name="PD port manual recovery",
                    visa_resource=_hw.PDNODE_IP,
                    channel=PD,
                    automatic=False,
                    run_if=_hw.FIXTURE_FAULT_INJECTION and _hw.OPERATOR_STEPS,
                    skip_reason=(
                        "No switchable short circuit is connected to the PD "
                        "and USB-A outputs, or no operator is present at the "
                        "test bench."
                    ),
                ),
                PDU.configure_fault_recovery(
                    name="USB-A port manual recovery",
                    visa_resource=_hw.PDNODE_IP,
                    channel=USBA,
                    automatic=False,
                    run_if=_hw.FIXTURE_FAULT_INJECTION and _hw.OPERATOR_STEPS,
                    skip_reason=(
                        "No switchable short circuit is connected to the PD "
                        "and USB-A outputs, or no operator is present at the "
                        "test bench."
                    ),
                ),
                PDU.clear_fault(
                    name="Clear the PD fault",
                    visa_resource=_hw.PDNODE_IP,
                    channel=PD,
                    run_if=_hw.FIXTURE_FAULT_INJECTION and _hw.OPERATOR_STEPS,
                    skip_reason=(
                        "No switchable short circuit is connected to the PD "
                        "and USB-A outputs, or no operator is present at the "
                        "test bench."
                    ),
                ),
                PDU.clear_fault(
                    name="Clear the USB-A fault",
                    visa_resource=_hw.PDNODE_IP,
                    channel=USBA,
                    run_if=_hw.FIXTURE_FAULT_INJECTION and _hw.OPERATOR_STEPS,
                    skip_reason=(
                        "No switchable short circuit is connected to the PD "
                        "and USB-A outputs, or no operator is present at the "
                        "test bench."
                    ),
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
        test_class_instance=tc_usba_faults_health(),
        test_name="tc_usba_faults_health",
        reports_dir="report_tc_usba_faults_health",
    )


if __name__ == "__main__":
    sys.exit(main())
