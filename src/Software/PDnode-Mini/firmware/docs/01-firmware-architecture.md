# PDNode-Mini - Firmware architecture

Applies to firmware 1.0.2 for hardware revision 1.0.0 (STM32C5A3VGT6).

## 1. Two parts: generated foundation and application

| Part | Location | Owner |
|---|---|---|
| MCU configuration: clocks, pins, peripherals, FreeRTOS, LwIP, USBX, FileX | `PDnode-Mini.ioc2` | STM32CubeMX2 |
| Generated project: HAL2 initialisation, middleware configuration, CMake files | `PDnode-Mini_cmake/` | STM32CubeMX2, overwritten on every generation |
| Application | `firmware/` | hand-written, never touched by the generator |

The application is attached to the generated project at two points only:

1. `PDnode-Mini_cmake/CMakeLists.txt` includes `../firmware/cmake/firmware.cmake` directly after `enable_language(C CXX ASM)`.
2. The generated `main.c` calls `app_main()` after the generated initialisation.

`firmware/cmake/firmware.cmake` adds the application sources and include paths to the generated target and embeds the web page. It also corrects the link order of the C library for the thread-safe libc pack and creates the update image after each build. `firmware/cmake/mx2_export_fixes.cmake` holds the corrections to the generated export.

For ST LwIP 2.5.1, the build copies `eth_interface_freertos.c` into the build directory and replaces the transmit and receive callbacks with `port/eth_buffers.h`. Both images use the corrected copy. The worker holds one reference per queued frame and copies chained or volatile payloads before the caller can reuse them. The 1528-byte RX descriptor holds a complete standard Ethernet frame. If the stack rejects it, the callback frees the frame and lets HAL refill the descriptor. Review these assumptions when changing the Ethernet pack or DMA buffer size.

The application takes the peripheral settings (bit timing, bus speed, clock, interrupt priorities, middleware options) from the generated code and does not duplicate them. The one exception is the CAN bit timing: when a bit rate is stored in the configuration, `bsp/bsp_can_timing.c` calculates the timing from the kernel clock of the FDCAN at the start. Without a stored rate, the generated timing is used (see Hardware drivers, CAN bit rates).

## 2. Layers

```text
firmware/
|-- app/          start-up sequence, RTOS tasks of the application
|-- boot/         bootloader: start-up, hardware it uses, start of an image
|-- test/         application layer of the hardware test firmware
|-- interfaces/   cli (USB CDC), http (web UI, JSON API, Prometheus), snmp, can
|-- services/     device functions, independent of the interface that uses them
|-- drivers/      one external component each
|-- bsp/          board signals and MCU peripherals on top of the generated HAL2 initialisation
|-- port/         glue required by generated middleware code (PHY binding)
|-- cmake/        integration into the generated CMake project
|-- web/          files of the embedded web interface
|-- tools/        image tool, parameter reference generator, source rule checker
|-- tests/host/   PC-side tests
|-- docs/         this documentation
`-- CONFIG.h      the only configuration file
```

A layer only calls the layers below it:

| Layer | Knows | Does not know |
|---|---|---|
| `interfaces/` | the parameter registry and a few service functions (authentication, firmware reception, log, register diagnostics) | drivers, BSP, hardware |
| `services/` | drivers and BSP | protocols of the interfaces |
| `drivers/` | bus functions of the BSP (I2C, SMBus, XSPI) or callbacks | board wiring, RTOS tasks |
| `bsp/` | generated HAL2 handles (`mx_<peripheral>_gethandle()`), generated pin names | components behind the buses |

### Services

| Service | Responsibility |
|---|---|
| `param` | Global parameter registry: the single access point of all interfaces (see Application API) |
| `settings`, `nvm_store` | User configuration and record storage in the EEPROM. Readers take a copy (`settings_get`) or hold the configuration for a short access (`settings_lock` / `settings_unlock`) |
| `identity` | Factory information: serial number, MAC address, hardware revision |
| `calibration` | Calibration coefficients, raw and calibrated readings, factory calibration |
| `auth` | Password protection of the web interface: password hash, sessions |
| `health` | Health flags and their history, task list with the free stack of every task of the scheduler, task supervision for the watchdog |
| `fault_recovery` | Recovery after a port fault: manual or automatic with retry limit and delay; used by `pd_ports` and `usba_ports` |
| `diag` | Register read-out of the PD controllers, the PAC1720 and the Ethernet PHY for the diagnostics of the web interface and the command line |
| `syslog` | Event log in RAM |
| `pd_ports` | USB-C PD ports: enable outputs, start-up state, MPQ4242 status and advertised objects, stored power profiles and protection settings and their upkeep, output voltage and constant-current limit of the selected object (`CFG_PD_OUTPUT_I2C_CONTROL`), fault recovery, VBUS measurement |
| `usba_ports` | Rear USB-A ports: enable, start-up state, fault and fault recovery, PAC1720 configuration, measurement and limits |
| `power_mon` | Supply voltage and current, CAN supply current, management VBUS, analog multiplexer |
| `measurement_log` | Once per second, a copy of the cached measurements of the power task into a queue; a separate task writes the queue into seven flash rings; history pages and CSV conversion for the web server |
| `can_bus` | CAN connector supply, termination, device detection, connector indicator, bit rates, error state and bus-off recovery |
| `net` | LwIP and Ethernet bring-up, address settings, mDNS, link state; link changes logged when they happen, TCP retransmissions resumed when the link returns |
| `usb` | USB role switching, CDC ACM transport, memory stick |
| `fw_update` | Firmware reception, image store, installation request (`fw_install`); validation and installation functions of the bootloader (`fw_boot`) |

## 3. One access path for every interface

Every value that can be read or changed from outside is one row of the parameter table (`services/param/param_table.c`). The web interface, the USB command line, CAN, SNMP and the Prometheus endpoint translate their protocol into parameter accesses and contain no device logic. A new parameter is added in one place and appears on all interfaces.

Each hardware component is accessed by exactly one service. Interfaces never start a measurement: they read the result of the last measurement cycle of the power task. The register diagnostics (`services/diag`) are the exception: they read the registers of a device at the moment of the request.

A value has one of two origins, and the parameter name says which: measured by the board (`in.*`, `usba.voltage`, `usba.current`, `pd.measured_*`) or reported by a controller (`pd.contract_*`, `pd.advertised*`). A value whose source cannot deliver it is reported as "not available" on every interface and never as 0 (see Application API).

## 4. FreeRTOS tasks

The application tasks and their stacks, mutexes and queues are allocated statically, except for the measurement logger: its 640-word stack, task control block, mutex and 64-sample queue are taken from the FreeRTOS heap, because almost all static SRAM is reserved. Priorities and stack sizes are in `CONFIG.h`, section B1.

| Task | Priority | Stack (words) | Function |
|---|---:|---:|---|
| supervisor | 12 | 384 | Watchdog, heartbeat LED, restart requests, uptime. Period 20 ms |
| power | 10 | 640 | Start-up of the power hardware, then every 250 ms: supply, PD ports, USB-A ports, configuration storage, firmware installation |
| can | 9 | 640 | CAN protocol, status broadcast, CAN supervision |
| usb | 8 | 1024 | USBX start, role switching, memory stick. Period 50 ms |
| net | 7 | 768 | LwIP and Ethernet start, address supervision |
| http | 6 | 1536 | Web interface, JSON API, Prometheus endpoint |
| snmp | 6 | 1024 | SNMP agent |
| cli | 5 | 1024 | Command line on USB CDC |
| measure-log | 4 | 640 | Recover flash sector headers, drain the acquisition queue, commit raw records; sleeps during flash busy time and between channels |

The middleware packs create further tasks of their own (LwIP TCP/IP thread and Ethernet workers, USBX threads). Their settings come from STM32CubeMX2.

The stack sizes are estimates and are not reduced on estimates. The firmware measures and reports the free stack of every task, the FreeRTOS heap, the LwIP heap and receive buffers and the USBX pool at run time (RAM budget, section 4). The sizes are set after that measurement on the hardware.

The MCU flash holds three images built from this source tree: bootloader, application and hardware test firmware (Internal flash layout; Hardware test firmware). The tasks above are those of the application.

### Shared resources

| Resource | Protection |
|---|---|
| I2C1 bus | recursive mutex in `bsp_i2c`; held across "select multiplexer channel, then talk to the device" |
| I2C2 / SMBus | mutex, transfer completion by semaphore from the interrupt |
| External flash | mutex in the W25Q128JV driver |
| Measurement ring state and history readers | Logger mutex; bounded pages are copied before any network send. Acquisition uses a zero-wait queue send and never takes this mutex |
| EEPROM records | mutex in `nvm_store` |
| Configuration, port state, measurements, update state, sessions | one mutex per service; readers get a copy |
| CAN reception | queue from the interrupt to the CAN task |
| USB console output | stream buffer |

## 5. Start-up sequence

1. Reset, generated start-up code and HAL2 initialisation (`mx_system.c` and the generated peripheral files).
2. `app_main()` before the scheduler starts:
   `bsp_system_init` (time base, reset cause) -> `bsp_gpio_init` (all outputs to their inactive level before they become outputs: USB-A outputs off, CAN supply off, termination off, resets released) -> I2C, SMBus, ADC, CAN objects -> flash driver -> USB role -> log, EEPROM store, configuration defaults, authentication, measurement and port services, update service.
3. The supervisor and power tasks are created and the scheduler starts.
4. Power task: load the configuration from the EEPROM -> factory information -> calibration -> password record -> probe the external flash -> MCP23017 and TCA9548A (PD port enables from the configuration) -> USB-A ports (enables from the configuration) -> create the CAN, USB, network, HTTP, SNMP and command line tasks.
5. CAN task: CAN supply and termination from the configuration, start of the controller. Network task: PHY reset and identification, LwIP, DHCP or static address, mDNS. USB task: clock recovery, USBX, role selection.

The MCP23017 keeps its outputs while the MCU restarts, so PD ports that were on stay on across a firmware restart.

The power task starts the measurement logger after the other application tasks. After each measurement cycle of the power task, `measurement_log_capture()` copies the cached measured values once a second has passed since the last copy. It does not access the flash or the hardware. Logging does not depend on a connected management interface. See [Measurement logging](19-measurement-logging.md) for scheduling, power-loss recovery and memory accounting.

Defaults of a new or factory-reset unit: PD ports enabled with the factory configuration of the controllers (45 W; without PPS objects while `CFG_PD_OUTPUT_I2C_CONTROL` = 1), USB-A outputs off, CAN supply off, CAN termination on, DHCP on.

The state of a port after a start follows `pd.startup` / `usba.startup` (off, on, or the state it had when it was last switched). For a port in the mode "stored profile", the power task writes the power profile again after every start of its controller. With `CFG_PD_OUTPUT_I2C_CONTROL` = 1 (default) the power task also sets output voltage and constant-current limit of every controller to the selected fixed object in every poll in which they differ, and keeps PPS objects from being advertised (see [Hardware drivers](03-hardware-drivers.md), section 1, "Output control").

The power task writes the connection and the contract of every PD port to the event log when they change:

- "PD port 2: device connected"
- "PD port 2: contract PDO2 fixed 9.00 V 3.00 A 27.00 W". For a PPS object the message has no voltage, because the controller does not report it.
- "PD port 2: contract ended", when the device stays connected without a contract
- "PD port 2: device removed"
- "PD port 2: first contract PDO1, VOUT left to the controller", when a sink starts with 5 V; the firmware sets the output from the first other object on
- "PD port 2: output 9000 mV / 3000 mA (PDO2)", when the firmware set output voltage and current limit; ", VOUT control taken over" the first time after a start of the controller. "PD port 2: output 9000 mV / 3000 mA failed: GO_BIT stuck, CTL_SYS0 01h" when it failed, with the step that failed (I2C read or write, GO_BIT not cleared within `CFG_MPQ4242_GO_TIMEOUT_MS`, or a register that read back a different value) and the register value

The values are the contract the controller reports, not measurements.

## 6. Configuration

`firmware/CONFIG.h` is the only configuration file:

| Part | Content |
|---|---|
| A | User configuration: identity, factory defaults of ports, network, CAN, update behaviour, indicators, password rules |
| B | Firmware tuning: tasks, periods, time-outs, buffers, firmware store, EEPROM memory map |
| C | Hardware description (schematic and datasheet values), changed only together with a board change |
| D | Derived values and compile-time consistency checks |

Values in part C carry a source tag: schematic, datasheet, generated code, measured during bring-up, or "no local datasheet copy available".

## 7. Limits and verification state

The sections "Limits" and "Not verified" of [README.md](README.md) list the specification items that cannot be met and everything that has not been verified on hardware.
