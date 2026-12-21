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
from UTFW.instr.LOAD_Owon_OEL1515 import owon_oel1515 as ELOAD
from UTFW.instr.USBPD_Fnirsi_FNBC2 import fnirsi_fnbc2 as USBPD
from UTFW.instr.DMM_Rigol_DM858x import rigol_dm858x as DMM

_hw = get_hwconfig()

# ==========================================================================
# TEST PARAMETERS
# ==========================================================================

# Load sweep within the 2 A limit of the 12 V 2 A PDO, 100 mA steps
SWEEP_PASS_MA = [
    500, 600, 700, 800, 900, 1000, 1100, 1200,
    1300, 1400, 1500, 1600, 1700, 1800, 1900, 2000,
]
# Load points above the limit between 2020 mA and 3100 mA: over-current
# expected, a load current that is still delivered is recorded and the
# sweep goes on
SWEEP_FAIL_MA = [2100, 2200, 2300, 2400, 2500, 2600, 2700, 2800, 2900, 3000]

# FNB-C2 against OEL1515 in the sweep within the limit: FNB-C2 tolerance at
# 2 A
C2_OEL_MAX_ERROR_MA = (2.0 * _hw.USBPD_CURRENT_REL_TOL + _hw.USBPD_CURRENT_TOL_A) * 1000

# Final check with the load at 1 A, OEL1515 and FNB-C2
VERIFY_CURRENT_A = 1.0
VERIFY_TOL_REL = 0.05

# Chart of the shunt voltage over the sweep, all load points in the order
# taken.  Expected = load setpoint x PD_SHUNT_MOHM.  Times are the nominal
# schedule in s, about 3 s per load point.
SHUNT_CHART_SLOTS = [
    "U_SH_500mA", "U_SH_600mA", "U_SH_700mA", "U_SH_800mA", "U_SH_900mA",
    "U_SH_1000mA", "U_SH_1100mA", "U_SH_1200mA", "U_SH_1300mA", "U_SH_1400mA",
    "U_SH_1500mA", "U_SH_1600mA", "U_SH_1700mA", "U_SH_1800mA", "U_SH_1900mA",
    "U_SH_2000mA", "U_SH_2020mA", "U_SH_2100mA", "U_SH_2200mA", "U_SH_2300mA",
    "U_SH_2400mA", "U_SH_2500mA", "U_SH_2600mA", "U_SH_2700mA", "U_SH_2800mA",
    "U_SH_2900mA", "U_SH_3000mA", "U_SH_3100mA",
]
SHUNT_CHART_TIMES_S = [
    3, 6, 9, 12, 15, 18, 21, 24, 27, 30, 33, 36, 39, 42,
    45, 48, 51, 54, 57, 60, 63, 66, 69, 72, 75, 78, 81, 84,
]
SHUNT_CHART_LABELS = [
    "500 mA", "600 mA", "700 mA", "800 mA", "900 mA", "1000 mA", "1100 mA",
    "1200 mA", "1300 mA", "1400 mA", "1500 mA", "1600 mA", "1700 mA", "1800 mA",
    "1900 mA", "2000 mA", "2020 mA", "2100 mA", "2200 mA", "2300 mA", "2400 mA",
    "2500 mA", "2600 mA", "2700 mA", "2800 mA", "2900 mA", "3000 mA", "3100 mA",
]
SHUNT_CHART_EXPECTED_MV = [
    0.5 * _hw.PD_SHUNT_MOHM, 0.6 * _hw.PD_SHUNT_MOHM, 0.7 * _hw.PD_SHUNT_MOHM, 0.8 * _hw.PD_SHUNT_MOHM,
    0.9 * _hw.PD_SHUNT_MOHM, 1 * _hw.PD_SHUNT_MOHM, 1.1 * _hw.PD_SHUNT_MOHM, 1.2 * _hw.PD_SHUNT_MOHM,
    1.3 * _hw.PD_SHUNT_MOHM, 1.4 * _hw.PD_SHUNT_MOHM, 1.5 * _hw.PD_SHUNT_MOHM, 1.6 * _hw.PD_SHUNT_MOHM,
    1.7 * _hw.PD_SHUNT_MOHM, 1.8 * _hw.PD_SHUNT_MOHM, 1.9 * _hw.PD_SHUNT_MOHM, 2 * _hw.PD_SHUNT_MOHM,
    2.02 * _hw.PD_SHUNT_MOHM, 2.1 * _hw.PD_SHUNT_MOHM, 2.2 * _hw.PD_SHUNT_MOHM, 2.3 * _hw.PD_SHUNT_MOHM,
    2.4 * _hw.PD_SHUNT_MOHM, 2.5 * _hw.PD_SHUNT_MOHM, 2.6 * _hw.PD_SHUNT_MOHM, 2.7 * _hw.PD_SHUNT_MOHM,
    2.8 * _hw.PD_SHUNT_MOHM, 2.9 * _hw.PD_SHUNT_MOHM, 3 * _hw.PD_SHUNT_MOHM, 3.1 * _hw.PD_SHUNT_MOHM,
]

# ==========================================================================
# MEASUREMENT BUFFER (auto-populated, do not modify)
# ==========================================================================

buf = MeasurementBuffer()


class tc_ocp_ground_loop_non_isolated:
    """PDNode-Mini Unit Tests - PD port over-current, non-isolated FNB-C2.

    Test objective:
        Sweep the load on PD port PD_LOAD_PORT with a 12 V 2 A contract
        from 500 mA to 3.1 A
        with the FNB-C2 PC connection direct to the PC: documents the
        ground loop over the PC, the FNB-C2 and the CDC connection of the
        PDNode, which bypasses the current sense resistor of the port, so
        that the over-current protection does not trip at 2020 mA.
        The FNB-C2 records IBUS over the whole sweep.  The DMM measures the
        voltage across the current sense shunt of the port at every load
        point, against load setpoint x PD_SHUNT_MOHM.

    Major steps:
         1  PSU 18 V 5 A on, PDNode ready
         2  No active fault, stored profile has a 12 V 2 A PDO
         3  PD port on, 12 V contract, FNB-C2 IBUS idle, recording start
         4  Load sweep 500 mA to 2000 mA in 100 mA steps
         5  2020 mA, above the 2 A limit: over-current expected
         6  Load sweep 2100 mA to 3000 mA: over-current expected
         7  3100 mA: over-current expected
         8  End of the sweep: FNB-C2 recording, FNB-C2 against OEL1515, shunt chart
         9  Failure status after the sweep
        10  Load off, PD port enabled again, 12 V contract
        11  Failure cleared
        12  OEL1515 CC 1 A, input on
        13  OEL1515 and FNB-C2 read 1 A +- 5 %, shunt voltage at 1 A

    Expected results:
        - Step 1: PSU at 18 V with 5 A limit, PDNode answers, all outputs
          off.
        - Step 2: no active health flag, PD port fault_state 0, stored PDO3
          fixed 12000 mV 2000 mA.
        - Step 3: contract of PD_TRIGGER_V, FNB-C2 IBUS below 50 mA,
          recording runs.
        - Steps 4 to 7, per point: shunt voltage = setpoint x PD_SHUNT_MOHM
          +- 3 % + 0.1 mV, a deviation is accepted and the test goes on.
        - Step 4, per point: OEL1515 current +- 0.2 % + 10 mA, FNB-C2 IBUS
          1 s mean +- 2 % + 10 mA.
        - Steps 5, 6, 7: OEL1515 current matches the setpoint, a deviation
          is accepted.  OEL1515 current and FNB-C2 IBUS at the setpoint
          fail as expected, the PDNode has switched the port off.  Steps 5
          and 6 go on after an unexpected pass, step 7 stops the test.
        - Step 8: recording saved with chart, FNB-C2 within 50 mA of the
          OEL1515 from 500 mA to 2000 mA, chart of the expected and the
          measured shunt voltage saved.
        - Step 9: PD port disabled, fault_state 0, health flag pd_fault
          active.
        - Step 10: load input off, PD port on, contract of PD_TRIGGER_V.
        - Step 11: no active health flag, fault_state 0.
        - Step 12: load set to 1 A.
        - Step 13: OEL1515 current and FNB-C2 IBUS 1 s mean 0.95 A to
          1.05 A, shunt voltage 12 mV +- 3 % + 0.1 mV.

    Test setup:
        See hardware_config.py: MP711130 to the PDNode.  PD port
        PD_LOAD_PORT to the FNB-C2 to the trigger module at 12 V / 3 A to
        the OEL1515.  DM858E on TP807/TP808, ISENS+/ISENS- of PD port 1.
        CDC USB of the PDNode connected to the PC.
        Non-isolated setup: the FNB-C2 PC/HID cable is connected directly
        to the PC.

    Run:
        python3 tc_ocp_ground_loop_non_isolated.py --hwcfg ..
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
                USBPD.connect(
                    name="Connect USB-C tester",
                    visa_resource=_hw.USBPD_RESOURCE,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                DMM.connect(
                    name="Connect DMM",
                    visa_resource=_hw.DMM_VISA_RESOURCE,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                name="Preconditions: instruments connected, load off",
            ),
        ]

    def setup(self):
        v = LTE.var()
        return [
            # =============================================================
            # STEP 1: PSU 18 V 5 A on, PDNode ready
            # Pass: PSU set and on, PDNode answers, all outputs off
            # =============================================================
            STE(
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
                name="PSU 18 V 5 A on, PDNode ready",
            ),
            # =============================================================
            # STEP 2: No active fault, stored profile has a 12 V 2 A PDO
            # Pass: no active health flag, fault_state 0, stored PDO3 fixed
            #       12000 mV 2000 mA
            # =============================================================
            STE(
                PDU.read_health(
                    name="No active health flag",
                    visa_resource=_hw.PDNODE_IP,
                    expect_no_faults=True,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.read_fault_state(
                    name="PD load port no fault action",
                    visa_resource=_hw.PDNODE_IP,
                    channel=_hw.PD_LOAD_PORT,
                    expected_state=_hw.FAULT_STATE_NONE,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.read_param(
                    name="Stored PDO3 is a fixed object",
                    visa_resource=_hw.PDNODE_IP,
                    param="pd.pdo3_type",
                    instance=_hw.PD_LOAD_PORT,
                    expected=1,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.read_param(
                    name="Stored PDO3 voltage 12000 mV",
                    visa_resource=_hw.PDNODE_IP,
                    param="pd.pdo3_voltage",
                    instance=_hw.PD_LOAD_PORT,
                    expected=12000,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.read_param(
                    name="Stored PDO3 current 2000 mA",
                    visa_resource=_hw.PDNODE_IP,
                    param="pd.pdo3_current",
                    instance=_hw.PD_LOAD_PORT,
                    expected=2000,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                name="No active fault, stored profile has a 12 V 2 A PDO",
            ),
            # =============================================================
            # STEP 3: PD port on, 12 V contract, FNB-C2 IBUS idle, recording start
            # Pass: contract of PD_TRIGGER_V, FNB-C2 IBUS below
            #       USBPD_IDLE_CURRENT_MAX_A, recording runs
            # =============================================================
            STE(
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
                USBPD.measure_current(
                    name="FNB-C2 IBUS, load off, 1 s mean",
                    visa_resource=_hw.USBPD_RESOURCE,
                    max_val=_hw.USBPD_IDLE_CURRENT_MAX_A,
                    unit="A",
                    average_samples=_hw.USBPD_SAMPLES_PER_S,
                    store_to=buf["I_C2_0mA"],
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                USBPD.start_recording(
                    name="FNB-C2 continuous recording start",
                    visa_resource=_hw.USBPD_RESOURCE,
                    recording="SWEEP",
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                name="PD port on, 12 V contract, FNB-C2 IBUS idle, recording start",
            ),
            # =============================================================
            # STEP 4: Load sweep 500 mA to 2000 mA in 100 mA steps
            # Pass: per point OEL1515 current +- 0.2 % + 10 mA, FNB-C2 IBUS 1 s
            #       mean +- 2 % + 10 mA, shunt voltage = setpoint x PD_SHUNT_MOHM
            #       +- 3 % + 0.1 mV, a shunt voltage deviation is accepted
            # =============================================================
            LTE(
                Act(ELOAD.set_cc_load,
                    name="OEL1515 CC {v} mA, input on",
                    visa_resource=_hw.ELOAD_VISA_RESOURCE,
                    current_a=v / 1000,
                    enable=True,
                    settle_s=_hw.LOAD_SETTLE_S,
                ),
                Act(DMM.measure_voltage_dc,
                    name="Shunt voltage at {v} mA",
                    visa_resource=_hw.DMM_VISA_RESOURCE,
                    range_val=_hw.DMM_SHUNT_RANGE,
                    min_val=v / 1000 * _hw.PD_SHUNT_MOHM * (1 - _hw.PD_SHUNT_DROP_REL_TOL) - _hw.PD_SHUNT_DROP_ABS_TOL_MV,
                    max_val=v / 1000 * _hw.PD_SHUNT_MOHM * (1 + _hw.PD_SHUNT_DROP_REL_TOL) + _hw.PD_SHUNT_DROP_ABS_TOL_MV,
                    unit="mV",
                    store_to=buf.key("U_SH_{v}mA"),
                    stop_on_failure=False,
                ),
                Act(ELOAD.measure_current,
                    name="OEL1515 current at {v} mA",
                    visa_resource=_hw.ELOAD_VISA_RESOURCE,
                    min_val=v / 1000 * (1 - _hw.LOAD_CURRENT_REL_TOL) - _hw.LOAD_READBACK_TOL_A,
                    max_val=v / 1000 * (1 + _hw.LOAD_CURRENT_REL_TOL) + _hw.LOAD_READBACK_TOL_A,
                    unit="A",
                    store_to=buf.key("I_OEL_{v}mA"),
                ),
                Act(USBPD.measure_current,
                    name="FNB-C2 IBUS at {v} mA, 1 s mean",
                    visa_resource=_hw.USBPD_RESOURCE,
                    min_val=v / 1000 * (1 - _hw.USBPD_CURRENT_REL_TOL) - _hw.USBPD_CURRENT_TOL_A,
                    max_val=v / 1000 * (1 + _hw.USBPD_CURRENT_REL_TOL) + _hw.USBPD_CURRENT_TOL_A,
                    unit="A",
                    average_samples=_hw.USBPD_SAMPLES_PER_S,
                    store_to=buf.key("I_C2_{v}mA"),
                ),
                over=SWEEP_PASS_MA,
                name="Load sweep 500 mA to 2000 mA in 100 mA steps",
                stop_on_failure=_hw.STOP_ON_FAILURE,
            ),
            # =============================================================
            # STEP 5: 2020 mA, above the 2 A limit: over-current expected
            # Pass: OEL1515 current and shunt voltage are recorded, a deviation
            #       from the setpoint is accepted.  MUST FAIL readings of OEL1515
            #       and FNB-C2 fail as expected, an unexpected pass is recorded
            #       and the test goes on
            # =============================================================
            STE(
                ELOAD.set_cc_load(
                    name="OEL1515 CC 2020 mA, input on",
                    visa_resource=_hw.ELOAD_VISA_RESOURCE,
                    current_a=2.02,
                    enable=True,
                    settle_s=_hw.LOAD_SETTLE_S,
                    stop_on_failure=False,
                ),
                ELOAD.measure_current(
                    name="OEL1515 current matches 2020 mA",
                    visa_resource=_hw.ELOAD_VISA_RESOURCE,
                    min_val=2.02 * (1 - _hw.LOAD_CURRENT_REL_TOL) - _hw.LOAD_READBACK_TOL_A,
                    max_val=2.02 * (1 + _hw.LOAD_CURRENT_REL_TOL) + _hw.LOAD_READBACK_TOL_A,
                    unit="A",
                    stop_on_failure=False,
                ),
                DMM.measure_voltage_dc(
                    name="Shunt voltage at 2020 mA",
                    visa_resource=_hw.DMM_VISA_RESOURCE,
                    range_val=_hw.DMM_SHUNT_RANGE,
                    min_val=2.02 * _hw.PD_SHUNT_MOHM * (1 - _hw.PD_SHUNT_DROP_REL_TOL) - _hw.PD_SHUNT_DROP_ABS_TOL_MV,
                    max_val=2.02 * _hw.PD_SHUNT_MOHM * (1 + _hw.PD_SHUNT_DROP_REL_TOL) + _hw.PD_SHUNT_DROP_ABS_TOL_MV,
                    unit="mV",
                    store_to=buf["U_SH_2020mA"],
                    stop_on_failure=False,
                ),
                ELOAD.measure_current(
                    name="MUST FAIL: OEL1515 current at 2020 mA",
                    visa_resource=_hw.ELOAD_VISA_RESOURCE,
                    min_val=2.02 * (1 - _hw.LOAD_CURRENT_REL_TOL) - _hw.LOAD_READBACK_TOL_A,
                    max_val=2.02 * (1 + _hw.LOAD_CURRENT_REL_TOL) + _hw.LOAD_READBACK_TOL_A,
                    unit="A",
                    store_to=buf["I_OEL_2020mA"],
                    negative_test=True,
                    stop_on_failure=False,
                ),
                USBPD.measure_current(
                    name="MUST FAIL: FNB-C2 IBUS at 2020 mA, 1 s mean",
                    visa_resource=_hw.USBPD_RESOURCE,
                    min_val=2.02 * (1 - _hw.USBPD_CURRENT_REL_TOL) - _hw.USBPD_CURRENT_TOL_A,
                    max_val=2.02 * (1 + _hw.USBPD_CURRENT_REL_TOL) + _hw.USBPD_CURRENT_TOL_A,
                    unit="A",
                    average_samples=_hw.USBPD_SAMPLES_PER_S,
                    store_to=buf["I_C2_2020mA"],
                    negative_test=True,
                    stop_on_failure=False,
                ),
                name="2020 mA, above the 2 A limit: over-current expected",
            ),
            # =============================================================
            # STEP 6: Load sweep 2100 mA to 3000 mA: over-current expected
            # Pass: per point OEL1515 current and shunt voltage are recorded, a
            #       deviation from the setpoint is accepted.  MUST FAIL readings
            #       of OEL1515 and FNB-C2 fail as expected, an unexpected pass is
            #       recorded and the test goes on
            # =============================================================
            LTE(
                Act(ELOAD.set_cc_load,
                    name="OEL1515 CC {v} mA, input on",
                    visa_resource=_hw.ELOAD_VISA_RESOURCE,
                    current_a=v / 1000,
                    enable=True,
                    settle_s=_hw.LOAD_SETTLE_S,
                    stop_on_failure=False,
                ),
                Act(ELOAD.measure_current,
                    name="OEL1515 current matches {v} mA",
                    visa_resource=_hw.ELOAD_VISA_RESOURCE,
                    min_val=v / 1000 * (1 - _hw.LOAD_CURRENT_REL_TOL) - _hw.LOAD_READBACK_TOL_A,
                    max_val=v / 1000 * (1 + _hw.LOAD_CURRENT_REL_TOL) + _hw.LOAD_READBACK_TOL_A,
                    unit="A",
                    stop_on_failure=False,
                ),
                Act(DMM.measure_voltage_dc,
                    name="Shunt voltage at {v} mA",
                    visa_resource=_hw.DMM_VISA_RESOURCE,
                    range_val=_hw.DMM_SHUNT_RANGE,
                    min_val=v / 1000 * _hw.PD_SHUNT_MOHM * (1 - _hw.PD_SHUNT_DROP_REL_TOL) - _hw.PD_SHUNT_DROP_ABS_TOL_MV,
                    max_val=v / 1000 * _hw.PD_SHUNT_MOHM * (1 + _hw.PD_SHUNT_DROP_REL_TOL) + _hw.PD_SHUNT_DROP_ABS_TOL_MV,
                    unit="mV",
                    store_to=buf.key("U_SH_{v}mA"),
                    stop_on_failure=False,
                ),
                Act(ELOAD.measure_current,
                    name="MUST FAIL: OEL1515 current at {v} mA",
                    visa_resource=_hw.ELOAD_VISA_RESOURCE,
                    min_val=v / 1000 * (1 - _hw.LOAD_CURRENT_REL_TOL) - _hw.LOAD_READBACK_TOL_A,
                    max_val=v / 1000 * (1 + _hw.LOAD_CURRENT_REL_TOL) + _hw.LOAD_READBACK_TOL_A,
                    unit="A",
                    store_to=buf.key("I_OEL_{v}mA"),
                    negative_test=True,
                    stop_on_failure=False,
                ),
                Act(USBPD.measure_current,
                    name="MUST FAIL: FNB-C2 IBUS at {v} mA, 1 s mean",
                    visa_resource=_hw.USBPD_RESOURCE,
                    min_val=v / 1000 * (1 - _hw.USBPD_CURRENT_REL_TOL) - _hw.USBPD_CURRENT_TOL_A,
                    max_val=v / 1000 * (1 + _hw.USBPD_CURRENT_REL_TOL) + _hw.USBPD_CURRENT_TOL_A,
                    unit="A",
                    average_samples=_hw.USBPD_SAMPLES_PER_S,
                    store_to=buf.key("I_C2_{v}mA"),
                    negative_test=True,
                    stop_on_failure=False,
                ),
                over=SWEEP_FAIL_MA,
                name="Load sweep 2100 mA to 3000 mA: over-current expected",
                stop_on_failure=False,
            ),
            # =============================================================
            # STEP 7: 3100 mA: over-current expected
            # Pass: OEL1515 current and shunt voltage are recorded, a deviation
            #       from the setpoint is accepted.  MUST FAIL readings of OEL1515
            #       and FNB-C2 fail as expected, an unexpected pass stops the test
            # =============================================================
            STE(
                ELOAD.set_cc_load(
                    name="OEL1515 CC 3100 mA, input on",
                    visa_resource=_hw.ELOAD_VISA_RESOURCE,
                    current_a=3.1,
                    enable=True,
                    settle_s=_hw.LOAD_SETTLE_S,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                ELOAD.measure_current(
                    name="OEL1515 current matches 3100 mA",
                    visa_resource=_hw.ELOAD_VISA_RESOURCE,
                    min_val=3.1 * (1 - _hw.LOAD_CURRENT_REL_TOL) - _hw.LOAD_READBACK_TOL_A,
                    max_val=3.1 * (1 + _hw.LOAD_CURRENT_REL_TOL) + _hw.LOAD_READBACK_TOL_A,
                    unit="A",
                    stop_on_failure=False,
                ),
                DMM.measure_voltage_dc(
                    name="Shunt voltage at 3100 mA",
                    visa_resource=_hw.DMM_VISA_RESOURCE,
                    range_val=_hw.DMM_SHUNT_RANGE,
                    min_val=3.1 * _hw.PD_SHUNT_MOHM * (1 - _hw.PD_SHUNT_DROP_REL_TOL) - _hw.PD_SHUNT_DROP_ABS_TOL_MV,
                    max_val=3.1 * _hw.PD_SHUNT_MOHM * (1 + _hw.PD_SHUNT_DROP_REL_TOL) + _hw.PD_SHUNT_DROP_ABS_TOL_MV,
                    unit="mV",
                    store_to=buf["U_SH_3100mA"],
                    stop_on_failure=False,
                ),
                ELOAD.measure_current(
                    name="MUST FAIL: OEL1515 current at 3100 mA",
                    visa_resource=_hw.ELOAD_VISA_RESOURCE,
                    min_val=3.1 * (1 - _hw.LOAD_CURRENT_REL_TOL) - _hw.LOAD_READBACK_TOL_A,
                    max_val=3.1 * (1 + _hw.LOAD_CURRENT_REL_TOL) + _hw.LOAD_READBACK_TOL_A,
                    unit="A",
                    store_to=buf["I_OEL_3100mA"],
                    negative_test=True,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                USBPD.measure_current(
                    name="MUST FAIL: FNB-C2 IBUS at 3100 mA, 1 s mean",
                    visa_resource=_hw.USBPD_RESOURCE,
                    min_val=3.1 * (1 - _hw.USBPD_CURRENT_REL_TOL) - _hw.USBPD_CURRENT_TOL_A,
                    max_val=3.1 * (1 + _hw.USBPD_CURRENT_REL_TOL) + _hw.USBPD_CURRENT_TOL_A,
                    unit="A",
                    average_samples=_hw.USBPD_SAMPLES_PER_S,
                    store_to=buf["I_C2_3100mA"],
                    negative_test=True,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                name="3100 mA: over-current expected",
            ),
            # =============================================================
            # STEP 8: End of the sweep: FNB-C2 recording, FNB-C2 against OEL1515, shunt chart
            # Pass: recording saved with chart, FNB-C2 within
            #       C2_OEL_MAX_ERROR_MA of the OEL1515 from 500 mA to 2000 mA,
            #       shunt voltage chart saved
            # =============================================================
            STE(
                USBPD.stop_recording(
                    name="FNB-C2 continuous recording, load sweep",
                    visa_resource=_hw.USBPD_RESOURCE,
                    recording="SWEEP",
                    quantity="current",
                    interval_s=0.1,
                    unit="A",
                    chart_quantities=["voltage", "power"],
                    file_prefix="fnbc2_sweep",
                    store_to=buf["FNB_SWEEP"],
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                STATS.accuracy_check(
                    name="FNB-C2 IBUS against OEL1515 current, 500 mA to 2000 mA",
                    buf=buf,
                    ref_pattern="I_OEL_{v}mA",
                    dut_pattern="I_C2_{v}mA",
                    setpoints=SWEEP_PASS_MA,
                    max_error=C2_OEL_MAX_ERROR_MA,
                    unit="mA",
                    chart_filename="oel_vs_fnb_current_chart.json",
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                STATS.timeline_chart(
                    name="Shunt voltage expected and measured, load sweep",
                    buf=buf,
                    slots=SHUNT_CHART_SLOTS,
                    times_s=SHUNT_CHART_TIMES_S,
                    expected=SHUNT_CHART_EXPECTED_MV,
                    labels=SHUNT_CHART_LABELS,
                    unit="mV",
                    chart_filename="shunt_voltage_chart.json",
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                name="End of the sweep: FNB-C2 recording, FNB-C2 against OEL1515, shunt chart",
            ),
            # =============================================================
            # STEP 9: Failure status after the sweep
            # Pass: PD port disabled, fault_state 0, health flag pd_fault
            #       active
            # =============================================================
            STE(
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
                name="Failure status after the sweep",
            ),
            # =============================================================
            # STEP 10: Load off, PD port enabled again, 12 V contract
            # Pass: load input off, PD port on, contract of PD_TRIGGER_V
            # =============================================================
            STE(
                ELOAD.input_off(
                    name="OEL1515 input off",
                    visa_resource=_hw.ELOAD_VISA_RESOURCE,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.enable_output(
                    name="PD load port on again",
                    visa_resource=_hw.PDNODE_IP,
                    channel=_hw.PD_LOAD_PORT,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.wait_pd_contract(
                    name="Trigger module negotiates 12 V again",
                    visa_resource=_hw.PDNODE_IP,
                    channel=_hw.PD_LOAD_PORT,
                    voltage=_hw.PD_TRIGGER_V,
                    timeout_s=_hw.PD_CONTRACT_TIMEOUT_S,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                name="Load off, PD port enabled again, 12 V contract",
            ),
            # =============================================================
            # STEP 11: Failure cleared
            # Pass: no active health flag, fault_state 0
            # =============================================================
            STE(
                PDU.read_health(
                    name="No active health flag",
                    visa_resource=_hw.PDNODE_IP,
                    expect_no_faults=True,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.read_fault_state(
                    name="PD load port no fault action",
                    visa_resource=_hw.PDNODE_IP,
                    channel=_hw.PD_LOAD_PORT,
                    expected_state=_hw.FAULT_STATE_NONE,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                name="Failure cleared",
            ),
            # =============================================================
            # STEP 12: OEL1515 CC 1 A, input on
            # Pass: load set
            # =============================================================
            ELOAD.set_cc_load(
                name="OEL1515 CC 1 A, input on",
                visa_resource=_hw.ELOAD_VISA_RESOURCE,
                current_a=VERIFY_CURRENT_A,
                enable=True,
                settle_s=_hw.LOAD_SETTLE_S,
                stop_on_failure=_hw.STOP_ON_FAILURE,
            ),
            # =============================================================
            # STEP 13: OEL1515 and FNB-C2 read 1 A +- 5 %, shunt voltage at 1 A
            # Pass: OEL1515 current and FNB-C2 IBUS 1 s mean within
            #       VERIFY_CURRENT_A +- VERIFY_TOL_REL, shunt voltage =
            #       VERIFY_CURRENT_A x PD_SHUNT_MOHM +- 3 % + 0.1 mV
            # =============================================================
            STE(
                ELOAD.measure_current(
                    name="OEL1515 current at 1 A",
                    visa_resource=_hw.ELOAD_VISA_RESOURCE,
                    min_val=VERIFY_CURRENT_A * (1 - VERIFY_TOL_REL),
                    max_val=VERIFY_CURRENT_A * (1 + VERIFY_TOL_REL),
                    unit="A",
                    store_to=buf["I_OEL_VERIFY"],
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                USBPD.measure_current(
                    name="FNB-C2 IBUS at 1 A, 1 s mean",
                    visa_resource=_hw.USBPD_RESOURCE,
                    min_val=VERIFY_CURRENT_A * (1 - VERIFY_TOL_REL),
                    max_val=VERIFY_CURRENT_A * (1 + VERIFY_TOL_REL),
                    unit="A",
                    average_samples=_hw.USBPD_SAMPLES_PER_S,
                    store_to=buf["I_C2_VERIFY"],
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                DMM.measure_voltage_dc(
                    name="Shunt voltage at 1 A",
                    visa_resource=_hw.DMM_VISA_RESOURCE,
                    range_val=_hw.DMM_SHUNT_RANGE,
                    min_val=VERIFY_CURRENT_A * _hw.PD_SHUNT_MOHM * (1 - _hw.PD_SHUNT_DROP_REL_TOL) - _hw.PD_SHUNT_DROP_ABS_TOL_MV,
                    max_val=VERIFY_CURRENT_A * _hw.PD_SHUNT_MOHM * (1 + _hw.PD_SHUNT_DROP_REL_TOL) + _hw.PD_SHUNT_DROP_ABS_TOL_MV,
                    unit="mV",
                    store_to=buf["U_SH_VERIFY"],
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                name="OEL1515 and FNB-C2 read 1 A +- 5 %, shunt voltage at 1 A",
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
                USBPD.disconnect_usbpd(
                    name="Disconnect USB-C tester",
                    visa_resource=_hw.USBPD_RESOURCE,
                ),
                DMM.disconnect_dmm(
                    name="Disconnect DMM",
                    visa_resource=_hw.DMM_VISA_RESOURCE,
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
                name="Testend, Teardown",
            ),
        ]


def main():
    return run_test_with_teardown(
        test_class_instance=tc_ocp_ground_loop_non_isolated(),
        test_name="tc_ocp_ground_loop_non_isolated",
        reports_dir="report_tc_ocp_ground_loop_non_isolated",
    )


if __name__ == "__main__":
    sys.exit(main())
