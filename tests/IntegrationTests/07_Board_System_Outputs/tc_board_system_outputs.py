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
from UTFW.instr.DMM_Rigol_DM858x import rigol_dm858x as DMM
from UTFW.instr.PSU_MP711130 import mp711130 as PSU1

_hw = get_hwconfig()

# ==========================================================================
# TEST PARAMETERS
# ==========================================================================

# IT-B05: supply settings inside the operating range and outside it
SUPPLY_SWEEP_V = [16.5, 17.0, 18.0, 19.0, 20.5]
SUPPLY_UNDER_V = 15.5
SUPPLY_OVER_V = 21.5
REFERENCE_MIN_MV = 1200
REFERENCE_MAX_MV = 1300

# IT-B06: calibration channels, offset used for the write test
CAL_CHANNELS = list(range(1, 13))
CAL_TEST_CHANNEL = 1
CAL_TEST_OFFSET = 25

# IT-B07: names written over the web API and read back over SNMP
NAME_CASES = [
    "pd.name.1=B07-PD1",
    "pd.name.2=B07-PD2",
    "pd.name.3=B07-PD3",
    "pd.name.4=B07-PD4",
    "usba.name.1=B07-USBA1",
    "usba.name.2=B07-USBA2",
]
# IT-B07: start-up modes with the enable state before the restart
STARTUP_SETUP = [
    ("pd.enable.1", 1), ("pd.startup.1", 0),
    ("pd.enable.2", 0), ("pd.startup.2", 1),
    ("pd.enable.3", 1), ("pd.startup.3", 2),
    ("pd.enable.4", 0), ("pd.startup.4", 2),
    ("usba.enable.1", 0), ("usba.startup.1", 1),
    ("usba.enable.2", 1), ("usba.startup.2", 2),
]
STARTUP_EXPECTED_ON = [2, 3, 5, 6]
STARTUP_RESTORE = [
    ("pd.startup.1", 0), ("pd.startup.2", 0), ("pd.startup.3", 0), ("pd.startup.4", 0),
    ("usba.startup.1", 0), ("usba.startup.2", 0),
]

# IT-B08: outputs switched one at a time
PD_CHANNELS = [1, 2, 3, 4]
USBA_CHANNELS = ["USBA1", "USBA2"]

PD_CURRENT_SOURCE = 0  # CFG_PD_CURRENT_TOTAL of hardware 1.0.0

# ==========================================================================
# MEASUREMENT BUFFER (auto-populated, do not modify)
# ==========================================================================

buf = MeasurementBuffer()


class tc_board_system_outputs:
    """PDNode-Mini Integration Tests - System, Supply, Calibration and Outputs.

    Test objective:
        Verify the system parameters, the storage of the configuration,
        restart and factory reset, the supply input measurement against a
        controlled supply, the calibration formula, port names and start-up
        modes, switching of the six outputs and the USB PD contract with a
        sink.

        NOTE: Restart, factory reset and calibration writes run only on a
        dedicated test board, the factory reset only with
        FACTORY_RESET_ALLOWED.  IT-B05 voltage changes need PSU1,
        IT-B09 a PD sink and an operator.

    Major steps:
         1  IT-B01: system parameters on startup and during activity
         2  IT-B02: automatic and explicit saving
         3  IT-B03: restart with pending changes, only on a dedicated
            test board
         4  IT-B04: factory reset, only if a factory reset is permitted
         5  IT-B05: supply input inside the operating range, only with
            the controllable bench power supply
         6  IT-B05: reference, power good and CAN/USB readings. Input
            fault injection needs the controllable bench power supply.
         7  IT-B06: calibration formula of the 12 channels
         8  IT-B06: write, persistence and restore of the calibration,
            only on a dedicated test board
         9  IT-B07: port names
        10  IT-B07: start-up modes after a restart, only on a dedicated
            test board
        11  IT-B08: PD outputs one at a time
        12  IT-B08: USB-A outputs one at a time
        13  IT-B08: physical output against the DMM, only with a
            multimeter on the USB-A output
        14  IT-B09: PD sink contracts, only with a USB PD sink and an
            operator
        15  IT-B10: PD output current not measured

    Expected results:
        - Step 1: identity and versions as expected, uptime advances,
          heap, task and bus figures present
        - Step 2: sys.unsaved 1 for 2 s, then 0; save stores at once;
          values kept after a restart
        - Step 3: restart acknowledged, saved values kept, restart-required
          change in effect
        - Step 4: defaults, identity kept, authentication kept
        - Step 5, 6: in.voltage within SUPPLY_TOLERANCE_V of the supply,
          vin_under below 16000 mV and vin_over above 21000 mV
        - Step 7, 8: value = raw x gain / 1000000 + offset on every channel,
          factory coefficients restored
        - Step 9, 10: names kept, modes 0, 1 and 2 after a restart
        - Step 11 to 13: only the selected output on, live values 0 with the
          output off
        - Step 14: contract, orientation and PPS reported, measured VBUS
        - Step 15: current and power not available while on

    Verifies:
        IT-B01, IT-B02, IT-B03, IT-B04, IT-B05, IT-B06, IT-B07, IT-B08,
        IT-B09, IT-B10

    Test setup:
        PDNode on Ethernet and CAN.  PSU1 supplies the PDNode with
        FIXTURE_PSU.  DMM on ELOAD_USBA_PORT with FIXTURE_DMM.  PD sink on
        PD_SINK_PORT with FIXTURE_PD_SINK.  No other loads.

    Run:
        py -3.13 tc_board_system_outputs.py --hwcfg ..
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
                PDU.disable_all_outputs(
                    name="All outputs off",
                    visa_resource=_hw.PDNODE_IP,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                DMM.connect(
                    name="Connect DMM",
                    visa_resource=_hw.DMM_VISA_RESOURCE,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                    run_if=_hw.FIXTURE_DMM,
                    skip_reason=(
                        "No multimeter is connected to check the USB-A output "
                        "voltage independently."
                    ),
                ),
                name="Preconditions: PDNode on the web API, outputs off, instruments",
            ),
        ]

    def setup(self):
        v = LTE.var()
        requires_psu = dict(
            run_if=_hw.FIXTURE_PSU,
            skip_reason="The board is not supplied by the controllable bench power supply.",
        )
        return [
            # =============================================================
            # STEP 1: IT-B01: system parameters on startup and during activity
            # Verifies: IT-B01
            # =============================================================
            STE(
                PDU.identify(
                    name="IT-B01: identity and firmware version",
                    visa_resource=_hw.PDNODE_IP,
                    expected=_hw.EXPECTED_FW_VERSION,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_params(
                    name="IT-B01: all system parameters",
                    visa_resource=_hw.PDNODE_IP,
                    params="sys",
                    store_to=buf["B01_SYS"],
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="IT-B01: vendor",
                    visa_resource=_hw.PDNODE_IP,
                    param="sys.vendor",
                    expected=_hw.VENDOR_NAME,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="IT-B01: hardware revision",
                    visa_resource=_hw.PDNODE_IP,
                    param="sys.hw_version",
                    expected=_hw.EXPECTED_HW_VERSION,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="IT-B01: uptime, first reading",
                    visa_resource=_hw.PDNODE_IP,
                    param="sys.uptime",
                    min_val=1,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                NOP.NOP(name="IT-B01: activity", duration_ms=2500),
                PDU.read_param(
                    name="IT-B01: uptime advances",
                    visa_resource=_hw.PDNODE_IP,
                    param="sys.uptime",
                    expect_change="increase",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="IT-B01: reset cause recorded",
                    visa_resource=_hw.PDNODE_IP,
                    param="sys.reset_cause",
                    min_val=1,
                    max_val=31,
                    store_to=buf["B01_RESET_CAUSE"],
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="IT-B01: free heap",
                    visa_resource=_hw.PDNODE_IP,
                    param="sys.heap_free",
                    min_val=1024,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="IT-B01: tasks in the task list",
                    visa_resource=_hw.PDNODE_IP,
                    param="sys.task_count",
                    min_val=4,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="IT-B01: stack of the first task",
                    visa_resource=_hw.PDNODE_IP,
                    param="sys.task_stack_free.1",
                    min_val=1,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_params(
                    name="IT-B01: watchdog and bus error counters",
                    visa_resource=_hw.PDNODE_IP,
                    params=["sys.watchdog", "sys.i2c_errors", "sys.smbus_errors", "sys.heap_size",
                            "sys.heap_min_free"],
                    allow_unavailable=False,
                    store_to=buf["B01_COUNTERS"],
                    stop_on_failure=_hw.REQ_STOP,
                ),
                name="IT-B01: system parameters on startup and during activity",
            ),
            # =============================================================
            # STEP 2: IT-B02: automatic and explicit saving
            # Verifies: IT-B02
            # =============================================================
            STE(
                PDU.write_param(
                    name="IT-B02: change the label",
                    visa_resource=_hw.PDNODE_IP,
                    param="sys.label",
                    value="IT-B02 auto",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                NOP.NOP(name="IT-B02: less than 2 s after the change", duration_ms=1000),
                PDU.read_param(
                    name="IT-B02: change pending",
                    visa_resource=_hw.PDNODE_IP,
                    param="sys.unsaved",
                    expected=1,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.wait_param(
                    name="IT-B02: saved automatically after 2 s without changes",
                    visa_resource=_hw.PDNODE_IP,
                    param="sys.unsaved",
                    expected=0,
                    timeout_s=4,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.write_param(
                    name="IT-B02: change the label again",
                    visa_resource=_hw.PDNODE_IP,
                    param="sys.label",
                    value="IT-B02 saved",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.save_config(
                    name="IT-B02: sys.save = 1 stores without the delay",
                    visa_resource=_hw.PDNODE_IP,
                    wait_s=1.5,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.reset(
                    name="IT-B02: restart",
                    visa_resource=_hw.PDNODE_IP,
                    wait_ready_s=_hw.BOOT_WAIT_S,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                    run_if=_hw.DEDICATED_TEST_BOARD,
                    skip_reason=(
                        "The board under test is not a dedicated test board, "
                        "so steps that restart it or permanently change its "
                        "configuration are not run."
                    ),
                ),
                PDU.expect_value(
                    name="IT-B02: saved label kept",
                    visa_resource=_hw.PDNODE_IP,
                    assignment="sys.label=IT-B02 saved",
                    stop_on_failure=_hw.REQ_STOP,
                    run_if=_hw.DEDICATED_TEST_BOARD,
                    skip_reason=(
                        "The board under test is not a dedicated test board, "
                        "so steps that restart it or permanently change its "
                        "configuration are not run."
                    ),
                ),
                name="IT-B02: automatic and explicit saving",
            ),
            # =============================================================
            # STEP 3: IT-B03: restart with pending changes
            # Verifies: IT-B03
            # Dedicated test board only
            # =============================================================
            STE(
                PDU.write_params(
                    name="IT-B03: pending label and restart-required change",
                    visa_resource=_hw.PDNODE_IP,
                    values=[("sys.label", "IT-B03"), ("net.mdns", 0)],
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.read_param(
                    name="IT-B03: restart required",
                    visa_resource=_hw.PDNODE_IP,
                    param="sys.restart_required",
                    expected=1,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.reset(
                    name="IT-B03: sys.reboot = 1 with the change pending",
                    visa_resource=_hw.PDNODE_IP,
                    settle_s=1.0,
                    wait_ready_s=_hw.BOOT_WAIT_S,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.expect_value(
                    name="IT-B03: pending label stored by the restart",
                    visa_resource=_hw.PDNODE_IP,
                    assignment="sys.label=IT-B03",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="IT-B03: restart-required change in effect",
                    visa_resource=_hw.PDNODE_IP,
                    param="sys.restart_required",
                    expected=0,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="IT-B03: reset cause with the software bit, no watchdog",
                    visa_resource=_hw.PDNODE_IP,
                    param="sys.reset_cause",
                    min_val=4,
                    max_val=7,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.write_param(
                    name="IT-B03: mDNS on again, used after the next restart",
                    visa_resource=_hw.PDNODE_IP,
                    param="net.mdns",
                    value=1,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                name="IT-B03: restart with pending changes",
                run_if=_hw.DEDICATED_TEST_BOARD,
                skip_reason=(
                    "The board under test is not a dedicated test board, so "
                    "steps that restart it or permanently change its "
                    "configuration are not run."
                ),
            ),
            # =============================================================
            # STEP 4: IT-B04: factory reset
            # Verifies: IT-B04
            # FACTORY_RESET_ALLOWED only; restore over CAN node 1
            # =============================================================
            STE(
                PDU.read_param(
                    name="IT-B04: serial number before",
                    visa_resource=_hw.PDNODE_IP,
                    param="sys.serial",
                    store_to=buf["B04_SERIAL"],
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="IT-B04: password state before",
                    visa_resource=_hw.PDNODE_IP,
                    param="auth.password_set",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.write_param(
                    name="IT-B04: sys.factory_reset = 1",
                    visa_resource=_hw.PDNODE_IP,
                    param="sys.factory_reset",
                    value=1,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.disconnect_pdu(
                    name="IT-B04: release the web connection",
                    visa_resource=_hw.PDNODE_IP,
                ),
                NOP.NOP(name="IT-B04: restart", duration_ms=5000),
                PDU.wait_ready(
                    name="IT-B04: unit answers on the default node 1",
                    visa_resource=_hw.PDNODE_CAN_FACTORY,
                    timeout_s=_hw.BOOT_WAIT_S,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.read_param(
                    name="IT-B04: default status period",
                    visa_resource=_hw.PDNODE_CAN_FACTORY,
                    param="can.status_period",
                    expected=1000,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="IT-B04: DHCP disabled after factory reset",
                    visa_resource=_hw.PDNODE_CAN_FACTORY,
                    param="net.dhcp",
                    expected=0,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="IT-B04: static IPv4 address after factory reset",
                    visa_resource=_hw.PDNODE_CAN_FACTORY,
                    param="net.active_ip",
                    expected=_hw.PDNODE_FACTORY_IP,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="IT-B04: default device label",
                    visa_resource=_hw.PDNODE_CAN_FACTORY,
                    param="sys.label",
                    expected=_hw.PRODUCT_NAME,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="IT-B04: default SNMP agent on",
                    visa_resource=_hw.PDNODE_CAN_FACTORY,
                    param="snmp.enable",
                    expected=1,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="IT-B04: factory identity kept",
                    visa_resource=_hw.PDNODE_CAN_FACTORY,
                    param="sys.hw_version",
                    expected=_hw.EXPECTED_HW_VERSION,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_calibration(
                    name="IT-B04: factory calibration or unity gain",
                    visa_resource=_hw.PDNODE_CAN_FACTORY,
                    cal_channel=1,
                    store_to=buf["B04_CAL1"],
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_params(
                    name="IT-B04: default start-up of the outputs",
                    visa_resource=_hw.PDNODE_CAN_FACTORY,
                    params=["pd.startup.1", "pd.startup.2", "pd.startup.3", "pd.startup.4",
                            "usba.startup.1", "usba.startup.2"],
                    store_to=buf["B04_STARTUP"],
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.write_params(
                    name="IT-B04: restore the board configuration over CAN",
                    visa_resource=_hw.PDNODE_CAN_FACTORY,
                    values=_hw.RESTORE_AFTER_FACTORY,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.reset(
                    name="IT-B04: restart with the board configuration",
                    visa_resource=_hw.PDNODE_CAN_FACTORY,
                    wait_ready_s=_hw.BOOT_WAIT_S,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.disconnect_pdu(
                    name="IT-B04: release the adapter channel",
                    visa_resource=_hw.PDNODE_CAN_FACTORY,
                ),
                PDU.wait_ready(
                    name="IT-B04: web API at the board address",
                    visa_resource=_hw.PDNODE_IP,
                    timeout_s=_hw.BOOT_WAIT_S,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.read_param(
                    name="IT-B04: web password kept by the factory reset",
                    visa_resource=_hw.PDNODE_IP,
                    param="auth.password_set",
                    expect_change="same",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.disable_all_outputs(
                    name="IT-B04: outputs off after the factory defaults",
                    visa_resource=_hw.PDNODE_IP,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                name="IT-B04: factory reset",
                run_if=_hw.FACTORY_RESET_ALLOWED,
                skip_reason=(
                    "Resetting this board to its factory defaults is not "
                    "permitted."
                ),
            ),
            # =============================================================
            # STEP 5: IT-B05: supply input inside the operating range
            # Verifies: IT-B05
            # Fixture: controlled supply PSU1
            # =============================================================
            LTE(
                Act(
                    PSU1.set_voltage,
                    name="IT-B05: supply {v} V",
                    visa_resource=_hw.PSU_VISA_RESOURCE,
                    channel=_hw.PSU_CHANNEL,
                    voltage=v,
                ),
                Act(NOP.NOP, name="IT-B05: settle {v} V", duration_ms=_hw.SUPPLY_SETTLE_MS),
                Act(
                    PDU.measure_voltage,
                    name="IT-B05: in.voltage at {v} V",
                    visa_resource=_hw.PDNODE_IP,
                    channel="IN",
                    expected=v,
                    tolerance=_hw.SUPPLY_TOLERANCE_V,
                    store_to=buf.key("B05_VIN_{v}"),
                ),
                Act(
                    PDU.measure_current,
                    name="IT-B05: in.current magnitude at {v} V",
                    visa_resource=_hw.PDNODE_IP,
                    channel="IN",
                    min_val=0.0,
                    store_to=buf.key("B05_IIN_{v}"),
                ),
                Act(
                    PDU.measure_power,
                    name="IT-B05: in.power at {v} V",
                    visa_resource=_hw.PDNODE_IP,
                    channel="IN",
                    min_val=0.0,
                    store_to=buf.key("B05_PIN_{v}"),
                ),
                over=SUPPLY_SWEEP_V,
                name="IT-B05: supply input inside the operating range",
                stop_on_failure=_hw.REQ_STOP,
                run_if=_hw.FIXTURE_PSU,
                skip_reason=(
                    "The board is not supplied by the controllable bench "
                    "power supply."
                ),
            ),
            # =============================================================
            # STEP 6: IT-B05: reference, power good and input health flags
            # Verifies: IT-B05
            # =============================================================
            STE(
                PDU.read_param(
                    name="IT-B05: reference of the current sense amplifiers",
                    visa_resource=_hw.PDNODE_IP,
                    param="in.reference",
                    min_val=REFERENCE_MIN_MV,
                    max_val=REFERENCE_MAX_MV,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="IT-B05: power good",
                    visa_resource=_hw.PDNODE_IP,
                    param="in.pgood",
                    expected=1,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_params(
                    name="IT-B05: CAN supply and management VBUS values",
                    visa_resource=_hw.PDNODE_IP,
                    params=["can.current", "can.power", "usb.mgmt_vbus"],
                    store_to=buf["B05_OTHER"],
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PSU1.set_voltage(
                    name="IT-B05: supply below 16000 mV",
                    visa_resource=_hw.PSU_VISA_RESOURCE,
                    channel=_hw.PSU_CHANNEL,
                    voltage=SUPPLY_UNDER_V,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                    **requires_psu,
                ),
                NOP.NOP(name="IT-B05: settle below the range", duration_ms=_hw.SUPPLY_SETTLE_MS, **requires_psu),
                PDU.read_health(
                    name="IT-B05: health flag vin_under",
                    visa_resource=_hw.PDNODE_IP,
                    expected_active=["vin_under"],
                    stop_on_failure=_hw.REQ_STOP,
                    **requires_psu,
                ),
                PSU1.set_voltage(
                    name="IT-B05: supply above 21000 mV",
                    visa_resource=_hw.PSU_VISA_RESOURCE,
                    channel=_hw.PSU_CHANNEL,
                    voltage=SUPPLY_OVER_V,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                    **requires_psu,
                ),
                NOP.NOP(name="IT-B05: settle above the range", duration_ms=_hw.SUPPLY_SETTLE_MS, **requires_psu),
                PDU.read_health(
                    name="IT-B05: health flag vin_over",
                    visa_resource=_hw.PDNODE_IP,
                    expected_active=["vin_over"],
                    stop_on_failure=_hw.REQ_STOP,
                    **requires_psu,
                ),
                PSU1.set_voltage(
                    name="IT-B05: supply back to nominal",
                    visa_resource=_hw.PSU_VISA_RESOURCE,
                    channel=_hw.PSU_CHANNEL,
                    voltage=_hw.SUPPLY_NOMINAL_V,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                    **requires_psu,
                ),
                NOP.NOP(name="IT-B05: settle at nominal", duration_ms=_hw.SUPPLY_SETTLE_MS, **requires_psu),
                PDU.read_health(
                    name="IT-B05: input flags cleared at nominal",
                    visa_resource=_hw.PDNODE_IP,
                    expect_no_faults=True,
                    stop_on_failure=_hw.REQ_STOP,
                    **requires_psu,
                ),
                name="IT-B05: reference, power good and input health flags",
            ),
            # =============================================================
            # STEP 7: IT-B06: calibration formula of the 12 channels
            # Verifies: IT-B06
            # =============================================================
            LTE(
                Act(
                    PDU.read_calibration,
                    name="IT-B06: channel {v} value = raw x gain / 1e6 + offset",
                    visa_resource=_hw.PDNODE_IP,
                    cal_channel=v,
                    check_formula=True,
                    store_to=buf.key("B06_CAL_{v}"),
                ),
                over=CAL_CHANNELS,
                name="IT-B06: calibration formula of the 12 channels",
                stop_on_failure=_hw.REQ_STOP,
            ),
            # =============================================================
            # STEP 8: IT-B06: write, persistence and restore of the calibration
            # Verifies: IT-B06
            # =============================================================
            STE(
                PDU.read_param(
                    name="IT-B06: offset before the write",
                    visa_resource=_hw.PDNODE_IP,
                    param="cal.offset." + str(CAL_TEST_CHANNEL),
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.set_calibration(
                    name="IT-B06: write the test offset",
                    visa_resource=_hw.PDNODE_IP,
                    cal_channel=CAL_TEST_CHANNEL,
                    offset=CAL_TEST_OFFSET,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                NOP.NOP(name="IT-B06: measurement cycles", duration_ms=_hw.MEAS_SETTLE_MS),
                PDU.read_calibration(
                    name="IT-B06: formula with the test offset",
                    visa_resource=_hw.PDNODE_IP,
                    cal_channel=CAL_TEST_CHANNEL,
                    check_formula=True,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.save_config(
                    name="IT-B06: store the coefficient",
                    visa_resource=_hw.PDNODE_IP,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.reset(
                    name="IT-B06: restart",
                    visa_resource=_hw.PDNODE_IP,
                    wait_ready_s=_hw.BOOT_WAIT_S,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.expect_value(
                    name="IT-B06: offset kept after the restart",
                    visa_resource=_hw.PDNODE_IP,
                    assignment="cal.offset." + str(CAL_TEST_CHANNEL) + "=" + str(CAL_TEST_OFFSET),
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.restore_factory_calibration(
                    name="IT-B06: cal.restore_factory = 1",
                    visa_resource=_hw.PDNODE_IP,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="IT-B06: factory offset restored",
                    visa_resource=_hw.PDNODE_IP,
                    param="cal.offset." + str(CAL_TEST_CHANNEL),
                    expect_change="same",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                name="IT-B06: write, persistence and restore of the calibration",
                run_if=_hw.DEDICATED_TEST_BOARD,
                skip_reason=(
                    "The board under test is not a dedicated test board, so "
                    "steps that restart it or permanently change its "
                    "configuration are not run."
                ),
            ),
            # =============================================================
            # STEP 9: IT-B07: port names
            # Verifies: IT-B07
            # =============================================================
            LTE(
                Act(
                    PDU.verify_write,
                    name="IT-B07: {v} kept",
                    visa_resource=_hw.PDNODE_IP,
                    assignment=v,
                    write_interface="web",
                    read_interface="snmp",
                    restore=True,
                ),
                over=NAME_CASES,
                name="IT-B07: port names",
                stop_on_failure=_hw.REQ_STOP,
            ),
            # =============================================================
            # STEP 10: IT-B07: start-up modes after a restart
            # Verifies: IT-B07
            # =============================================================
            STE(
                PDU.write_params(
                    name="IT-B07: start-up modes 0, 1 and 2 with the enable states",
                    visa_resource=_hw.PDNODE_IP,
                    values=STARTUP_SETUP,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.save_config(
                    name="IT-B07: store the start-up modes",
                    visa_resource=_hw.PDNODE_IP,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.reset(
                    name="IT-B07: restart",
                    visa_resource=_hw.PDNODE_IP,
                    wait_ready_s=_hw.BOOT_WAIT_S,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.verify_outputs(
                    name="IT-B07: off, on and last state after the restart",
                    visa_resource=_hw.PDNODE_IP,
                    on_channels=STARTUP_EXPECTED_ON,
                    timeout_s=6,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.write_params(
                    name="IT-B07: restore start-up modes",
                    visa_resource=_hw.PDNODE_IP,
                    values=STARTUP_RESTORE,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.disable_all_outputs(
                    name="IT-B07: all outputs off",
                    visa_resource=_hw.PDNODE_IP,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                name="IT-B07: start-up modes after a restart",
                run_if=_hw.DEDICATED_TEST_BOARD,
                skip_reason=(
                    "The board under test is not a dedicated test board, so "
                    "steps that restart it or permanently change its "
                    "configuration are not run."
                ),
            ),
            # =============================================================
            # STEP 11: IT-B08: PD outputs one at a time
            # Verifies: IT-B08
            # =============================================================
            LTE(
                Act(
                    PDU.disable_all_outputs,
                    name="IT-B08: all outputs off before PD{v}",
                    visa_resource=_hw.PDNODE_IP,
                ),
                Act(
                    PDU.enable_output,
                    name="IT-B08: PD{v} on",
                    visa_resource=_hw.PDNODE_IP,
                    channel=v,
                ),
                Act(
                    PDU.verify_outputs,
                    name="IT-B08: only PD{v} on, enable and state 1",
                    visa_resource=_hw.PDNODE_IP,
                    on_channels=v,
                ),
                Act(
                    PDU.disable_output,
                    name="IT-B08: PD{v} off",
                    visa_resource=_hw.PDNODE_IP,
                    channel=v,
                ),
                Act(NOP.NOP, name="IT-B08: measurement cycles PD{v}", duration_ms=_hw.MEAS_SETTLE_MS),
                Act(
                    PDU.measure_voltage,
                    name="IT-B08: PD{v} live voltage 0 with the output off",
                    visa_resource=_hw.PDNODE_IP,
                    channel=v,
                    expected=0.0,
                ),
                Act(
                    PDU.measure_current,
                    name="IT-B08: PD{v} live current 0 with the output off",
                    visa_resource=_hw.PDNODE_IP,
                    channel=v,
                    expected=0.0,
                ),
                over=PD_CHANNELS,
                name="IT-B08: PD outputs one at a time",
                stop_on_failure=_hw.REQ_STOP,
            ),
            # =============================================================
            # STEP 12: IT-B08: USB-A outputs one at a time
            # Verifies: IT-B08
            # =============================================================
            LTE(
                Act(
                    PDU.disable_all_outputs,
                    name="IT-B08: all outputs off before {v}",
                    visa_resource=_hw.PDNODE_IP,
                ),
                Act(
                    PDU.enable_output,
                    name="IT-B08: {v} on",
                    visa_resource=_hw.PDNODE_IP,
                    channel=v,
                ),
                Act(
                    PDU.verify_outputs,
                    name="IT-B08: only {v} on, enable and state 1",
                    visa_resource=_hw.PDNODE_IP,
                    on_channels=v,
                ),
                Act(NOP.NOP, name="IT-B08: measurement cycles {v} on", duration_ms=1500),
                Act(
                    PDU.measure_voltage,
                    name="IT-B08: {v} output voltage",
                    visa_resource=_hw.PDNODE_IP,
                    channel=v,
                    expected=_hw.USBA_NOMINAL_V,
                    tolerance=_hw.USBA_TOLERANCE_V,
                    store_to=buf.key("B08_V_{v}"),
                ),
                Act(
                    PDU.disable_output,
                    name="IT-B08: {v} off",
                    visa_resource=_hw.PDNODE_IP,
                    channel=v,
                ),
                Act(NOP.NOP, name="IT-B08: measurement cycles {v} off", duration_ms=_hw.MEAS_SETTLE_MS),
                Act(
                    PDU.measure_voltage,
                    name="IT-B08: {v} live voltage 0 with the output off",
                    visa_resource=_hw.PDNODE_IP,
                    channel=v,
                    expected=0.0,
                ),
                Act(
                    PDU.measure_current,
                    name="IT-B08: {v} live current 0 with the output off",
                    visa_resource=_hw.PDNODE_IP,
                    channel=v,
                    expected=0.0,
                ),
                Act(
                    PDU.measure_power,
                    name="IT-B08: {v} live power 0 with the output off",
                    visa_resource=_hw.PDNODE_IP,
                    channel=v,
                    expected=0.0,
                ),
                over=USBA_CHANNELS,
                name="IT-B08: USB-A outputs one at a time",
                stop_on_failure=_hw.REQ_STOP,
            ),
            # =============================================================
            # STEP 13: IT-B08: physical output against the DMM
            # Verifies: IT-B08
            # =============================================================
            STE(
                PDU.enable_output(
                    name="IT-B08: DMM port on",
                    visa_resource=_hw.PDNODE_IP,
                    channel=_hw.ELOAD_USBA_PORT,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                DMM.measure_voltage_dc(
                    name="IT-B08: physical output voltage on the DMM",
                    visa_resource=_hw.DMM_VISA_RESOURCE,
                    min_val=_hw.USBA_NOMINAL_V - _hw.USBA_TOLERANCE_V,
                    max_val=_hw.USBA_NOMINAL_V + _hw.USBA_TOLERANCE_V,
                    unit="V",
                    settle_s=0.5,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.disable_output(
                    name="IT-B08: DMM port off",
                    visa_resource=_hw.PDNODE_IP,
                    channel=_hw.ELOAD_USBA_PORT,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                DMM.measure_voltage_dc(
                    name="IT-B08: physical output off on the DMM",
                    visa_resource=_hw.DMM_VISA_RESOURCE,
                    max_val=0.5,
                    unit="V",
                    settle_s=1.0,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                name="IT-B08: physical output against the DMM",
                run_if=_hw.FIXTURE_DMM_USBA,
                skip_reason=(
                    "No multimeter is connected to check the USB-A output "
                    "voltage independently."
                ),
            ),
            # =============================================================
            # STEP 14: IT-B09: PD sink contracts
            # Verifies: IT-B09
            # Fixture: PD sink, operator
            # =============================================================
            STE(
                PDU.set_pd_profile(
                    name="IT-B09: sink port offers the fixed and the PPS object",
                    visa_resource=_hw.PDNODE_IP,
                    channel=_hw.PD_SINK_PORT,
                    pdos=[("fixed", 9.0, 3.0), ("fixed", _hw.PD_SINK_FIXED_V, 3.0),
                          ("pps", _hw.PD_SINK_PPS_MAX_V, 3.0)],
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.enable_output(
                    name="IT-B09: sink port on",
                    visa_resource=_hw.PDNODE_IP,
                    channel=_hw.PD_SINK_PORT,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                UI.wait_for_key(
                    name="IT-B09: sink attached",
                    instructions=f"""
                        1. Set the PD sink to a fixed {_hw.PD_SINK_FIXED_V:g} V request.
                        2. Connect it to PD port {_hw.PD_SINK_PORT}.
                        3. Press Enter.
                    """,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.wait_pd_contract(
                    name="IT-B09: fixed contract negotiated",
                    visa_resource=_hw.PDNODE_IP,
                    channel=_hw.PD_SINK_PORT,
                    voltage=_hw.PD_SINK_FIXED_V,
                    timeout_s=_hw.PD_CONTRACT_TIMEOUT_S,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_pd_contract(
                    name="IT-B09: contract fields",
                    visa_resource=_hw.PDNODE_IP,
                    channel=_hw.PD_SINK_PORT,
                    expect_attached=True,
                    expected_voltage=_hw.PD_SINK_FIXED_V,
                    store_to=buf["B09_CONTRACT_FIXED"],
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="IT-B09: controller identity",
                    visa_resource=_hw.PDNODE_IP,
                    param="pd.controller." + str(_hw.PD_SINK_PORT),
                    expected_contains="MPQ4242",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="IT-B09: controller communication",
                    visa_resource=_hw.PDNODE_IP,
                    param="pd.comm_ok." + str(_hw.PD_SINK_PORT),
                    expected=1,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="IT-B09: no capability mismatch",
                    visa_resource=_hw.PDNODE_IP,
                    param="pd.mismatch." + str(_hw.PD_SINK_PORT),
                    expected=0,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="IT-B09: cable rating",
                    visa_resource=_hw.PDNODE_IP,
                    param="pd.cable_5a." + str(_hw.PD_SINK_PORT),
                    store_to=buf["B09_CABLE"],
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.measure_voltage(
                    name="IT-B09: measured VBUS at the fixed contract",
                    visa_resource=_hw.PDNODE_IP,
                    channel=_hw.PD_SINK_PORT,
                    expected=_hw.PD_SINK_FIXED_V,
                    tolerance=0.6,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="IT-B09: orientation before the flip",
                    visa_resource=_hw.PDNODE_IP,
                    param="pd.plug_flipped." + str(_hw.PD_SINK_PORT),
                    stop_on_failure=_hw.REQ_STOP,
                ),
                UI.wait_for_key(
                    name="IT-B09: plug turned",
                    instructions=f"""
                        1. Unplug the PD sink from PD port {_hw.PD_SINK_PORT}.
                        2. Turn the USB-C plug upside down.
                        3. Plug it into PD port {_hw.PD_SINK_PORT} again.
                        4. Press Enter.
                    """,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.wait_pd_contract(
                    name="IT-B09: contract after the flip",
                    visa_resource=_hw.PDNODE_IP,
                    channel=_hw.PD_SINK_PORT,
                    voltage=_hw.PD_SINK_FIXED_V,
                    timeout_s=_hw.PD_CONTRACT_TIMEOUT_S,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="IT-B09: orientation reported changed",
                    visa_resource=_hw.PDNODE_IP,
                    param="pd.plug_flipped." + str(_hw.PD_SINK_PORT),
                    expect_change="change",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                UI.wait_for_key(
                    name="IT-B09: sink requests PPS",
                    instructions=f"""
                        1. Set the PD sink to a PPS request of {_hw.PD_SINK_PPS_MAX_V:g} V or less.
                        2. Press Enter.
                    """,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.wait_param(
                    name="IT-B09: PPS contract",
                    visa_resource=_hw.PDNODE_IP,
                    param="pd.pps." + str(_hw.PD_SINK_PORT),
                    expected=1,
                    timeout_s=_hw.PD_CONTRACT_TIMEOUT_S,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="IT-B09: PPS contract voltage not available",
                    visa_resource=_hw.PDNODE_IP,
                    param="pd.contract_voltage." + str(_hw.PD_SINK_PORT),
                    expect_unavailable=True,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.measure_voltage(
                    name="IT-B09: measured VBUS inside the PPS range",
                    visa_resource=_hw.PDNODE_IP,
                    channel=_hw.PD_SINK_PORT,
                    min_val=3.0,
                    max_val=_hw.PD_SINK_PPS_MAX_V + 0.5,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                UI.wait_for_key(
                    name="IT-B09: sink detached",
                    instructions=f"""
                        1. Unplug the PD sink from PD port {_hw.PD_SINK_PORT}.
                        2. Press Enter.
                    """,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.wait_param(
                    name="IT-B09: detach reported",
                    visa_resource=_hw.PDNODE_IP,
                    param="pd.attached." + str(_hw.PD_SINK_PORT),
                    expected=0,
                    timeout_s=5,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.disable_output(
                    name="IT-B09: sink port off",
                    visa_resource=_hw.PDNODE_IP,
                    channel=_hw.PD_SINK_PORT,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.set_pd_profile_mode(
                    name="IT-B09: sink port back to the factory profile",
                    visa_resource=_hw.PDNODE_IP,
                    channel=_hw.PD_SINK_PORT,
                    mode="factory",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                name="IT-B09: PD sink contracts",
                run_if=_hw.FIXTURE_PD_SINK and _hw.OPERATOR_STEPS,
                skip_reason=(
                    "No USB PD sink is connected to the PD test port, or no "
                    "operator is present at the test bench."
                ),
            ),
            # =============================================================
            # STEP 15: IT-B10: PD output current not measured
            # Verifies: IT-B10
            # =============================================================
            STE(
                PDU.read_param(
                    name="IT-B10: current source of the graph",
                    visa_resource=_hw.PDNODE_IP,
                    param="pd.current_source",
                    expected=PD_CURRENT_SOURCE,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.enable_output(
                    name="IT-B10: PD1 on",
                    visa_resource=_hw.PDNODE_IP,
                    channel=1,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                NOP.NOP(name="IT-B10: measurement cycles", duration_ms=_hw.MEAS_SETTLE_MS),
                PDU.read_param(
                    name="IT-B10: measured current not available while on",
                    visa_resource=_hw.PDNODE_IP,
                    param="pd.measured_current.1",
                    expect_unavailable=True,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="IT-B10: measured power not available while on",
                    visa_resource=_hw.PDNODE_IP,
                    param="pd.measured_power.1",
                    expect_unavailable=True,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.disable_output(
                    name="IT-B10: PD1 off",
                    visa_resource=_hw.PDNODE_IP,
                    channel=1,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                name="IT-B10: PD output current not measured",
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
                PDU.write_param(
                    name="Restore the label",
                    visa_resource=_hw.PDNODE_IP,
                    param="sys.label",
                    value=_hw.BOARD_LABEL,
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
                DMM.disconnect_dmm(
                    name="Disconnect DMM",
                    visa_resource=_hw.DMM_VISA_RESOURCE,
                    run_if=_hw.FIXTURE_DMM,
                    skip_reason=(
                        "No multimeter is connected to check the USB-A output "
                        "voltage independently."
                    ),
                ),
                PDU.disconnect_pdu(
                    name="Disconnect PDNode",
                    visa_resource=_hw.PDNODE_IP,
                ),
                name="Testend, Teardown",
            ),
        ]


def main():
    return run_test_with_teardown(
        test_class_instance=tc_board_system_outputs(),
        test_name="tc_board_system_outputs",
        reports_dir="report_tc_board_system_outputs",
    )


if __name__ == "__main__":
    sys.exit(main())
