#!/usr/bin/env python3

import sys

from UTFW.core import (
    MeasurementBuffer,
    STE,
    run_test_with_teardown,
    get_hwconfig,
)
from UTFW.instr.PDU_PDNode import pdnode_mini as PDU
from UTFW.instr.PSU_MP711130 import mp711130 as PSU1

_hw = get_hwconfig()

# ==========================================================================
# TEST PARAMETERS
# ==========================================================================

# Values recorded for the report: hardware revision, firmware version, node
# id, bit rates in use, IP address and starting configuration
SETUP_RECORD = [
    "sys.hw_version",
    "sys.fw_version",
    "sys.serial",
    "sys.label",
    "can.node_id",
    "can.active_nominal_bitrate",
    "can.active_data_bitrate",
    "can.tx_fd",
    "can.tx_brs",
    "can.status_period",
    "net.active_ip",
    "net.hostname",
    "net.dhcp",
    "snmp.enable",
    "net.metrics",
    "auth.enabled",
    "auth.password_set",
    "fw.boot_version",
]

# ==========================================================================
# MEASUREMENT BUFFER (auto-populated, do not modify)
# ==========================================================================

buf = MeasurementBuffer()


class tc_prerequisites:
    """PDNode-Mini Integration Tests - Prerequisites.

    Test objective:
        Detect the PDNode-Mini on every interface used by the integration
        tests, record the setup required by PDNode_DMT-HW-PDNM-RQIT-V100
        and bring the outputs into the start state: all PD and USB-A
        outputs off, CAN connector supply off.

        NOTE: In the suite this test is required: when it fails, the other
        tests are skipped.

    Major steps:
         1  Connect over web API, SNMP and Prometheus
         2  Connect over Classic CAN and CAN FD, one at a time
         3  Record hardware revision, firmware, node id, bit rates, IP
            address and configuration
         4  Parameter table matches the firmware
         5  Switch all outputs and the CAN connector supply off
         6  Health flags at start
         7  Console answers, only with the management console connected

    Verifies:
        Test setup and acceptance of PDNode_DMT-HW-PDNM-RQIT-V100

    Test setup:
        See hardware_config.py: PDNode on Ethernet, isolated CAN bus with
        the PCAN adapter, management USB-C to the test PC, loads off.

    Run:
        py -3.13 tc_prerequisites.py --hwcfg ..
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
                name="Preconditions: PDNode supplied",
            ),
        ]

    def setup(self):
        return [
            # =============================================================
            # STEP 1: Connect over web API, SNMP and Prometheus
            # Pass: identity contains PRODUCT_NAME on web, SNMP, Prometheus
            # =============================================================
            STE(
                PDU.connect(
                    name="Connect PDNode web API",
                    visa_resource=_hw.PDNODE_IP,
                    snmp_community_ro=_hw.SNMP_COMMUNITY_RO,
                    snmp_community_rw=_hw.SNMP_COMMUNITY_RW,
                    password=_hw.WEB_PASSWORD_CURRENT,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.identify(
                    name="Identify over web API",
                    visa_resource=_hw.PDNODE_IP,
                    expected=_hw.PRODUCT_NAME,
                    interface="web",
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.identify(
                    name="Identify over SNMP",
                    visa_resource=_hw.PDNODE_IP,
                    expected=_hw.PRODUCT_NAME,
                    interface="snmp",
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.identify(
                    name="Identify over Prometheus",
                    visa_resource=_hw.PDNODE_IP,
                    expected=_hw.PRODUCT_NAME,
                    interface="prometheus",
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                name="Connect over web API, SNMP and Prometheus",
            ),
            # =============================================================
            # STEP 2: Connect over Classic CAN and CAN FD, one at a time
            # Pass: identity over Classic CAN, node id CAN_NODE_ID
            # =============================================================
            STE(
                PDU.connect(
                    name="Connect PDNode Classic CAN",
                    visa_resource=_hw.PDNODE_CAN,
                    can_bitrate=_hw.CAN_NOMINAL_BITRATE,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.read_param(
                    name="Node id over Classic CAN",
                    visa_resource=_hw.PDNODE_CAN,
                    param="can.node_id",
                    expected=_hw.CAN_NODE_ID,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.disconnect_pdu(
                    name="Release the adapter channel",
                    visa_resource=_hw.PDNODE_CAN,
                ),
                PDU.connect(
                    name="Connect PDNode CAN FD",
                    visa_resource=_hw.PDNODE_CANFD,
                    can_bitrate=_hw.CAN_NOMINAL_BITRATE,
                    can_data_bitrate=_hw.CAN_DATA_BITRATE,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                    run_if=_hw.CAN_FD_CAPABLE,
                    skip_reason=(
                        "The CAN adapter or the CAN bus of the test setup "
                        "does not support CAN FD."
                    ),
                ),
                PDU.read_param(
                    name="Node id over CAN FD",
                    visa_resource=_hw.PDNODE_CANFD,
                    param="can.node_id",
                    expected=_hw.CAN_NODE_ID,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                    run_if=_hw.CAN_FD_CAPABLE,
                    skip_reason=(
                        "The CAN adapter or the CAN bus of the test setup "
                        "does not support CAN FD."
                    ),
                ),
                PDU.disconnect_pdu(
                    name="Release the adapter channel after CAN FD",
                    visa_resource=_hw.PDNODE_CANFD,
                    run_if=_hw.CAN_FD_CAPABLE,
                    skip_reason=(
                        "The CAN adapter or the CAN bus of the test setup "
                        "does not support CAN FD."
                    ),
                ),
                name="Connect over Classic CAN and CAN FD, one at a time",
            ),
            # =============================================================
            # STEP 3: Record hardware revision, firmware, node id, bit rates, IP address and configuration
            # Pass: values readable, bit rates as configured
            # =============================================================
            STE(
                PDU.read_params(
                    name="Record setup values",
                    visa_resource=_hw.PDNODE_IP,
                    params=SETUP_RECORD,
                    store_to=buf["SETUP_RECORD"],
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.read_params(
                    name="Record starting configuration",
                    visa_resource=_hw.PDNODE_IP,
                    params="all",
                    store_to=buf["START_CONFIG"],
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.read_param(
                    name="Nominal bit rate in use",
                    visa_resource=_hw.PDNODE_IP,
                    param="can.active_nominal_bitrate",
                    expected=_hw.CAN_NOMINAL_BITRATE,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.read_param(
                    name="Data bit rate in use",
                    visa_resource=_hw.PDNODE_IP,
                    param="can.active_data_bitrate",
                    expected=_hw.CAN_DATA_BITRATE,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.read_param(
                    name="Firmware version",
                    visa_resource=_hw.PDNODE_IP,
                    param="sys.fw_version",
                    expected=_hw.EXPECTED_FW_VERSION,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="Hardware revision",
                    visa_resource=_hw.PDNODE_IP,
                    param="sys.hw_version",
                    expected=_hw.EXPECTED_HW_VERSION,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                name="Record hardware revision, firmware, node id, bit rates, IP address and configuration",
            ),
            # =============================================================
            # STEP 4: Parameter table matches the firmware
            # Pass: names, ids and instance counts of GET /api/meta match
            # =============================================================
            PDU.read_param_meta(
                name="Parameter table matches the firmware",
                visa_resource=_hw.PDNODE_IP,
                check_driver_table=True,
                stop_on_failure=_hw.STOP_ON_FAILURE,
            ),
            # =============================================================
            # STEP 5: Switch all outputs and the CAN connector supply off
            # Pass: all six outputs and the CAN supply read back off
            # =============================================================
            STE(
                PDU.disable_all_outputs(
                    name="All outputs and CAN supply off",
                    visa_resource=_hw.PDNODE_IP,
                    include_can_supply=True,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.verify_outputs(
                    name="All outputs read back off",
                    visa_resource=_hw.PDNODE_IP,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.read_param(
                    name="CAN connector supply pin off",
                    visa_resource=_hw.PDNODE_IP,
                    param="can.supply_state",
                    expected=0,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                name="Switch all outputs and the CAN connector supply off",
            ),
            # =============================================================
            # STEP 6: Health flags at start
            # A failed read stops the test.
            # =============================================================
            PDU.read_health(
                name="Health flags at start",
                visa_resource=_hw.PDNODE_IP,
                store_to=buf["START_HEALTH"],
                stop_on_failure=_hw.REQ_STOP,
            ),
            # =============================================================
            # STEP 7: Console answers
            # Pass: prompt answers
            # =============================================================
            PDU.console_wait_ready(
                name="Console answers",
                visa_resource=_hw.PDNODE_CONSOLE,
                timeout_s=10,
                stop_on_failure=_hw.STOP_ON_FAILURE,
                run_if=_hw.CONSOLE_CONNECTED,
                skip_reason=(
                    "The management USB-C console of the board is not "
                    "connected to the test PC."
                ),
            ),
        ]

    def post(self):
        return []

    def teardown(self):
        return [
            STE(
                PDU.console_close(
                    name="Close console",
                    visa_resource=_hw.PDNODE_CONSOLE,
                    run_if=_hw.CONSOLE_CONNECTED,
                    skip_reason=(
                        "The management USB-C console of the board is not "
                        "connected to the test PC."
                    ),
                ),
                PDU.disconnect_pdu(
                    name="Disconnect Classic CAN",
                    visa_resource=_hw.PDNODE_CAN,
                ),
                PDU.disconnect_pdu(
                    name="Disconnect web API",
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
        test_class_instance=tc_prerequisites(),
        test_name="tc_prerequisites",
        reports_dir="report_tc_prerequisites",
    )


if __name__ == "__main__":
    sys.exit(main())
