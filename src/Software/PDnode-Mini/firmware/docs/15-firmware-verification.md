# PDNode-Mini - Firmware verification

State: 2026-12-18, firmware 1.0.2.

| Level | State |
|---|---|
| 1. Build of the complete firmware | Done; the export builds with values copied into the generated code by hand (section 1) |
| 2. PC-side tests of the hardware-independent code | 665 checks in 15 tests passed on 2026-12-21 (section 2) |
| 2a. Web interface in a browser against a stand-in for the device | 17 Chromium checks passed on 2026-12-18 (section 2) |
| 3. Checks of the generated configuration | Done by reading the generated code (section 3) |
| 4. Tests on the hardware | Integration tests of prerequisites, SNMP and HTTP passed on the board (section 5). The procedure of section 4 has not been carried out |

## 1. Build

Toolchain: GNU Arm toolchain 14.3.1 from the STM32Cube bundle, CMake presets of the STM32CubeMX2 export. Only the release configuration is built. It is compiled with `-Os -g`, so the ELF files hold the debug information.

```bash
cd PDnode-Mini_cmake
cmake --preset release_GCC_STM32C5A3VGT6
cmake --build --preset release_GCC_STM32C5A3VGT6
```

`python firmware/tools/build.py build` runs these steps with a versioned build directory, `build/PDNMINI_vXYZ_release/`: [Internal flash layout](16-internal-flash-layout.md), section 7. Use `python build.py clean-build-flash` from `firmware/tools/` to clean, build and program all partitions through SWD.

The export in the repository is the code generated on 2026-12-06, with the sources of HAL drivers and device pack 2.2.0 and the values of `PDnode-Mini.ioc2` copied in by hand (`USE_HAL_ETH_REGISTER_CALLBACKS` 1, `USE_HAL_HCD_USER_DATA` 1, `configUSE_TRACE_FACILITY` 1, `UX_MAX_DEVICES` 2, `UX_MAX_ED` 8, I2C2 timing `0xC021080D` for 400 kHz). It builds and links without errors and without warnings in the application code (`-Wall -Wextra -Wshadow`). Vendor packs and STM32CubeMX2 code are compiled with `-w`. Their `#pragma message` deprecation notes are removed through renamed-pragma copies in the build folder (`pdnm_quiet_vendor_sources()` in `cmake/firmware.cmake`); the compiled code is the same. A build prints only its progress lines.

The export exactly as STM32CubeMX2 generates it (HAL drivers and device pack 2.1.0, `USE_HAL_ETH_REGISTER_CALLBACKS` 0) does not link. All application files compile, but `middleware/lwip/interfaces/ethernet/eth_interface_freertos.c` of the LwIP pack 2.5.1 does not. It needs the register-callback functions of the Ethernet driver, which are compiled only with `USE_HAL_ETH_REGISTER_CALLBACKS` = 1, and the member `vlan_tag` of `hal_eth_tx_pkt_config_t` and `hal_eth_rx_cb_pkt_data_t`, which HAL 2.1.0 does not have (its members are `vlan_tag_id` and `vlan_tag_ids`).

Build of 2026-12-16, firmware 1.0.1: `python firmware/tools/build.py build` builds application, bootloader, test firmware and production file without errors or warnings. `interfaces/http/http_server.c` and `services/pd_ports/pd_ports.c` also compile with `-Wextra` without warnings. Sizes (`text` + `data` of `arm-none-eabi-size`):

| Image | Flash bytes | Partition (without image header) |
|---|---:|---:|
| Bootloader | 10980 | 32768 |
| Application | 304720 | 851904 |
| Test firmware | 99336 | 163776 |

RAM reserved by the linker: application 261744 of 262144 bytes (build of 2026-12-16, [RAM budget](17-ram-budget.md)); bootloader 2988 bytes and test firmware 173200 bytes (build of 2026-12-07, firmware 1.0.0). The RAM figure is what the linker reserved, not what is used. In the application, 87 percent of it are memory blocks handed out at run time (FreeRTOS heap, USBX pool, LwIP pools, task stacks).

A script checked the output files of the build of 2026-12-07:

- The production file covers 0x08000000 - 0x080FFFFF without overlapping data.
- The bootloader carries its information word at 0x08000040.
- The image headers at the end of the application and of the test firmware partition are valid and name the address of their partition. Their CRC matches the content of the partition.
- The update image is identical to the content of the application partition, and its header to the header in the partition.
- The ELF files hold debug information.

## 2. PC-side tests

The firmware sources are compiled unchanged with a PC compiler and linked with stand-ins for FreeRTOS, LwIP, EEPROM, flash memories and the board support package. Location: `firmware/tests/host/`.

```bash
python firmware/tests/host/run_tests.py        # all tests
python firmware/tests/host/run_tests.py -v     # every check listed
python firmware/tests/host/run_tests.py http   # one test
```

Requirements: Python 3 and clang or gcc. Expected result: every test reports `ok`, last line `All tests passed.`, exit code 0.

| Test | Code under test | Checks | What is checked |
|---|---|---:|---|
| `measurement` | `services/measurement_log/measurement_store.c` | 18 | Simulated NOR flash: ring wrap, independent regions, header and record commits interrupted at every byte, partly erased sectors, recovery after a restart, CRC rejection, timestamps, empty CSV fields as opposed to a valid 0, fixed export snapshots |
| `measurement_service` | `services/measurement_log/measurement_log.c`, `measurement_store.c` | 24 | Capture of the cached measurements, queue overflow, old measurements, a port that is off is marked at capture and not written, the supply is always logged, logging resumes when a port is switched on, history pages, clearing |
| `log_flash` | `drivers/w25q128jv/w25q128jv.c` | 7 | Shared flash driver: presence check while the device is busy, yielding during erase, readiness after a reset, page boundaries, serialised commands |
| `sha` | `services/auth/sha256.c` | 8 | SHA-256 and PBKDF2-HMAC-SHA-256 against published test vectors |
| `conv` | `drivers/mpq4242/mpq4242_pdo.c`, `drivers/pac1720/pac1720_conv.c`, `bsp/bsp_can_timing.c`, `services/fault_recovery/fault_recovery.c` | 109 | Coding and decoding of the power data objects of the MPQ4242 and their limits; coding of its protection settings; output voltage and current limit of a fixed contract from contract power, object current, the 3 A limit below 20 V and the cable rating; PPS objects switched off in a profile image; need for PPS_3A_5A; conversion of the PAC1720 registers and limits for every range and sample time; CAN bit timing: exact rates found, rates that cannot be made exactly are refused, sample points; fault recovery |
| `nvm` | `settings`, `nvm_store`, `calibration`, `identity`, `auth` | 84 | Blank EEPROM gives defaults; delayed write; alternation of the two copies; a damaged copy and an interrupted write fall back to the previous record; a shorter record of an older firmware, including a version 1 configuration record, loads with defaults for new members; calibration arithmetic and limits; factory reset keeps serial number, factory calibration and password record; password never stored in clear text; login throttle, sessions and expiry; reserved EEPROM regions stay untouched |
| `fw` | `fw_update`, `fw_store`, `fw_install`, `fw_boot`, `tools/mkimage.py` | 67 | Image made by the tool is accepted; file name rules of the USB stick; flash is only programmed after erase; neighbour slots untouched; busy and abort handling; installation request: rollback slot holds the running firmware, installation mark written as pending, one restart, the application does not write the MCU flash; bootloader: starts only a partition with a valid image header, installs a pending mark, programs only the application partition, stores the result in the mark and does not install a finished mark again; an installation interrupted by a loss of power leaves no application that would be started and is repeated; the application reports the result and removes the mark; a slot damaged after reception fails before the restart or is refused by the bootloader, which keeps the application; corrupted, truncated, over-long and foreign-product images are rejected and not offered for installation; test firmware started on request and when the application is damaged |
| `can` | `interfaces/can/can_proto.c`, `param.c` | 91 | GET and SET of numbers, range and unknown-parameter errors, text read and write in pieces with Classic and CAN FD frame sizes (including texts that end on a piece boundary, empty and over-long texts), status broadcast content and its markers for values that are not available, status 6 for a value that is not available |
| `canfw` | `interfaces/can/can_proto.c` | 31 | Firmware transfer: begin, 600 Classic frames with sequence wrap, writing in blocks, repeated and skipped frames, wrong length field, end, abort, CAN FD transfer, restart by a second begin, flash error, invalid size, time-out |
| `snmp` | `interfaces/snmp/snmp_agent.c`, `param.c` | 25 | BER coding of all types; Get, GetNext walk order, GetBulk, including objects that are not available across repetitions; SNMPv1 and v2c error and exception behaviour (`noSuchInstance` for a value that is not available, skipped in a walk); community check; Set with type and range errors; malformed messages; message size limit |
| `http` | `interfaces/http/http_server.c`, `param.c`, `auth.c` | 87 | Files of the web interface, gzip encoding and `406` for a client without gzip, cache handling (tag, 304); selection of parameters in `/api/params` and `/api/meta`; JSON API with `null` for values that are not available; parameter write; Prometheus output (units, labels, counters, health flags, no secrets, no sample for values that are not available); every request refused without login when protection is on, including the firmware upload before any data is taken; login, cookie handling, foreign tokens, session expiry, logout, password change, Basic authorization for `/metrics`, throttle; oversized header; chunk framing of long replies; connection kept open for generated replies, files and 304, closed for `Connection: close`, HTTP/1.0 (no chunks), a pipelined request and an unknown method; history batch request: channel order, busy channels, `503` when the first channel is busy, malformed lists refused, login required |
| `phy` | `port/mx_phy1.c` | 18 | Link up and a change of speed or duplex reported at once; a loss kept for 300 ms, then reported; a 200 ms interruption not reported but logged; further interruptions within 5 s counted into the next log entry; one failed MDIO read keeps the link and sets the `phy` flag; a PHY that stops answering is reported down; LED and `net.link` follow the reported state |
| `eth_buffers` | `port/eth_buffers.h` | 10 | 96 chained sends with delayed completion, queue and allocation failures, recovery after a rejected receive frame; stand-ins for LwIP and DMA |
| `pd_profile` | `services/pd_ports/pd_ports.c` | 47 | Port manager with a simulated MPQ4242: profile write after fast controller restarts, repeated failed writes and the retry delay, an explicit apply, recovery; PPS objects of the factory and of a stored profile not advertised while `CFG_PD_OUTPUT_I2C_CONTROL` is 1; nothing written without a contract (no sink, sink without a contract, detach), VOUT given back to the controller instead; without a sink a profile write sends no Source_Capabilities; IOUT_LIM scaled for the 12 mOhm shunt; output setting applied with GO_BIT on a new contract even when the registers already hold it, written again when a register changes, retry delay after a failure; PDO1 as the first contract left to the PD engine, control taken at the next object, PDO1 set after that; restart of the sink between two polls; line drop compensation set, restored after a controller start, failure reported; over-current (FAULT with CC_CV) disables the port at the first poll without the fault recovery, another fault goes to the fault recovery after `CFG_PD_FAULT_CONFIRM_POLLS` polls |
| `mpq4242` | `drivers/mpq4242/mpq4242.c` | 39 | Output update of the MPQ4242 against a simulated register file: write order VOUT_L, VOUT_H, IOUT_LIM, I2C_CTL_VOUT_EN, GO_BIT; register codes; reserved bits kept; GO_BIT cleared by the device, time-out and NAK, GO_BIT cleared after a time-out and set from 0 when found set, each reported with its step; I2C_CTL_VOUT_EN cleared after a time-out and by `mpq4242_release_output()`; read-back; values out of range refused; line drop compensation; PPS_3A_5A written only on a change |

Result of the run of 2026-12-21 on the working tree: 665 checks passed, 0 failed.

Limits of these tests: they do not cover the drivers other than the W25Q128JV, the BSP, the start-up sequence, RTOS timing, stack usage, LwIP, USBX or FileX. The `fw` test runs the code of the bootloader that validates, installs and selects an image (`fw_boot.c`) against stand-ins for both flash memories. The start-up code of the bootloader and the start of an image (`boot/boot.c`) are not covered. The parameter table used by the `can`, `snmp` and `http` tests is a small test table, not the product table. The measurement tests do not show the behaviour at a real loss of power, the scheduling delays, the stack and heap margin or long operation on the board.

Further checks, run on 2026-12-18:

| Check | Result |
|---|---|
| `python firmware/tests/host/test_build_can.py` (needs python-can): CAN installation of `tools/build.py` against a simulated device, bus and clock | 14 checks passed. Covered: a restart during which nothing answers and the adapter refuses to send is no error, also with a 60 s copy; a failed check of the image, an old firmware after the restart and a device that does not come back are reported; responses the adapter repeated during the restart are not taken as answers to later requests; output of one line per step, driver warnings counted (`bus_warnings`), a `RESULT` line that splits with shlex, `--json` with one object per line and a final result object |
| `python firmware/tests/host/test_outputs.py` (needs Playwright and its Chromium): the Outputs page against a simulated API | 17 checks passed. Covered: six port graphs read with one request (five requests for five minutes); values at least four times and graphs one to four times within 3 s; a switch shows its new state before the reply; PD current and power not shown while not measured; supply input and history download in the side menu; smoothing and gaps without changing the data; total supply current in the PD graphs; independent axes; a port that is off clears its graph; interrupted connection and resume; cancelled download leaves no partial file; CSV assembled from several pages in order, with retries; Clear of the history; narrow layout without horizontal overflow or script errors; the sun/moon colour set button. Optional argument: output directory for screenshots |
| CRC of the image tool against the CRC-32/MPEG-2 check value | 0x0376E6E7, as specified |
| Scripts of the web interface | pass `node --check` |
| Source rules (`tools/check_style.py`): Doxygen block on every function, ASCII only, layout | 170 files checked, 0 problems |
| `tools/gen_param_reference.py --check` | parameter reference matches the table |

### Web interface in a browser

The files of `firmware/web/` were run in Chrome on a PC against a small program that serves them and answers `/api/meta`, `/api/params`, `/api/set` and `/api/log`. Its parameters are those of the parameter table. The values are invented and include values that are not available (`null`) and negative currents. Checked:

- All six pages are built and filled without a script error and were checked visually in desktop and narrow width.
- A value that is not available is shown as "--" and not as 0.
- Currents are shown as magnitudes.
- Save profile writes a power data object with one request in the order type 0, voltage, lowest voltage, current, type and then `pdlib.apply` after the confirmation.
- Apply to the selected ports, the choice of what a PD port offers and the link to the Advanced options page send or show what is documented.
- The fault history shows the recorded cause.

This shows that the pages work against the documented API. It does not show the login, the firmware upload or that the firmware delivers these answers on the hardware. The JSON output of the firmware is covered by the `http` test with the test table.

## 3. Generated configuration

Checked by reading the generated code in `PDnode-Mini_cmake/generated/`:

| Item | Finding |
|---|---|
| LwIP | `LWIP_IGMP` 1, `LWIP_MDNS_RESPONDER` 1, `MEMP_NUM_SYS_TIMEOUT` 17, `MEMP_NUM_UDP_PCB` 4 |
| USB clock recovery | CRS generated with USB as synchronisation source and automatic trimming; started by the firmware |
| FDCAN | Global filter passes non-matching frames to FIFO 0; FIFO 0 new-message interrupt enabled |
| Thread-safe C library | Lock functions are taken from the pack; the link order is corrected in `firmware.cmake`. The pack warns that `configUSE_NEWLIB_REENTRANT` is 0 in the generated `FreeRTOSConfig.h` |
| Random number generator | Generated and initialised; used for salts and session tokens |
| Hash peripheral | Not enabled; SHA-256 is calculated in software |
| Watchdog | Period 131072 ms |
| I2C2 timing | `0xC021080D`, 400000 Hz, in `PDnode-Mini.ioc2` and in `mx_i2c2.c` as the specification asks. The value in `mx_i2c2.c` was copied in by hand |
| FDCAN bit timing | Generated default 500 kbit/s nominal, 2 Mbit/s data at 144 MHz; transmitter delay compensation not enabled |
| USBX host limits | `UX_MAX_DEVICES` 2, `UX_MAX_ED` 8 for one memory stick (RAM budget, section 4), in `PDnode-Mini.ioc2` and copied by hand into the generated `ux_user.h`. `UX_ENABLE_MEMORY_STATISTICS` is a compile definition of `firmware.cmake` |
| FreeRTOS trace facility | `configUSE_TRACE_FACILITY` 1 in `PDnode-Mini.ioc2` and copied by hand into the generated `FreeRTOSConfig.h`; needed for the stack measurement of the middleware tasks |
| Linker script | `user_modifiable/Device/STM32C5A3VGT6/stm32c5a3xg_flash.ld` is changed at the first CMake configuration by `mx2_export_fixes.cmake` (Internal flash layout, section 7) |
| USBX | `UX_DEVICE_SIDE_ONLY` and `UX_HOST_SIDE_ONLY` generated together; corrected in `mx2_export_fixes.cmake` |
| Regeneration | The application hooks are present in `CMakeLists.txt` and `main.c`. Whether a new generation keeps them has not been tested |

## 4. Hardware test procedures

The procedure has not been carried out as a whole; section 5 lists the hardware runs made so far. Preconditions: board supplied with 18 V, production file (bootloader, application, test firmware) programmed over SWD, USB serial console connected. Before the first power-up with this firmware, disconnect loads from the outputs: the firmware switches power outputs.

| No. | Procedure | Expected result |
|---:|---|---|
| 0 | `python firmware/tools/build.py flash`, then read the flash back with the debugger | Programming and verification without error; the application starts (step 1). Shows that the bootloader starts, validates the application and hands over |
| 1 | Power up, open the console, `log` | Start message with version and reset cause; "configuration loaded" or "no valid configuration"; no error entries. `get fw.boot_version`: 1.0.0 |
| 2 | `get sys.health` | 0 on a healthy board with a stored configuration (256 before the first configuration write) |
| 3 | Heartbeat LED | 1 s on, 1 s off |
| 4 | `status` | Supply voltage about 18000 mV, plausible current, `in.pgood` 1; `get pd.present`: 1 for the four ports that are switched on |
| 5 | `set pd.enable.1 0`, `set pd.enable.1 1` | Port 1 loses and regains VBUS; state survives `reboot` |
| 6 | Attach a PD sink to each port | `pd.attached` 1; `pd.measured_voltage` within the tolerance of `pd.contract_voltage`; `pd.contract_power` plausible for the sink; `pd.measured_current` and `pd.measured_power` "not available" |
| 6a | Switch a port off (`set pd.enable.1 0`), `get pd.contract_power.1` | "not available", not 0; `pd.comm_ok.1` 0; no `pd_comm` flag |
| 6b | Power profile: on the Port setup page change the current of object 1 of one port, Apply | `pd.profile_state` 1; `pd.advertised1` shows the new object; the sink negotiates again. After a restart the profile is in effect again. Back to "factory configuration", Apply: the controller is restarted and reports its factory objects. This relies on the controller reloading its configuration when its enable input is low, which has not been verified |
| 6c | Profile above 45 W on one port with a 100 W sink and an electronic load | Only after the thermal behaviour of the board has been assessed. This is the validation the 45 W default waits for |
| 6d | Stored profile with 20 V 5 A on one port, a 20 V 5 A sink (for example a trigger/decoy board) connected through a 5 A e-marked cable before the port is switched on; switch the port on | Log: "power profile written (... ), hard reset: the device negotiates again", then a contract with the 20 V object; `pd.cable_5a` 1, `pd.mismatch` 0. Without a sink connected: no hard reset in the log |
| 6e | Attach a sink that requests a fixed object above 5 V (for example 12 V or 20 V); Diagnostics page, Ports section | `pd.output_state` 1; `pd.vout_register` the voltage of the object (PDO1 after another object: 5100 mV); `pd.iout_limit` the current the firmware calculated for the contract (log entry "PD port n: output ... mV / ... mA"); `pd.measured_voltage` within the tolerance of the object; no PPS object in `pd.advertised1`..`7`. Load the port above `pd.iout_limit` with an electronic load: the converter limits the current |
| 6f | Attach a sink that requests 5 V first, then 9, 12, 15 and 20 V, then 5 V again | At the first 5 V: `pd.output_state` 0, log "first contract PDO1, VOUT left to the controller"; from 9 V on `pd.output_state` 1; `pd.measured_voltage` follows every contract; no "GO_BIT stuck" in the log |
| 6g | After a 9 V contract detach the sink, then request 9 V with QC2 and with FCP, without a PD contract | `pd.measured_voltage` about 9 V for both; register 0x1F bit 1 is 0 after the detach |
| 7 | `set usba.enable.1 1`, load the port | `usba.voltage` about 5000 mV, `usba.current` follows the load; default after factory reset is off |
| 7a | Set `usba.current_high.1` below the load current | `usba.limit_status.1` not 0, health flag `usba_limit`, `usba.limit_events.1` counts; clears when the limit is raised |
| 8 | Short a USB-A port briefly | `usba.fault` 1, health flag 32, fast heartbeat. With fault recovery manual (default) the port stays off, `usba.fault_state` shows the latched state, and the port comes back with `set usba.fault_clear.<n> 1` or by switching it off and on |
| 8a | `set usba.fault_recovery.1 1`, short the port again, remove the short | The port is switched on again after `usba.fault_retry_delay`; `usba.fault_retries` counts. With the short left in place the port stays off after `usba.fault_retry_limit` retries |
| 8b | The same with a PD port (`pd.fault_recovery`), fault made with an overload | Port restarted after the delay; latched after the retry limit; `pd.fault_clear` releases it |
| 8c | Port setup page: change one protection setting of a PD port (for example the over-temperature warning), Apply; restart | `pd.prot_state` 1; the register of the controller on the Diagnostics page holds the value; in effect again after a restart. Back to "factory configuration": the controller is restarted and holds its factory values |
| 9 | Connect Ethernet | Link LED on; log shows link and address; web page opens at the address and at `pdnode-mini.local` |
| 9a | Web page (Outputs) open, `ping -t` to the device. Pull the cable for 2 s, 10 s and 60 s and plug it in again each time; also plug in slowly or wiggle the plug | Log: one "NET: link down" and one "NET: link up" per pull; bounce while plugging in appears only as "link interruption(s) ... ignored". Ping answers within about 1 s after the link LED is on; the page is online again within about 2 s without going offline again. Through a managed switch the port may need its own start-up time (spanning tree) |
| 10 | Web page: switch outputs, change the label, restart | State and label kept |
| 10a | Outputs page open for 10 min, also while a profile is applied, a history CSV is downloaded and `/metrics` is scraped | Values change twice a second, graphs once a second without pauses of several seconds; a switch changes at the click; the browser keeps two or three connections to the device (developer tools, network) |
| 11 | Set a password, enable protection, reload | Login form; API refused without login; `/metrics` asks for Basic authorization |
| 12 | `snmpwalk` of the device tree | Objects as in the parameter reference |
| 13 | Scrape `/metrics` with Prometheus | Target up, metrics as documented |
| 14 | CAN: send a GET for `in.voltage` from a CAN adapter | Response as in the CAN protocol; status broadcast every second; `can.peer` 1 |
| 14a | `set can.nominal_bitrate 250000`, `reboot`, adapter at 250 kbit/s | `sys.restart_required` 1 before the restart; afterwards `can.active_nominal_bitrate` 250000, `can.bitrate_fallback` 0, communication at the new rate |
| 14b | Disconnect the bus while the device transmits (bus-off), reconnect | `can.bus_off` 1, then 0; `can.recoveries` counts |
| 15 | `set can.termination 0/1`, `set can.supply 1` | Termination measurable on the bus (about 60 ohm with a second terminator, 120 ohm alone); supply on the connector, `can.current` follows the load |
| 16 | Detach the management USB-C cable, plug a FAT stick with `PDNMINI_Firmware_vXYZ.bin` into the front USB-A | Web page: role host, stick mounted; the image is stored and installed, the device restarts with the new version; plugging the same stick in again installs nothing |
| 17 | Upload an image on the web page, Install | Device restarts; after about the time of an erase and a copy of the image the application starts; `sys.fw_version` is the new version; `fw.result` 0; log entry of the installation; rollback slot holds the previous version; `fw.boot_version` unchanged |
| 18 | Install, and remove the supply while the bootloader copies (1 to 5 s after the restart) | After power-up the bootloader repeats the installation; the new version runs; `fw.result` 0 |
| 18a | Read the flash with the debugger before and after an installation | Bootloader partition (0x08000000 - 0x08007FFF) and test firmware partition (0x080D8000 - 0x080FFFFF) unchanged |
| 19 | Install the rollback slot | Previous version runs again |
| 19a | Erase the application partition with the debugger, reset | The test firmware answers on the USB console (`info`) |
| 20 | Interrupt an upload (close the browser) and a CAN transfer (stop sending) | Running firmware unaffected; download slot shows no version |
| 21 | Calibrate the supply voltage (Calibration specification), `mfg calstore`, `factory` | Calibration kept after the factory reset |
| 22 | Watchdog: halt a supervised task with the debugger and let the others run | `task_stalled` in the log, reset after the watchdog period, `sys.reset_cause` 8 |
| 23 | Let the device run for 24 h with all interfaces polled | No reset, no error entries. Read `sys.heap_min_free`, `sys.task_stack_free` of every task, `usb.pool_min_free`, `net.heap_max_used`, `net.pbuf_max_used`; each block keeps more than 25 percent unused (RAM budget, section 4) |
| 24 | Diagnostics page: read the registers of a PD controller, the PAC1720 and the PHY; pull the I2C lines of one PD port low | Registers shown with name, hexadecimal and binary content and meaning; for a PD controller the summary lists sink, contract, cable and the seven objects as in `pd.advertised<k>`; the hex dump below matches; the port reports "not available" and `pd_comm`; the fault history shows count and time |
| 25 | Lost password: `auth off`, `passwd <new password>`, `auth on` on the USB console | Web interface reachable with the new password |
| 26 | `testmode PDNM-HARDWARE-TEST <password>` on the USB console | The serial port disappears and comes back; `info` answers `firmware=test`. Shows that the RAM keeps the boot request word over a reset |
| 27 | `test all` in the test firmware, with a second CAN node and a memory stick | `RESULT` line for every test, `SUMMARY`; see Hardware test firmware, section 4 |
| 28 | `auth <password>`, `test eeprom-write`, `test xspi-write`; `exit`; `status` | Both pass; the application starts with its configuration, calibration and firmware slots unchanged |
| 29 | `test wdg` in the test firmware, wait for the reset, `test wdg` | The test firmware is running again and reports the watchdog as reset cause |

Step 23 also answers the open questions of the stack sizes and of the heap and pool sizes, which are estimates.

Step 23 also answers the open questions of the stack sizes and of the heap and pool sizes, which are estimates.

Not run on the board as of 2026-12-16: the CAN installation with `tools/build.py flash --via can`, the debounce of the Ethernet link (step 9a), the web server under load (step 10a), the hard reset after the first profile write (step 6d) and the register view with live data (step 24). The HTTP runs of section 5.2 used the web server of firmware 1.0.2.

## 5. Hardware runs

### 5.1 Programming and register view

The production file was programmed with pyOCD and the application partition was read back ([README](README.md), "Not verified"). On 2026-12-07 items 13 and 14 of the configuration table in the README were checked on the board. On 2026-12-16 the decoded register view was checked in Chromium against a register dump of PD-Port2 read on the board.

### 5.2 HTTP integration test with PD port cycling, 2026-12-17

Board SN968768. Firmware programmed with `tools/build.py clean-build-flash --image application` over SWD and verified by readback.

Finding: an earlier version of the HTTP test passed although the second enable of PD2 set `pd_profile`. With profile-state checks added, IT-H11 failed at step 6.4 on the firmware of that day: profile state 3 instead of 1, and the profile fault counter went from 1 to 2. Correction in the firmware: the 5 s retry delay starts only after a failed profile write. PC-side checks (`pd_profile`) cover a restart after a successful write, repeated failures, an explicit apply and recovery.

IT-H03 and IT-H11 wait for controller communication and check the profile state against the configured mode before they switch a port off. Each cycle checks that the profile fault count does not change. IT-H03 holds PD2 off for 1 s, the restart interval of the controller.

In five runs with the corrected firmware both profiles were applied every time, but two EEPROM saves failed. A register dump of the disabled PD2 in the same series returned values that were not available and raised the I2C error count by 56. Corrections: the register diagnostics do not access a controller whose port is disabled, and `sys.unsaved` stays 1 until the EEPROM write has been read back and its health result is set. The test checks the I2C error count around IT-H13 and the settings fault counter after the delayed save. The cause of the two failed saves has not been found.

Result with firmware 1.0.2: five HTTP runs passed all 95 enabled steps with no health history and no I2C errors. In the normal teardown the test does not write back settings it has already restored; an interrupted test restores them. With this test version, five further runs on the same boot passed all 94 enabled steps each, with no accepted failure. The runs started 10.001 to 10.002 s after the end of the previous run. Each run logged two successful profile writes 2 s apart and one settings save (log sequences 446 to 450). Active health flags, health history, all fault counters and I2C errors stayed 0. All six outputs were off and no change was pending directly after each run and again 3.6 s later. The operator cases and the cases that need a dedicated board were disabled.

### 5.3 SNMP GetBulk, 2026-12-17

Finding: step 3.2.1 of `03_SNMP/tc_snmp.py` returned 34 objects over SNMPv2c and 537 over SNMPv1. After the last fault counter, eight timestamps that were not available used up all eight repetitions of a GetBulk, and the empty response ended the walk. Correction: GetBulk uses the same lookup as GetNext for each column; only an object that is available advances the column. A failed read returns `genErr` with the index of the request binding. Two PC-side checks of `snmp` reproduce the empty response and the shifted columns of the agent before the correction. They pass on the corrected agent, including a request for one repetition across four unavailable instances.

The application was programmed with `tools/build.py clean-build-flash --image application` and verified by readback. The first run on the board passed the walk but failed its HTTP teardown write at the 20 s keep-alive limit. IT-S07 checks over HTTP that the agent is still enabled after malformed packets, between the 8 s and the 12 s groups of time-out checks.

Result: five runs 10 s apart passed all 55 enabled steps each, with no accepted failure. The cases for credentials and the enable switch, which need a dedicated board, were disabled. SNMPv1 and v2c returned 537 objects each time. Walks with retries disabled returned the same 537 identifiers and types in the same order for GetNext and for GetBulk with 1, 8 and 60 repetitions. The TCP/IP input message pool recorded nine failed allocations since the start. No packet buffer was lost.

### 5.4 Ethernet buffer ownership, 2026-12-17

Finding: the first build of firmware 1.0.2 stopped answering SNMP during repeated runs of the prerequisite tests. The image descriptor of the running firmware matched the local build. A read-only SWD inspection found all 16 `MEMP_PBUF` entries with reference count 1, each pointing into the SNMP reply buffer, and 57 failed allocations. The Ethernet driver took an extra reference on every segment of an outgoing UDP chain, so every reply kept one descriptor. An identity read sends six GETs, so which parameter failed depended on the traffic before it.

The RX pool reported 0 buffers in use, but only 4 of its 20 buffers were on its free list. The TCP/IP input message pool had recorded 35 allocation failures. On a rejected frame the receive callback returned `HAL_BUSY`, which lets HAL present the same descriptor again after the callback has freed its buffer. This is a possible cause of the loss of HTTP and ping that followed.

Correction: the transmit and receive callbacks of `port/eth_buffers.h` ([Firmware architecture](01-firmware-architecture.md), section 1), covered by the `eth_buffers` test. The release build passed.

Result: the application was programmed with `tools/build.py clean-build-flash --image application` and verified by readback. Five consecutive runs of `tc_prerequisites.py`, 10 s apart and without reset, passed all 25 steps each. 96 further identity GETs (16 rounds of six, retries disabled) returned the expected values, and HTTP and ping still answered. Afterwards `MEMP_PBUF` had 0 of 16 entries in use, a peak of 1 and no allocation failures. The RX pool had 4 buffers in use by DMA and 16 on the free list. The `TCPIP_MSG_INPKT` pool recorded two allocation failures during the observation; no RX buffer was lost.

## 6. Known open points

See [README.md](README.md), sections "Required in STM32CubeMX2", "Limits" and "Not verified".
