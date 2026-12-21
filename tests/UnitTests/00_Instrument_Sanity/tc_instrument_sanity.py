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
from UTFW.modules import statistics as STATS
from UTFW.instr.PDU_PDNode import pdnode_mini as PDU
from UTFW.instr.PSU_MP711130 import mp711130 as PSU1
from UTFW.instr.DMM_Rigol_DM858x import rigol_dm858x as DMM
from UTFW.instr.LOAD_Owon_OEL1515 import owon_oel1515 as ELOAD

_hw = get_hwconfig()

# ==========================================================================
# TEST PARAMETERS
# ==========================================================================

# Load sweep within the 2 A limit of the 12 V contract
LOAD_POINTS_MA = [750, 1000, 1500, 2000]

# 5 readings of current and voltage per point, READING_SETTLE_S before
# each reading: 5 s per point
READING_SETTLE_S = 0.5

# Timeline charts of all readings in the order taken: load off, the
# sweep, 2050 mA and load off after the fault with the PD port enabled
# again.  Times are the nominal schedule in s.
TIMELINE_CURRENT_SLOTS = [
    "I_OEL_0mA_1", "I_OEL_0mA_2", "I_OEL_0mA_3", "I_OEL_0mA_4", "I_OEL_0mA_5",
    "I_OEL_750mA_1", "I_OEL_750mA_2", "I_OEL_750mA_3", "I_OEL_750mA_4", "I_OEL_750mA_5",
    "I_OEL_1000mA_1", "I_OEL_1000mA_2", "I_OEL_1000mA_3", "I_OEL_1000mA_4", "I_OEL_1000mA_5",
    "I_OEL_1500mA_1", "I_OEL_1500mA_2", "I_OEL_1500mA_3", "I_OEL_1500mA_4", "I_OEL_1500mA_5",
    "I_OEL_2000mA_1", "I_OEL_2000mA_2", "I_OEL_2000mA_3", "I_OEL_2000mA_4", "I_OEL_2000mA_5",
    "I_OEL_2050mA_1", "I_OEL_2050mA_2", "I_OEL_2050mA_3", "I_OEL_2050mA_4", "I_OEL_2050mA_5",
    "I_OEL_AFTER_FAULT_1", "I_OEL_AFTER_FAULT_2", "I_OEL_AFTER_FAULT_3",
    "I_OEL_AFTER_FAULT_4", "I_OEL_AFTER_FAULT_5",
]
TIMELINE_VOLTAGE_SLOTS = [
    "V_OEL_0mA_1", "V_OEL_0mA_2", "V_OEL_0mA_3", "V_OEL_0mA_4", "V_OEL_0mA_5",
    "V_OEL_750mA_1", "V_OEL_750mA_2", "V_OEL_750mA_3", "V_OEL_750mA_4", "V_OEL_750mA_5",
    "V_OEL_1000mA_1", "V_OEL_1000mA_2", "V_OEL_1000mA_3", "V_OEL_1000mA_4", "V_OEL_1000mA_5",
    "V_OEL_1500mA_1", "V_OEL_1500mA_2", "V_OEL_1500mA_3", "V_OEL_1500mA_4", "V_OEL_1500mA_5",
    "V_OEL_2000mA_1", "V_OEL_2000mA_2", "V_OEL_2000mA_3", "V_OEL_2000mA_4", "V_OEL_2000mA_5",
    "V_OEL_2050mA_1", "V_OEL_2050mA_2", "V_OEL_2050mA_3", "V_OEL_2050mA_4", "V_OEL_2050mA_5",
    "V_OEL_AFTER_FAULT_1", "V_OEL_AFTER_FAULT_2", "V_OEL_AFTER_FAULT_3",
    "V_OEL_AFTER_FAULT_4", "V_OEL_AFTER_FAULT_5",
]
TIMELINE_TIMES_S = [
    1, 2, 3, 4, 5,
    7, 8, 9, 10, 11,
    13, 14, 15, 16, 17,
    19, 20, 21, 22, 23,
    25, 26, 27, 28, 29,
    30, 31, 32, 33, 34,
    61, 62, 63, 64, 65,
]
TIMELINE_LABELS = (
    ["load off"] * 5 + ["750 mA"] * 5 + ["1000 mA"] * 5 + ["1500 mA"] * 5
    + ["2000 mA"] * 5 + ["2050 mA"] * 5 + ["after the fault"] * 5
)
TIMELINE_EXPECTED_A = (
    [0.0] * 5 + [0.75] * 5 + [1.0] * 5 + [1.5] * 5 + [2.0] * 5 + [0.0] * 10
)
TIMELINE_EXPECTED_V = [_hw.PD_TRIGGER_V] * 25 + [0.0] * 5 + [_hw.PD_TRIGGER_V] * 5

# ==========================================================================
# MEASUREMENT BUFFER (auto-populated, do not modify)
# ==========================================================================

buf = MeasurementBuffer()


class tc_instrument_sanity:
    """PDNode-Mini Unit Tests - OEL1515 sanity check and PD current limit.

    Test objective:
        Check that the OWON OEL1515 load driver works on the bench over the
        load range of a 12 V PD contract of the PDNode, up to 2000 mA, that
        the PDNode disables the port without a latched fault at 2050 mA,
        above the 2 A limit, and that 12 V returns and the fault flag is
        cleared when the port is enabled again with the load off.  All
        values are read from the OEL1515, 5 readings of current and voltage
        over 5 s per point, shown in one timeline chart per quantity.

    Major steps:
         1  OEL1515 input off, no protection active
         2  PD port on, 12 V contract with the trigger module
         3  Load off, 5 readings over 5 s
         4  Load sweep 750 mA to 2000 mA, 5 readings over 5 s per point
         5  2050 mA, above the 2 A limit: over-current, PD port disabled
         6  Load off, PD port enabled, 12 V back, fault cleared
         7  Load off: input off, no current, no protection
         8  Timeline charts of all readings, current and voltage

    Expected results:
        - Step 1: load input off, no protection tripped.
        - Step 2: VBUS measured by the PDNode 11.4 V to 12.6 V, contract
          of PD_TRIGGER_V on PD_LOAD_PORT.
        - Step 3: every current reading below 10 mA, every voltage
          reading 11.0 V to 12.6 V.
        - Step 4, per point: setpoint read back +- 1 mA, every current
          reading +- 0.2 % + 10 mA of the setpoint, every voltage reading
          11.0 V to 12.6 V.
        - Step 5: load set with input on, readings recorded, the OEL1515
          current at the setpoint fails as expected, OEL1515 voltage below
          1 V, PD port disabled with enable and output 0, fault_state 0,
          health flag pd_fault active.
        - Step 6: contract of PD_TRIGGER_V, VBUS on the PDNode 11.4 V to
          12.6 V, every current reading below 10 mA, every voltage reading
          11.0 V to 12.6 V, health flag pd_fault no longer active,
          fault_state 0.
        - Step 7: load input reads back off, current below 10 mA, no
          protection tripped.
        - Step 8: one chart of all current readings and one of all
          voltage readings against the expected values.

    Test setup:
        See hardware_config.py: MP711130 at 18 V / 5 A to the PDNode.  PD
        port PD_LOAD_PORT to the trigger module at 12 V / 3 A to the
        OEL1515.  The DM858E is not used for measurements by this test.

    Run:
        python3 tc_instrument_sanity.py --hwcfg ..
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
                ),
                PSU1.set_voltage(
                    name="PSU at 18 V",
                    visa_resource=_hw.PSU_VISA_RESOURCE,
                    channel=_hw.PSU_CHANNEL,
                    voltage=_hw.SUPPLY_NOMINAL_V,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PSU1.set_current(
                    name="PSU current limit 5 A",
                    visa_resource=_hw.PSU_VISA_RESOURCE,
                    channel=_hw.PSU_CHANNEL,
                    current=_hw.SUPPLY_CURRENT_LIMIT_A,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PSU1.enable_output(
                    name="PSU output on",
                    visa_resource=_hw.PSU_VISA_RESOURCE,
                    channel=_hw.PSU_CHANNEL,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.wait_ready(
                    name="PDNode ready after power-on",
                    visa_resource=_hw.PDNODE_IP,
                    timeout_s=_hw.BOOT_WAIT_S,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.connect(
                    name="Connect PDNode web API",
                    visa_resource=_hw.PDNODE_IP,
                    password=_hw.WEB_PASSWORD_CURRENT,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.disable_all_outputs(
                    name="All PDNode outputs off",
                    visa_resource=_hw.PDNODE_IP,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                DMM.connect(
                    name="Connect DMM",
                    visa_resource=_hw.DMM_VISA_RESOURCE,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                ELOAD.connect(
                    name="Connect electronic load",
                    visa_resource=_hw.ELOAD_VISA_RESOURCE,
                    baudrate=_hw.ELOAD_BAUDRATE,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                ELOAD.input_off(
                    name="Load input off",
                    visa_resource=_hw.ELOAD_VISA_RESOURCE,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                name="Preconditions: PDNode supplied at 18 V, instruments connected",
            ),
        ]

    def setup(self):
        v = LTE.var()
        return [
            # =============================================================
            # STEP 1: OEL1515 start state
            # Pass: load input off, no protection
            # =============================================================
            STE(
                ELOAD.read_input_state(
                    name="E-Load input reads back off",
                    visa_resource=_hw.ELOAD_VISA_RESOURCE,
                    expected=False,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                ELOAD.read_protection_status(
                    name="E-Load no protection active",
                    visa_resource=_hw.ELOAD_VISA_RESOURCE,
                    expect_clear=True,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                name="E-Load start state",
            ),
            # =============================================================
            # STEP 2: PD port on, 12 V contract with the trigger module
            # Pass: VBUS measured by the PDNode in range, contract of
            #       PD_TRIGGER_V
            # =============================================================
            STE(
                PDU.enable_output(
                    name="PD load port on",
                    visa_resource=_hw.PDNODE_IP,
                    channel=_hw.PD_LOAD_PORT,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.wait_param(
                    name="PDNode measures VBUS at 12 V",
                    visa_resource=_hw.PDNODE_IP,
                    param=f"pd.measured_voltage.{_hw.PD_LOAD_PORT}",
                    min_val=_hw.VBUS_MIN_V,
                    max_val=_hw.VBUS_MAX_V,
                    unit="V",
                    timeout_s=_hw.PD_CONTRACT_TIMEOUT_S,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.wait_pd_contract(
                    name="Trigger module negotiates 12 V",
                    visa_resource=_hw.PDNODE_IP,
                    channel=_hw.PD_LOAD_PORT,
                    voltage=_hw.PD_TRIGGER_V,
                    timeout_s=_hw.PD_CONTRACT_TIMEOUT_S,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.read_pd_contract(
                    name="Contract fields",
                    visa_resource=_hw.PDNODE_IP,
                    channel=_hw.PD_LOAD_PORT,
                    expect_attached=True,
                    expected_voltage=_hw.PD_TRIGGER_V,
                    store_to=buf["CONTRACT"],
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                name="PD port on, 12 V contract with the trigger module",
            ),
            # =============================================================
            # STEP 3: Load off, 5 readings over 5 s
            # Pass: every current reading below LOAD_OFF_CURRENT_MAX_A, every
            #       voltage reading LOAD_VBUS_MIN_V..LOAD_VBUS_MAX_V
            # =============================================================
            STE(
                ELOAD.measure_current(
                    name="E-Load current load off, reading 1",
                    visa_resource=_hw.ELOAD_VISA_RESOURCE,
                    max_val=_hw.LOAD_OFF_CURRENT_MAX_A,
                    unit="A",
                    settle_s=READING_SETTLE_S,
                    store_to=buf["I_OEL_0mA_1"],
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                ELOAD.measure_voltage(
                    name="E-Load voltage load off, reading 1",
                    visa_resource=_hw.ELOAD_VISA_RESOURCE,
                    min_val=_hw.LOAD_VBUS_MIN_V,
                    max_val=_hw.LOAD_VBUS_MAX_V,
                    unit="V",
                    settle_s=READING_SETTLE_S,
                    store_to=buf["V_OEL_0mA_1"],
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                ELOAD.measure_current(
                    name="E-Load current load off, reading 2",
                    visa_resource=_hw.ELOAD_VISA_RESOURCE,
                    max_val=_hw.LOAD_OFF_CURRENT_MAX_A,
                    unit="A",
                    settle_s=READING_SETTLE_S,
                    store_to=buf["I_OEL_0mA_2"],
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                ELOAD.measure_voltage(
                    name="E-Load voltage load off, reading 2",
                    visa_resource=_hw.ELOAD_VISA_RESOURCE,
                    min_val=_hw.LOAD_VBUS_MIN_V,
                    max_val=_hw.LOAD_VBUS_MAX_V,
                    unit="V",
                    settle_s=READING_SETTLE_S,
                    store_to=buf["V_OEL_0mA_2"],
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                ELOAD.measure_current(
                    name="E-Load current load off, reading 3",
                    visa_resource=_hw.ELOAD_VISA_RESOURCE,
                    max_val=_hw.LOAD_OFF_CURRENT_MAX_A,
                    unit="A",
                    settle_s=READING_SETTLE_S,
                    store_to=buf["I_OEL_0mA_3"],
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                ELOAD.measure_voltage(
                    name="E-Load voltage load off, reading 3",
                    visa_resource=_hw.ELOAD_VISA_RESOURCE,
                    min_val=_hw.LOAD_VBUS_MIN_V,
                    max_val=_hw.LOAD_VBUS_MAX_V,
                    unit="V",
                    settle_s=READING_SETTLE_S,
                    store_to=buf["V_OEL_0mA_3"],
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                ELOAD.measure_current(
                    name="E-Load current load off, reading 4",
                    visa_resource=_hw.ELOAD_VISA_RESOURCE,
                    max_val=_hw.LOAD_OFF_CURRENT_MAX_A,
                    unit="A",
                    settle_s=READING_SETTLE_S,
                    store_to=buf["I_OEL_0mA_4"],
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                ELOAD.measure_voltage(
                    name="E-Load voltage load off, reading 4",
                    visa_resource=_hw.ELOAD_VISA_RESOURCE,
                    min_val=_hw.LOAD_VBUS_MIN_V,
                    max_val=_hw.LOAD_VBUS_MAX_V,
                    unit="V",
                    settle_s=READING_SETTLE_S,
                    store_to=buf["V_OEL_0mA_4"],
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                ELOAD.measure_current(
                    name="E-Load current load off, reading 5",
                    visa_resource=_hw.ELOAD_VISA_RESOURCE,
                    max_val=_hw.LOAD_OFF_CURRENT_MAX_A,
                    unit="A",
                    settle_s=READING_SETTLE_S,
                    store_to=buf["I_OEL_0mA_5"],
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                ELOAD.measure_voltage(
                    name="E-Load voltage load off, reading 5",
                    visa_resource=_hw.ELOAD_VISA_RESOURCE,
                    min_val=_hw.LOAD_VBUS_MIN_V,
                    max_val=_hw.LOAD_VBUS_MAX_V,
                    unit="V",
                    settle_s=READING_SETTLE_S,
                    store_to=buf["V_OEL_0mA_5"],
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                name="Load off, 5 readings over 5 s",
            ),
            # =============================================================
            # STEP 4: Load sweep 750 mA to 2000 mA, 5 readings over 5 s per point
            # Pass: setpoint read back +- 1 mA, every current reading
            #       +- 0.2 % + 10 mA, every voltage reading in range
            # =============================================================
            LTE(
                Act(ELOAD.set_cc_load,
                    name="E-Load CC {v} mA, input on",
                    visa_resource=_hw.ELOAD_VISA_RESOURCE,
                    current_a=v / 1000,
                    enable=True,
                    settle_s=_hw.LOAD_SETTLE_S,
                ),
                Act(ELOAD.read_level,
                    name="E-Load setpoint reads back {v} mA",
                    visa_resource=_hw.ELOAD_VISA_RESOURCE,
                    function="CC",
                    min_val=v / 1000 - 0.001,
                    max_val=v / 1000 + 0.001,
                    unit="A",
                ),
                Act(ELOAD.measure_current,
                    name="E-Load current at {v} mA, reading 1",
                    visa_resource=_hw.ELOAD_VISA_RESOURCE,
                    min_val=v / 1000 * (1 - _hw.LOAD_CURRENT_REL_TOL) - _hw.LOAD_READBACK_TOL_A,
                    max_val=v / 1000 * (1 + _hw.LOAD_CURRENT_REL_TOL) + _hw.LOAD_READBACK_TOL_A,
                    unit="A",
                    settle_s=READING_SETTLE_S,
                    store_to=buf.key("I_OEL_{v}mA_1"),
                ),
                Act(ELOAD.measure_voltage,
                    name="E-Load voltage at {v} mA, reading 1",
                    visa_resource=_hw.ELOAD_VISA_RESOURCE,
                    min_val=_hw.LOAD_VBUS_MIN_V,
                    max_val=_hw.LOAD_VBUS_MAX_V,
                    unit="V",
                    settle_s=READING_SETTLE_S,
                    store_to=buf.key("V_OEL_{v}mA_1"),
                ),
                Act(ELOAD.measure_current,
                    name="E-Load current at {v} mA, reading 2",
                    visa_resource=_hw.ELOAD_VISA_RESOURCE,
                    min_val=v / 1000 * (1 - _hw.LOAD_CURRENT_REL_TOL) - _hw.LOAD_READBACK_TOL_A,
                    max_val=v / 1000 * (1 + _hw.LOAD_CURRENT_REL_TOL) + _hw.LOAD_READBACK_TOL_A,
                    unit="A",
                    settle_s=READING_SETTLE_S,
                    store_to=buf.key("I_OEL_{v}mA_2"),
                ),
                Act(ELOAD.measure_voltage,
                    name="E-Load voltage at {v} mA, reading 2",
                    visa_resource=_hw.ELOAD_VISA_RESOURCE,
                    min_val=_hw.LOAD_VBUS_MIN_V,
                    max_val=_hw.LOAD_VBUS_MAX_V,
                    unit="V",
                    settle_s=READING_SETTLE_S,
                    store_to=buf.key("V_OEL_{v}mA_2"),
                ),
                Act(ELOAD.measure_current,
                    name="E-Load current at {v} mA, reading 3",
                    visa_resource=_hw.ELOAD_VISA_RESOURCE,
                    min_val=v / 1000 * (1 - _hw.LOAD_CURRENT_REL_TOL) - _hw.LOAD_READBACK_TOL_A,
                    max_val=v / 1000 * (1 + _hw.LOAD_CURRENT_REL_TOL) + _hw.LOAD_READBACK_TOL_A,
                    unit="A",
                    settle_s=READING_SETTLE_S,
                    store_to=buf.key("I_OEL_{v}mA_3"),
                ),
                Act(ELOAD.measure_voltage,
                    name="E-Load voltage at {v} mA, reading 3",
                    visa_resource=_hw.ELOAD_VISA_RESOURCE,
                    min_val=_hw.LOAD_VBUS_MIN_V,
                    max_val=_hw.LOAD_VBUS_MAX_V,
                    unit="V",
                    settle_s=READING_SETTLE_S,
                    store_to=buf.key("V_OEL_{v}mA_3"),
                ),
                Act(ELOAD.measure_current,
                    name="E-Load current at {v} mA, reading 4",
                    visa_resource=_hw.ELOAD_VISA_RESOURCE,
                    min_val=v / 1000 * (1 - _hw.LOAD_CURRENT_REL_TOL) - _hw.LOAD_READBACK_TOL_A,
                    max_val=v / 1000 * (1 + _hw.LOAD_CURRENT_REL_TOL) + _hw.LOAD_READBACK_TOL_A,
                    unit="A",
                    settle_s=READING_SETTLE_S,
                    store_to=buf.key("I_OEL_{v}mA_4"),
                ),
                Act(ELOAD.measure_voltage,
                    name="E-Load voltage at {v} mA, reading 4",
                    visa_resource=_hw.ELOAD_VISA_RESOURCE,
                    min_val=_hw.LOAD_VBUS_MIN_V,
                    max_val=_hw.LOAD_VBUS_MAX_V,
                    unit="V",
                    settle_s=READING_SETTLE_S,
                    store_to=buf.key("V_OEL_{v}mA_4"),
                ),
                Act(ELOAD.measure_current,
                    name="E-Load current at {v} mA, reading 5",
                    visa_resource=_hw.ELOAD_VISA_RESOURCE,
                    min_val=v / 1000 * (1 - _hw.LOAD_CURRENT_REL_TOL) - _hw.LOAD_READBACK_TOL_A,
                    max_val=v / 1000 * (1 + _hw.LOAD_CURRENT_REL_TOL) + _hw.LOAD_READBACK_TOL_A,
                    unit="A",
                    settle_s=READING_SETTLE_S,
                    store_to=buf.key("I_OEL_{v}mA_5"),
                ),
                Act(ELOAD.measure_voltage,
                    name="E-Load voltage at {v} mA, reading 5",
                    visa_resource=_hw.ELOAD_VISA_RESOURCE,
                    min_val=_hw.LOAD_VBUS_MIN_V,
                    max_val=_hw.LOAD_VBUS_MAX_V,
                    unit="V",
                    settle_s=READING_SETTLE_S,
                    store_to=buf.key("V_OEL_{v}mA_5"),
                ),
                over=LOAD_POINTS_MA,
                name="Load sweep 750 mA to 2000 mA, 5 readings over 5 s per point",
                stop_on_failure=_hw.STOP_ON_FAILURE,
            ),
            # =============================================================
            # STEP 5: 2050 mA: over-current, PD port disabled
            # Pass: load set, 5 readings over 5 s recorded, the load current
            #       fails as expected, VBUS below LOAD_VBUS_OFF_MAX_V, PD port
            #       disabled, fault_state 0, pd_fault flag active
            # =============================================================
            STE(
                ELOAD.set_cc_load(
                    name="E-Load CC 2050 mA, input on",
                    visa_resource=_hw.ELOAD_VISA_RESOURCE,
                    current_a=2.05,
                    enable=True,
                    settle_s=0,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                ELOAD.measure_current(
                    name="E-Load current at 2050 mA, reading 1",
                    visa_resource=_hw.ELOAD_VISA_RESOURCE,
                    unit="A",
                    settle_s=READING_SETTLE_S,
                    store_to=buf["I_OEL_2050mA_1"],
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                ELOAD.measure_voltage(
                    name="E-Load voltage at 2050 mA, reading 1",
                    visa_resource=_hw.ELOAD_VISA_RESOURCE,
                    unit="V",
                    settle_s=READING_SETTLE_S,
                    store_to=buf["V_OEL_2050mA_1"],
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                ELOAD.measure_current(
                    name="E-Load current at 2050 mA, reading 2",
                    visa_resource=_hw.ELOAD_VISA_RESOURCE,
                    unit="A",
                    settle_s=READING_SETTLE_S,
                    store_to=buf["I_OEL_2050mA_2"],
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                ELOAD.measure_voltage(
                    name="E-Load voltage at 2050 mA, reading 2",
                    visa_resource=_hw.ELOAD_VISA_RESOURCE,
                    unit="V",
                    settle_s=READING_SETTLE_S,
                    store_to=buf["V_OEL_2050mA_2"],
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                ELOAD.measure_current(
                    name="E-Load current at 2050 mA, reading 3",
                    visa_resource=_hw.ELOAD_VISA_RESOURCE,
                    unit="A",
                    settle_s=READING_SETTLE_S,
                    store_to=buf["I_OEL_2050mA_3"],
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                ELOAD.measure_voltage(
                    name="E-Load voltage at 2050 mA, reading 3",
                    visa_resource=_hw.ELOAD_VISA_RESOURCE,
                    unit="V",
                    settle_s=READING_SETTLE_S,
                    store_to=buf["V_OEL_2050mA_3"],
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                ELOAD.measure_current(
                    name="E-Load current at 2050 mA, reading 4",
                    visa_resource=_hw.ELOAD_VISA_RESOURCE,
                    unit="A",
                    settle_s=READING_SETTLE_S,
                    store_to=buf["I_OEL_2050mA_4"],
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                ELOAD.measure_voltage(
                    name="E-Load voltage at 2050 mA, reading 4",
                    visa_resource=_hw.ELOAD_VISA_RESOURCE,
                    unit="V",
                    settle_s=READING_SETTLE_S,
                    store_to=buf["V_OEL_2050mA_4"],
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                ELOAD.measure_current(
                    name="E-Load current at 2050 mA, reading 5",
                    visa_resource=_hw.ELOAD_VISA_RESOURCE,
                    unit="A",
                    settle_s=READING_SETTLE_S,
                    store_to=buf["I_OEL_2050mA_5"],
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                ELOAD.measure_voltage(
                    name="E-Load voltage at 2050 mA, reading 5",
                    visa_resource=_hw.ELOAD_VISA_RESOURCE,
                    unit="V",
                    settle_s=READING_SETTLE_S,
                    store_to=buf["V_OEL_2050mA_5"],
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                ELOAD.measure_current(
                    name="MUST FAIL: OEL1515 current at 2050 mA",
                    visa_resource=_hw.ELOAD_VISA_RESOURCE,
                    min_val=2.05 * (1 - _hw.LOAD_CURRENT_REL_TOL) - _hw.LOAD_READBACK_TOL_A,
                    max_val=2.05 * (1 + _hw.LOAD_CURRENT_REL_TOL) + _hw.LOAD_READBACK_TOL_A,
                    unit="A",
                    negative_test=True,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                ELOAD.measure_voltage(
                    name="E-Load voltage at 2050 mA, PD port off",
                    visa_resource=_hw.ELOAD_VISA_RESOURCE,
                    max_val=_hw.LOAD_VBUS_OFF_MAX_V,
                    unit="V",
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.read_output_state(
                    name="PD load port disabled",
                    visa_resource=_hw.PDNODE_IP,
                    channel=_hw.PD_LOAD_PORT,
                    expected=False,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.read_fault_state(
                    name="PD load port not latched",
                    visa_resource=_hw.PDNODE_IP,
                    channel=_hw.PD_LOAD_PORT,
                    expected_state=_hw.FAULT_STATE_NONE,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.read_health(
                    name="pd_fault flag active after the over-current",
                    visa_resource=_hw.PDNODE_IP,
                    expected_active=["pd_fault"],
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                name="2050 mA: over-current, PD port disabled",
            ),
            # =============================================================
            # STEP 6: Load off, PD port enabled, 12 V back, fault cleared
            # Pass: contract of PD_TRIGGER_V, VBUS on the PDNode in range,
            #       5 readings over 5 s with current below
            #       LOAD_OFF_CURRENT_MAX_A and voltage
            #       LOAD_VBUS_MIN_V..LOAD_VBUS_MAX_V, pd_fault flag cleared,
            #       fault_state 0
            # =============================================================
            STE(
                ELOAD.input_off(
                    name="E-Load input off",
                    visa_resource=_hw.ELOAD_VISA_RESOURCE,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.enable_output(
                    name="PD load port on",
                    visa_resource=_hw.PDNODE_IP,
                    channel=_hw.PD_LOAD_PORT,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.wait_pd_contract(
                    name="Trigger module negotiates 12 V",
                    visa_resource=_hw.PDNODE_IP,
                    channel=_hw.PD_LOAD_PORT,
                    voltage=_hw.PD_TRIGGER_V,
                    timeout_s=_hw.PD_CONTRACT_TIMEOUT_S,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.wait_param(
                    name="PDNode measures VBUS at 12 V",
                    visa_resource=_hw.PDNODE_IP,
                    param=f"pd.measured_voltage.{_hw.PD_LOAD_PORT}",
                    min_val=_hw.VBUS_MIN_V,
                    max_val=_hw.VBUS_MAX_V,
                    unit="V",
                    timeout_s=_hw.PD_CONTRACT_TIMEOUT_S,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                ELOAD.measure_current(
                    name="E-Load current after the fault, reading 1",
                    visa_resource=_hw.ELOAD_VISA_RESOURCE,
                    max_val=_hw.LOAD_OFF_CURRENT_MAX_A,
                    unit="A",
                    settle_s=READING_SETTLE_S,
                    store_to=buf["I_OEL_AFTER_FAULT_1"],
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                ELOAD.measure_voltage(
                    name="E-Load voltage after the fault, reading 1",
                    visa_resource=_hw.ELOAD_VISA_RESOURCE,
                    min_val=_hw.LOAD_VBUS_MIN_V,
                    max_val=_hw.LOAD_VBUS_MAX_V,
                    unit="V",
                    settle_s=READING_SETTLE_S,
                    store_to=buf["V_OEL_AFTER_FAULT_1"],
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                ELOAD.measure_current(
                    name="E-Load current after the fault, reading 2",
                    visa_resource=_hw.ELOAD_VISA_RESOURCE,
                    max_val=_hw.LOAD_OFF_CURRENT_MAX_A,
                    unit="A",
                    settle_s=READING_SETTLE_S,
                    store_to=buf["I_OEL_AFTER_FAULT_2"],
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                ELOAD.measure_voltage(
                    name="E-Load voltage after the fault, reading 2",
                    visa_resource=_hw.ELOAD_VISA_RESOURCE,
                    min_val=_hw.LOAD_VBUS_MIN_V,
                    max_val=_hw.LOAD_VBUS_MAX_V,
                    unit="V",
                    settle_s=READING_SETTLE_S,
                    store_to=buf["V_OEL_AFTER_FAULT_2"],
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                ELOAD.measure_current(
                    name="E-Load current after the fault, reading 3",
                    visa_resource=_hw.ELOAD_VISA_RESOURCE,
                    max_val=_hw.LOAD_OFF_CURRENT_MAX_A,
                    unit="A",
                    settle_s=READING_SETTLE_S,
                    store_to=buf["I_OEL_AFTER_FAULT_3"],
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                ELOAD.measure_voltage(
                    name="E-Load voltage after the fault, reading 3",
                    visa_resource=_hw.ELOAD_VISA_RESOURCE,
                    min_val=_hw.LOAD_VBUS_MIN_V,
                    max_val=_hw.LOAD_VBUS_MAX_V,
                    unit="V",
                    settle_s=READING_SETTLE_S,
                    store_to=buf["V_OEL_AFTER_FAULT_3"],
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                ELOAD.measure_current(
                    name="E-Load current after the fault, reading 4",
                    visa_resource=_hw.ELOAD_VISA_RESOURCE,
                    max_val=_hw.LOAD_OFF_CURRENT_MAX_A,
                    unit="A",
                    settle_s=READING_SETTLE_S,
                    store_to=buf["I_OEL_AFTER_FAULT_4"],
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                ELOAD.measure_voltage(
                    name="E-Load voltage after the fault, reading 4",
                    visa_resource=_hw.ELOAD_VISA_RESOURCE,
                    min_val=_hw.LOAD_VBUS_MIN_V,
                    max_val=_hw.LOAD_VBUS_MAX_V,
                    unit="V",
                    settle_s=READING_SETTLE_S,
                    store_to=buf["V_OEL_AFTER_FAULT_4"],
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                ELOAD.measure_current(
                    name="E-Load current after the fault, reading 5",
                    visa_resource=_hw.ELOAD_VISA_RESOURCE,
                    max_val=_hw.LOAD_OFF_CURRENT_MAX_A,
                    unit="A",
                    settle_s=READING_SETTLE_S,
                    store_to=buf["I_OEL_AFTER_FAULT_5"],
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                ELOAD.measure_voltage(
                    name="E-Load voltage after the fault, reading 5",
                    visa_resource=_hw.ELOAD_VISA_RESOURCE,
                    min_val=_hw.LOAD_VBUS_MIN_V,
                    max_val=_hw.LOAD_VBUS_MAX_V,
                    unit="V",
                    settle_s=READING_SETTLE_S,
                    store_to=buf["V_OEL_AFTER_FAULT_5"],
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.read_health(
                    name="MUST FAIL: pd_fault flag still active",
                    visa_resource=_hw.PDNODE_IP,
                    expected_active=["pd_fault"],
                    negative_test=True,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.read_fault_state(
                    name="PD load port no fault action",
                    visa_resource=_hw.PDNODE_IP,
                    channel=_hw.PD_LOAD_PORT,
                    expected_state=_hw.FAULT_STATE_NONE,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                name="Load off, PD port enabled, 12 V back, fault cleared",
            ),
            # =============================================================
            # STEP 7: Load off
            # Pass: input reads back off, no current, no protection
            # =============================================================
            STE(
                ELOAD.input_off(
                    name="E-Load input off",
                    visa_resource=_hw.ELOAD_VISA_RESOURCE,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                ELOAD.read_input_state(
                    name="E-Load input reads back off",
                    visa_resource=_hw.ELOAD_VISA_RESOURCE,
                    expected=False,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                ELOAD.measure_current(
                    name="E-Load current, input off",
                    visa_resource=_hw.ELOAD_VISA_RESOURCE,
                    max_val=_hw.LOAD_OFF_CURRENT_MAX_A,
                    unit="A",
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                ELOAD.read_protection_status(
                    name="E-Load no protection after the test",
                    visa_resource=_hw.ELOAD_VISA_RESOURCE,
                    expect_clear=True,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                name="Load off",
            ),
            # =============================================================
            # STEP 8: Timeline charts of all readings, current and voltage
            # Pass: chart of every reading against the expected value, no
            #       limits
            # =============================================================
            STE(
                STATS.timeline_chart(
                    name="E-Load current, all readings",
                    buf=buf,
                    slots=TIMELINE_CURRENT_SLOTS,
                    times_s=TIMELINE_TIMES_S,
                    expected=TIMELINE_EXPECTED_A,
                    labels=TIMELINE_LABELS,
                    unit="A",
                    chart_filename="oel_current_timeline_chart.json",
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                STATS.timeline_chart(
                    name="E-Load voltage, all readings",
                    buf=buf,
                    slots=TIMELINE_VOLTAGE_SLOTS,
                    times_s=TIMELINE_TIMES_S,
                    expected=TIMELINE_EXPECTED_V,
                    labels=TIMELINE_LABELS,
                    unit="V",
                    chart_filename="oel_voltage_timeline_chart.json",
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                name="Timeline charts of all readings, current and voltage",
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
                    stop_on_failure=False,
                ),
                ELOAD.set_local(
                    name="Load front panel unlocked",
                    visa_resource=_hw.ELOAD_VISA_RESOURCE,
                    stop_on_failure=False,
                ),
                ELOAD.disconnect_load(
                    name="Disconnect electronic load",
                    visa_resource=_hw.ELOAD_VISA_RESOURCE,
                ),
                PDU.disable_output(
                    name="PD load port off",
                    visa_resource=_hw.PDNODE_IP,
                    channel=_hw.PD_LOAD_PORT,
                    stop_on_failure=False,
                ),
                PDU.disconnect_pdu(
                    name="Disconnect web API",
                    visa_resource=_hw.PDNODE_IP,
                ),
                DMM.disconnect_dmm(
                    name="Disconnect DMM",
                    visa_resource=_hw.DMM_VISA_RESOURCE,
                ),
                # PSU1.disconnect_psu(
                #     name="Disconnect PSU",
                #     visa_resource=_hw.PSU_VISA_RESOURCE,
                # ),
                name="Testend, Teardown",
            ),
        ]


def main():
    return run_test_with_teardown(
        test_class_instance=tc_instrument_sanity(),
        test_name="tc_instrument_sanity",
        reports_dir="report_tc_instrument_sanity",
    )


if __name__ == "__main__":
    sys.exit(main())
