#!/usr/bin/env python3
"""!
@file    test_build_can.py
@brief   PC-side test of the CAN installation in tools/build.py against a
         simulated device on a simulated bus, with a simulated clock. The
         device checks the image (and answers), restarts (and does not take
         part in the bus while the bootloader copies the image: the adapter
         repeats the unacknowledged request, queues the following ones and
         then refuses to send), and starts again, first working off the
         requests the adapter kept. Also checks the output of the script: readable
lines, the RESULT line and the JSON lines of --json, and that warnings of
the CAN driver during the restart are counted instead of interrupting the
output. Requires python-can.

Every check prints one line "PASS <name>" or "FAIL <name>". The exit code is
the number of failed checks.
"""
import io
import json
import logging
import re
import shlex
import struct
import sys
from pathlib import Path

import can

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import build  # noqa: E402

NODE = 1
REQUEST_ID = build.config_number("CFG_CAN_ID_REQUEST_BASE") + NODE
RESPONSE_ID = build.config_number("CFG_CAN_ID_RESPONSE_BASE") + NODE


class Clock:
    """!
    @brief  Simulated time for time.monotonic() and time.sleep() of build.py.
    """

    def __init__(self):
        """!
        @brief  Start at 1000 s.
        @param  None
        @return None
        """
        self.now = 1000.0

    def monotonic(self) -> float:
        """!
        @brief  Simulated time.
        @param  None
        @return Seconds.
        """
        return self.now

    def sleep(self, seconds: float) -> None:
        """!
        @brief  Let simulated time pass.
        @param  seconds  Time.
        @return None
        """
        self.now += max(0.0, seconds)


class Device:
    """!
    @brief  Simulated PDNode-Mini: old firmware, check of the image, restart,
            silent copy by the bootloader, new firmware.
    """

    def __init__(self, clock: Clock, outcome: str, check_s: float = 2.0, copy_s: float = 12.0):
        """!
        @brief  Set up the device.
        @param  clock    Simulated clock.
        @param  outcome  "ok": new firmware runs; "check": the check of the image fails
                         (result 6, no restart); "old": the bootloader keeps the old firmware.
        @param  check_s  Duration of the check of the image.
        @param  copy_s   Time without an answer: restart, copy, start.
        @return None
        """
        self.clock = clock
        self.outcome = outcome
        self.check_s = check_s
        self.copy_s = copy_s
        self.boot_at = clock.now - 500.0
        self.version = "1.0.0"
        self.install_at = None
        self.state = 0
        self.result = 0

    def phase(self) -> str:
        """!
        @brief  Phase at the present time.
        @param  None
        @return "run", "check" or "silent".
        """
        if self.install_at is None:
            return "run"
        since = self.clock.now - self.install_at
        if since < self.check_s:
            return "check"
        if self.outcome == "check":
            self.state, self.result, self.install_at = 0, 6, None
            return "run"
        if since < self.check_s + self.copy_s:
            return "silent"
        # Started again.
        self.boot_at = self.install_at + self.check_s + self.copy_s
        self.version = "1.0.1" if self.outcome == "ok" else "1.0.0"
        self.result = 0 if self.outcome == "ok" else 10
        self.state = 0
        self.install_at = None
        return "run"

    def answer(self, data: bytes):
        """!
        @brief  Response of the device to one request.
        @param  data  Request.
        @return Response data, or None.
        """
        command, group, item = data[0], data[1], data[2]
        if command == build.CMD_GET:
            if (group, item) == build.PARAM_UPTIME:
                value = int(self.clock.now - self.boot_at)
            elif (group, item) == build.PARAM_FW_STATE:
                value = self.state
            elif (group, item) == build.PARAM_FW_RESULT:
                value = self.result
            else:
                value = 0
            return bytes((0x81, 0, group, item)) + struct.pack("<I", value)
        if command == build.CMD_GET_TEXT:
            piece = self.version.encode()[data[4]:data[4] + 4]
            return bytes((0x83, 0, group, item)) + piece.ljust(4, b"\0")
        if command == build.CMD_SET and (group, item) == build.PARAM_FW_INSTALL:
            self.install_at = self.clock.now
            self.state = 4
            return bytes((0x82, 0, group, item))
        return bytes((data[0] | 0x80, 3, group, item))


class Bus:
    """!
    @brief  Simulated bus with one adapter and the device. While the device is
            silent, sent frames are queued (nobody acknowledges them); with a
            full queue send() raises CanOperationError as a real adapter does.
            When the device answers again it first works off the queue.
    """

    QUEUE = 3

    def __init__(self, clock: Clock, device: Device):
        """!
        @brief  Set up the bus.
        @param  clock   Simulated clock.
        @param  device  Simulated device.
        @return None
        """
        self.clock = clock
        self.device = device
        self.pending = []
        self.inbox = []
        self.refused = 0
        self.flushed = 0

    def send(self, msg, timeout=None) -> None:
        """!
        @brief  Send a frame.
        @param  msg      Frame.
        @param  timeout  Not used.
        @return None
        """
        if self.device.phase() == "silent":
            if len(self.pending) >= self.QUEUE:
                self.refused += 1
                # A real adapter driver also logs its error state.
                logging.getLogger("can.pcan").warning("Bus error: an error counter reached the 'heavy'/'warning' limit")
                raise can.CanOperationError("transmit queue full (no acknowledge)")
            self.pending.append(bytes(msg.data))
            return
        for data in self.pending + [bytes(msg.data)]:
            reply = self.device.answer(data)
            if reply is not None:
                self.inbox.append(can.Message(arbitration_id=RESPONSE_ID, data=reply, is_extended_id=False))
        self.pending = []

    def recv(self, timeout=None):
        """!
        @brief  Receive a frame.
        @param  timeout  Longest wait in seconds.
        @return Frame or None.
        """
        if self.inbox:
            self.clock.now += 0.002
            return self.inbox.pop(0)
        self.clock.now += timeout or 0.0
        return None

    def flush_tx_buffer(self) -> None:
        """!
        @brief  Drop the queued frames.
        @param  None
        @return None
        """
        self.flushed += 1
        self.pending = []


fails = 0


def check(name: str, condition: bool) -> None:
    """!
    @brief  Print the result of a check and count a failure.
    @param  name       Name of the check.
    @param  condition  Result.
    @return None
    """
    global fails
    print(("PASS " if condition else "FAIL ") + name)
    if not condition:
        fails += 1


def run(outcome: str, json_lines: bool = False, **device_args):
    """!
    @brief  Run can_install() against a simulated device, with the output of
            the script collected.
    @param  outcome      See Device.
    @param  json_lines   True for the output of --json.
    @param  device_args  Further arguments of Device.
    @return (error text or None, bus, output text).
    """
    clock = Clock()
    build.time.monotonic = clock.monotonic
    build.time.sleep = clock.sleep
    output = io.StringIO()
    build.REPORT = build.Reporter(json_lines=json_lines, stream=output)
    driver_log = logging.getLogger("can")
    driver_log.handlers = [build.DriverLog()]
    driver_log.setLevel(logging.INFO)
    driver_log.propagate = False
    device = Device(clock, outcome, **device_args)
    bus = Bus(clock, device)
    try:
        build.can_install(build.CanLink(bus, NODE, False), "1.0.1")
        return None, bus, output.getvalue()
    except build.BuildError as error:
        return str(error), bus, output.getvalue()


def main() -> int:
    """!
    @brief  Run the checks.
    @param  None
    @return Number of failed checks.
    """
    error, bus, text = run("ok")
    check("restart without an answer is no error", error is None)
    check("full transmit queue during the restart was handled", bus.refused > 0 and bus.flushed > 0)
    lines = text.splitlines()
    layout = [re.match(r"^\[\s*\d+\.\d\] (\S+)\s+(\S+)\s", line) for line in lines]
    check("text: one line per step, in the layout [time] phase event",
          all(layout) and [list(m.groups()) for m in layout] ==
          [["install", "check"], ["install", "restart"], ["install", "done"]])
    done = dict(field.split("=", 1) for field in shlex.split(lines[-1].split("  ")[-1]))
    check("text: driver warnings during the restart counted, not shown",
          "Bus error" not in text and int(done["bus_warnings"]) == bus.refused and done["version"] == "1.0.1")

    error, bus, _ = run("ok", copy_s=60.0)
    check("long copy by the bootloader is no error", error is None)

    error, _, _ = run("check")
    check("failed check of the image is reported", error is not None and "image checksum error" in error)

    error, _, _ = run("old")
    check("old firmware after the restart is reported", error is not None and "1.0.0" in error and
          "bootloader did not install" in error)

    error, _, _ = run("ok", copy_s=500.0)
    check("device that does not come back is reported", error is not None and "did not answer again" in error)

    error, bus, text = run("ok", json_lines=True)
    records = [json.loads(line) for line in text.splitlines()]
    check("json: every line is one object with time, phase, event, level, message",
          error is None and all({"time", "phase", "event", "level", "message"} <= set(r) for r in records))
    steps = [(r["phase"], r["event"]) for r in records if r["phase"] != "can"]
    check("json: steps of the installation in order",
          steps == [("install", "check"), ("install", "restart"), ("install", "done")])
    drivers = [r for r in records if r["event"] == "driver"]
    check("json: driver warnings during the restart written, marked as expected",
          len(drivers) == bus.refused and all(r["expected"] and r["level"] == "warn" for r in drivers))
    check("json: done carries version and counted warnings",
          records[-1]["version"] == "1.0.1" and records[-1]["bus_warnings"] == bus.refused)

    output = io.StringIO()
    report = build.Reporter(stream=output)
    report.result(False, command="flash", via="can", error='the device did not "answer" in time')
    fields = shlex.split(output.getvalue())
    check("RESULT line can be split with shlex", fields[:2] == ["RESULT", "FAIL"] and
          fields[-1] == 'error=the device did not "answer" in time')
    output = io.StringIO()
    build.Reporter(json_lines=True, stream=output).result(True, command="flash", version="1.0.2")
    result = json.loads(output.getvalue())
    check("json: result object", result["event"] == "result" and result["ok"] is True and result["version"] == "1.0.2")

    print(f"{fails} failed")
    return fails


if __name__ == "__main__":
    sys.exit(main())
