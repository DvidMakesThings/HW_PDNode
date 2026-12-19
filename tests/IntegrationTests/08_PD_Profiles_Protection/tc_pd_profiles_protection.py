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

PORT = _hw.PD_PROFILE_PORT
NEIGHBOUR = 3 if PORT != 3 else 2
P = "." + str(PORT)

# IT-B11: stored profile, objects 2..7: 9 V, 15 V, PPS 3.3..21 V, 20 V, off, off
PROFILE = [("fixed", 9.0, 3.0), ("fixed", 15.0, 3.0), ("pps", 21.0, 3.0, 3.3), ("fixed", 20.0, 2.25)]
PROFILE_EXPECTED = [
    "pd.pdo1_current" + P + "=3000",
    "pd.pdo2_type" + P + "=1",
    "pd.pdo2_voltage" + P + "=9000",
    "pd.pdo2_current" + P + "=3000",
    "pd.pdo3_type" + P + "=1",
    "pd.pdo3_voltage" + P + "=15000",
    "pd.pdo4_type" + P + "=2",
    "pd.pdo4_voltage" + P + "=21000",
    "pd.pdo4_min_voltage" + P + "=3300",
    "pd.pdo5_type" + P + "=1",
    # The MPQ4242 encodes fixed PDO current in 20 mA steps, rounding down.
    "pd.pdo5_current" + P + "=2240",
    "pd.pdo6_type" + P + "=0",
    "pd.pdo7_type" + P + "=0",
    "pd.profile_max_power" + P + "=63000",
    "pd.profile_modified" + P + "=1",
]
PROFILE_REJECTS = [
    "pd.pdo1_current" + P + "=10",
    "pd.pdo1_current" + P + "=5001",
    "pd.pdo2_voltage" + P + "=22501",
    "pd.pdo2_current" + P + "=5001",
    "pd.pdo2_type" + P + "=3",
]
# IT-B12: controller read-back of the applied profile
ADVERTISED_EXPECTED = {
    1: "fixed 5000 mV 3000 mA",
    2: "fixed 9000 mV 3000 mA",
    3: "fixed 15000 mV 3000 mA",
    4: "pps 3300-21000 mV 3000 mA",
    5: "fixed 20000 mV 2240 mA",
    6: "off",
    7: "off",
}

# IT-B14, IT-B15: library profiles 2..4 written by the test, profile 1
# "Default" is used but not changed
LIBRARY_PROFILES = [2, 3, 4]
LIB_PDOS = [("fixed", 9.0, 2.0), ("fixed", 12.0, 2.0)]
LIB_PDOS_EDITED = [("fixed", 9.0, 2.0), ("fixed", 12.0, 3.0), ("fixed", 15.0, 2.0)]

# IT-B16: protection codes written in mode 1
PROTECTION = {
    "otp_threshold": 1,
    "otw1_threshold": 3,
    "otw2_threshold": 5,
    "cc_blank_time": 2,
    "peak_limit": 2,
    "vin_low1_threshold": 4,
    "vin_low2_threshold": 6,
    "vin_low3_threshold": 8,
    "vin_low_blank_time": 1,
    "vin_low1_power": 80,
    "vin_low2_power": 60,
    "otw1_power": 90,
    "otw2_power": 50,
}
PROTECTION_EXPECTED = [
    "pd.prot_otp_threshold" + P + "=1",
    "pd.prot_otw1_threshold" + P + "=3",
    "pd.prot_otw2_threshold" + P + "=5",
    "pd.prot_cc_blank_time" + P + "=2",
    "pd.prot_peak_limit" + P + "=2",
    "pd.prot_vin_low1_threshold" + P + "=4",
    "pd.prot_vin_low2_threshold" + P + "=6",
    "pd.prot_vin_low3_threshold" + P + "=8",
    "pd.prot_vin_low_blank_time" + P + "=1",
    "pd.prot_vin_low1_power" + P + "=80",
    "pd.prot_vin_low2_power" + P + "=60",
    "pd.prot_otw1_power" + P + "=90",
    "pd.prot_otw2_power" + P + "=50",
]

PROTECTION_PARAMS = [
    "pd.prot_otp_threshold" + P,
    "pd.prot_otw1_threshold" + P,
    "pd.prot_otw2_threshold" + P,
    "pd.prot_cc_blank_time" + P,
    "pd.prot_peak_limit" + P,
    "pd.prot_vin_low1_threshold" + P,
    "pd.prot_vin_low2_threshold" + P,
    "pd.prot_vin_low3_threshold" + P,
    "pd.prot_vin_low_blank_time" + P,
    "pd.prot_vin_low1_power" + P,
    "pd.prot_vin_low2_power" + P,
    "pd.prot_otw1_power" + P,
    "pd.prot_otw2_power" + P,
]

CONTROLLER_START_MS = 1500

# ==========================================================================
# MEASUREMENT BUFFER (auto-populated, do not modify)
# ==========================================================================

buf = MeasurementBuffer()


class tc_pd_profiles_protection:
    """PDNode-Mini Integration Tests - USB PD Profiles, Library and Protection.

    Test objective:
        Verify the stored power profile of a USB-C PD port, its application
        to the MPQ4242 controller, the copy from the controller, the profile
        library with its followers, the protection settings of the
        controller and the port restart and hard reset.

        NOTE: The port PD_PROFILE_PORT is switched on without a sink so
        that its controller answers.  The profile of the port and the
        library entries 2 to 4 are changed and set back at the end: the
        port returns to the factory configuration, the entries 2 to 4 are
        removed.  The hard reset with renegotiation needs a PD sink and an
        operator.

    Major steps:
         1  IT-B11: edit the stored profile
         2  IT-B11: stored values, maximum power and modified state
         3  IT-B11: out-of-range object values rejected
         4  IT-B11: invalid object combinations rejected
         5  IT-B12: apply the stored profile, read-back, factory mode
         6  IT-B13: copy the controller objects
         7  IT-B14: library profile 1 is Default
         8  IT-B14: library entries 2 to 4
         9  IT-B14: follower port, unused source, removal
        10  IT-B15: edit and apply a library profile
        11  IT-B16: protection settings in mode 1
        12  IT-B16: threshold, blanking, peak and power codes stored
        13  IT-B16: back to mode 0
        14  IT-B17: port restart and PD hard reset
        15  IT-B17: PD hard reset with a sink, only with a USB PD sink
            and an operator

    Verifies:
        IT-B11, IT-B12, IT-B13, IT-B14, IT-B15, IT-B16, IT-B17

    Test setup:
        PDNode on Ethernet.  No sink on PD_PROFILE_PORT.  PD sink on
        PD_SINK_PORT with FIXTURE_PD_SINK.

    Run:
        py -3.13 tc_pd_profiles_protection.py --hwcfg ..
    """

    def __init__(self):
        self.needs_shutdown = True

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
                # The previous run may already have stored the exact test
                # profile. Establish a distinct baseline with the port off.
                PDU.set_pdo(
                    name="Baseline object 1 current 2 A before editing",
                    visa_resource=_hw.PDNODE_IP,
                    channel=PORT,
                    index=1,
                    current=2.0,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.set_pd_profile_mode(
                    name="Profile port in factory mode",
                    visa_resource=_hw.PDNODE_IP,
                    channel=PORT,
                    mode="factory",
                    apply=True,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                name="Preconditions: PDNode on the web API, outputs off, factory profile",
            ),
        ]

    def setup(self):
        v = LTE.var()
        return [
            # =============================================================
            # STEP 1: IT-B11: edit the stored profile
            # Verifies: IT-B11
            # =============================================================
            STE(
                PDU.set_pdo(
                    name="IT-B11: object 1 current 3 A",
                    visa_resource=_hw.PDNODE_IP,
                    channel=PORT,
                    index=1,
                    current=3.0,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.set_pd_profile(
                    name="IT-B11: objects 2 to 7: 9 V, 15 V, PPS 21 V, 20 V, off, off",
                    visa_resource=_hw.PDNODE_IP,
                    channel=PORT,
                    pdos=PROFILE,
                    apply=False,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.wait_param(
                    name="IT-B11: poll detects the pending profile change",
                    visa_resource=_hw.PDNODE_IP,
                    param="pd.profile_modified" + P,
                    expected=1,
                    timeout_s=3,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                name="IT-B11: edit the stored profile",
            ),
            # =============================================================
            # STEP 2: IT-B11: stored values, maximum power and modified state
            # Verifies: IT-B11
            # =============================================================
            LTE(
                Act(
                    PDU.expect_value,
                    name="IT-B11: stored {v}",
                    visa_resource=_hw.PDNODE_IP,
                    assignment=v,
                ),
                over=PROFILE_EXPECTED,
                name="IT-B11: stored values, maximum power and modified state",
                stop_on_failure=_hw.REQ_STOP,
            ),
            # =============================================================
            # STEP 3: IT-B11: out-of-range object values rejected
            # Verifies: IT-B11
            # =============================================================
            LTE(
                Act(
                    PDU.expect_write_rejected,
                    name="IT-B11: rejects {v}",
                    visa_resource=_hw.PDNODE_IP,
                    assignment=v,
                    interface="web",
                ),
                over=PROFILE_REJECTS,
                name="IT-B11: out-of-range object values rejected",
                stop_on_failure=_hw.REQ_STOP,
            ),
            # =============================================================
            # STEP 4: IT-B11: invalid object combinations rejected
            # Verifies: IT-B11
            # =============================================================
            STE(
                PDU.write_params(
                    name="IT-B11: object 6 type 0, PPS lowest voltage above its highest",
                    visa_resource=_hw.PDNODE_IP,
                    values=[
                        ("pd.pdo6_type" + P, 0),
                        ("pd.pdo6_voltage" + P, 5000),
                        ("pd.pdo6_min_voltage" + P, 11000),
                        ("pd.pdo6_current" + P, 3000),
                    ],
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.expect_write_rejected(
                    name="IT-B11: PPS with lowest above highest voltage rejected",
                    visa_resource=_hw.PDNODE_IP,
                    assignment="pd.pdo6_type" + P + "=2",
                    interface="web",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.write_params(
                    name="IT-B11: object 6 values of 110 W",
                    visa_resource=_hw.PDNODE_IP,
                    values=[
                        ("pd.pdo6_voltage" + P, 22000),
                        ("pd.pdo6_min_voltage" + P, 0),
                        ("pd.pdo6_current" + P, 5000),
                    ],
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.expect_write_rejected(
                    name="IT-B11: fixed object above 100 W rejected",
                    visa_resource=_hw.PDNODE_IP,
                    assignment="pd.pdo6_type" + P + "=1",
                    interface="web",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.expect_value(
                    name="IT-B11: object 6 stays off",
                    visa_resource=_hw.PDNODE_IP,
                    assignment="pd.pdo6_type" + P + "=0",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                name="IT-B11: invalid object combinations rejected",
            ),
            # =============================================================
            # STEP 5: IT-B12: apply the stored profile, read-back, factory mode
            # Verifies: IT-B12
            # =============================================================
            STE(
                PDU.enable_output(
                    name="IT-B12: profile port on, controller powered",
                    visa_resource=_hw.PDNODE_IP,
                    channel=PORT,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                NOP.NOP(name="IT-B12: controller start", duration_ms=CONTROLLER_START_MS),
                PDU.read_param(
                    name="IT-B12: profile write count before",
                    visa_resource=_hw.PDNODE_IP,
                    param="pd.profile_writes" + P,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.set_pd_profile_mode(
                    name="IT-B12: mode 1, stored profile",
                    visa_resource=_hw.PDNODE_IP,
                    channel=PORT,
                    mode="stored",
                    apply=False,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.apply_pd_profile(
                    name="IT-B12: pd.profile_apply = 1, state 1",
                    visa_resource=_hw.PDNODE_IP,
                    channel=PORT,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                # The driver also accepts factory state 0 while a poll is
                # finishing. Allow the next poll to publish the readback.
                NOP.NOP(name="IT-B12: settle after profile apply", duration_ms=1000),
                PDU.read_advertised_pdos(
                    name="IT-B12: advertised objects equal the stored profile",
                    visa_resource=_hw.PDNODE_IP,
                    channel=PORT,
                    expected_contains=ADVERTISED_EXPECTED,
                    store_to=buf["B12_ADVERTISED"],
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.expect_value(
                    name="IT-B12: advertised maximum power",
                    visa_resource=_hw.PDNODE_IP,
                    assignment="pd.advertised_max_power" + P + "=63000",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.expect_value(
                    name="IT-B12: stored profile in effect",
                    visa_resource=_hw.PDNODE_IP,
                    assignment="pd.profile_state" + P + "=1",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.expect_value(
                    name="IT-B12: no unapplied change",
                    visa_resource=_hw.PDNODE_IP,
                    assignment="pd.profile_modified" + P + "=0",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="IT-B12: profile write counted",
                    visa_resource=_hw.PDNODE_IP,
                    param="pd.profile_writes" + P,
                    expect_change="increase",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.set_pd_profile_mode(
                    name="IT-B12: mode 0 restores the factory operation",
                    visa_resource=_hw.PDNODE_IP,
                    channel=PORT,
                    mode="factory",
                    apply=False,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.apply_pd_profile(
                    name="IT-B12: factory configuration in effect, state 0",
                    visa_resource=_hw.PDNODE_IP,
                    channel=PORT,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.expect_value(
                    name="IT-B12: profile state 0",
                    visa_resource=_hw.PDNODE_IP,
                    assignment="pd.profile_state" + P + "=0",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.wait_param(
                    name="IT-B12: controller restarts in factory mode",
                    visa_resource=_hw.PDNODE_IP,
                    param="pd.state" + P,
                    expected=0,
                    poll_s=0.1,
                    timeout_s=2,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.wait_param(
                    name="IT-B12: factory objects available after restart",
                    visa_resource=_hw.PDNODE_IP,
                    param="pd.comm_ok" + P,
                    expected=1,
                    timeout_s=5,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                name="IT-B12: apply the stored profile, read-back, factory mode",
            ),
            # =============================================================
            # STEP 6: IT-B13: copy the controller objects
            # Verifies: IT-B13
            # =============================================================
            STE(
                PDU.use_library_profile(
                    name="IT-B13: follow library profile 1",
                    visa_resource=_hw.PDNODE_IP,
                    channel=PORT,
                    profile=1,
                    apply=False,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.copy_pd_profile_from_controller(
                    name="IT-B13: pd.profile_copy = 1",
                    visa_resource=_hw.PDNODE_IP,
                    channel=PORT,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.expect_value(
                    name="IT-B13: library association cleared",
                    visa_resource=_hw.PDNODE_IP,
                    assignment="pd.profile_source" + P + "=0",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="IT-B13: copied objects give the advertised maximum power",
                    visa_resource=_hw.PDNODE_IP,
                    param="pd.profile_max_power" + P,
                    expected_param="pd.advertised_max_power" + P,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.disable_output(
                    name="IT-B13: port off, controller without read-back",
                    visa_resource=_hw.PDNODE_IP,
                    channel=PORT,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                NOP.NOP(name="IT-B13: controller off", duration_ms=1000),
                PDU.expect_write_rejected(
                    name="IT-B13: copy without a valid read-back fails",
                    visa_resource=_hw.PDNODE_IP,
                    assignment="pd.profile_copy" + P + "=1",
                    interface="web",
                    expected_error="operation failed",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                name="IT-B13: copy the controller objects",
            ),
            # =============================================================
            # STEP 7: IT-B14: library profile 1 is Default
            # Verifies: IT-B14
            # =============================================================
            PDU.read_param(
                name="IT-B14: record the existing name of library profile 1",
                visa_resource=_hw.PDNODE_IP,
                param="pdlib.name.1",
                expected_contains="Default",
                stop_on_failure=_hw.REQ_STOP,
            ),
            # =============================================================
            # STEP 8: IT-B14: library entries 2 to 4
            # Verifies: IT-B14
            # =============================================================
            LTE(
                Act(
                    PDU.set_library_profile,
                    name="IT-B14: write library profile {v}",
                    visa_resource=_hw.PDNODE_IP,
                    profile=v,
                    profile_name="IT-LIB{v}",
                    pdos=LIB_PDOS,
                    pdo1_current=2.0,
                ),
                Act(
                    PDU.read_param,
                    name="IT-B14: library profile {v} 12 V object",
                    visa_resource=_hw.PDNODE_IP,
                    param="pdlib.pdo3_voltage",
                    instance=v,
                    expected=12000,
                ),
                Act(
                    PDU.read_param,
                    name="IT-B14: library profile {v} maximum power",
                    visa_resource=_hw.PDNODE_IP,
                    param="pdlib.max_power",
                    instance=v,
                    expected=24000,
                ),
                over=LIBRARY_PROFILES,
                name="IT-B14: library entries 2 to 4",
                stop_on_failure=_hw.REQ_STOP,
            ),
            # =============================================================
            # STEP 9: IT-B14: follower port, unused source, removal
            # Verifies: IT-B14
            # =============================================================
            STE(
                PDU.use_library_profile(
                    name="IT-B14: port follows library profile 2",
                    visa_resource=_hw.PDNODE_IP,
                    channel=PORT,
                    profile=2,
                    apply=False,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.expect_value(
                    name="IT-B14: source selected",
                    visa_resource=_hw.PDNODE_IP,
                    assignment="pd.profile_source" + P + "=2",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.expect_value(
                    name="IT-B14: stored mode selected",
                    visa_resource=_hw.PDNODE_IP,
                    assignment="pd.profile_mode" + P + "=1",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.expect_value(
                    name="IT-B14: profile copied into the port",
                    visa_resource=_hw.PDNODE_IP,
                    assignment="pd.pdo3_voltage" + P + "=12000",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.delete_library_profile(
                    name="IT-B14: remove library profile 4",
                    visa_resource=_hw.PDNODE_IP,
                    profile=4,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.expect_write_rejected(
                    name="IT-B14: unused source rejected",
                    visa_resource=_hw.PDNODE_IP,
                    assignment="pd.profile_source" + P + "=4",
                    interface="web",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.delete_library_profile(
                    name="IT-B14: remove the followed library profile 2",
                    visa_resource=_hw.PDNODE_IP,
                    profile=2,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.expect_value(
                    name="IT-B14: follower detached",
                    visa_resource=_hw.PDNODE_IP,
                    assignment="pd.profile_source" + P + "=0",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.expect_value(
                    name="IT-B14: follower keeps the objects",
                    visa_resource=_hw.PDNODE_IP,
                    assignment="pd.pdo3_voltage" + P + "=12000",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                name="IT-B14: follower port, unused source, removal",
            ),
            # =============================================================
            # STEP 10: IT-B15: edit and apply a library profile
            # Verifies: IT-B15
            # =============================================================
            STE(
                PDU.use_library_profile(
                    name="IT-B15: port follows library profile 3",
                    visa_resource=_hw.PDNODE_IP,
                    channel=PORT,
                    profile=3,
                    apply=False,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="IT-B15: object 3 of the unlinked port before",
                    visa_resource=_hw.PDNODE_IP,
                    param="pd.pdo3_voltage." + str(NEIGHBOUR),
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.set_library_profile(
                    name="IT-B15: edit library profile 3 and apply it",
                    visa_resource=_hw.PDNODE_IP,
                    profile=3,
                    profile_name="IT-LIB3",
                    pdos=LIB_PDOS_EDITED,
                    pdo1_current=2.0,
                    apply_to_ports=True,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.expect_value(
                    name="IT-B15: maximum power of the edited entry",
                    visa_resource=_hw.PDNODE_IP,
                    assignment="pdlib.max_power.3=36000",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.expect_value(
                    name="IT-B15: linked port received the edited object",
                    visa_resource=_hw.PDNODE_IP,
                    assignment="pd.pdo4_voltage" + P + "=15000",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="IT-B15: unlinked port unchanged",
                    visa_resource=_hw.PDNODE_IP,
                    param="pd.pdo3_voltage." + str(NEIGHBOUR),
                    expect_change="same",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.set_pdo(
                    name="IT-B15: local edit of the linked port",
                    visa_resource=_hw.PDNODE_IP,
                    channel=PORT,
                    index=5,
                    pdo_type="fixed",
                    voltage=20.0,
                    current=1.5,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.expect_value(
                    name="IT-B15: local edit detaches the port",
                    visa_resource=_hw.PDNODE_IP,
                    assignment="pd.profile_source" + P + "=0",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="IT-B15: library profile 1 name unchanged",
                    visa_resource=_hw.PDNODE_IP,
                    param="pdlib.name.1",
                    expect_change="same",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                name="IT-B15: edit and apply a library profile",
            ),
            # =============================================================
            # STEP 11: IT-B16: protection settings in mode 1
            # Verifies: IT-B16
            # =============================================================
            STE(
                PDU.enable_output(
                    name="IT-B16: profile port on, controller powered",
                    visa_resource=_hw.PDNODE_IP,
                    channel=PORT,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                NOP.NOP(name="IT-B16: controller start", duration_ms=CONTROLLER_START_MS),
                PDU.configure_pd_protection(
                    name="IT-B16: copy the controller codes, mode unchanged",
                    visa_resource=_hw.PDNODE_IP,
                    channel=PORT,
                    copy_from_controller=True,
                    mode=None,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                NOP.NOP(name="IT-B16: let the power task finish the protection copy", duration_ms=1000),
                PDU.read_params(
                    name="IT-B16: codes copied from the controller",
                    visa_resource=_hw.PDNODE_IP,
                    params=PROTECTION_PARAMS,
                    allow_unavailable=False,
                    store_to=buf["B16_COPIED"],
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.configure_pd_protection(
                    name="IT-B16: write the test codes, mode 1",
                    visa_resource=_hw.PDNODE_IP,
                    channel=PORT,
                    settings=PROTECTION,
                    mode=1,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.wait_param(
                    name="IT-B16: controller holds the stored settings",
                    visa_resource=_hw.PDNODE_IP,
                    param="pd.prot_state" + P,
                    expected=1,
                    timeout_s=6,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_registers(
                    name="IT-B16: controller registers for the record",
                    visa_resource=_hw.PDNODE_IP,
                    device="pd" + str(PORT),
                    store_to=buf["B16_REGISTERS"],
                    stop_on_failure=_hw.REQ_STOP,
                ),
                name="IT-B16: protection settings in mode 1",
            ),
            # =============================================================
            # STEP 12: IT-B16: threshold, blanking, peak and power codes stored
            # Verifies: IT-B16
            # =============================================================
            LTE(
                Act(
                    PDU.expect_value,
                    name="IT-B16: stored {v}",
                    visa_resource=_hw.PDNODE_IP,
                    assignment=v,
                ),
                over=PROTECTION_EXPECTED,
                name="IT-B16: threshold, blanking, peak and power codes stored",
                stop_on_failure=_hw.REQ_STOP,
            ),
            # =============================================================
            # STEP 13: IT-B16: back to mode 0
            # Verifies: IT-B16
            # =============================================================
            STE(
                PDU.configure_pd_protection(
                    name="IT-B16: mode 0",
                    visa_resource=_hw.PDNODE_IP,
                    channel=PORT,
                    mode=0,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.restart_pd_port(
                    name="IT-B16: restart the port to restore the controller defaults",
                    visa_resource=_hw.PDNODE_IP,
                    channel=PORT,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.wait_param(
                    name="IT-B16: nothing written in mode 0",
                    visa_resource=_hw.PDNODE_IP,
                    param="pd.prot_state" + P,
                    expected=0,
                    timeout_s=6,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                name="IT-B16: back to mode 0",
            ),
            # =============================================================
            # STEP 14: IT-B17: port restart and PD hard reset
            # Verifies: IT-B17
            # =============================================================
            STE(
                PDU.enable_output(
                    name="IT-B17: neighbour port on",
                    visa_resource=_hw.PDNODE_IP,
                    channel=NEIGHBOUR,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.verify_outputs(
                    name="IT-B17: profile port and neighbour on",
                    visa_resource=_hw.PDNODE_IP,
                    on_channels=[PORT, NEIGHBOUR],
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.restart_pd_port(
                    name="IT-B17: pd.restart = 1",
                    visa_resource=_hw.PDNODE_IP,
                    channel=PORT,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.wait_param(
                    name="IT-B17: controller enable low",
                    visa_resource=_hw.PDNODE_IP,
                    param="pd.state" + P,
                    expected=0,
                    timeout_s=0.8,
                    poll_s=0.1,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                NOP.NOP(name="IT-B17: inside the 1000 ms hold time", duration_ms=500),
                PDU.read_param(
                    name="IT-B17: enable still low",
                    visa_resource=_hw.PDNODE_IP,
                    param="pd.state" + P,
                    expected=0,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.wait_param(
                    name="IT-B17: requested state restored",
                    visa_resource=_hw.PDNODE_IP,
                    param="pd.state" + P,
                    expected=1,
                    timeout_s=4,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.verify_outputs(
                    name="IT-B17: neighbour unaffected",
                    visa_resource=_hw.PDNODE_IP,
                    on_channels=[PORT, NEIGHBOUR],
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.pd_hard_reset(
                    name="IT-B17: pd.hard_reset = 1 without a sink",
                    visa_resource=_hw.PDNODE_IP,
                    channel=PORT,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                NOP.NOP(name="IT-B17: let the controller process the hard reset", duration_ms=1000),
                PDU.verify_outputs(
                    name="IT-B17: ports stay on after the hard reset",
                    visa_resource=_hw.PDNODE_IP,
                    on_channels=[PORT, NEIGHBOUR],
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.disable_all_outputs(
                    name="IT-B17: all outputs off",
                    visa_resource=_hw.PDNODE_IP,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                name="IT-B17: port restart and PD hard reset",
            ),
            # =============================================================
            # STEP 15: IT-B17: PD hard reset with a sink
            # Verifies: IT-B17
            # =============================================================
            STE(
                PDU.enable_output(
                    name="IT-B17: sink port on",
                    visa_resource=_hw.PDNODE_IP,
                    channel=_hw.PD_SINK_PORT,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                UI.wait_for_key(
                    name="IT-B17: sink attached",
                    instructions=f"""
                        1. Set the PD sink to a fixed {_hw.PD_SINK_FIXED_V:g} V request.
                        2. Connect it to PD port {_hw.PD_SINK_PORT}.
                        3. Press Enter.
                    """,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.wait_pd_contract(
                    name="IT-B17: contract before the hard reset",
                    visa_resource=_hw.PDNODE_IP,
                    channel=_hw.PD_SINK_PORT,
                    timeout_s=_hw.PD_CONTRACT_TIMEOUT_S,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.pd_hard_reset(
                    name="IT-B17: hard reset to the sink",
                    visa_resource=_hw.PDNODE_IP,
                    channel=_hw.PD_SINK_PORT,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.wait_pd_contract(
                    name="IT-B17: renegotiated after the hard reset",
                    visa_resource=_hw.PDNODE_IP,
                    channel=_hw.PD_SINK_PORT,
                    timeout_s=_hw.PD_CONTRACT_TIMEOUT_S,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                UI.wait_for_key(
                    name="IT-B17: sink detached",
                    instructions=f"""
                        1. Unplug the PD sink from PD port {_hw.PD_SINK_PORT}.
                        2. Press Enter.
                    """,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.disable_output(
                    name="IT-B17: sink port off",
                    visa_resource=_hw.PDNODE_IP,
                    channel=_hw.PD_SINK_PORT,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                name="IT-B17: PD hard reset with a sink",
                run_if=_hw.FIXTURE_PD_SINK and _hw.OPERATOR_STEPS,
                skip_reason=(
                    "No USB PD sink is connected to the PD test port, or no "
                    "operator is present at the test bench."
                ),
            ),
        ]

    def post(self):
        # Both normal paths already switch the ports off. Verify the actual
        # states instead of issuing six more writes in quick succession.
        def verify_shutdown():
            PDU.verify_outputs(
                name="All outputs off after PD profile tests",
                visa_resource=_hw.PDNODE_IP,
                stop_on_failure=_hw.REQ_STOP,
            )()
            self.needs_shutdown = False

        return [
            TestAction("Verify all outputs off after PD profile tests", verify_shutdown,
                       stop_on_failure=_hw.REQ_STOP),
        ]

    def teardown(self):
        return [
            *([PDU.disable_all_outputs(
                name="All outputs off",
                visa_resource=_hw.PDNODE_IP,
            )] if self.needs_shutdown else []),
            STE(
                PDU.configure_pd_protection(
                    name="Protection of the profile port in mode 0",
                    visa_resource=_hw.PDNODE_IP,
                    channel=PORT,
                    mode=0,
                ),
                PDU.set_pd_profile_mode(
                    name="Profile port back to the factory configuration",
                    visa_resource=_hw.PDNODE_IP,
                    channel=PORT,
                    mode="factory",
                ),
                PDU.delete_library_profile(
                    name="Remove library profile 2",
                    visa_resource=_hw.PDNODE_IP,
                    profile=2,
                ),
                PDU.delete_library_profile(
                    name="Remove library profile 3",
                    visa_resource=_hw.PDNODE_IP,
                    profile=3,
                ),
                PDU.delete_library_profile(
                    name="Remove library profile 4",
                    visa_resource=_hw.PDNODE_IP,
                    profile=4,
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
        test_class_instance=tc_pd_profiles_protection(),
        test_name="tc_pd_profiles_protection",
        reports_dir="report_tc_pd_profiles_protection",
    )


if __name__ == "__main__":
    sys.exit(main())
