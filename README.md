# PDNode

## Managed USB-C PD power distribution for compact 10-inch racks

![Hardware Development Status](https://img.shields.io/badge/hardware-Rev%201.0.0%20operating-green)
![Firmware Development Status](https://img.shields.io/badge/firmware-Near%20completion-yellowgreen)
![Validation Status](https://img.shields.io/badge/validation-In%20progress-orange)

## Project update

**The original PDNode-600 Pro specifications cannot be carried forward.** Prototyping showed that a suitable power supply could not fit within the available space in the 10-inch enclosure. I'm sorry for the change of plans; these physical constraints required a revised design.

The PDU is now being developed in two forms:

- **PDNode-Mini:** the headless version, designed for remote control and monitoring without a local display. Mini is the design currently being implemented.
- **PDNode-Pro:** a planned version with an integrated display and capacitive touch control. It will follow revised specifications rather than the original Pro specification.

**PDNode-Mini integrates all control, power conversion, monitoring, and interfaces on one PCB.** It combines four USB-C PD outputs rated up to 100 W each with auxiliary USB-A power, Ethernet, and CAN connectivity. Remote management includes an HTML web interface, CAN, SNMP, and Prometheus metrics.

The **Rev. 1.0.0 prototype is built and fully operating**. Hardware bring-up is complete, and the firmware runs on the prototype. Firmware development is near completion. Testing found only minor flaws, mostly caused by limitations of the MPQ4242 PD controller; see the [MPQ4242 evaluation](src/Software/PDnode-Mini/MPQ4242-Component_Evaluation_and_Design_Limitations.md). Hardware revision **1.1.0** is designed and planned based on these findings. Load and thermal validation are still open.

## Connections and power

### Back panel

| Connection | Capability |
|---|---|
| 4 x USB-C PD outputs | Up to 100 W per port, with individual power stages and port enable control |
| 2 x USB-A power outputs | 5 V, 500 mA per port, with individual switching and power monitoring |
| RJ45 CAN | CAN interface with switchable termination, switchable V_CAN power (input voltage), and power monitoring |

The rear RJ45 is the CAN connection. The separate front RJ45 is Ethernet.

### Front panel

| Connection | Capability |
|---|---|
| Ethernet | 100 Mbps network interface for management and monitoring |
| USB-C FS | USB 2.0 Full Speed device connection |
| USB-A FS | USB 2.0 Full Speed host connection for firmware updates from a USB flash drive; also a third 5 V, 500 mA USB-A power source when USB-C is disconnected |

The two front USB connectors **share one USB data pair**. USB-C attachment controls the data multiplexer and the USB-A power switch:

- **USB-C connected:** data is routed to USB-C and the unit operates in device mode. Front USB-A host power is disabled.
- **USB-C disconnected:** data is routed to USB-A and the unit operates in host mode. USB-A data use is intended only for firmware updates from a USB flash drive. The port can also power a 5 V, 500 mA device.

The firmware implements the USB CDC console in device mode and firmware updates from a USB flash drive in host mode.

### Power distribution

The board takes DC through a fused input. The design voltage is 24 V; Rev. 1.0.0 runs from **18 V** because the input overvoltage protection of the MPQ4242-0001 trips at 22.4 V typical. Four onboard MPQ4242 buck-boost PD stages (interchangeable with the SC87580Q) supply the rear USB-C ports. Separate regulators generate the local 5 V and 3.3 V supplies. Input-current sensing, bus-voltage sensing, power-good signals, and reset supervision support system monitoring and bring-up.

**Total system power tops out at approximately 450 W.** The four USB-C PD outputs are rated up to **100 W per port** (400 W combined). The total system budget also covers auxiliary loads and conversion losses; usable output limits will be confirmed through load and thermal testing.

## Integrated hardware

The Rev. 1.0.0 manufacturing documentation specifies a **188.0 x 151.5 mm, six-layer PCB** with controlled impedance and assembly on both sides.

| Function | Implementation |
|---|---|
| Main controller | STM32C5A3VGT6; the firmware target is configured for a Cortex-M33 at 144 MHz |
| Storage | W25Q128JVPIQ external flash and AT24C256C I2C EEPROM |
| USB-C PD | Four MPQ4242 power stages (interchangeable with SC87580Q) with individual enable control, VBUS sensing, current-sense shunts, and NTC temperature-sensing networks |
| Port management | TCA9548A I2C switch and MCP23017 GPIO expander |
| Analog monitoring | CD74HC4067 multiplexer and buffer for PD-output and input bus-voltage measurements |
| Rear USB-A | AP22653 current-limited power switches and PAC1720 dual-channel monitoring |
| Ethernet | KSZ8081 RMII PHY and RJ45 connector |
| Front USB | FSUSB42 data multiplexer, USB-C attachment detection, and switched USB-A host power |
| CAN | TCAN1044A CAN-FD-capable transceiver, switchable termination, and switched V_CAN output with INA190 current sensing |
| Local power | AOZ1268-based 5 V and 3.3 V regulators, input-current measurement, and power-good logic |
| Debug and recovery | SWD connector, reset button, reset supervision, and status indicators |

<img src="src/HardwareDesign/PDNode_Mini/1.0.0/Images/PDNode-Mini_100%20_TOP.png" alt="PDNode-Mini Rev. 1.0.0 integrated PCB, top view" width="800">

## Development roadmap

Status legend: ✅ Completed / 🟠 Ongoing / 🔵 Planned

Statuses below describe the design files and current implementation. Completed design work does not imply completed load and thermal validation.

### Hardware and mechanical work

| Milestone | Status | Scope / next step |
|---|---|---|
| Integrated schematic | ✅ Completed | PDNode-Mini Rev. 1.0.0 |
| PCB layout | ✅ Completed | Six-layer integrated board |
| Manufacturing package | ✅ Completed | Gerbers, BOM, placement files, and released manufacturing documentation are present |
| Mechanical documentation | ✅ Completed | Top enclosure, bottom enclosure, and heatsink drawings are present; physical fit remains to be tested |
| Test-point access list | ✅ Completed | 83 documented access entries for bring-up and diagnostics |
| First prototype | ✅ Completed | Rev. 1.0.0 built and fully operating |
| Hardware bring-up | ✅ Completed | Assembly inspection, rails, references, reset behavior, MCU, and interfaces |
| Enclosure and heatsink integration | 🔵 Planned | Connector alignment, mounting, clearances, thermal contact, and cooling |
| Hardware revisions and production optimization | 🟠 Ongoing | Rev. 1.1.0 designed and planned from the Rev. 1.0.0 findings: `CAN_LINKDET/PWREN` wired, four INA190A1IDCK amplifiers for PD output current measurement |
| Final documentation and release package | 🔵 Planned | Record validated ratings, test results, firmware, and operating instructions |

## Firmware: development and functionality

### Current implementation

The [Mini firmware](src/Software/PDnode-Mini/firmware/) runs on FreeRTOS with LwIP on top of the STM32CubeMX2 project in [PDnode-Mini_cmake](src/Software/PDnode-Mini/PDnode-Mini_cmake/). Firmware 1.0.0 runs on the Rev. 1.0.0 prototype. The [firmware documentation](src/Software/PDnode-Mini/firmware/docs/README.md) describes the build, interfaces, memory maps, update, calibration, faults, and verification.

### Functionality

| Feature | Functionality |
|---|---|
| HTML web interface | Browser-based remote control, configuration, live status, measurement graphs, diagnostics, and firmware upload |
| CAN integration | Remote control, status exchange, and firmware transfer over CAN, including termination and V_CAN power control |
| SNMP integration | SNMP agent under private enterprise number 68013 |
| Prometheus metrics | A metrics endpoint exposing measurements, operating status, and fault information for Prometheus collection |
| Power monitoring | Voltage, current, and power monitoring using the board's available sensing paths, with calibration and limit checking. PD output current is not measured on Rev. 1.0.0 |
| Thermal monitoring | Over-temperature warnings and NTC events reported by the PD controllers; the MPQ4242 provides no temperature readout |
| Safety and shutdown modes | Individual-output fault shutdown with manual or automatic recovery, system-wide output switch-off, and fault reporting |
| DHCP and mDNS | Static default address `http://192.168.0.24/`, DHCP selectable; mDNS discovery at `pdnode-mini.local` |

### Development status

| Workstream | Status | Scope / next step |
|---|---|---|
| Firmware foundation | ✅ Completed | Generated MCU configuration, peripheral initialization, build configuration, FreeRTOS integration, bootloader |
| Application tasks and system supervision | ✅ Completed | Startup sequencing, task structure, heartbeat, health checks, fault handling, and recovery |
| I2C port management | ✅ Completed | TCA9548A channel selection, MCP23017 control, bus recovery, and per-port enable handling |
| PD controller integration | ✅ Completed | MPQ4242 communication, runtime PD profiles, port state, configuration, and fault handling |
| Measurement and calibration | ✅ Completed | ADC and analog-mux acquisition, input and CAN current sensing, PAC1720 readings, scaling, and calibration; PD output current needs Rev. 1.1.0 |
| Persistent configuration | ✅ Completed | External flash and EEPROM drivers, settings storage, and recovery from invalid data |
| Ethernet management | ✅ Completed | PHY/link handling, DHCP, mDNS discovery at `pdnode-mini.local`, HTML remote control, and telemetry/status reporting |
| SNMP integration | ✅ Completed | SNMP agent under private enterprise number 68013 |
| Prometheus integration | ✅ Completed | Metrics endpoint with measurement and status export |
| Thermal monitoring | ✅ Completed | Limited to the over-temperature warnings and NTC events of the PD controllers |
| Safety and shutdown modes | 🟠 Ongoing | Per-output fault shutdown, recovery, and fault reporting implemented; consumption-limit shutdown and thermal-runaway detection not implemented |
| CAN communication | ✅ Completed | Message handling, termination control, V_CAN switching and monitoring, and bus-error recovery |
| USB-C device mode | ✅ Completed | USB CDC management console |
| USB-A firmware updates | ✅ Completed | Host-mode flash-drive access, update validation, programming, and recovery from interrupted updates |
| USB role switching | ✅ Completed | Host/device software coordinated with attachment detection, data routing, and host-power switching |
| Integration and release | 🟠 Ongoing | Connect control, telemetry, persistence, updates, and user interfaces; regression testing and release documentation |

## Testing and validation

The [test-point access document](docs/Reports/PDNode-Mini_Required_Test_Points.md) identifies probing locations and their purposes across power, reset, storage, Ethernet, USB, CAN, I2C, PD, and auxiliary outputs. It is a bring-up access list, not a record of passed tests. Bring-up test reports are in [PDnode-Mini_BringUpTest/reports](src/Software/PDnode-Mini_BringUpTest/reports/).

The following validation work covers those interfaces and the intended operating modes:

| Test area | Status | Coverage |
|---|---|---|
| Assembly and first power-up | ✅ Completed | Visual inspection, polarity, shorts, input fuse path, controlled startup, and idle consumption |
| Rails, references, and reset | ✅ Completed | Input, 5 V, 3.3 V, PHY supply, measurement references, power-good sequencing, reset assertion and release, and power cycling |
| MCU, storage, and control buses | ✅ Completed | SWD access, clocks, flash/EEPROM read-write, I2C channel isolation, GPIO control, and recovery after bus faults |
| PD negotiation and port control | 🟠 Ongoing | Each of the four ports, supported negotiated profiles, suitable cables, attach/detach, enable/disable, and renegotiation |
| Output regulation and load response | 🔵 Planned | Per-port load sweeps, ripple, load steps, shared input loading, conversion losses, and simultaneous operation |
| USB-A outputs and protection | 🔵 Planned | 5 V operation at the specified 500 mA load, output switching, current limiting, fault signals, and recovery |
| Measurement accuracy | 🟠 Ongoing | Input and V_CAN current, bus and PD output voltage, PAC1720 readings, offsets, scaling, and calibration against instruments |
| Front USB behavior | 🔵 Planned | USB-C device enumeration, USB-A host enumeration, attachment priority, data switching, and USB-A power disable when USB-C is connected |
| Firmware update and recovery | 🔵 Planned | Flash-drive compatibility, valid and invalid update files, interrupted updates, and restart/recovery behavior |
| Ethernet and management | 🟠 Ongoing | Link negotiation, DHCP address assignment and renewal, mDNS resolution of `pdnode-mini.local`, HTML control, SNMP, Prometheus metrics collection, reconnects, and concurrent traffic |
| CAN and V_CAN power | 🔵 Planned | Transmit/receive, termination switching, bus-error recovery, V_CAN switching, load behavior, and monitoring |
| Fault handling | 🔵 Planned | Consumption-limit and short-circuit response, individual-output and system-wide output shutdown, supply dips, disconnects, fault reporting, and controlled recovery |
| Thermal and mechanical | 🔵 Planned | Temperature-sensor calibration, power-stage and connector temperatures, overtemperature and thermal-runaway detection and shutdown, heatsink contact, enclosure fit, cooling, and sustained combined loads |
| Endurance and regression | 🔵 Planned | Extended operation, repeated power cycles and USB attachments, configuration persistence, combined interface activity, and repeat testing after changes |

Results from these tests will determine the validated power budget, operating limits, and release readiness.

## Documentation and source files

| Resource | Contents |
|---|---|
| [Schematic PDF](src/HardwareDesign/PDNode_Mini/1.0.0/Doc/PDNode-Mini_100_Schematic.pdf) | Controller, interfaces, four PD channels, USB-A power, and supply circuitry |
| [PCB PDF](src/HardwareDesign/PDNode_Mini/1.0.0/Doc/PDNode-Mini_100_Board.pdf) | Board documentation |
| [KiCad project](src/HardwareDesign/PDNode_Mini/1.0.0/) | Editable schematic and PCB design |
| [Manufacturing documentation](src/HardwareDesign/PDNode_Mini/1.0.0/Fabrication/PDNode_DMT-HW-PDNM-MF-V100.pdf) | Stackup, fabrication requirements, assembly details, and component list |
| [Manufacturing outputs](src/HardwareDesign/PDNode_Mini/1.0.0/Fabrication/) | Gerbers, BOM, and component placement files |
| [Rev. 1.1.0 KiCad project](src/HardwareDesign/PDNode_Mini/1.1.0/) | Next hardware revision, with [schematic](src/HardwareDesign/PDNode_Mini/1.1.0/Doc/PDNode-Mini_110_Schematic.pdf) and [PCB](src/HardwareDesign/PDNode_Mini/1.1.0/Doc/PDNode-Mini_110_Board.pdf) PDFs |
| [Test-point access list](docs/Reports/PDNode-Mini_Required_Test_Points.md) | 83 individual bring-up and diagnostic access entries |
| [Enclosure and heatsink drawings](src/Enclosure/) | Top and bottom enclosure drawings, engraving files, and heatsink drawing |
| [Firmware sources](src/Software/PDnode-Mini/) | STM32CubeMX2 configuration, CMake project, and application firmware |
| [Firmware documentation](src/Software/PDnode-Mini/firmware/docs/README.md) | Architecture, interfaces, memory maps, update, calibration, faults, and verification |
| [MPQ4242 evaluation](src/Software/PDnode-Mini/MPQ4242-Component_Evaluation_and_Design_Limitations.md) | PD controller limitations found during development |

## License
### Software Components
This project's software is licensed under the **GNU Affero General Public License v3.0 (AGPL-3.0)**.
See the [Software License](LICENSE-AGPL) file for details.

#### What AGPL-3.0 means:

- ✅ **You can** freely use, modify, and distribute this software
- ✅ **You can** use this project for personal, educational, or internal purposes
- ✅ **You can** contribute improvements back to this project

- ⚠️ **You must** share any modifications you make if you distribute the software
- ⚠️ **You must** release the source code if you run a modified version on a server that others interact with
- ⚠️ **You must** keep all copyright notices intact

- ❌ **You cannot** incorporate this code into proprietary software without sharing your source code
- ❌ **You cannot** use this project in a commercial product without either complying with AGPL or obtaining a different license

### Hardware Components
Hardware designs, schematics, and related documentation are licensed under the **Creative Commons Attribution-NonCommercial-ShareAlike 4.0 International License (CC BY-NC-SA 4.0 International License)**. See the [Hardware License](LICENSE-CC-BY-NC-SA) file for details.

#### What CC BY-NC-SA 4.0 means:

- ✅ **You can** study, modify, and distribute the hardware designs
- ✅ **You can** create derivative works for personal, educational, or non-commercial use
- ✅ **You can** build this project for your own personal use

- ⚠️ **You must** give appropriate credit and indicate if changes were made
- ⚠️ **You must** share any modifications under the same license terms
- ⚠️ **You must** include the original license and copyright notices

- ❌ **You cannot** use the designs for commercial purposes without explicit permission
- ❌ **You cannot** manufacture and sell products based on these designs without a commercial license
- ❌ **You cannot** create closed-source derivatives for commercial purposes
- ❌ **You cannot** use the designer's trademarks without permission

### Commercial & Enterprise Use

Commercial use of this project is prohibited without obtaining a separate commercial license. If you are interested in:

- Manufacturing and selling products based on these designs
- Incorporating these designs into commercial products
- Any other commercial applications

Please contact me through any of the channels listed in the [Contact](#contact) section to discuss commercial licensing arrangements. Commercial licenses are available with reasonable terms to support ongoing development.

## Contact

For questions or feedback:
- **Email:** [dvidmakesthings@gmail.com](mailto:dvidmakesthings@gmail.com)
- **GitHub:** [DvidMakesThings](https://github.com/DvidMakesThings)

## Contributing

Contributions are welcome! As this is an early-stage project, please reach out before 
making substantial changes:

1. Fork the repository
2. Create a feature branch (`git checkout -b feature/concept`)
3. Commit your changes (`git commit -m 'Add concept'`)
4. Push to the branch (`git push origin feature/concept`)
5. Open a Pull Request with a detailed description
