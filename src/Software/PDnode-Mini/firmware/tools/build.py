#!/usr/bin/env python3
"""!
@file    build.py
@brief   Build the PDNode-Mini firmware and program it into the device.

Commands:
    build              configure when needed and build
    clean-build        delete the build directory, configure and build
    flash              program the output of the last build
    clean-build-flash  clean build, then program

The firmware is programmed through SWD unless --via can is given.

    SWD  A HEX file is written into the MCU flash with pyOCD and the MCU is
         reset. SWD programming does not use the external flash.
         --image production (default) writes PDNMINI_Production_v<version>.hex:
         bootloader, application and test firmware. --image application,
         --image bootloader and --image test write one partition. After
         production and application the application partition is read back
         and compared with the binary of the build.
         Needs "pip install pyocd" and, once, the device support pack:
         "python -m pyocd pack install STM32C5A3VGT6". Any CMSIS-DAP probe
         that pyOCD lists can be used; the connection was checked with an
         Atmel-ICE (SAM port, SWD).
    CAN  The update image PDNMINI_Firmware_v<version>.bin is sent to the
         running firmware (docs/07-can-protocol.md, section 4), which stores
         and checks it, installs it and restarts. While the device restarts
         and the bootloader copies the image, it does not answer and does not
         acknowledge frames; this is expected and not an error. The script
         waits up to 180 s for the device to answer again and then compares
         the firmware version. Needs "pip install
         python-can" and a CAN adapter supported by python-can. Without
         --can-interface and --can-channel the default configuration of
         python-can is used.

The build uses the CMake presets of the STM32CubeMX2 export
(PDnode-Mini_cmake/CMakePresets.json). cmake and ninja are taken from PATH.

The script runs in the Python virtual environment of the project, by default
~/.venvs/pdnode (another one with PDNODE_VENV). When it is started with another
Python, it starts itself again with the Python of that environment, with the
environment activated (VIRTUAL_ENV set, its bin or Scripts directory first in
PATH), so ninja, pyOCD and python-can installed there are found. When the
environment does not exist, the script runs with the Python that started it.
arm-none-eabi-gcc is taken from the STM32Cube bundle directory
(CUBE_BUNDLE_PATH, otherwise %LOCALAPPDATA%/stm32cube/bundles) in the version
the preset names; when that is not installed, from PATH.

Only the release configuration is built. It keeps the debug information in
the ELF files, and the flash partitions are sized for it.

Version, file names, CAN identifiers and the flash addresses are read from
firmware/CONFIG.h.

Output: one line per step, "[time] phase event message key=value ...", with
the seconds since the start, and a last line "RESULT OK key=value ..." or
"RESULT FAIL error=..."; values with spaces are in double quotes, so the line
can be split with shlex. On a terminal the transfer shows a progress bar,
otherwise one line per 10 %. Messages of the CAN driver (python-can logging)
are shown as their own lines; warnings while the device restarts (no node
acknowledges) are expected and only counted. --verbose shows every driver
message. --json writes one JSON object per line instead, with the members
time, phase, event, level, message and the values of the step; the last
object has event "result" and ok true or false. The output of cmake and
pyOCD then goes to stderr, so stdout holds only JSON.

Usage:
    python build.py build
    python build.py clean-build
    python build.py flash --probe <serial number>
    python build.py clean-build-flash
    python build.py flash --via can --can-interface pcan --can-channel PCAN_USBBUS1
    python build.py flash --via can --can-interface pcan --can-channel PCAN_USBBUS1 --json

Exit code 0 on success, 1 on failure.
"""

import argparse
import json
import logging
import os
import re
import shutil
import struct
import subprocess
import sys
import time
from pathlib import Path

FIRMWARE = Path(__file__).resolve().parent.parent
PROJECT = FIRMWARE.parent / "PDnode-Mini_cmake"
CONFIG = FIRMWARE / "CONFIG.h"
PRESETS = {"release": "release_GCC_STM32C5A3VGT6"}
GCC = "arm-none-eabi-gcc"

# CAN protocol, docs/07-can-protocol.md.
CMD_GET = 0x01
CMD_SET = 0x02
CMD_GET_TEXT = 0x03
CMD_FW_BEGIN = 0x10
CMD_FW_DATA = 0x11
CMD_FW_END = 0x12
CMD_FW_ABORT = 0x13
FW_DATA_CLASSIC = 5
FW_DATA_FD = 61
FW_RESULT_SEQUENCE = 11
FD_LENGTHS = (8, 12, 16, 20, 24, 32, 48, 64)
# Parameters (group, item), docs/parameter-reference.md.
PARAM_FW_VERSION = (1, 4)
PARAM_UPTIME = (1, 6)
PARAM_FW_STATE = (9, 1)
PARAM_FW_RESULT = (9, 3)
PARAM_FW_INSTALL = (9, 8)
# Texts of fw_result_t, services/fw_update/fw_store.h.
FW_RESULTS = (
    "ok", "busy", "invalid argument", "invalid image size", "external flash error", "invalid image header",
    "image checksum error", "installation request could not be stored", "MCU flash erase or program error",
    "MCU flash verification failed", "bootloader did not install the image", "not allowed in this state",
)
IMAGE_HEADER_SIZE = 64
IMAGE_VERSION_OFFSET = 16
# Commands of the parameter access; their responses repeat group and item.
PARAM_COMMANDS = (0x01, 0x02, 0x03, 0x04)
# Longest time from the installation command to the new firmware answering:
# check of the image, restart, copy by the bootloader, start.
INSTALL_TIMEOUT_S = 180.0


class BuildError(Exception):
    """!
    @brief  Failure of a build or programming step; the text is shown to the
            user.
    """


def text_value(value) -> str:
    """!
    @brief  Value of a key=value field of a text line.
    @param  value  Value.
    @return Text; "yes"/"no" for booleans, one decimal for floats, double
            quotes around a text with spaces or quotes.
    """
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, float):
        return f"{value:.1f}"
    text = str(value)
    if text == "" or any(c in text for c in " \t\"'="):
        return json.dumps(text)
    return text


class Reporter:
    """!
    @brief  Output of the script: one line per step, either readable text or
            one JSON object per line (--json). See the description of the file.
    """

    BAR = 24

    def __init__(self, json_lines: bool = False, verbose: bool = False, stream=None):
        """!
        @brief  Set up the output.
        @param  json_lines  True for JSON lines.
        @param  verbose     True shows every message of the CAN driver.
        @param  stream      Output stream; default sys.stdout.
        @return None
        """
        self.json = json_lines
        self.verbose = verbose
        self.stream = stream if stream is not None else sys.stdout
        self.tty = (not json_lines) and hasattr(self.stream, "isatty") and self.stream.isatty()
        self.started = time.monotonic()
        self.open_line = False
        self.steps = {}
        self.restarting = False
        self.restart_warnings = 0
        self.driver_seen = {}

    def elapsed(self) -> float:
        """!
        @brief  Seconds since the start of the script.
        @param  None
        @return Seconds.
        """
        return time.monotonic() - self.started

    def close_line(self) -> None:
        """!
        @brief  End a progress line that is still open on the terminal.
        @param  None
        @return None
        """
        if self.open_line:
            self.stream.write("\n")
            self.open_line = False

    def line(self, phase: str, event: str, message: str = "", level: str = "info", **fields) -> str:
        """!
        @brief  Format one step as a text line.
        @param  phase    Phase: build, swd, can, transfer, install.
        @param  event    Step within the phase.
        @param  message  Text for the reader.
        @param  level    info, warn or error.
        @param  fields   Values of the step.
        @return Line without line end.
        """
        marker = {"warn": "WARN ", "error": "ERROR "}.get(level, "")
        text = f"[{self.elapsed():7.1f}] {phase:<9}{event:<10}{marker}{message}"
        values = " ".join(f"{key}={text_value(value)}" for key, value in fields.items() if value is not None)
        return text + ("  " + values if values else "")

    def event(self, phase: str, event: str, message: str = "", level: str = "info", **fields) -> None:
        """!
        @brief  Report one step.
        @param  phase    Phase: build, swd, can, transfer, install.
        @param  event    Step within the phase.
        @param  message  Text for the reader.
        @param  level    info, warn or error.
        @param  fields   Values of the step (numbers, texts, booleans).
        @return None
        """
        if self.json:
            record = {"time": round(self.elapsed(), 3), "phase": phase, "event": event, "level": level,
                      "message": message}
            record.update({key: value for key, value in fields.items() if value is not None})
            self.stream.write(json.dumps(record) + "\n")
        else:
            self.close_line()
            self.stream.write(self.line(phase, event, message, level, **fields) + "\n")
        self.stream.flush()

    def progress(self, phase: str, percent: int, message: str = "", **fields) -> None:
        """!
        @brief  Report the progress of a long step: a bar that is redrawn on a
                terminal, otherwise one "progress" step per 10 %.
        @param  phase    Phase.
        @param  percent  0..100.
        @param  message  Text for the reader.
        @param  fields   Values of the step.
        @return None
        """
        if self.tty:
            filled = self.BAR * percent // 100
            bar = "[" + "#" * filled + "." * (self.BAR - filled) + f"] {percent:3d} %"
            self.stream.write("\r" + self.line(phase, "progress", f"{bar}  {message}".rstrip(), **fields))
            self.open_line = True
            self.stream.flush()
            return
        step = percent // 10
        if self.steps.get(phase) != step:
            self.steps[phase] = step
            self.event(phase, "progress", message, percent=percent, **fields)

    def waiting(self, phase: str, message: str, seconds: float) -> None:
        """!
        @brief  Show that the script waits; only on a terminal, redrawn in place.
        @param  phase    Phase.
        @param  message  What the script waits for.
        @param  seconds  Time waited so far.
        @return None
        """
        if self.tty:
            self.stream.write("\r" + self.line(phase, "waiting", f"{message}  {seconds:.0f} s"))
            self.open_line = True
            self.stream.flush()

    def driver(self, record: logging.LogRecord) -> None:
        """!
        @brief  Report a message of the CAN driver (python-can logging). While
                the device restarts, warnings are expected (no node
                acknowledges) and only counted. A message that repeats is
                shown once. Messages below warning level and repeated ones are
                shown with --verbose only; in JSON every message is written.
        @param  record  Log record.
        @return None
        """
        text = record.getMessage().strip()
        level = "error" if record.levelno >= logging.ERROR else "warn" if record.levelno >= logging.WARNING else "info"
        expected = self.restarting and level == "warn"
        if expected:
            self.restart_warnings += 1
        count = self.driver_seen.get(text, 0) + 1
        self.driver_seen[text] = count
        if self.json:
            self.event("can", "driver", text, level, logger=record.name, expected=expected, count=count)
            return
        if self.verbose or (level == "error") or (level == "warn" and not expected and count == 1):
            self.event("can", "driver", text, level, expected=expected if expected else None)

    def result(self, ok: bool, **fields) -> None:
        """!
        @brief  Report the result of the script; always the last output.
        @param  ok      True on success.
        @param  fields  Values: command, version, seconds, error, ...
        @return None
        """
        fields = {key: value for key, value in fields.items() if value is not None}
        if self.json:
            record = {"time": round(self.elapsed(), 3), "phase": "result", "event": "result",
                      "level": "info" if ok else "error", "ok": ok}
            record.update(fields)
            self.stream.write(json.dumps(record) + "\n")
        else:
            self.close_line()
            values = " ".join(f"{key}={text_value(value)}" for key, value in fields.items())
            self.stream.write(f"RESULT {'OK' if ok else 'FAIL'}" + (" " + values if values else "") + "\n")
        self.stream.flush()


class DriverLog(logging.Handler):
    """!
    @brief  Hands the log records of python-can to the reporter, so they do
            not interrupt its lines.
    """

    def emit(self, record: logging.LogRecord) -> None:
        """!
        @brief  Report one record.
        @param  record  Log record.
        @return None
        """
        REPORT.driver(record)


# Output of the script; main() replaces it according to the command line.
REPORT = Reporter()


def config_value(name: str) -> str:
    """!
    @brief  Read a #define from firmware/CONFIG.h.
    @param  name  Name of the macro.
    @return Value as written in the file: the content of a string literal,
            or the first word behind the name. BuildError when the macro is
            missing.
    """
    text = CONFIG.read_text(encoding="ascii")
    match = re.search(r"^[ \t]*#define[ \t]+" + name + r"[ \t]+(\"[^\"]*\"|\S+)", text, re.MULTILINE)
    if match is None:
        raise BuildError(f"{name} not found in {CONFIG}")
    return match.group(1).strip('"')


def config_number(name: str) -> int:
    """!
    @brief  Read a #define from firmware/CONFIG.h that is an integer constant.
    @param  name  Name of the macro.
    @return Value; the suffixes U and L are ignored.
    """
    return int(config_value(name).rstrip("uUlL"), 0)


def firmware_version() -> tuple:
    """!
    @brief  Read the firmware version from firmware/CONFIG.h.
    @param  None
    @return Tuple (major, minor, patch).
    """
    return tuple(config_number("CFG_FW_VERSION_" + part) for part in ("MAJOR", "MINOR", "PATCH"))


def output_base() -> str:
    """!
    @brief  Name of the output files without extension:
            CFG_FWUP_USB_FILE_NAME with the '*' replaced by the version
            digits, for example PDNMINI_Firmware_v100.
    @param  None
    @return File name without extension.
    """
    major, minor, patch = firmware_version()
    return Path(config_value("CFG_FWUP_USB_FILE_NAME").replace("*", f"{major}{minor}{patch}")).stem


def production_file() -> str:
    """!
    @brief  Name of the HEX file with bootloader, application and test
            firmware, for example PDNMINI_Production_v100.hex.
    @param  None
    @return File name.
    """
    major, minor, patch = firmware_version()
    return f"PDNMINI_Production_v{major}{minor}{patch}.hex"


def partition_base(image: str) -> str:
    """!
    @brief  Versioned artifact base name for a firmware partition.
    @param  image  application, bootloader or test.
    @return File name without extension.
    """
    if image == "application":
        return output_base()
    version = "".join(str(part) for part in firmware_version())
    role = {"bootloader": "Bootloader", "test": "TestFirmware"}[image]
    return f"PDNMINI_{role}_v{version}"


def build_dir(config: str) -> Path:
    """!
    @brief  Build directory of a configuration.
    @param  config  Build configuration, a key of PRESETS.
    @return PDnode-Mini_cmake/build/PDNMINI_v<version>_<configuration>.
    """
    version = "".join(str(part) for part in firmware_version())
    return PROJECT / "build" / f"PDNMINI_v{version}_{config}"


def toolchain_version(config: str) -> str:
    """!
    @brief  Version of the GNU toolchain a configuration is built with, taken
            from the name of the toolchain file in CMakePresets.json
            (GCC.<version>.cmake).
    @param  config  Build configuration, a key of PRESETS.
    @return Version, for example "14.3.1"; empty when the preset names no
            such file.
    """
    presets = json.loads((PROJECT / "CMakePresets.json").read_text(encoding="utf-8"))
    for preset in presets.get("configurePresets", []):
        if preset.get("name") == PRESETS[config]:
            name = preset.get("cacheVariables", {}).get("TOOLCHAIN_FILE", "")
            if name.startswith("GCC.") and name.endswith(".cmake"):
                return name[len("GCC."):-len(".cmake")]
    return ""


def tool_environment(config: str) -> dict:
    """!
    @brief  Environment for cmake. The toolchain of the STM32Cube bundle
            directory whose version the preset names is put in front of PATH;
            when it is not installed, the arm-none-eabi-gcc found in PATH is
            used. BuildError when cmake, ninja or the compiler is missing.
    @param  config  Build configuration, a key of PRESETS.
    @return Environment for subprocess.run().
    """
    env = dict(os.environ)
    for tool in ("cmake", "ninja"):
        if shutil.which(tool) is None:
            raise BuildError(f"{tool} not found in PATH")
    version = toolchain_version(config)
    bundles = os.environ.get("CUBE_BUNDLE_PATH")
    if bundles is None and "LOCALAPPDATA" in os.environ:
        bundles = str(Path(os.environ["LOCALAPPDATA"]) / "stm32cube" / "bundles")
    found = sorted(Path(bundles).glob(f"gnu-tools-for-stm32/{version}*/bin")) if bundles and version else []
    found = [path for path in found if shutil.which(GCC, path=str(path)) is not None]
    if found:
        env["PATH"] = str(found[-1]) + os.pathsep + env["PATH"]
    compiler = shutil.which(GCC, path=env["PATH"])
    if compiler is None:
        raise BuildError(f"{GCC} not found in the STM32Cube bundle directory or in PATH")
    REPORT.event("build", "compiler", compiler)
    return env


def run(arguments: list, env: dict) -> None:
    """!
    @brief  Run a command in the project directory and show its output.
            BuildError when it ends with an error.
    @param  arguments  Program and arguments.
    @param  env        Environment of the process.
    @return None
    """
    REPORT.event("build", "run", " ".join(str(argument) for argument in arguments))
    REPORT.close_line()
    # With JSON output stdout carries only the JSON lines.
    output = sys.stderr if REPORT.json else None
    if subprocess.run(arguments, cwd=PROJECT, env=env, check=False, stdout=output).returncode != 0:
        raise BuildError(f"{arguments[0]} failed")


def build(config: str, clean: bool) -> None:
    """!
    @brief  Build the firmware. The build directory is configured when it
            does not exist yet; with clean it is deleted first.
    @param  config  Build configuration, a key of PRESETS.
    @param  clean   True for a clean build.
    @return None
    """
    env = tool_environment(config)
    directory = build_dir(config)
    if clean and directory.is_dir():
        if directory.resolve().parent != (PROJECT / "build").resolve():
            raise BuildError(f"refusing to clean outside the project build directory: {directory}")
        REPORT.event("build", "clean", str(directory))
        shutil.rmtree(directory)
    if not (directory / "build.ninja").is_file():
        run(["cmake", "--preset", PRESETS[config], "-B", str(directory)], env)
    run(["cmake", "--build", str(directory)], env)
    base = output_base()
    for name in (base + ".hex", base + ".bin", production_file(),
                 partition_base("bootloader") + ".hex", partition_base("test") + ".hex"):
        path = directory / name
        if not path.is_file():
            raise BuildError(f"{path} was not created")
        REPORT.event("build", "output", name, size=path.stat().st_size)
    REPORT.event("build", "done", str(directory), version=".".join(str(part) for part in firmware_version()))


def output_file(config: str, name: str) -> Path:
    """!
    @brief  Path of a file of the last build. BuildError when it is missing.
    @param  config  Build configuration, a key of PRESETS.
    @param  name    File name in the build directory.
    @return Path of the file.
    """
    path = build_dir(config) / name
    if not path.is_file():
        raise BuildError(f"{path} not found; build the firmware first")
    return path


def swd_session(args: argparse.Namespace, connect_helper):
    """!
    @brief  Open a pyOCD session with the debug probe. BuildError when no
            probe is found or more than one is connected and none selected.
    @param  args            Command line: probe, target, frequency, connect.
    @param  connect_helper  pyocd.core.helpers.ConnectHelper.
    @return pyOCD session, to be used in a with statement.
    """
    probes = connect_helper.get_all_connected_probes(blocking=False)
    if not args.probe and len(probes) != 1:
        raise BuildError(f"found {len(probes)} debug probes; select one with --probe")
    session = connect_helper.session_with_chosen_probe(
        unique_id=args.probe or probes[0].unique_id, blocking=False, return_first=False,
        target_override=args.target, frequency=args.frequency, connect_mode=args.connect,
        options={"dap_protocol": "swd", "resume_on_disconnect": True})
    if session is None:
        raise BuildError("debug probe not found")
    return session


def flash_swd(args: argparse.Namespace) -> None:
    """!
    @brief  Program a HEX file into the MCU flash through SWD, compare the
            application partition with the raw binary of the same build and
            reset the MCU.
    @param  args  Command line: config, image, probe, target, frequency,
                  connect.
    @return None
    """
    try:
        from pyocd.core.helpers import ConnectHelper
        from pyocd.flash.file_programmer import FileProgrammer
    except ImportError as error:
        raise BuildError("pyOCD is not installed: pip install pyocd, then "
                         "python -m pyocd pack install STM32C5A3VGT6") from error

    if args.image == "production":
        name = production_file()
    else:
        name = partition_base(args.image) + ".hex"
    hex_file = output_file(args.config, name)
    raw_name = output_base() + "_raw.bin"
    binary = (output_file(args.config, raw_name).read_bytes()
              if args.image in ("production", "application") else None)
    base = config_number("CFG_MCU_FLASH_BASE") + config_number("CFG_PART_APP_OFFSET")

    with swd_session(args, ConnectHelper) as session:
        target = session.target
        # Clear application interrupts before running the flash algorithm in
        # RAM. Attaching to a running HAL time base can otherwise interrupt
        # FLM Init and leave it in the application's HardFault handler.
        target.reset_and_halt()
        REPORT.event("swd", "program", hex_file.name, probe=args.probe)
        FileProgrammer(session, chip_erase="sector", smart_flash=True).program(str(hex_file))
        if args.image in ("production", "application"):
            target.halt()
            for offset in range(0, len(binary), 4096):
                expected = binary[offset:offset + 4096]
                if bytes(target.read_memory_block8(base + offset, len(expected))) != expected:
                    raise BuildError(f"flash differs from {raw_name} at 0x{base + offset:08X}")
            REPORT.event("swd", "verify", "application partition matches the build", size=len(binary))
        target.reset()
        REPORT.event("swd", "reset", "the MCU starts")


def pad_frame(data: bytes, fd: bool) -> bytes:
    """!
    @brief  Fill a request with zero bytes to a length a frame can have.
    @param  data  Request.
    @param  fd    True for a CAN FD frame.
    @return Request of 8 bytes at most in a Classic frame, of the next CAN FD
            length otherwise.
    """
    if not fd or len(data) <= 8:
        return data
    return data.ljust(next(length for length in FD_LENGTHS if length >= len(data)), bytes(1))


class CanLink:
    """!
    @brief  Request and response exchange with one PDNode-Mini on a CAN bus.
    """

    def __init__(self, bus, node: int, fd: bool):
        """!
        @brief  Store the bus and calculate the identifiers of the node.
        @param  bus   python-can bus.
        @param  node  Node address 1..127 of the device.
        @param  fd    True to send CAN FD frames with bit-rate switching.
        @return None
        """
        self.bus = bus
        self.fd = fd
        self.request_id = config_number("CFG_CAN_ID_REQUEST_BASE") + node
        self.response_id = config_number("CFG_CAN_ID_RESPONSE_BASE") + node

    def drain(self) -> None:
        """!
        @brief  Discard the frames received so far. A response that arrives
                after its request was given up (for example while the device
                starts again and works off requests the adapter kept
                repeating) must not be taken as the response to a later
                request.
        @param  None
        @return None
        """
        import can

        try:
            while self.bus.recv(0) is not None:
                pass
        except can.CanError:
            pass

    def discard_pending(self) -> None:
        """!
        @brief  Drop the requests the adapter still tries to send. While the
                device does not take part in the bus (it restarts), nobody
                acknowledges a frame; the adapter repeats it and queues the
                following ones until its transmit queue is full.
        @param  None
        @return None
        """
        import can

        try:
            self.bus.flush_tx_buffer()
        except (NotImplementedError, can.CanError):
            pass

    def request(self, data: bytes, timeout: float):
        """!
        @brief  Send a request and wait for its response. A request that the
                adapter cannot send (transmit queue full, error state of the
                adapter because no node acknowledges) and a failed receive
                count as "no response", like a missing answer.
        @param  data     Request, first byte = command.
        @param  timeout  Longest wait in seconds.
        @return Data of the response, or None when none arrived in time.
        """
        import can

        self.drain()
        deadline = time.monotonic() + timeout
        try:
            self.bus.send(can.Message(arbitration_id=self.request_id, data=pad_frame(data, self.fd),
                                      is_extended_id=False, is_fd=self.fd, bitrate_switch=self.fd),
                          timeout=min(timeout, 0.5))
        except can.CanError:
            self.discard_pending()
            time.sleep(max(0.0, min(deadline - time.monotonic(), 0.2)))
            return None
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return None
            try:
                reply = self.bus.recv(remaining)
            except can.CanError:
                return None
            if reply is None:
                return None
            if (reply.arbitration_id != self.response_id or reply.is_extended_id or reply.is_error_frame or
                    len(reply.data) < 4 or reply.data[0] != (data[0] | 0x80)):
                continue
            if data[0] in PARAM_COMMANDS and bytes(reply.data[2:4]) != bytes(data[1:3]):
                # Response to another parameter: an older request.
                continue
            return bytes(reply.data)

    def get(self, param: tuple):
        """!
        @brief  Read a numeric parameter.
        @param  param  (group, item).
        @return Value, or None when the device did not answer or the value is
                not available.
        """
        reply = self.request(bytes((CMD_GET, param[0], param[1], 0)), 0.5)
        if reply is None or reply[1] != 0 or len(reply) < 8:
            return None
        return struct.unpack_from("<I", reply, 4)[0]

    def get_text(self, param: tuple):
        """!
        @brief  Read a text parameter piece by piece.
        @param  param  (group, item).
        @return Text, or None when the device did not answer.
        """
        text = b""
        while True:
            reply = self.request(bytes((CMD_GET_TEXT, param[0], param[1], 0, len(text))), 0.5)
            if reply is None or reply[1] != 0:
                return None
            piece = reply[4:].split(bytes(1))[0]
            text += piece
            # A piece that does not fill its frame ends the text.
            if len(piece) < (60 if len(reply) > 8 else 4):
                return text.decode("ascii", errors="replace")

    def firmware_command(self, data: bytes, timeout: float = 5.0) -> tuple:
        """!
        @brief  Send a firmware transfer command; it is repeated twice when
                no response arrives. BuildError when the device stays silent.
        @param  data     Request.
        @param  timeout  Longest wait for one response in seconds.
        @return Tuple (result code, expected sequence number, bytes accepted).
        """
        for _ in range(3):
            reply = self.request(data, timeout)
            if reply is not None and len(reply) >= 8:
                return reply[1], reply[2], struct.unpack_from("<I", reply, 4)[0]
        raise BuildError("no response from the device on the CAN bus")


def result_text(code: int) -> str:
    """!
    @brief  Text of a firmware result code.
    @param  code  Result code of the device.
    @return Text with the number.
    """
    return f"{FW_RESULTS[code] if code < len(FW_RESULTS) else 'unknown'} (result {code})"


def can_transfer(link: CanLink, image: bytes) -> None:
    """!
    @brief  Send an update image into the download slot of the device and
            have it checked there. BuildError when the device rejects it.
    @param  link   Connection to the device.
    @param  image  Content of the update image file.
    @return None
    """
    step = FW_DATA_FD if link.fd else FW_DATA_CLASSIC
    started = time.monotonic()
    REPORT.event("transfer", "start", "the device prepares the download slot", size=len(image))
    result, _, _ = link.firmware_command(bytes((CMD_FW_BEGIN, 0, 0, 0)) + struct.pack("<I", len(image)))
    if result != 0:
        raise BuildError("transfer not started: " + result_text(result))

    offset = 0
    sequence = 0
    repeats = 0
    REPORT.progress("transfer", 0, size=len(image))
    while offset < len(image):
        chunk = image[offset:offset + step]
        result, expected, accepted = link.firmware_command(bytes((CMD_FW_DATA, sequence, len(chunk))) + chunk)
        following = (sequence + 1) & 0xFF
        if result == 0 or (result == FW_RESULT_SEQUENCE and expected == following and accepted == offset + len(chunk)):
            # Accepted now, or accepted before and only the response was lost.
            offset += len(chunk)
            sequence = following
            repeats = 0
        elif result == FW_RESULT_SEQUENCE and expected == sequence and repeats < 3:
            repeats += 1
        else:
            link.request(bytes((CMD_FW_ABORT, 0, 0, 0)), 1.0)
            raise BuildError(f"transfer failed at byte {offset}: " + result_text(result))
        REPORT.progress("transfer", 100 * offset // len(image), size=len(image))

    sent_s = time.monotonic() - started
    REPORT.event("transfer", "sent", "the device checks the stored image", size=len(image), seconds=sent_s,
                 rate_kib_s=len(image) / 1024 / max(sent_s, 0.001))
    result, _, _ = link.firmware_command(bytes((CMD_FW_END, 0, 0, 0)), 30.0)
    if result != 0:
        raise BuildError("image rejected: " + result_text(result))
    REPORT.event("transfer", "done", "image stored and checked", seconds=time.monotonic() - started)


def read_version(link: CanLink):
    """!
    @brief  Read the firmware version of a device that has just started; a
            missing answer is repeated.
    @param  link  Connection to the device.
    @return Version text, or None when the device did not answer.
    """
    for _ in range(5):
        running = link.get_text(PARAM_FW_VERSION)
        if running is not None:
            return running
        time.sleep(0.5)
    return None


def can_install(link: CanLink, version: str) -> None:
    """!
    @brief  Install the image of the download slot and wait until the device
            has restarted with the new firmware.

    The device first checks the image and answers meanwhile. Then it restarts,
    and the bootloader copies the image; during that time the device does not
    take part in the bus and nothing answers. This is the normal course and is
    only reported once. The restart is recognised by the uptime of the device,
    which is then shorter than the time since the installation command; a
    single missing answer is not taken as a restart.

    BuildError when the device refuses the installation, reports a failed
    check, runs another version after the restart, or does not answer again
    within INSTALL_TIMEOUT_S.
    @param  link     Connection to the device.
    @param  version  Version of the image as "major.minor.patch".
    @return None
    """
    before = link.get(PARAM_UPTIME)
    started = time.monotonic()
    # Download slot 0: fw.install takes the slot number + 1.
    reply = link.request(bytes((CMD_SET, PARAM_FW_INSTALL[0], PARAM_FW_INSTALL[1], 0)) + struct.pack("<I", 1), 2.0)
    if reply is None:
        raise BuildError("no response from the device on the CAN bus")
    if reply[1] != 0:
        raise BuildError(f"installation not accepted (status {reply[1]})")
    REPORT.event("install", "check", "the device checks the image before the restart")

    # From now on the device may leave the bus at any time: warnings of the
    # driver are expected until it answers again after the restart.
    REPORT.restart_warnings = 0
    REPORT.restarting = True
    try:
        wait_for_restart(link, version, before, started)
    finally:
        REPORT.restarting = False


def wait_for_restart(link: CanLink, version: str, before, started: float) -> None:
    """!
    @brief  Second part of can_install(): wait until the device runs again and
            compare its firmware version.
    @param  link     Connection to the device.
    @param  version  Version of the image as "major.minor.patch".
    @param  before   Uptime of the device before the installation, or None.
    @param  started  time.monotonic() of the installation command.
    @return None
    """
    silent = False
    while time.monotonic() - started < INSTALL_TIMEOUT_S:
        time.sleep(1.0)
        uptime = link.get(PARAM_UPTIME)
        elapsed = time.monotonic() - started
        if uptime is None:
            if not silent:
                silent = True
                REPORT.event("install", "restart",
                             "the device restarts and the bootloader copies the image; no answers meanwhile (expected)")
            REPORT.waiting("install", "waiting for the device", elapsed)
            continue
        if before is not None:
            restarted = uptime + 5 < before + elapsed
        else:
            restarted = silent and uptime <= elapsed
        if restarted:
            REPORT.restarting = False
            running = read_version(link)
            if running is None:
                raise BuildError("the device answers again, but its firmware version could not be read")
            if running != version:
                result = link.get(PARAM_FW_RESULT)
                reason = "" if result in (None, 0) else ": " + result_text(result)
                raise BuildError(f"the device restarted with firmware {running}, expected {version}{reason}")
            REPORT.event("install", "done", f"the device runs firmware {running}", version=running,
                         seconds=elapsed, bus_warnings=REPORT.restart_warnings)
            return
        if silent:
            # Answers again without a restart: a lost response, not the restart.
            silent = False
        result = link.get(PARAM_FW_RESULT)
        if link.get(PARAM_FW_STATE) == 0 and result not in (None, 0):
            raise BuildError("installation failed: " + result_text(result))
    if silent:
        raise BuildError(f"the device did not answer again within {INSTALL_TIMEOUT_S:.0f} s after the restart")
    raise BuildError(f"the device did not restart within {INSTALL_TIMEOUT_S:.0f} s")


def flash_can(args: argparse.Namespace) -> str:
    """!
    @brief  Send the update image to the device over CAN and install it.
    @param  args  Command line: config, can_interface, can_channel,
                  can_bitrate, can_data_bitrate, can_fd, can_node, no_install.
    @return Version of the image.
    """
    try:
        import can
    except ImportError as error:
        raise BuildError("python-can is not installed: pip install python-can") from error

    image_file = output_file(args.config, output_base() + ".bin")
    image = image_file.read_bytes()
    if len(image) <= IMAGE_HEADER_SIZE:
        raise BuildError(f"{image_file} is not an update image")
    packed = struct.unpack_from("<I", image, IMAGE_VERSION_OFFSET)[0]
    version = f"{(packed >> 16) & 0xFF}.{(packed >> 8) & 0xFF}.{packed & 0xFF}"
    node = args.can_node if args.can_node is not None else config_number("CFG_CAN_NODE_ID_DEFAULT")

    options = {"bitrate": args.can_bitrate}
    if args.can_interface:
        options["interface"] = args.can_interface
    if args.can_channel:
        options["channel"] = args.can_channel
    if args.can_fd:
        options["fd"] = True
        options["data_bitrate"] = args.can_data_bitrate
    # Messages of the driver become lines of the report instead of
    # interrupting them.
    driver_log = logging.getLogger("can")
    driver_log.addHandler(DriverLog())
    driver_log.setLevel(logging.DEBUG if REPORT.verbose else logging.INFO)
    driver_log.propagate = False

    REPORT.event("can", "connect", "opening the CAN adapter", interface=args.can_interface,
                 channel=args.can_channel, bitrate=args.can_bitrate,
                 data_bitrate=args.can_data_bitrate if args.can_fd else None, fd=args.can_fd, node=node)
    REPORT.event("transfer", "image", image_file.name, version=version, size=len(image))
    try:
        bus = can.Bus(**options)
    except (can.CanError, ValueError, OSError) as error:
        raise BuildError(f"the CAN adapter could not be opened: {error}") from error
    with bus:
        link = CanLink(bus, node, args.can_fd)
        can_transfer(link, image)
        if not args.no_install:
            can_install(link, version)
    return version


def main() -> int:
    """!
    @brief  Entry point: read the command line and run the command.
    @param  None
    @return Process exit code: 0 on success, 1 on failure.
    """
    parser = argparse.ArgumentParser(description="Build the PDNode-Mini firmware and program it into the device.")
    parser.add_argument("command", choices=("build", "clean-build", "flash", "clean-build-flash"))
    parser.add_argument("--config", choices=tuple(PRESETS), default="release", help="build configuration")
    parser.add_argument("--image", choices=("production", "application", "bootloader", "test"),
                        default="production", help="SWD: all three partitions, or one of them")
    parser.add_argument("--via", choices=("swd", "can"), default="swd", help="programming interface")
    swd = parser.add_argument_group("SWD")
    swd.add_argument("--probe", help="unique ID of the debug probe (needed when more than one is connected)")
    swd.add_argument("--target", default="stm32c5a3vgt6", help="pyOCD target name")
    swd.add_argument("--frequency", type=int, default=1000000, help="SWD clock in Hz")
    swd.add_argument("--connect", choices=("halt", "under-reset", "attach"), default="halt", help="connect mode")
    bus = parser.add_argument_group("CAN")
    bus.add_argument("--can-interface", help="python-can interface, for example pcan, kvaser, slcan, socketcan")
    bus.add_argument("--can-channel", help="channel of the interface")
    bus.add_argument("--can-bitrate", type=int, default=500000, help="nominal bit rate in bit/s")
    bus.add_argument("--can-fd", action="store_true", help="send CAN FD frames with bit-rate switching")
    bus.add_argument("--can-data-bitrate", type=int, default=2000000, help="data bit rate in bit/s with --can-fd")
    bus.add_argument("--can-node", type=int, help="node address of the device (default: CFG_CAN_NODE_ID_DEFAULT)")
    bus.add_argument("--no-install", action="store_true", help="only store the image in the download slot")
    output = parser.add_argument_group("output")
    output.add_argument("--json", action="store_true", help="one JSON object per line on stdout (for test tools)")
    output.add_argument("--verbose", action="store_true", help="show every message of the CAN driver")
    args = parser.parse_args()

    global REPORT
    REPORT = Reporter(json_lines=args.json, verbose=args.verbose)
    via = args.via if args.command in ("flash", "clean-build-flash") else None
    version = ".".join(str(part) for part in firmware_version())
    try:
        if args.command in ("build", "clean-build", "clean-build-flash"):
            build(args.config, args.command != "build")
        if args.command in ("flash", "clean-build-flash"):
            if args.via == "can":
                version = flash_can(args)
            else:
                flash_swd(args)
    except BuildError as error:
        REPORT.result(False, command=args.command, via=via, seconds=REPORT.elapsed(), error=str(error))
        return 1
    except KeyboardInterrupt:
        REPORT.result(False, command=args.command, via=via, seconds=REPORT.elapsed(), error="interrupted")
        return 1
    REPORT.result(True, command=args.command, via=via, version=version, seconds=REPORT.elapsed())
    return 0


def activate_venv() -> None:
    """!
    @brief  Activate the virtual environment of the project (PDNODE_VENV,
            default ~/.venvs/pdnode): VIRTUAL_ENV set, its bin (Windows:
            Scripts) directory first in PATH, PYTHONHOME removed. When the
            script runs with another Python, it is started again with the
            Python of the environment and this process ends with its exit
            code. Nothing happens when the environment does not exist.
    @param  None
    @return None
    """
    venv = Path(os.environ.get("PDNODE_VENV", str(Path.home() / ".venvs" / "pdnode"))).expanduser()
    bindir = venv / ("Scripts" if os.name == "nt" else "bin")
    python = bindir / ("python.exe" if os.name == "nt" else "python")
    if not python.is_file():
        return
    os.environ["VIRTUAL_ENV"] = str(venv)
    os.environ.pop("PYTHONHOME", None)
    paths = [path for path in os.environ.get("PATH", "").split(os.pathsep) if path and Path(path) != bindir]
    os.environ["PATH"] = os.pathsep.join([str(bindir)] + paths)
    if Path(sys.prefix).resolve() != venv.resolve():
        sys.exit(subprocess.run([str(python), str(Path(__file__).resolve())] + sys.argv[1:],
                                check=False).returncode)


if __name__ == "__main__":
    activate_venv()
    sys.exit(main())
