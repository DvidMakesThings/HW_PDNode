#!/usr/bin/env python3

import subprocess
import sys
import time

from UTFW.core import (
    MeasurementBuffer,
    STE,
    TestAction,
    build_step_meta,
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

CAN = _hw.PDNODE_CAN
FW_CAN = _hw.PDNODE_CANFD if _hw.CAN_FD_CAPABLE else _hw.PDNODE_CAN

# CAN firmware commands, size 65536 bytes = 00 00 01 00 little endian
BEGIN_SHORT = "10 00 00 00"
BEGIN_SIZE_0 = "10 00 00 00 00 00 00 00"
BEGIN_SIZE_17 = "10 00 00 00 11 00 00 00"
BEGIN_VALID = "10 00 00 00 00 00 01 00"
DATA_SEQ0_5 = "11 00 05 AA BB CC DD EE"
DATA_SEQ2_5 = "11 02 05 AA BB CC DD EE"
DATA_SEQ1_3 = "11 01 03 01 02 03 04 05"
DATA_SEQ2_0 = "11 02 00 01 02 03 04 05"
DATA_FD_61 = "11 00 3D " + "5A " * 61
FW_END = "12 00 00 00"
FW_ABORT = "13 00 00 00"

FW_TRANSFER_TIMEOUT_MS = 11000  # more than the 10000 ms of CFG_CAN_FW_TIMEOUT_MS

TEST_LABEL = "IT-F08 kept"

INSTALL_RESET_TIMEOUT_S = 60  # longest wait for the reset into the bootloader


def _wait_no_answer(name, ip, timeout_s, **kwargs):
    """Ping the unit until it stops answering: the application has handed
    the marked installation to the bootloader, which has no network."""
    count = "-n" if sys.platform == "win32" else "-c"

    def execute():
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            r = subprocess.run(
                [
                    "ping",
                    count,
                    "1",
                    "-W" if count == "-c" else "-w",
                    "1" if count == "-c" else "1000",
                    ip,
                ],
                capture_output=True,
            )
            if r.returncode != 0:
                return "no answer"
        raise RuntimeError(f"{ip} still answers after {timeout_s} s")

    return TestAction(
        name,
        execute,
        metadata=build_step_meta(command=f"ping {ip} until no answer"),
        **kwargs,
    )


# ==========================================================================
# MEASUREMENT BUFFER (auto-populated, do not modify)
# ==========================================================================

buf = MeasurementBuffer()


class tc_firmware_update:
    """PDNode-Mini Integration Tests - Firmware Update and Recovery.

    Test objective:
        Verify the firmware transfer over CAN and over the web API, the
        rejection of invalid images, the capture of the running firmware,
        the installation of the download, rollback and spare slots and
        the recovery of an interrupted installation.

        NOTE: The protocol cases IT-F01, IT-F02 and IT-F04 send small
        transfers that never stage an image.  Staging, capture and
        installation replace firmware: they run only on a dedicated test
        board with FW_IMAGE_NEW and FW_IMAGE_OLD.  The board ends on
        FW_IMAGE_OLD.  The stick update needs an operator and a USB
        memory stick.  The interrupted installation switches the supply
        off and on with PSU1.

    Major steps:
         1  IT-F01: FW_BEGIN short, invalid size, valid, repeated
         2  IT-F02: FW_DATA sequence, byte count, duplicate and gap
         3  IT-F02: CAN FD data frame of 61 bytes, only with a CAN FD
            capable adapter and bus
         4  IT-F04: FW_ABORT and the 10000 ms transfer timeout
         5  IT-F03, IT-F05, IT-F10: incomplete and invalid images
            rejected
         6  IT-F05: transfer refused while CAN owns the service
         7  IT-F07: capture into the spare slot, only on a dedicated
            test board
         8  IT-F03, IT-F05: valid image staged over CAN and over web,
            only on a dedicated test board
         9  IT-F08: install of the download slot, only on a dedicated
            test board
        10  IT-F09: rollback slot and spare slot, only on a dedicated
            test board
        11  IT-F06: update from a USB stick, only on a dedicated test
            board with a USB memory stick and an operator
        12  IT-F10: interrupted installation, only on a dedicated test
            board supplied by PSU1
        13  Return to FW_IMAGE_OLD, only on a dedicated test board

    Verifies:
        IT-F01, IT-F02, IT-F03, IT-F04, IT-F05, IT-F06, IT-F07, IT-F08,
        IT-F09, IT-F10

    Test setup:
        PDNode on Ethernet and on the CAN bus.  Image files FW_IMAGE_NEW
        and FW_IMAGE_OLD made by tools/mkimage.py.

    Run:
        py -3.13 tc_firmware_update.py --hwcfg ..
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
                PDU.connect(
                    name="Connect PDNode Classic CAN",
                    visa_resource=CAN,
                    can_bitrate=_hw.CAN_NOMINAL_BITRATE,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.can_request(
                    name="No transfer active",
                    visa_resource=CAN,
                    data=FW_ABORT,
                    expected_response="93 00",
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.read_firmware_status(
                    name="Update service idle",
                    visa_resource=_hw.PDNODE_IP,
                    store_to=buf["FW_STATUS_START"],
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.read_param(
                    name="Running firmware version",
                    visa_resource=_hw.PDNODE_IP,
                    param="sys.fw_version",
                    expected=_hw.EXPECTED_FW_VERSION,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                name="Preconditions: PDNode on web API and CAN, update service idle",
            ),
        ]

    def setup(self):
        return [
            # =============================================================
            # STEP 1: IT-F01: FW_BEGIN short, invalid size, valid, repeated
            # Verifies: IT-F01
            # =============================================================
            STE(
                PDU.can_request(
                    name="IT-F01: short FW_BEGIN returns result 2",
                    visa_resource=CAN,
                    data=BEGIN_SHORT,
                    expected_response="90 02",
                    expected_length=8,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.can_request(
                    name="IT-F01: size 0 returns result 3",
                    visa_resource=CAN,
                    data=BEGIN_SIZE_0,
                    expected_response="90 03",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.can_request(
                    name="IT-F01: size not a multiple of 16 returns result 3",
                    visa_resource=CAN,
                    data=BEGIN_SIZE_17,
                    expected_response="90 03",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.can_request(
                    name="IT-F01: valid FW_BEGIN, sequence and count 0",
                    visa_resource=CAN,
                    data=BEGIN_VALID,
                    expected_response="90 00 00 00 00 00 00 00",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="IT-F01: service receiving",
                    visa_resource=_hw.PDNODE_IP,
                    param="fw.state",
                    expected=1,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.can_request(
                    name="IT-F01: data before the repeated begin",
                    visa_resource=CAN,
                    data=DATA_SEQ0_5,
                    expected_response="91 00 01 00 05 00 00 00",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.can_request(
                    name="IT-F01: new complete begin replaces the transfer",
                    visa_resource=CAN,
                    data=BEGIN_VALID,
                    expected_response="90 00 00 00 00 00 00 00",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                name="IT-F01: FW_BEGIN short, invalid size, valid, repeated",
            ),
            # =============================================================
            # STEP 2: IT-F02: FW_DATA sequence, byte count, duplicate and gap
            # Verifies: IT-F02
            # Reply: result, next sequence, 0, accepted bytes little endian
            # =============================================================
            STE(
                PDU.can_request(
                    name="IT-F02: sequence 0 with 5 bytes accepted",
                    visa_resource=CAN,
                    data=DATA_SEQ0_5,
                    expected_response="91 00 01 00 05 00 00 00",
                    expected_length=8,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.can_request(
                    name="IT-F02: duplicate sequence 0 returns 11, counters unchanged",
                    visa_resource=CAN,
                    data=DATA_SEQ0_5,
                    expected_response="91 0B 01 00 05 00 00 00",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.can_request(
                    name="IT-F02: skipped sequence 2 returns 11, counters unchanged",
                    visa_resource=CAN,
                    data=DATA_SEQ2_5,
                    expected_response="91 0B 01 00 05 00 00 00",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.can_request(
                    name="IT-F02: resume at the reported sequence, only declared bytes",
                    visa_resource=CAN,
                    data=DATA_SEQ1_3,
                    expected_response="91 00 02 00 08 00 00 00",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.can_request(
                    name="IT-F02: byte count 0 returns result 2",
                    visa_resource=CAN,
                    data=DATA_SEQ2_0,
                    expected_response="91 02",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.can_request(
                    name="IT-F02: abort the test transfer",
                    visa_resource=CAN,
                    data=FW_ABORT,
                    expected_response="93 00",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                name="IT-F02: FW_DATA sequence, byte count, duplicate and gap",
            ),
            # =============================================================
            # STEP 3: IT-F02: CAN FD data frame of 61 bytes
            # Verifies: IT-F02
            # =============================================================
            STE(
                PDU.disconnect_pdu(
                    name="IT-F02: release the adapter channel for CAN FD",
                    visa_resource=CAN,
                ),
                PDU.can_request(
                    name="IT-F02: FD begin",
                    visa_resource=_hw.PDNODE_CANFD,
                    data=BEGIN_VALID,
                    expected_response="90 00 00 00 00 00 00 00",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.can_request(
                    name="IT-F02: FD frame with 61 bytes accepted",
                    visa_resource=_hw.PDNODE_CANFD,
                    data=DATA_FD_61,
                    expected_response="91 00 01 00 3D 00 00 00",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.can_request(
                    name="IT-F02: FD abort",
                    visa_resource=_hw.PDNODE_CANFD,
                    data=FW_ABORT,
                    expected_response="93 00",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.disconnect_pdu(
                    name="IT-F02: release the adapter channel after CAN FD",
                    visa_resource=_hw.PDNODE_CANFD,
                ),
                name="IT-F02: CAN FD data frame of 61 bytes",
                run_if=_hw.CAN_FD_CAPABLE,
                skip_reason=(
                    "The CAN adapter or the CAN bus of the test setup does "
                    "not support CAN FD."
                ),
            ),
            # =============================================================
            # STEP 4: IT-F04: FW_ABORT and the 10000 ms transfer timeout
            # Verifies: IT-F04
            # =============================================================
            STE(
                PDU.can_request(
                    name="IT-F04: begin before the abort",
                    visa_resource=CAN,
                    data=BEGIN_VALID,
                    expected_response="90 00",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.can_request(
                    name="IT-F04: FW_ABORT discards the reception",
                    visa_resource=CAN,
                    data=FW_ABORT,
                    expected_response="93 00",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.can_request(
                    name="IT-F04: data after the abort returns 11",
                    visa_resource=CAN,
                    data=DATA_SEQ0_5,
                    expected_response="91 0B",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.can_request(
                    name="IT-F04: end after the abort returns 11",
                    visa_resource=CAN,
                    data=FW_END,
                    expected_response="92 0B",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="IT-F04: service released",
                    visa_resource=_hw.PDNODE_IP,
                    param="fw.state",
                    expected=0,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.can_request(
                    name="IT-F04: begin before the timeout",
                    visa_resource=CAN,
                    data=BEGIN_VALID,
                    expected_response="90 00",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                NOP.NOP(
                    name="IT-F04: no update command for more than 10000 ms",
                    duration_ms=FW_TRANSFER_TIMEOUT_MS,
                ),
                PDU.can_request(
                    name="IT-F04: data after the timeout returns 11",
                    visa_resource=CAN,
                    data=DATA_SEQ0_5,
                    expected_response="91 0B",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="IT-F04: service released after the timeout",
                    visa_resource=_hw.PDNODE_IP,
                    param="fw.state",
                    expected=0,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                name="IT-F04: FW_ABORT and the 10000 ms transfer timeout",
            ),
            # =============================================================
            # STEP 5: IT-F03, IT-F05, IT-F10: incomplete and invalid images rejected
            # Verifies: IT-F03, IT-F05, IT-F10
            # =============================================================
            STE(
                PDU.can_request(
                    name="IT-F03: begin of an incomplete transfer",
                    visa_resource=CAN,
                    data=BEGIN_VALID,
                    expected_response="90 00",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.can_request(
                    name="IT-F03: one data frame",
                    visa_resource=CAN,
                    data=DATA_SEQ0_5,
                    expected_response="91 00",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.can_request(
                    name="MUST FAIL: IT-F03: FW_END of an incomplete transfer",
                    visa_resource=CAN,
                    data=FW_END,
                    expected_status=0,
                    timeout_s=5,
                    negative_test=True,
                    stop_on_failure=False,
                ),
                PDU.read_param(
                    name="IT-F03: running version unchanged",
                    visa_resource=_hw.PDNODE_IP,
                    param="sys.fw_version",
                    expected=_hw.EXPECTED_FW_VERSION,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.upload_firmware(
                    name="MUST FAIL: IT-F10: web image with a damaged header",
                    visa_resource=_hw.PDNODE_IP,
                    image_path=_hw.FW_IMAGE_NEW,
                    corruption="header",
                    interface="web",
                    negative_test=True,
                    stop_on_failure=False,
                    run_if=_hw.DEDICATED_TEST_BOARD,
                    skip_reason=(
                        "The board under test is not a dedicated test board, "
                        "so steps that restart it or permanently change its "
                        "configuration are not run."
                    ),
                ),
                PDU.upload_firmware(
                    name="MUST FAIL: IT-F10: web image with a payload checksum error",
                    visa_resource=_hw.PDNODE_IP,
                    image_path=_hw.FW_IMAGE_NEW,
                    corruption="payload",
                    interface="web",
                    negative_test=True,
                    stop_on_failure=False,
                    run_if=_hw.DEDICATED_TEST_BOARD,
                    skip_reason=(
                        "The board under test is not a dedicated test board, "
                        "so steps that restart it or permanently change its "
                        "configuration are not run."
                    ),
                ),
                PDU.upload_firmware(
                    name="MUST FAIL: IT-F10: truncated web image",
                    visa_resource=_hw.PDNODE_IP,
                    image_path=_hw.FW_IMAGE_NEW,
                    corruption="truncate",
                    interface="web",
                    negative_test=True,
                    stop_on_failure=False,
                    run_if=_hw.DEDICATED_TEST_BOARD,
                    skip_reason=(
                        "The board under test is not a dedicated test board, "
                        "so steps that restart it or permanently change its "
                        "configuration are not run."
                    ),
                ),
                PDU.read_param(
                    name="IT-F05: result of the rejected upload",
                    visa_resource=_hw.PDNODE_IP,
                    param="fw.result",
                    min_val=1,
                    stop_on_failure=_hw.REQ_STOP,
                    run_if=_hw.DEDICATED_TEST_BOARD,
                    skip_reason=(
                        "The board under test is not a dedicated test board, "
                        "so steps that restart it or permanently change its "
                        "configuration are not run."
                    ),
                ),
                PDU.expect_write_rejected(
                    name="IT-F08: empty download slot not installable",
                    visa_resource=_hw.PDNODE_IP,
                    assignment="fw.install=1",
                    interface="web",
                    stop_on_failure=_hw.REQ_STOP,
                    run_if=_hw.DEDICATED_TEST_BOARD,
                    skip_reason=(
                        "The board under test is not a dedicated test board, "
                        "so steps that restart it or permanently change its "
                        "configuration are not run."
                    ),
                ),
                name="IT-F03, IT-F05, IT-F10: incomplete and invalid images rejected",
            ),
            # =============================================================
            # STEP 6: IT-F05: transfer refused while CAN owns the service
            # Verifies: IT-F05
            # =============================================================
            STE(
                PDU.can_request(
                    name="IT-F05: CAN transfer owns the service",
                    visa_resource=CAN,
                    data=BEGIN_VALID,
                    expected_response="90 00",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.http_request(
                    name="IT-F05: web upload during the CAN transfer returns 409",
                    visa_resource=_hw.PDNODE_IP,
                    path="/api/fw/upload",
                    method="POST",
                    data=b"\x00" * 128,
                    headers={"Content-Type": "application/octet-stream"},
                    expected_status=409,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.can_request(
                    name="IT-F05: release the service",
                    visa_resource=CAN,
                    data=FW_ABORT,
                    expected_response="93 00",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                name="IT-F05: transfer refused while CAN owns the service",
            ),
            # =============================================================
            # STEP 7: IT-F07: capture into the spare slot
            # Verifies: IT-F03, IT-F05, IT-F06, IT-F07, IT-F08, IT-F09, IT-F10
            # Dedicated test board only: firmware replacement
            # =============================================================
            STE(
                PDU.read_param(
                    name="IT-F07: uptime before the capture",
                    visa_resource=_hw.PDNODE_IP,
                    param="sys.uptime",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.capture_firmware(
                    name="IT-F07: fw.capture = 4 copies the running firmware",
                    visa_resource=_hw.PDNODE_IP,
                    slot=3,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.expect_value(
                    name="IT-F07: spare slot holds the running version",
                    visa_resource=_hw.PDNODE_IP,
                    assignment="fw.slot_version.4=" + _hw.EXPECTED_FW_VERSION,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_param(
                    name="IT-F07: no restart",
                    visa_resource=_hw.PDNODE_IP,
                    param="sys.uptime",
                    expect_change="increase",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                name="IT-F07: capture into the spare slot",
                run_if=_hw.DEDICATED_TEST_BOARD,
                skip_reason=(
                    "The board under test is not a dedicated test board, so "
                    "steps that restart it or permanently change its "
                    "configuration are not run."
                ),
            ),
            # =============================================================
            # STEP 8: IT-F03, IT-F05: valid image staged over CAN and over web
            # Verifies: IT-F03, IT-F05
            # =============================================================
            STE(
                PDU.disconnect_pdu(
                    name="IT-F03: release the Classic CAN channel",
                    visa_resource=CAN,
                ),
                PDU.upload_firmware(
                    name="IT-F03: valid image over CAN stages slot 1",
                    visa_resource=FW_CAN,
                    image_path=_hw.FW_IMAGE_NEW,
                    expected_version=_hw.FW_VERSION_NEW,
                    interface="can",
                    stop_on_failure=_hw.REQ_STOP,
                    run_if=_hw.LONG_TESTS or _hw.CAN_FD_CAPABLE,
                    skip_reason=(
                        "CAN FD is not available, and sending a whole image "
                        "over Classic CAN takes too long because long-running "
                        "steps are left out of this test run."
                    ),
                ),
                PDU.upload_firmware(
                    name="MUST FAIL: IT-F10: CAN image with a payload checksum error",
                    visa_resource=FW_CAN,
                    image_path=_hw.FW_IMAGE_NEW,
                    corruption="payload",
                    interface="can",
                    negative_test=True,
                    stop_on_failure=False,
                    run_if=_hw.LONG_TESTS or _hw.CAN_FD_CAPABLE,
                    skip_reason=(
                        "CAN FD is not available, and sending a whole image "
                        "over Classic CAN takes too long because long-running "
                        "steps are left out of this test run."
                    ),
                ),
                PDU.disconnect_pdu(
                    name="IT-F03: release the adapter channel",
                    visa_resource=FW_CAN,
                    run_if=_hw.LONG_TESTS or _hw.CAN_FD_CAPABLE,
                    skip_reason=(
                        "CAN FD is not available, and sending a whole image "
                        "over Classic CAN takes too long because long-running "
                        "steps are left out of this test run."
                    ),
                ),
                PDU.upload_firmware(
                    name="IT-F05: valid image over web stages slot 1",
                    visa_resource=_hw.PDNODE_IP,
                    image_path=_hw.FW_IMAGE_NEW,
                    expected_version=_hw.FW_VERSION_NEW,
                    interface="web",
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.read_param(
                    name="IT-F03: running version unchanged after staging",
                    visa_resource=_hw.PDNODE_IP,
                    param="sys.fw_version",
                    expected=_hw.EXPECTED_FW_VERSION,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                name="IT-F03, IT-F05: valid image staged over CAN and over web",
                run_if=_hw.DEDICATED_TEST_BOARD,
                skip_reason=(
                    "The board under test is not a dedicated test board, so "
                    "steps that restart it or permanently change its "
                    "configuration are not run."
                ),
            ),
            # =============================================================
            # STEP 9: IT-F08: install of the download slot
            # Verifies: IT-F08
            # =============================================================
            STE(
                PDU.write_param(
                    name="IT-F08: setting to keep over the installation",
                    visa_resource=_hw.PDNODE_IP,
                    param="sys.label",
                    value=TEST_LABEL,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.save_config(
                    name="IT-F08: store the setting",
                    visa_resource=_hw.PDNODE_IP,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_params(
                    name="IT-F08: identity, calibration and authentication before",
                    visa_resource=_hw.PDNODE_IP,
                    params=[
                        "sys.serial",
                        "sys.hw_version",
                        "cal.gain.1",
                        "cal.offset.1",
                        "auth.enabled",
                        "auth.password_set",
                    ],
                    store_to=buf["F08_BEFORE"],
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.install_firmware(
                    name="IT-F08: install slot 1 and restart",
                    visa_resource=_hw.PDNODE_IP,
                    slot="download",
                    expected_version=_hw.FW_VERSION_NEW,
                    wait_ready_s=_hw.FW_INSTALL_WAIT_S,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.read_firmware_status(
                    name="IT-F08: result 0 after the installation",
                    visa_resource=_hw.PDNODE_IP,
                    expect_result_ok=True,
                    store_to=buf["F08_STATUS"],
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.expect_value(
                    name="IT-F08: settings kept",
                    visa_resource=_hw.PDNODE_IP,
                    assignment="sys.label=" + TEST_LABEL,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_params(
                    name="IT-F08: identity, calibration and authentication after",
                    visa_resource=_hw.PDNODE_IP,
                    params=[
                        "sys.serial",
                        "sys.hw_version",
                        "cal.gain.1",
                        "cal.offset.1",
                        "auth.enabled",
                        "auth.password_set",
                    ],
                    store_to=buf["F08_AFTER"],
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.expect_value(
                    name="IT-F08: identity kept",
                    visa_resource=_hw.PDNODE_IP,
                    assignment="sys.hw_version=" + _hw.EXPECTED_HW_VERSION,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.expect_value(
                    name="IT-F08: prior image in the rollback slot",
                    visa_resource=_hw.PDNODE_IP,
                    assignment="fw.slot_version.2=" + _hw.EXPECTED_FW_VERSION,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                name="IT-F08: install of the download slot",
                run_if=_hw.DEDICATED_TEST_BOARD,
                skip_reason=(
                    "The board under test is not a dedicated test board, so "
                    "steps that restart it or permanently change its "
                    "configuration are not run."
                ),
            ),
            # =============================================================
            # STEP 10: IT-F09: rollback slot and spare slot
            # Verifies: IT-F09
            # =============================================================
            STE(
                PDU.install_firmware(
                    name="IT-F09: install the rollback slot",
                    visa_resource=_hw.PDNODE_IP,
                    slot="rollback",
                    expected_version=_hw.EXPECTED_FW_VERSION,
                    wait_ready_s=_hw.FW_INSTALL_WAIT_S,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.read_param(
                    name="IT-F09: bootloader version readable",
                    visa_resource=_hw.PDNODE_IP,
                    param="fw.boot_version",
                    expected_contains=".",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                NOP.NOP(
                    name="IT-F09: uptime past the restart check window",
                    duration_ms=15000,
                ),
                PDU.install_firmware(
                    name="IT-F09: install the captured spare slot",
                    visa_resource=_hw.PDNODE_IP,
                    slot=3,
                    expected_version=_hw.EXPECTED_FW_VERSION,
                    wait_ready_s=_hw.FW_INSTALL_WAIT_S,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                name="IT-F09: rollback slot and spare slot",
                run_if=_hw.DEDICATED_TEST_BOARD,
                skip_reason=(
                    "The board under test is not a dedicated test board, so "
                    "steps that restart it or permanently change its "
                    "configuration are not run."
                ),
            ),
            # =============================================================
            # STEP 11: IT-F06: update from a USB stick
            # Verifies: IT-F06
            # =============================================================
            STE(
                UI.wait_for_key(
                    name="IT-F06: stick update done",
                    instructions=f"""
                        1. Copy this file to the top folder of the FAT USB stick:
                           {_hw.FW_IMAGE_NEW}
                        2. Unplug the USB-C cable from the PDNode management port.
                        3. Insert the USB stick into the front USB-A port.
                        4. Wait until the PDNode has restarted.
                        5. Remove the USB stick.
                        6. Plug the USB-C cable into the management port again.
                        7. Press Enter.
                    """,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.wait_ready(
                    name="IT-F06: unit back after the stick installation",
                    visa_resource=_hw.PDNODE_IP,
                    timeout_s=_hw.FW_INSTALL_WAIT_S,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.expect_value(
                    name="IT-F06: stick image running",
                    visa_resource=_hw.PDNODE_IP,
                    assignment="sys.fw_version=" + _hw.FW_VERSION_NEW,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                name="IT-F06: update from a USB stick",
                run_if=_hw.DEDICATED_TEST_BOARD
                and _hw.OPERATOR_STEPS
                and _hw.FIXTURE_USB_STICK,
                skip_reason=(
                    "The update from a USB memory stick needs a dedicated "
                    "test board, a memory stick in the front USB-A port and "
                    "an operator, and this setup does not provide all of "
                    "them."
                ),
            ),
            # =============================================================
            # STEP 12: IT-F10: interrupted installation
            # Verifies: IT-F10
            # =============================================================
            STE(
                PDU.upload_firmware(
                    name="IT-F10: stage the image for the interrupted installation",
                    visa_resource=_hw.PDNODE_IP,
                    image_path=_hw.FW_IMAGE_NEW,
                    expected_version=_hw.FW_VERSION_NEW,
                    interface="web",
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.write_param(
                    name="IT-F10: start the installation",
                    visa_resource=_hw.PDNODE_IP,
                    param="fw.install",
                    value=1,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                _wait_no_answer(
                    name="IT-F10: bootloader started the installation",
                    ip=_hw.PDNODE_IP,
                    timeout_s=INSTALL_RESET_TIMEOUT_S,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PSU1.disable_output(
                    name="IT-F10: supply off during the installation",
                    visa_resource=_hw.PSU_VISA_RESOURCE,
                    channel=_hw.PSU_CHANNEL,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                NOP.NOP(name="IT-F10: supply off for 5 s", duration_ms=5000),
                PSU1.enable_output(
                    name="IT-F10: supply on again",
                    visa_resource=_hw.PSU_VISA_RESOURCE,
                    channel=_hw.PSU_CHANNEL,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.wait_ready(
                    name="IT-F10: bootloader completed the installation",
                    visa_resource=_hw.PDNODE_IP,
                    timeout_s=_hw.FW_INSTALL_WAIT_S,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.expect_value(
                    name="IT-F10: installed version running",
                    visa_resource=_hw.PDNODE_IP,
                    assignment="sys.fw_version=" + _hw.FW_VERSION_NEW,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_firmware_status(
                    name="IT-F10: recorded result",
                    visa_resource=_hw.PDNODE_IP,
                    expect_result_ok=True,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                name="IT-F10: interrupted installation",
                run_if=_hw.DEDICATED_TEST_BOARD and _hw.FIXTURE_PSU,
                skip_reason=(
                    "The interrupted installation needs a dedicated test "
                    "board supplied by the controllable bench power supply."
                ),
            ),
            # =============================================================
            # STEP 13: Return to FW_IMAGE_OLD
            # =============================================================
            STE(
                PDU.upload_firmware(
                    name="Return to the board firmware",
                    visa_resource=_hw.PDNODE_IP,
                    image_path=_hw.FW_IMAGE_OLD,
                    expected_version=_hw.EXPECTED_FW_VERSION,
                    install=True,
                    wait_ready_s=_hw.FW_INSTALL_WAIT_S,
                    interface="web",
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.write_param(
                    name="Restore the label",
                    visa_resource=_hw.PDNODE_IP,
                    param="sys.label",
                    value=_hw.BOARD_LABEL,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                name="Return to FW_IMAGE_OLD",
                run_if=_hw.DEDICATED_TEST_BOARD,
                skip_reason=(
                    "The board under test is not a dedicated test board, so "
                    "steps that restart it or permanently change its "
                    "configuration are not run."
                ),
            ),
        ]

    def post(self):
        return []

    def teardown(self):
        return [
            STE(
                PDU.can_request(
                    name="No CAN transfer left active",
                    visa_resource=CAN,
                    data=FW_ABORT,
                ),
                PDU.disconnect_pdu(
                    name="Disconnect CAN FD",
                    visa_resource=_hw.PDNODE_CANFD,
                ),
                PDU.disconnect_pdu(
                    name="Disconnect Classic CAN",
                    visa_resource=CAN,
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
        test_class_instance=tc_firmware_update(),
        test_name="tc_firmware_update",
        reports_dir="report_tc_firmware_update",
    )


if __name__ == "__main__":
    sys.exit(main())
