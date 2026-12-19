#!/usr/bin/env python3

import sys
import time
from pathlib import Path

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
from UTFW.instr.PDU_PDNode import pdnode_mini as PDU
from UTFW.instr.PSU_MP711130 import mp711130 as PSU1
from UTFW.instr.PDU_PDNode.commands.web_api import WebApiError
from UTFW.instr.PDU_PDNode.device import get_or_connect
from UTFW.instr.PDU_PDNode.helpers import HISTORY_CHANNELS
from UTFW.instr.LOAD_Owon_OEL1515 import owon_oel1515 as ELOAD

_hw = get_hwconfig()

# ==========================================================================
# TEST PARAMETERS
# ==========================================================================

# UTFW uses output numbering (6 = USB-A2). Only raw HTTP uses 6 for supply.
SUPPLY_CHANNEL = "IN"
SUPPLY_HTTP_ID = HISTORY_CHANNELS[SUPPLY_CHANNEL]
LOGGED_PORT = _hw.ELOAD_USBA_PORT
UNLOGGED_PORT = "PD2"

LOG_INTERVAL_S = 10  # logging without a connected client
OFF_INTERVAL_S = 12  # a port that is off must not be logged
MAX_NEWEST_AGE_S = 3  # one record per second, plus the cycle of the logger
ERASE_MAX_NEW_RECORDS = 80  # queued samples of the erase time, 64 at most, plus the wait

CSV_PATH = str(Path(_hw.RESULTS_DIR) / "history_supply.csv")

# IT-L05: invalid history queries answered with 400
INVALID_HISTORY_QUERIES = [
    "channel=7&cursor=0&end=0&recent=0",
    "channel=6&cursor=200&end=100&recent=0",
    "channel=6&cursor=0&end=0&recent=2",
    "channel=6&channel=6&cursor=0&end=0",
]

# ==========================================================================
# MEASUREMENT BUFFER (auto-populated, do not modify)
# ==========================================================================

buf = MeasurementBuffer()


def recent_history(name, channel, *, min_records=1, min_newest_age_s=None,
                   max_newest_age_s=None, store_to=None):
    """Follow the recent window to its fixed end before testing sample age."""
    meta = {"display_command": f"GET /api/history ({channel}, recent=1)"}

    def execute():
        # IT-L01 deliberately disconnected the client while logging.
        web = get_or_connect(_hw.PDNODE_IP).web()
        cursor = end = 0
        records = []
        # recent=1 bounds the window to 384 positions. A single response
        # scans at most 64 and can be several minutes behind the newest one.
        for _ in range(6):
            for attempt in range(12):
                try:
                    page = web.get_history(HISTORY_CHANNELS[channel], cursor, end, True)
                    break
                except WebApiError as exc:
                    if exc.http_status != 503 or attempt == 11:
                        raise
                    time.sleep(0.5)
            if not cursor:
                end, boot, now = page["end"], page["boot"], page["now"]
            if page["end"] != end or page["boot"] != boot or not cursor < page["next"] <= end:
                raise PDU.PDNodeError(f"{channel}: inconsistent history page at {cursor}, end {end}")
            if len(page["records"]) > 64 or any(len(row) != 5 for row in page["records"]):
                raise PDU.PDNodeError(f"{channel}: malformed records at {cursor}")
            records.extend(page["records"])
            cursor = page["next"]
            if cursor == end:
                break
        else:
            raise PDU.PDNodeError(f"{channel}: recent history incomplete at {cursor} of {end}")

        keys = [(row[0], row[1]) for row in records]
        if keys != sorted(keys):
            raise PDU.PDNodeError(f"{channel}: records out of order")
        samples = [stamp for session, stamp in keys if session == boot]
        if len(samples) < min_records:
            raise PDU.PDNodeError(f"{channel}: {len(samples)} records in boot {boot}, expected >= {min_records}")
        age = now - samples[-1]
        meta["got"] = f"{len(samples)} records in boot {boot}, newest {age} s old"
        if min_newest_age_s is not None and age < min_newest_age_s:
            raise PDU.PDNodeError(f"{channel}: newest record {age} s old, expected >= {min_newest_age_s}")
        if max_newest_age_s is not None and age > max_newest_age_s:
            raise PDU.PDNodeError(f"{channel}: newest record {age} s old, expected <= {max_newest_age_s}")
        return records

    return TestAction(name, execute, metadata=meta, store_to=store_to, stop_on_failure=_hw.REQ_STOP)


class tc_measurement_history:
    """PDNode-Mini Integration Tests - Persistent Measurement History.

    Test objective:
        Verify the persistent measurement logging of the PDNode-Mini: one
        record per second for every port that is on and for the supply
        input, no records for a port that is off, records kept over a
        restart with a new boot id, the JSON, batch and CSV read-out and
        the erase of the history.

        NOTE: The load step of IT-L01 needs the electronic load on the rear
        USB-A port ELOAD_USBA_PORT, otherwise the port runs without load.
        The restart of IT-L01 and the erase of IT-L06 run only on a
        dedicated test board.

    Major steps:
         1  IT-L01: supply and an enabled port logged without a client
         2  IT-L01: a port that is off is not logged
         3  IT-L01: records kept over a restart with a new boot id, only
            on a dedicated test board
         4  IT-L02: JSON pages of the supply channel, recent page
         5  IT-L03: batch read of three channels, duplicate channel
         6  IT-L04: CSV export with one header
         7  IT-L05: invalid queries answered with 400
         8  IT-L06: erase of all channels, only on a dedicated test
            board

    Verifies:
        IT-L01, IT-L02, IT-L03, IT-L04, IT-L05, IT-L06

    Test setup:
        PDNode on Ethernet.  Electronic load on the rear USB-A port
        ELOAD_USBA_PORT with FIXTURE_ELOAD.

    Run:
        py -3.13 tc_measurement_history.py --hwcfg ..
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
        v = LTE.var()
        return [
            # =============================================================
            # STEP 1: IT-L01: supply and an enabled port logged without a client
            # Verifies: IT-L01
            # =============================================================
            STE(
                PDU.enable_output(
                    name="IT-L01: logged port on",
                    visa_resource=_hw.PDNODE_IP,
                    channel=LOGGED_PORT,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                ELOAD.set_cc_load(
                    name="IT-L01: constant current load on the logged port",
                    visa_resource=_hw.ELOAD_VISA_RESOURCE,
                    current_a=_hw.ELOAD_CURRENT_A,
                    enable=True,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                    run_if=_hw.FIXTURE_ELOAD,
                    skip_reason="No load is connected to the rear USB-A port.",
                ),
                PDU.disconnect_pdu(
                    name="IT-L01: no client connected",
                    visa_resource=_hw.PDNODE_IP,
                ),
                NOP.NOP(name="IT-L01: logging without a client", duration_ms=LOG_INTERVAL_S * 1000),
                recent_history(
                    name="IT-L01: supply logged at one-second deadlines",
                    channel=SUPPLY_CHANNEL,
                    min_records=LOG_INTERVAL_S - 2,
                    max_newest_age_s=MAX_NEWEST_AGE_S,
                    store_to=buf["L01_SUPPLY"],
                ),
                recent_history(
                    name="IT-L01: enabled port logged",
                    channel=LOGGED_PORT,
                    min_records=LOG_INTERVAL_S - 2,
                    max_newest_age_s=MAX_NEWEST_AGE_S,
                    store_to=buf["L01_PORT"],
                ),
                PDU.measure_current(
                    name="IT-L01: load current measured on the logged port",
                    visa_resource=_hw.PDNODE_IP,
                    channel=LOGGED_PORT,
                    expected=_hw.ELOAD_CURRENT_A,
                    tolerance=0.05,
                    stop_on_failure=_hw.REQ_STOP,
                    run_if=_hw.FIXTURE_ELOAD,
                    skip_reason="No load is connected to the rear USB-A port.",
                ),
                ELOAD.input_off(
                    name="IT-L01: load off",
                    visa_resource=_hw.ELOAD_VISA_RESOURCE,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                    run_if=_hw.FIXTURE_ELOAD,
                    skip_reason="No load is connected to the rear USB-A port.",
                ),
                PDU.disable_output(
                    name="IT-L01: logged port off",
                    visa_resource=_hw.PDNODE_IP,
                    channel=LOGGED_PORT,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                name="IT-L01: supply and an enabled port logged without a client",
            ),
            # =============================================================
            # STEP 2: IT-L01: a port that is off is not logged
            # Verifies: IT-L01
            # =============================================================
            STE(
                PDU.enable_output(
                    name="IT-L01: second port on",
                    visa_resource=_hw.PDNODE_IP,
                    channel=UNLOGGED_PORT,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                NOP.NOP(name="IT-L01: second port logged", duration_ms=3000),
                PDU.disable_output(
                    name="IT-L01: second port off",
                    visa_resource=_hw.PDNODE_IP,
                    channel=UNLOGGED_PORT,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                NOP.NOP(name="IT-L01: port off time", duration_ms=OFF_INTERVAL_S * 1000),
                recent_history(
                    name="IT-L01: no new record while the port is off",
                    channel=UNLOGGED_PORT,
                    min_newest_age_s=OFF_INTERVAL_S - 2,
                ),
                recent_history(
                    name="IT-L01: supply still logged",
                    channel=SUPPLY_CHANNEL,
                    max_newest_age_s=MAX_NEWEST_AGE_S,
                ),
                PDU.enable_output(
                    name="IT-L01: second port on again",
                    visa_resource=_hw.PDNODE_IP,
                    channel=UNLOGGED_PORT,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                NOP.NOP(name="IT-L01: logging resumes", duration_ms=3000),
                recent_history(
                    name="IT-L01: logging resumes after the port is on again",
                    channel=UNLOGGED_PORT,
                    max_newest_age_s=MAX_NEWEST_AGE_S,
                ),
                PDU.disable_output(
                    name="IT-L01: second port off at the end",
                    visa_resource=_hw.PDNODE_IP,
                    channel=UNLOGGED_PORT,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                name="IT-L01: a port that is off is not logged",
            ),
            # =============================================================
            # STEP 3: IT-L01: records kept over a restart with a new boot id
            # Verifies: IT-L01
            # Dedicated test board only
            # =============================================================
            STE(
                PDU.read_history(
                    name="IT-L01: boot id before the restart",
                    visa_resource=_hw.PDNODE_IP,
                    channel=SUPPLY_CHANNEL,
                    recent=True,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.reset(
                    name="IT-L01: restart",
                    visa_resource=_hw.PDNODE_IP,
                    wait_ready_s=_hw.BOOT_WAIT_S,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                NOP.NOP(name="IT-L01: logging after the restart", duration_ms=5000),
                PDU.read_history(
                    name="IT-L01: new boot id, records of the earlier boot kept",
                    visa_resource=_hw.PDNODE_IP,
                    channel=SUPPLY_CHANNEL,
                    expect_boot_change=True,
                    expect_previous_boot_records=True,
                    max_newest_age_s=MAX_NEWEST_AGE_S,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                name="IT-L01: records kept over a restart with a new boot id",
                run_if=_hw.DEDICATED_TEST_BOARD,
                skip_reason=(
                    "The board under test is not a dedicated test board, so "
                    "steps that restart it or permanently change its "
                    "configuration are not run."
                ),
            ),
            # =============================================================
            # STEP 4: IT-L02: JSON pages of the supply channel, recent page
            # Verifies: IT-L02
            # =============================================================
            STE(
                PDU.read_history(
                    name="IT-L02: supply channel, pages to the original end",
                    visa_resource=_hw.PDNODE_IP,
                    channel=SUPPLY_CHANNEL,
                    min_records=1,
                    store_to=buf["L02_SUPPLY_ALL"],
                    stop_on_failure=_hw.REQ_STOP,
                ),
                recent_history(
                    name="IT-L02: recent page of the supply channel",
                    channel=SUPPLY_CHANNEL,
                    min_records=1,
                    max_newest_age_s=MAX_NEWEST_AGE_S,
                    store_to=buf["L02_SUPPLY_RECENT"],
                ),
                PDU.http_request(
                    name="IT-L02: first page with counters when optional recent is omitted",
                    visa_resource=_hw.PDNODE_IP,
                    path="/api/history",
                    params={"channel": SUPPLY_HTTP_ID, "cursor": 0, "end": 0},
                    expected_contains='"dropped":',
                    stop_on_failure=_hw.REQ_STOP,
                ),
                name="IT-L02: JSON pages of the supply channel, recent page",
            ),
            # =============================================================
            # STEP 5: IT-L03: batch read of three channels, duplicate channel
            # Verifies: IT-L03
            # =============================================================
            STE(
                PDU.read_history(
                    name="IT-L03: batch of PD1, USB-A1 and supply",
                    visa_resource=_hw.PDNODE_IP,
                    channel=["PD1", "USBA1", SUPPLY_CHANNEL],
                    store_to=buf["L03_BATCH"],
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.http_request(
                    name="IT-L03: duplicate channel returns 400",
                    visa_resource=_hw.PDNODE_IP,
                    path="/api/history/batch",
                    params={"c": "6:0,6:0"},
                    expected_status=400,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                name="IT-L03: batch read of three channels, duplicate channel",
            ),
            # =============================================================
            # STEP 6: IT-L04: CSV export with one header
            # Verifies: IT-L04
            # =============================================================
            STE(
                PDU.download_history_csv(
                    name="IT-L04: supply history as one CSV export",
                    visa_resource=_hw.PDNODE_IP,
                    channel=SUPPLY_CHANNEL,
                    path=CSV_PATH,
                    min_rows=1,
                    store_to=buf["L04_CSV"],
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.http_request(
                    name="IT-L04: chunk headers present",
                    visa_resource=_hw.PDNODE_IP,
                    path="/api/history.csv",
                    params={"channel": SUPPLY_HTTP_ID, "cursor": 0, "end": 0},
                    expected_header={"X-History-Next": "", "X-History-End": "", "X-History-Gaps": ""},
                    expected_contains="timestamp,boot_id,uptime_s,voltage_V,current_A,power_W",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                name="IT-L04: CSV export with one header",
            ),
            # =============================================================
            # STEP 7: IT-L05: invalid queries answered with 400
            # Verifies: IT-L05
            # =============================================================
            LTE(
                Act(
                    PDU.http_request,
                    name="IT-L05: /api/history?{v} returns 400",
                    visa_resource=_hw.PDNODE_IP,
                    path="/api/history?" + v,
                    expected_status=400,
                ),
                over=INVALID_HISTORY_QUERIES,
                name="IT-L05: invalid queries answered with 400",
                stop_on_failure=_hw.REQ_STOP,
            ),
            # =============================================================
            # STEP 8: IT-L06: erase of all channels
            # Verifies: IT-L06
            # Dedicated test board only: history erasure
            # =============================================================
            STE(
                PDU.read_param(
                    name="IT-L06: firmware slot 1 before the erase",
                    visa_resource=_hw.PDNODE_IP,
                    param="fw.slot_version.2",
                    allow_unavailable=True,
                    store_to=buf["L06_SLOT_BEFORE"],
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.clear_measurement_history(
                    name="IT-L06: sys.clear_meas_history = 1, wait for the end",
                    visa_resource=_hw.PDNODE_IP,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                NOP.NOP(name="IT-L06: new records after the erase", duration_ms=4000),
                PDU.read_history(
                    name="IT-L06: supply holds only new records of the running boot",
                    visa_resource=_hw.PDNODE_IP,
                    channel=SUPPLY_CHANNEL,
                    min_records=1,
                    max_count=ERASE_MAX_NEW_RECORDS,
                    max_newest_age_s=MAX_NEWEST_AGE_S,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_history(
                    name="IT-L06: PD1 history empty, the port is off",
                    visa_resource=_hw.PDNODE_IP,
                    channel="PD1",
                    max_count=0,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_history(
                    name="IT-L06: USB-A1 history empty, the port is off",
                    visa_resource=_hw.PDNODE_IP,
                    channel="USBA1",
                    max_count=0,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.read_firmware_status(
                    name="IT-L06: firmware slots intact",
                    visa_resource=_hw.PDNODE_IP,
                    store_to=buf["L06_FW_STATUS"],
                    stop_on_failure=_hw.REQ_STOP,
                ),
                name="IT-L06: erase of all channels",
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
        test_class_instance=tc_measurement_history(),
        test_name="tc_measurement_history",
        reports_dir="report_tc_measurement_history",
    )


if __name__ == "__main__":
    sys.exit(main())
