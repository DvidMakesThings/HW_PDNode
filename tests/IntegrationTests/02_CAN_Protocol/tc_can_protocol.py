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
from UTFW.modules.ext_tools import PU2CANFD
from UTFW.instr.PDU_PDNode import pdnode_mini as PDU
from UTFW.instr.PSU_MP711130 import mp711130 as PSU1

_hw = get_hwconfig()

# ==========================================================================
# TEST PARAMETERS
# ==========================================================================

NODE = _hw.CAN_NODE_ID
REQUEST_ID = 0x100 + NODE

# IT-C04: text lengths over Classic CAN, 3 characters per piece: empty,
# one full piece plus an empty final piece, two full pieces, 25 characters
LABELS_CAN = [
    "sys.label=",
    "sys.label=abc",
    "sys.label=Bench6",
    "sys.label=A label of 25 characters!",
]

# IT-C07: low 16 health bits, supply voltage window of the broadcast
BROADCAST_VIN_MIN_V = _hw.SUPPLY_NOMINAL_V - 2.0
BROADCAST_VIN_MAX_V = _hw.SUPPLY_NOMINAL_V + 2.0

# IT-C08: bit-rate pairs the firmware cannot realize or must refuse
BITRATE_REJECTS = [
    "can.nominal_bitrate=333333",
    "can.nominal_bitrate=1000001",
    "can.data_bitrate=8000001",
]

# ==========================================================================
# MEASUREMENT BUFFER (auto-populated, do not modify)
# ==========================================================================

buf = MeasurementBuffer()


class tc_can_protocol:
    """PDNode-Mini Integration Tests - Classic CAN and CAN FD Protocol.

    Test objective:
        Verify the CAN request / response protocol of the PDNode-Mini:
        parameter GET, SET, GET_TEXT and SET_TEXT with their status codes,
        frames the node has to ignore, node id and transmit format changes,
        the status broadcast, bit-rate changes, the connector functions and
        the bus state supervision.

        NOTE: Classic and FD requests use the same adapter channel, which
        can be opened only once: the test closes one resource before it
        opens the other.  CAN FD cases run only with CAN_FD_CAPABLE.  The
        bit-rate change needs a dedicated test board, the connector and
        bus-off cases a fixture and an operator.

    Major steps:
         1  IT-C01: GET of number, Boolean, IPv4 and text parameters
         2  IT-C02: SET with four value bytes, short value, text target
         3  IT-C03: GET_TEXT pieces, end of the text
         4  IT-C04: SET_TEXT committed by a short or empty final piece
         5  IT-C04: SET_TEXT gap and mismatched continuation
         6  IT-C05: frames without a reply, unsupported opcode
         7  IT-C06: node id change
         8  IT-C03, IT-C04, IT-C06: CAN FD text pieces, transmit format
            and bit-rate switching, only with a CAN FD capable adapter
            and bus
         9  IT-C07: status broadcast period, content and switch-off
        10  IT-C08: unrealizable bit rates rejected, only on a dedicated
            test board
        11  IT-C08: bit-rate change with restart, only on a dedicated
            test board
        12  IT-C09: connector supply and termination, only with a load
            on the CAN connector supply
        13  IT-C10: peer detection, bus-off and recovery, only with an
            operator at the test bench

    Expected results:
        - Step 1: four value bytes, IPv4 first octet first, text status 4
        - Step 2: value applied, 4-byte reply, short value and text target
          status 4
        - Step 3 to 5: text reassembled, empty piece at the end, gap and
          wrong continuation status 4
        - Step 6: no reply, unsupported opcode status 3, next request ok
        - Step 7: reply with the old id, then traffic on the new id
        - Step 8: replies follow can.tx_fd and can.tx_brs, FD text reply
          longer than 8 bytes
        - Step 9: eight-byte broadcast every 1000 ms, silence with period 0
        - Step 10, 11: unrealizable rates rejected, accepted rates in use after
          restart
        - Step 12: pin feedback, supply current, controls independent
        - Step 13: peer timeout 3000 ms, bus-off reported and recovered

    Verifies:
        IT-C01, IT-C02, IT-C03, IT-C04, IT-C05, IT-C06, IT-C07, IT-C08,
        IT-C09, IT-C10

    Test setup:
        Isolated CAN bus, PCAN adapter and PDNode only.  Ethernet for the
        settings and the cross-check.  CAN supply load and an operator for
        IT-C09 and IT-C10.

    Run:
        py -3.13 tc_can_protocol.py --hwcfg ..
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
                PDU.configure_can(
                    name="Classic replies, broadcast period as configured",
                    visa_resource=_hw.PDNODE_IP,
                    tx_fd=False,
                    tx_brs=bool(_hw.CAN_TX_BRS),
                    status_period_ms=_hw.CAN_STATUS_PERIOD_MS,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.connect(
                    name="Connect PDNode Classic CAN",
                    visa_resource=_hw.PDNODE_CAN,
                    can_bitrate=_hw.CAN_NOMINAL_BITRATE,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.disable_all_outputs(
                    name="All outputs and CAN supply off",
                    visa_resource=_hw.PDNODE_IP,
                    include_can_supply=True,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                name="Preconditions: PDNode on web API and Classic CAN, outputs off",
            ),
        ]

    def setup(self):
        v = LTE.var()
        return [
            # =============================================================
            # STEP 1: IT-C01: GET of number, Boolean, IPv4 and text parameters
            # Verifies: IT-C01
            # =============================================================
            STE(
                PDU.can_request(
                    name="IT-C01: GET in.voltage returns four value bytes",
                    visa_resource=_hw.PDNODE_CAN,
                    data="01 02 01 00",
                    expected_status=0,
                    expected_response="81 00 02 01",
                    expected_length=8,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.can_request(
                    name="IT-C01: GET Boolean pd.enable.1 is 0",
                    visa_resource=_hw.PDNODE_CAN,
                    data="01 03 02 01",
                    expected_response="81 00 03 02 00 00 00 00",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.compare_interfaces(
                    name="IT-C01: IPv4 net.active_ip first octet first",
                    visa_resource=_hw.PDNODE_IP,
                    param="net.active_ip",
                    interfaces=["web"],
                    other_resources=[_hw.PDNODE_CAN],
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.compare_interfaces(
                    name="IT-C01: u32 can.node_id same as web",
                    visa_resource=_hw.PDNODE_IP,
                    param="can.node_id",
                    interfaces=["web"],
                    other_resources=[_hw.PDNODE_CAN],
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.can_request(
                    name="IT-C01: GET of text sys.name returns status 4",
                    visa_resource=_hw.PDNODE_CAN,
                    data="01 01 01 00",
                    expected_status=4,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.can_request(
                    name="IT-C01: GET of instance 5 returns status 2",
                    visa_resource=_hw.PDNODE_CAN,
                    data="01 03 02 05",
                    expected_status=2,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                name="IT-C01: GET of number, Boolean, IPv4 and text parameters",
            ),
            # =============================================================
            # STEP 2: IT-C02: SET with four value bytes, short value, text target
            # Verifies: IT-C02
            # =============================================================
            STE(
                PDU.verify_write(
                    name="IT-C02: SET can.status_period applied, read over web",
                    visa_resource=_hw.PDNODE_CAN,
                    assignment="can.status_period=1300",
                    read_resource=_hw.PDNODE_IP,
                    restore=True,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.can_request(
                    name="IT-C02: SET reply is the four-byte header",
                    visa_resource=_hw.PDNODE_CAN,
                    data="02 06 05 00 E8 03 00 00",
                    expected_response="82 00 06 05",
                    expected_length=4,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.can_request(
                    name="IT-C02: SET with a short value returns status 4",
                    visa_resource=_hw.PDNODE_CAN,
                    data="02 06 05 00 E8 03",
                    expected_status=4,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.can_request(
                    name="IT-C02: SET of text sys.label returns status 4",
                    visa_resource=_hw.PDNODE_CAN,
                    data="02 01 05 00 41 42 43 00",
                    expected_status=4,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.write_param(
                    name="IT-C02: restore the broadcast period",
                    visa_resource=_hw.PDNODE_IP,
                    param="can.status_period",
                    value=_hw.CAN_STATUS_PERIOD_MS,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                name="IT-C02: SET with four value bytes, short value, text target",
            ),
            # =============================================================
            # STEP 3: IT-C03: GET_TEXT pieces, end of the text
            # Verifies: IT-C03
            # =============================================================
            STE(
                PDU.read_param(
                    name="IT-C03: sys.vendor reassembled from 4-character pieces",
                    visa_resource=_hw.PDNODE_CAN,
                    param="sys.vendor",
                    expected=_hw.VENDOR_NAME,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.can_request(
                    name="IT-C03: first piece holds 4 characters",
                    visa_resource=_hw.PDNODE_CAN,
                    data="03 01 02 00 00",
                    expected_response="83 00 01 02",
                    expected_length=8,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.can_request(
                    name="IT-C03: piece at the end of the text is empty",
                    visa_resource=_hw.PDNODE_CAN,
                    data="03 01 02 00 " + format(len(_hw.VENDOR_NAME), "02X"),
                    expected_status=0,
                    expected_length=4,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.can_request(
                    name="IT-C03: piece beyond the end is empty",
                    visa_resource=_hw.PDNODE_CAN,
                    data="03 01 02 00 40",
                    expected_status=0,
                    expected_length=4,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                name="IT-C03: GET_TEXT pieces, end of the text",
            ),
            # =============================================================
            # STEP 4: IT-C04: SET_TEXT committed by a short or empty final piece
            # Verifies: IT-C04
            # =============================================================
            LTE(
                Act(
                    PDU.verify_write,
                    name="IT-C04: SET_TEXT {v} read over web",
                    visa_resource=_hw.PDNODE_CAN,
                    assignment=v,
                    read_resource=_hw.PDNODE_IP,
                ),
                over=LABELS_CAN,
                name="IT-C04: SET_TEXT committed by a short or empty final piece",
                stop_on_failure=_hw.REQ_STOP,
            ),
            # =============================================================
            # STEP 5: IT-C04: SET_TEXT gap and mismatched continuation
            # Verifies: IT-C04
            # =============================================================
            STE(
                PDU.write_param(
                    name="IT-C04: known label",
                    visa_resource=_hw.PDNODE_IP,
                    param="sys.label",
                    value="IT-C04",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.can_request(
                    name="IT-C04: piece at offset 3 without a start returns status 4",
                    visa_resource=_hw.PDNODE_CAN,
                    data="04 01 05 00 03 41 42 43",
                    expected_status=4,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.can_request(
                    name="IT-C04: full first piece accepted without commit",
                    visa_resource=_hw.PDNODE_CAN,
                    data="04 01 05 00 00 41 42 43",
                    expected_status=0,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.can_request(
                    name="IT-C04: continuation for another parameter returns status 4",
                    visa_resource=_hw.PDNODE_CAN,
                    data="04 03 0F 01 03 44 45 46",
                    expected_status=4,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.expect_value(
                    name="IT-C04: label unchanged after the rejected sequence",
                    visa_resource=_hw.PDNODE_IP,
                    assignment="sys.label=IT-C04",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.write_param(
                    name="IT-C04: restore the label",
                    visa_resource=_hw.PDNODE_IP,
                    param="sys.label",
                    value=_hw.BOARD_LABEL,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                name="IT-C04: SET_TEXT gap and mismatched continuation",
            ),
            # =============================================================
            # STEP 6: IT-C05: frames without a reply, unsupported opcode
            # Verifies: IT-C05
            # =============================================================
            STE(
                PDU.can_request(
                    name="IT-C05: request to another node id gets no reply",
                    visa_resource=_hw.PDNODE_CAN,
                    data="01 02 01 00",
                    arbitration_id=_hw.CAN_OTHER_NODE_REQUEST_ID,
                    expect_no_response=True,
                    timeout_s=0.5,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.can_request(
                    name="IT-C05: extended id gets no reply",
                    visa_resource=_hw.PDNODE_CAN,
                    data="01 02 01 00",
                    arbitration_id=REQUEST_ID,
                    extended=True,
                    expect_no_response=True,
                    timeout_s=0.5,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.can_request(
                    name="IT-C05: remote frame gets no reply",
                    visa_resource=_hw.PDNODE_CAN,
                    data="01 02 01 00",
                    remote=True,
                    expect_no_response=True,
                    timeout_s=0.5,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.can_request(
                    name="IT-C05: three request bytes get no reply",
                    visa_resource=_hw.PDNODE_CAN,
                    data="01 02 01",
                    expect_no_response=True,
                    timeout_s=0.5,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.can_request(
                    name="IT-C05: unsupported opcode 05 returns status 3",
                    visa_resource=_hw.PDNODE_CAN,
                    data="05 01 01 00",
                    expected_status=3,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.can_request(
                    name="IT-C05: unsupported opcode 7F returns status 3",
                    visa_resource=_hw.PDNODE_CAN,
                    data="7F 02 01 00",
                    expected_status=3,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="IT-C05: next valid request succeeds",
                    visa_resource=_hw.PDNODE_CAN,
                    param="can.node_id",
                    expected=NODE,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                name="IT-C05: frames without a reply, unsupported opcode",
            ),
            # =============================================================
            # STEP 7: IT-C06: node id change
            # Verifies: IT-C06
            # Pass: SET acknowledged on the old id, then the new id answers
            # and the old one is silent
            # =============================================================
            STE(
                PDU.write_param(
                    name="IT-C06: can.node_id to the test id over CAN",
                    visa_resource=_hw.PDNODE_CAN,
                    param="can.node_id",
                    value=_hw.CAN_NODE_ID_TEST,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.read_param(
                    name="IT-C06: new id answers",
                    visa_resource=_hw.PDNODE_CAN,
                    param="can.node_id",
                    expected=_hw.CAN_NODE_ID_TEST,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.can_request(
                    name="IT-C06: old id is silent",
                    visa_resource=_hw.PDNODE_CAN,
                    data="01 06 01 00",
                    arbitration_id=REQUEST_ID,
                    expect_no_response=True,
                    timeout_s=0.5,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.write_param(
                    name="IT-C06: can.node_id back over CAN",
                    visa_resource=_hw.PDNODE_CAN,
                    param="can.node_id",
                    value=NODE,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.expect_value(
                    name="IT-C06: node id restored, read over web",
                    visa_resource=_hw.PDNODE_IP,
                    assignment="can.node_id=" + str(NODE),
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                name="IT-C06: node id change",
            ),
            # =============================================================
            # STEP 8: IT-C03, IT-C04, IT-C06: CAN FD text pieces, transmit format and bit-rate switching
            # Verifies: IT-C03, IT-C04, IT-C06
            # Pass: replies follow can.tx_fd regardless of the request
            # format, BRS only in FD, FD text reply longer than 8 bytes
            # =============================================================
            STE(
                PDU.disconnect_pdu(
                    name="Release the adapter channel for CAN FD",
                    visa_resource=_hw.PDNODE_CAN,
                ),
                PDU.connect(
                    name="Connect PDNode CAN FD",
                    visa_resource=_hw.PDNODE_CANFD,
                    can_bitrate=_hw.CAN_NOMINAL_BITRATE,
                    can_data_bitrate=_hw.CAN_DATA_BITRATE,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.can_request(
                    name="IT-C06: tx_fd 0, FD request gets a Classic reply",
                    visa_resource=_hw.PDNODE_CANFD,
                    data="01 02 01 00",
                    expect_fd=False,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.can_request(
                    name="IT-C06: tx_fd 0 with tx_brs 1, no bit-rate switching",
                    visa_resource=_hw.PDNODE_CANFD,
                    data="01 02 01 00",
                    expect_brs=False,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.configure_can(
                    name="IT-C06: can.tx_fd = 1, can.tx_brs = 1",
                    visa_resource=_hw.PDNODE_IP,
                    tx_fd=True,
                    tx_brs=True,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.can_request(
                    name="IT-C06: tx_fd 1, Classic request gets an FD reply",
                    visa_resource=_hw.PDNODE_CANFD,
                    data="01 02 01 00",
                    frame_format="classic",
                    expect_fd=True,
                    expect_brs=True,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.can_request(
                    name="IT-C06: FD text reply longer than eight bytes",
                    visa_resource=_hw.PDNODE_CANFD,
                    data="03 01 02 00 00",
                    expected_status=0,
                    min_length=9,
                    expect_fd=True,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="IT-C03: FD text reassembled, padding ignored",
                    visa_resource=_hw.PDNODE_CANFD,
                    param="sys.vendor",
                    expected=_hw.VENDOR_NAME,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.verify_write(
                    name="IT-C04: FD SET_TEXT with zero padding",
                    visa_resource=_hw.PDNODE_CANFD,
                    assignment="sys.label=Padded FD label",
                    read_resource=_hw.PDNODE_IP,
                    restore=True,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.configure_can(
                    name="IT-C06: can.tx_brs = 0",
                    visa_resource=_hw.PDNODE_IP,
                    tx_brs=False,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.can_request(
                    name="IT-C06: tx_brs 0, FD reply without bit-rate switching",
                    visa_resource=_hw.PDNODE_CANFD,
                    data="01 02 01 00",
                    expect_fd=True,
                    expect_brs=False,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.configure_can(
                    name="IT-C06: restore can.tx_fd and can.tx_brs",
                    visa_resource=_hw.PDNODE_IP,
                    tx_fd=bool(_hw.CAN_TX_FD),
                    tx_brs=bool(_hw.CAN_TX_BRS),
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.disconnect_pdu(
                    name="Release the adapter channel after CAN FD",
                    visa_resource=_hw.PDNODE_CANFD,
                ),
                PDU.connect(
                    name="Connect PDNode Classic CAN again",
                    visa_resource=_hw.PDNODE_CAN,
                    can_bitrate=_hw.CAN_NOMINAL_BITRATE,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                name="IT-C03, IT-C04, IT-C06: CAN FD text pieces, transmit format and bit-rate switching",
                run_if=_hw.CAN_FD_CAPABLE,
                skip_reason=(
                    "The CAN adapter or the CAN bus of the test setup does "
                    "not support CAN FD."
                ),
            ),
            # =============================================================
            # STEP 9: IT-C07: status broadcast period, content and switch-off
            # Verifies: IT-C07
            # =============================================================
            STE(
                PDU.write_param(
                    name="IT-C07: can.status_period = 1000",
                    visa_resource=_hw.PDNODE_IP,
                    param="can.status_period",
                    value=1000,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.read_can_status_broadcast(
                    name="IT-C07: eight-byte broadcast every 1000 ms, all ports off",
                    visa_resource=_hw.PDNODE_CAN,
                    count=4,
                    expected_period_ms=1000,
                    timeout_s=3.0,
                    min_vin=BROADCAST_VIN_MIN_V,
                    max_vin=BROADCAST_VIN_MAX_V,
                    expected_pd_enable=[False, False, False, False],
                    store_to=buf["C07_BROADCAST_OFF"],
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.enable_output(
                    name="IT-C07: PD1 on, bit 0 of the enable mask",
                    visa_resource=_hw.PDNODE_IP,
                    channel=1,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.read_can_status_broadcast(
                    name="IT-C07: enable mask with PD1 on",
                    visa_resource=_hw.PDNODE_CAN,
                    timeout_s=3.0,
                    expected_pd_enable=[True, False, False, False],
                    store_to=buf["C07_BROADCAST_PD1"],
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.disable_output(
                    name="IT-C07: PD1 off",
                    visa_resource=_hw.PDNODE_IP,
                    channel=1,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.write_param(
                    name="IT-C07: can.status_period = 0",
                    visa_resource=_hw.PDNODE_IP,
                    param="can.status_period",
                    value=0,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.read_can_status_broadcast(
                    name="MUST FAIL: IT-C07: no broadcast with period 0",
                    visa_resource=_hw.PDNODE_CAN,
                    timeout_s=3.0,
                    negative_test=True,
                    stop_on_failure=False,
                ),
                PDU.write_param(
                    name="IT-C07: restore the broadcast period",
                    visa_resource=_hw.PDNODE_IP,
                    param="can.status_period",
                    value=_hw.CAN_STATUS_PERIOD_MS,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                name="IT-C07: status broadcast period, content and switch-off",
            ),
            # =============================================================
            # STEP 10: IT-C08: unrealizable bit rates rejected
            # Verifies: IT-C08
            # Dedicated test board only: two restarts
            # =============================================================
            LTE(
                Act(
                    PDU.expect_write_rejected,
                    name="IT-C08: rejects {v}",
                    visa_resource=_hw.PDNODE_IP,
                    assignment=v,
                    interface="web",
                ),
                over=BITRATE_REJECTS,
                name="IT-C08: unrealizable bit rates rejected",
                stop_on_failure=_hw.REQ_STOP,
                run_if=_hw.DEDICATED_TEST_BOARD,
                skip_reason=(
                    "The board under test is not a dedicated test board, so "
                    "steps that restart it or permanently change its "
                    "configuration are not run."
                ),
            ),
            # =============================================================
            # STEP 11: IT-C08: bit-rate change with restart
            # Verifies: IT-C08
            # =============================================================
            STE(
                PDU.write_params(
                    name="IT-C08: test bit rates",
                    visa_resource=_hw.PDNODE_IP,
                    values=[
                        ("can.nominal_bitrate", _hw.CAN_TEST_NOMINAL_BITRATE),
                        ("can.data_bitrate", _hw.CAN_TEST_DATA_BITRATE),
                    ],
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.expect_write_rejected(
                    name="IT-C08: data rate below the nominal rate rejected",
                    visa_resource=_hw.PDNODE_IP,
                    assignment="can.data_bitrate=" + str(_hw.CAN_TEST_NOMINAL_BITRATE // 2),
                    interface="web",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="IT-C08: restart required",
                    visa_resource=_hw.PDNODE_IP,
                    param="sys.restart_required",
                    expected=1,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.disconnect_pdu(
                    name="IT-C08: release the adapter channel",
                    visa_resource=_hw.PDNODE_CAN,
                ),
                # A SocketCAN interface stays on the bus at its old rate and
                # would drive the restarted unit to bus-off; PCAN leaves the bus.
                PU2CANFD.can.set_bitrate(
                    name="IT-C08: adapter to the test bit rates (SocketCAN)",
                    channel=_hw.PDNODE_CAN_CHANNEL,
                    bitrate=_hw.CAN_TEST_NOMINAL_BITRATE,
                    dbitrate=_hw.CAN_TEST_DATA_BITRATE,
                    fd=_hw.CAN_FD_CAPABLE,
                    sample_point=_hw.CAN_SAMPLE_POINT,
                    dsample_point=_hw.CAN_DATA_SAMPLE_POINT,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.reset(
                    name="IT-C08: restart with the test bit rates",
                    visa_resource=_hw.PDNODE_IP,
                    wait_ready_s=_hw.BOOT_WAIT_S,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.connect(
                    name="IT-C08: connect CAN at the test bit rate",
                    visa_resource=_hw.PDNODE_CAN,
                    can_bitrate=_hw.CAN_TEST_NOMINAL_BITRATE,
                    can_data_bitrate=_hw.CAN_TEST_DATA_BITRATE,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.read_param(
                    name="IT-C08: nominal bit rate in use",
                    visa_resource=_hw.PDNODE_CAN,
                    param="can.active_nominal_bitrate",
                    expected=_hw.CAN_TEST_NOMINAL_BITRATE,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="IT-C08: data bit rate in use",
                    visa_resource=_hw.PDNODE_CAN,
                    param="can.active_data_bitrate",
                    expected=_hw.CAN_TEST_DATA_BITRATE,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="IT-C08: nominal sample point",
                    visa_resource=_hw.PDNODE_CAN,
                    param="can.nominal_sample_point",
                    min_val=700,
                    max_val=900,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="IT-C08: no fallback to the generated timing",
                    visa_resource=_hw.PDNODE_CAN,
                    param="can.bitrate_fallback",
                    expected=0,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.write_params(
                    name="IT-C08: generated timing, bit rates 0",
                    visa_resource=_hw.PDNODE_IP,
                    values=[
                        ("can.nominal_bitrate", 0),
                        ("can.data_bitrate", 0),
                    ],
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.disconnect_pdu(
                    name="IT-C08: release the adapter channel again",
                    visa_resource=_hw.PDNODE_CAN,
                ),
                PU2CANFD.can.set_bitrate(
                    name="IT-C08: adapter back to the default bit rates (SocketCAN)",
                    channel=_hw.PDNODE_CAN_CHANNEL,
                    bitrate=_hw.CAN_NOMINAL_BITRATE,
                    dbitrate=_hw.CAN_DATA_BITRATE,
                    fd=_hw.CAN_FD_CAPABLE,
                    sample_point=_hw.CAN_SAMPLE_POINT,
                    dsample_point=_hw.CAN_DATA_SAMPLE_POINT,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.reset(
                    name="IT-C08: restart with the generated timing",
                    visa_resource=_hw.PDNODE_IP,
                    wait_ready_s=_hw.BOOT_WAIT_S,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.connect(
                    name="IT-C08: connect CAN at the default bit rate",
                    visa_resource=_hw.PDNODE_CAN,
                    can_bitrate=_hw.CAN_NOMINAL_BITRATE,
                    can_data_bitrate=_hw.CAN_DATA_BITRATE,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.read_param(
                    name="IT-C08: generated nominal bit rate in use",
                    visa_resource=_hw.PDNODE_CAN,
                    param="can.active_nominal_bitrate",
                    expected=_hw.CAN_NOMINAL_BITRATE,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="IT-C08: generated data bit rate in use",
                    visa_resource=_hw.PDNODE_CAN,
                    param="can.active_data_bitrate",
                    expected=_hw.CAN_DATA_BITRATE,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="IT-C08: generated data sample point",
                    visa_resource=_hw.PDNODE_CAN,
                    param="can.data_sample_point",
                    min_val=650,
                    max_val=850,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                name="IT-C08: bit-rate change with restart",
                run_if=_hw.DEDICATED_TEST_BOARD,
                skip_reason=(
                    "The board under test is not a dedicated test board, so "
                    "steps that restart it or permanently change its "
                    "configuration are not run."
                ),
            ),
            # =============================================================
            # STEP 12: IT-C09: connector supply and termination
            # Verifies: IT-C09
            # Fixture: load on the CAN connector supply
            # =============================================================
            STE(
                PDU.set_can_supply(
                    name="IT-C09: CAN supply on, pin feedback 1",
                    visa_resource=_hw.PDNODE_IP,
                    enable=True,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                NOP.NOP(name="IT-C09: measurement cycles", duration_ms=_hw.MEAS_SETTLE_MS),
                PDU.measure_current(
                    name="IT-C09: CAN supply current",
                    visa_resource=_hw.PDNODE_IP,
                    channel="CAN",
                    min_val=_hw.CAN_SUPPLY_MIN_A,
                    store_to=buf["C09_CAN_CURRENT"],
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.measure_power(
                    name="IT-C09: CAN supply power",
                    visa_resource=_hw.PDNODE_IP,
                    channel="CAN",
                    min_val=0.001,
                    store_to=buf["C09_CAN_POWER"],
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="IT-C09: termination unchanged by the supply",
                    visa_resource=_hw.PDNODE_IP,
                    param="can.termination_state",
                    expected=1,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.set_can_supply(
                    name="IT-C09: CAN supply off, pin feedback 0",
                    visa_resource=_hw.PDNODE_IP,
                    enable=False,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.set_can_termination(
                    name="IT-C09: termination off, pin feedback 0",
                    visa_resource=_hw.PDNODE_IP,
                    enable=False,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="IT-C09: supply unchanged by the termination",
                    visa_resource=_hw.PDNODE_IP,
                    param="can.supply_state",
                    expected=0,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                UI.wait_for_key(
                    name="IT-C09: termination resistance checked by the operator",
                    instructions="""
                        1. Measure the resistance CANH to CANL at the PDNode CAN connector.
                        2. Expected: about 120 Ohm.
                        3. Press Y if it is about 120 Ohm, N if not.
                    """,
                    key="y",
                    abort_key="n",
                    stop_on_failure=_hw.REQ_STOP,
                    run_if=_hw.OPERATOR_STEPS,
                    skip_reason=(
                        "No operator is present at the test bench to carry "
                        "out the manual actions of this step."
                    ),
                ),
                PDU.set_can_termination(
                    name="IT-C09: termination on again",
                    visa_resource=_hw.PDNODE_IP,
                    enable=True,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                name="IT-C09: connector supply and termination",
                run_if=_hw.FIXTURE_CAN_SUPPLY,
                skip_reason=(
                    "No load is connected to the supply output of the CAN "
                    "connector."
                ),
            ),
            # =============================================================
            # STEP 13: IT-C10: peer detection, bus-off and recovery
            # Verifies: IT-C10
            # Operator: peer traffic and the CANH to CANL short
            # =============================================================
            STE(
                UI.wait_for_key(
                    name="IT-C10: no other CAN traffic",
                    instructions="""
                        1. Make sure no other device sends on the CAN bus
                           (no cangen, no PCAN-View transmitting).
                        2. Press Enter.
                    """,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                NOP.NOP(name="IT-C10: longer than the 3000 ms peer timeout", duration_ms=3500),
                PDU.read_param(
                    name="IT-C10: no peer detected",
                    visa_resource=_hw.PDNODE_IP,
                    param="can.peer",
                    expected=0,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                UI.wait_for_key(
                    name="IT-C10: peer traffic started",
                    instructions=(
                        """
                            1. In a second terminal run:  cangen can0 -I 300 -L 8 -g 100
                            2. Leave it running.
                            3. Press Enter.
                        """
                        if sys.platform == "linux"
                        else """
                            1. In PCAN-View send ID 300h, 8 bytes, cycle time 100 ms.
                            2. Leave it running.
                            3. Press Enter.
                        """
                    ),
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.wait_param(
                    name="IT-C10: peer detected",
                    visa_resource=_hw.PDNODE_IP,
                    param="can.peer",
                    expected=1,
                    timeout_s=3,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="IT-C10: frames received",
                    visa_resource=_hw.PDNODE_IP,
                    param="can.rx_frames",
                    min_val=1,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                UI.wait_for_key(
                    name="IT-C10: CANH to CANL short applied",
                    instructions="""
                        1. Keep the CAN traffic running.
                        2. Connect CANH to CANL at the PDNode CAN connector (short them).
                        3. Press Enter.
                    """,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.wait_param(
                    name="IT-C10: bus-off reported",
                    visa_resource=_hw.PDNODE_IP,
                    param="can.bus_off",
                    expected=1,
                    timeout_s=10,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="IT-C10: transmit error count at the bus-off limit",
                    visa_resource=_hw.PDNODE_IP,
                    param="can.tx_errors",
                    min_val=128,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_health(
                    name="IT-C10: health flag can_bus_off",
                    visa_resource=_hw.PDNODE_IP,
                    expected_active=["can_bus_off"],
                    stop_on_failure=_hw.REQ_STOP,
                ),
                UI.wait_for_key(
                    name="IT-C10: short removed",
                    instructions="""
                        1. Remove the CANH-CANL short.
                        2. Keep the CAN traffic running.
                        3. Press Enter.
                    """,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.wait_param(
                    name="IT-C10: bus-off recovered",
                    visa_resource=_hw.PDNODE_IP,
                    param="can.bus_off",
                    expected=0,
                    timeout_s=15,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="IT-C10: recovery counted",
                    visa_resource=_hw.PDNODE_IP,
                    param="can.recoveries",
                    min_val=1,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.wait_param(
                    name="IT-C10: error passive cleared",
                    visa_resource=_hw.PDNODE_IP,
                    param="can.error_passive",
                    expected=0,
                    timeout_s=15,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="IT-C10: communication resumes over CAN",
                    visa_resource=_hw.PDNODE_CAN,
                    param="can.node_id",
                    expected=NODE,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                UI.wait_for_key(
                    name="IT-C10: peer traffic stopped",
                    instructions=(
                        """
                            1. Stop cangen in the second terminal (Ctrl+C).
                            2. Press Enter.
                        """
                        if sys.platform == "linux"
                        else """
                            1. Stop the cyclic message in PCAN-View.
                            2. Press Enter.
                        """
                    ),
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                name="IT-C10: peer detection, bus-off and recovery",
                run_if=_hw.OPERATOR_STEPS,
                skip_reason=(
                    "No operator is present at the test bench to carry out "
                    "the manual actions of this step."
                ),
            ),
        ]

    def post(self):
        return []

    def teardown(self):
        return [
            STE(
                PDU.configure_can(
                    name="Restore CAN transmit settings",
                    visa_resource=_hw.PDNODE_IP,
                    tx_fd=bool(_hw.CAN_TX_FD),
                    tx_brs=bool(_hw.CAN_TX_BRS),
                    status_period_ms=_hw.CAN_STATUS_PERIOD_MS,
                ),
                PDU.disable_all_outputs(
                    name="All outputs and CAN supply off",
                    visa_resource=_hw.PDNODE_IP,
                    include_can_supply=True,
                ),
                PDU.set_can_termination(
                    name="Termination on",
                    visa_resource=_hw.PDNODE_IP,
                    enable=True,
                ),
                PDU.disconnect_pdu(
                    name="Disconnect CAN FD",
                    visa_resource=_hw.PDNODE_CANFD,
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
        test_class_instance=tc_can_protocol(),
        test_name="tc_can_protocol",
        reports_dir="report_tc_can_protocol",
    )


if __name__ == "__main__":
    sys.exit(main())
