# PDNode-Mini - Hardware driver documentation

Every external component has one driver in `firmware/drivers/<component>/`. A driver knows only its component. Bus access goes through the BSP (`bsp_i2c`, `bsp_smbus`, `bsp_xspi`) or through callbacks, and board wiring (addresses, channels, shunts) comes from `CONFIG.h` part C. The full function documentation is in the header files (Doxygen comments).

| Component | Driver | Bus | Used by |
|---|---|---|---|
| MPQ4242 USB-C PD controller | `drivers/mpq4242` | I2C1 behind TCA9548A | `services/pd_ports` |
| TCA9548A I2C switch | `drivers/tca9548a` | I2C1 | `services/pd_ports` |
| MCP23017 port expander | `drivers/mcp23017` | I2C1 | `services/pd_ports`, `services/power_mon` |
| PAC1720 current/voltage monitor | `drivers/pac1720` | I2C2 (SMBus) | `services/usba_ports` |
| KSZ8081RNA Ethernet PHY | `drivers/ksz8081` | MDIO (callbacks) | `port/mx_phy1.c` |
| AT24C256C EEPROM | `drivers/at24c256` | I2C1 | `services/settings/nvm_store` |
| W25Q128JV serial flash | `drivers/w25q128jv` | XSPI1 | `services/fw_update`, `services/measurement_log` |

The CD74HC4067 analog multiplexer and the INA190A1 amplifiers have no register interface. `services/power_mon` handles them (select lines through the MCP23017, conversion on ADC3). The AP22653 power switches are plain enable and fault signals in `services/usba_ports`.

## 1. MPQ4242

Register map: MPS MPQ4242 datasheet rev. 1.0, section "I2C register map". All controllers have address 0x61. The caller selects the TCA9548A channel and holds the I2C bus lock.

| Function | Capability |
|---|---|
| `mpq4242_identify()` | Checks manufacturer ID (0x09) and device ID (0x58) |
| `mpq4242_read_status()` | Reads and decodes STATUS1, STATUS2, STATUS3, FW_REV, MAX_REQ_CUR, VOUT_H/L, IOUT_LIM, CTL_SYS2 |
| `mpq4242_read_reg()` | Reads one register |
| `mpq4242_write_reg()` | Writes one register; enables the device clock first (CLK_ON), which is stopped without a sink |
| `mpq4242_set_output()` | Writes VOUT_L, VOUT_H and IOUT_LIM, sets CTL_SYS2.I2C_CTL_VOUT_EN when it is not set, sets CTL_SYS0.GO_BIT, waits up to `CFG_MPQ4242_GO_TIMEOUT_MS` (50 ms) until the controller clears GO_BIT, and reads VOUT_H/L, IOUT_LIM and I2C_CTL_VOUT_EN back. Reserved bits are kept; I2C_CTL_VOUT_EN stays set |
| `mpq4242_release_output()` | Clears CTL_SYS2.I2C_CTL_VOUT_EN: the USB PD engine controls VOUT again; the other bits are kept |
| `mpq4242_set_line_drop()` | Sets the line drop compensation (PWR_CTL1.LINE_DROP_COMP, 18h bits 2:1); the other bits are kept |
| `mpq4242_set_pps_5a()` | Sets or clears CTL_SYS5.PPS_3A_5A (APDO current after a power reduction: 3 A or 5 A); the other bits are kept. Not used while `CFG_PD_OUTPUT_I2C_CONTROL` = 1, because no APDO is advertised then |

Decoded status: sink attached, CC polarity, fault, short to supply, constant-current limiting, NTC event, input-low flags, over-temperature warnings, selected PDO index and type (fixed / PPS), contract power (0.5 W steps), capability mismatch, give-back, 5 A cable, firmware revision, maximum requested current (20 mA steps), output voltage setting, constant-current limit setting (IOUT_LIM, 50 mA steps), I2C control of VOUT and IOUT_LIM (CTL_SYS2.I2C_CTL_VOUT_EN).

Reading STATUS1 and STATUS2 clears them, so exactly one poll reports an event. `pd.fault_events` counts them.

STATUS1 bits (datasheet, register 0x30): D7 ATTACHED, D6 NTC2_ENTER, D5 POL, D4 SHORT_VBATT, D3 FAULT, D2 OTP_PAGE, D1 CC_CV, D0 NTC_ENTER. OTP_PAGE is 1 on a controller with a programmed factory configuration (MPQ4242-0001): 0x04 without a sink is the normal reading. FAULT only says that one of over-current, over-temperature or a pin short to the supply occurred. CC_CV says that the output was in its constant-current limit at some time since the last read. A sink with input capacitance also causes this for a moment. In fixed-PDO mode the controller answers a current above its constant-current limit with a hard reset, and a persisting over-current with hiccup mode. It protects itself without the firmware. VCONN is limited to 100 mW unless GPIO2 is configured for a VCONN supply. The FAULT pin of the controller is not connected to the MCU on this hardware. The firmware sees faults only through the status poll (`CFG_POWER_POLL_PERIOD_MS`).

When a poll reads STATUS1.FAULT, the firmware records these values before it reacts: the registers of this poll and of the poll before, the phase of the connection (no sink, attach, negotiation, change of the selected object, stable contract), VBUS, and the times since enable, attach and the last change of the selected object. The parameters are `pd.fault_registers`, `pd.fault_phase`, `pd.fault_vbus` and `pd.fault_time`. `pd.fault_setpoint` holds the output voltage and current limit settings with the profile in effect. The firmware also writes two lines to the event log. At the first poll that reads an over-current (FAULT with CC_CV) it disables the port, as if it was switched off by the user (`pd.enable` = 0, stored, log "PD port 1: over-current, port disabled"): no fault recovery and no latch; the port stays off until it is enabled again, and the health flag `pd_fault` stays set until then. Another fault switches the port off after `CFG_PD_FAULT_CONFIRM_POLLS` polls in a row with the fault bit (default 10) and is then handled by the fault recovery (manual by default: off until `pd.fault_clear` or until it is switched off and on).

Power data objects (`mpq4242_pdo.c`, no bus access, tested on the PC):

| Function | Capability |
|---|---|
| `mpq4242_read_identity()` | Suffix and revision of the factory (OTP) configuration, registers 33h and 34h |
| `mpq4242_read_pdo_image()` | Reads the registers 00h..15h: the seven power data objects the controller advertises |
| `mpq4242_write_pdo_image()` | Writes the objects of an image (HOST_SET is left as it is) and reads them back |
| `mpq4242_send_source_capabilities()` | Makes the controller send its capabilities again (CTL_SYS1.SEND_SRC_CAP) |
| `mpq4242_pdo_decode()`, `mpq4242_pdo_encode()` | Conversion between the registers of one object and type, voltage, lowest voltage and current; the encoder rejects an object outside the limits of the device |
| `mpq4242_pdo_image_equal()`, `mpq4242_pdo_image_max_power_mw()` | Comparison of two images; largest voltage x current of the enabled objects |
| `mpq4242_contract()` | Contract values from the status and the objects: the voltage of the selected fixed object and the current that follows from the contract power |
| `mpq4242_output_target()` | Output voltage and constant-current limit of the active fixed contract, see "Output control" below |
| `mpq4242_pdo_image_has_pps()`, `mpq4242_pdo_image_disable_pps()` | Whether an image advertises an APDO; clearing the enable bits of all APDOs of an image (their values are kept) |
| `mpq4242_pps_5a_required()` | Whether an enabled APDO of an image advertises more than 3 A (CTL_SYS5.PPS_3A_5A needed) |

The driver checks these limits of an object:

- Object 1 is fixed 5 V with a current of 20 to 5000 mA.
- Fixed objects: 5000 to 22500 mV.
- PPS objects: the lowest voltage from 3300 mV and below the highest voltage.
- Current up to 5000 mA.
- Voltage (PPS: highest voltage) x current of an enabled object up to 100 W.
- Resolution 100 mV, 20 mA for fixed objects, 50 mA for PPS objects.

The upper limits are the recommended operating conditions of the datasheet (output voltage 3.3 V to 22.5 V, output current "5A or 100W peak"). The driver therefore refuses a PPS object of 21 V and 5 A. Its current has to be 4750 mA or less.

Fitted variant: MPQ4242GVE-0001-AEC1, whose one-time programmable memory holds a 45 W configuration and cannot be written again (datasheet, ordering information; specification section 21.1). The objects written through I2C are volatile. The firmware reads the variant from the controller (`pd.controller`) and does not assume register compatibility with the SC87580Q of the original design.

The register map of the MPQ4242 has no register for a measured output voltage, output current or output power. The controller reports the number of the selected object, the contract power (STATUS3), the current the sink requested with the capability mismatch bit (MAX_REQ_CUR) and the output voltage setting (VOUT). The firmware therefore keeps these values apart:

| Value | Source | Parameter |
|---|---|---|
| Output voltage of a port | Measured by the ADC of the MCU through the analog multiplexer | `pd.measured_voltage` |
| Output current and power of a port | Not measured on hardware 1.0.0 (no current sensor in the port outputs; the IMON output of the controller is not routed to the MCU) | `pd.measured_current`, `pd.measured_power`: always not available |
| Contract power | STATUS3 | `pd.contract_power` |
| Contract voltage | Voltage of the selected fixed object. For a PPS contract the controller does not report the voltage the sink requested: not available | `pd.contract_voltage` |
| Contract current | Contract power divided by the voltage of the selected object | `pd.contract_current` |

The service `services/pd_ports` uses these functions to keep a stored profile in the controller of every port that is in the mode "stored profile": it reads the objects back every 2 s and writes them again when they differ (for example after the controller was switched off and on, which restores its factory configuration). A port in the mode "factory configuration" keeps the objects of the controller; only while the output is controlled through I2C (below) the enable bits of its APDOs are cleared. The controller starts with its factory objects, and a sink that is already plugged in negotiates with those before the first poll can write the stored profile. Sending the capabilities again (CTL_SYS1.SEND_SRC_CAP) does not make every sink negotiate again: a 20 V 5 A decoy with a 5 A cable kept PDO1 (5 V) although the controller held 20 V 5 A and reported the 5 A cable. The first write after a controller start is therefore followed by a USB PD hard reset (PD_CTL2.HDRST) when a sink is attached, so that the sink negotiates from the start with the stored objects; its supply drops for a moment less than a second after it was switched on. Later writes (an applied profile change) only send the capabilities again. Without a sink only the objects (and the PDO1 voltage) are written; nothing is sent, and the controller offers the objects when a sink attaches. Not verified on hardware.

Output control (`CFG_PD_OUTPUT_I2C_CONTROL` = 1, the default). The firmware sets output voltage and constant-current limit of every controller through I2C and leaves CTL_SYS2.I2C_CTL_VOUT_EN set from the first contract with another object than object 1; the USB PD engine still negotiates, checks the cable and reduces the power. `services/pd_ports` compares VOUT_H/L, IOUT_LIM and I2C_CTL_VOUT_EN with the target in every status poll and calls `mpq4242_set_output()` when they differ: after a new or changed contract, a change of the contract power (power reduction), and a controller that started again. Without a contract (no sink, a sink that has not negotiated yet, or one that uses QC or FCP) no setting is written and I2C_CTL_VOUT_EN is cleared, so that the controller sets VOUT itself. Measured on PD-Port1 (2026-12-21) with the bit left set after a 9 V contract: QC2 and FCP requests for 9 V were acknowledged, VBUS stayed at 5.11 V; with the bit clear both gave 8.95 V. Verified with the firmware that clears the bit (same day): after a 9 V contract and detach, QC2 and FCP both gave 8.95 V.

Object 1 (5 V) as the first contract of a sink: the controller does not complete a GO_BIT. Observed on the board (event log, 2026-12-21): GO_BIT stays set at 5150 mV and at every setting after it until the sink is removed ("GO_BIT stuck, CTL_SYS0 01h"), and because the PD engine does not change VOUT while I2C_CTL_VOUT_EN is set, the output stayed at 5.1 V with a 12 V contract. With 9 V as the first contract, 9, 12, 15 and 20 V were applied. The firmware therefore leaves VOUT to the PD engine while object 1 is the first contract: it clears an I2C_CTL_VOUT_EN left from an earlier sink (`mpq4242_release_output()`), sets neither VOUT nor IOUT_LIM, and reports `pd.output_state` 0. The PD engine makes the first change of the voltage; the firmware takes control at that contract. After that, object 1 is set like any other object. Verified on PD-Port1 (2026-12-21): 5 V first, then 9 V (8.95 V measured), then 5 V (5.11 V measured).

A sink can restart with object 1 between two polls (short interruption of the connection, hard reset). No poll then reads "no contract", and setting object 1 fails as above (seen on 2026-12-21 when the connection was interrupted by accident). When object 1 cannot be set, the next poll checks the measured VBUS: up to `CFG_PD_PDO1_VBUS_MAX_MV` (6 V) VOUT is left to the controller without an error, above it the failure is logged and reported. Verified on PD-Port1 (2026-12-21): of 31 detach/attach cycles of 0.37 s from 9 V one fell between two polls and was handled this way, without an error.

Line drop compensation (`CFG_PD_LINE_DROP_COMP`, default 2 = 300 mV at 3 A): the controller raises the output with the output current, by the same amount at every output voltage. The firmware sets it at the first contact with a controller and checks it every `CFG_PD_PROFILE_CHECK_MS` (2 s), because the register is volatile. Reason: 174 mOhm between PDNode and an FNB-C2 meter behind a USB-C cable, 4.80 V at 0.9 A with a 5 V contract. 600 mV (code 3) is refused at build time, 5.1 V would exceed 5.5 V at the connector. Measured on PD-Port1 (2026-12-21, code 2, FNB-C2, against the same sweep without compensation): +120 mV at 1 A, +238 mV at 2 A, +331 mV at 2.8 A, the same within 6 mV at 5, 9, 12, 15 and 20 V. That is 1.2 times the datasheet value, the ratio of the 12 mOhm shunts to RSENS = 10 mOhm, and gives about 355 mV at 3 A. Not measured above 2.8 A.

Level at 5 V without load, measured on PD-Port1 (2026-12-21, CTL_SYS17.VBUS_VOLTAGE = 3 in every case; `CFG_PD_PDO1_VOLTAGE_CODE` is 2 = 5.10 V since then, 5.06 V measured when the firmware sets object 1): 5.11 V after an attach and when the firmware sets object 1; 4.96 V when the controller sets VOUT itself, after a first 5 V contract, a BC1.2 handshake or a return from QC or FCP. The controller uses VBUS_VOLTAGE for the attach level only and 5.00 V after that.

The target (`mpq4242_output_target()`):

| State | VOUT | Current limit in effect (IOUT_LIM = this x 12/10, see below) |
|---|---|---|
| Fixed object 2..7 selected | Voltage of the object | Contract power (STATUS3) / voltage of the object, at most the current of the object, at most 3 A below 20 V, at most 3 A without a 5 A cable |
| Object 1 selected, first contract of the sink | Not written, PD engine | Not written |
| Object 1 selected after another object | 5.00 V + CTL_SYS17.VBUS_VOLTAGE x 50 mV | As above with 5 V |
| No contract, also no sink | Not written, controller (I2C_CTL_VOUT_EN cleared) | Not written |
| PPS object selected | Not written | Not written |

Register values: VOUT code = (VOUT - 2.5 V) / 10 mV, VOUT_H = code >> 3, VOUT_L[2:0] = code & 7 (12 V: 950 = 76h / 6; 20 V: 1750 = DAh / 6). IOUT_LIM[6:0] = register current / 50 mA. The register current is the limit in effect x `CFG_PD_SHUNT_UOHM` / `CFG_MPQ4242_RSENS_UOHM` (12/10, current sense below), rounded down to 50 mA, at least 1 A (14h), at most 6.35 A (7Fh): 2 A = 2.4 A = 30h, 3 A = 3.6 A = 48h, 5 A = 6.0 A = 78h. The VOUT slew rate is at least 1 V/ms (SLEW_RATE), so GO_BIT clears within 19.2 ms for 3.3 V to 22.5 V. GO_BIT is always set from 0: writing 1 over a GO_BIT that is still set does not start a change. A GO_BIT found set (a change the controller did not complete, for example GO_BIT written during the hard reset that follows a quick off/on of the port) is cleared before the new change, and GO_BIT is cleared after a time-out, so that the retry starts a change. I2C_CTL_VOUT_EN is cleared after a time-out too, so that the PD engine can set VOUT for the next contract. A setting counts as applied only after the firmware has written it and GO_BIT has cleared; VOUT_H/L and IOUT_LIM that merely hold the target do not count, because the registers change during a negotiation without a write from the firmware. The firmware writes the setting again when the target changes, when the registers no longer hold the applied setting, or when I2C_CTL_VOUT_EN is clear. A setting that could not be applied is logged once per setting with the step that failed and the register value read there, marks the port (`pd.output_state` 3, health "output not set") and is tried again after `CFG_PD_OUTPUT_RETRY_MS` (1 s); a different setting is tried at once. The setting follows a contract change at the next status poll (`CFG_POWER_POLL_PERIOD_MS`, 250 ms).

The controller does not report the voltage a sink requests inside a PPS range, so the firmware cannot set VOUT for it. While the output is controlled through I2C, APDOs are therefore not advertised: the enable bits of the APDOs are cleared in the factory objects of the controller and left out of a stored profile when it is written (the stored profile keeps them). Control is taken only once the controller advertises no APDO. With `CFG_PD_OUTPUT_I2C_CONTROL` = 0 the firmware writes none of VOUT_H/L, IOUT_LIM, GO_BIT and CTL_SYS2, and the objects are advertised as configured.

Not verified on hardware: the behaviour at a contract change between two polls.

Protection settings (`mpq4242_pdo.c` for the table and the checks, `mpq4242.c` for the bus access):

| Function | Capability |
|---|---|
| `mpq4242_protection_reg()`, `mpq4242_protection_default()`, `mpq4242_protection_valid()` | Register, bit field, datasheet default and valid codes of a setting |
| `mpq4242_protection_get()`, `mpq4242_protection_put()` | Field value from and into a register value |
| `mpq4242_read_protection()` | Reads all settings from the controller |
| `mpq4242_write_protection()` | Writes the settings that differ and reads them back |

These are all protection fields the datasheet makes writable through I2C while the controller negotiates USB PD. The firmware offers exactly the codes of the datasheet and applies no other limit. The registers are volatile: after the enable input was low, the controller holds its factory configuration again. `services/pd_ports` therefore writes the stored settings again (mode `pd.prot_mode` = 1, checked every 2 s like a stored profile).

| Parameter | Field | Register | Codes | Datasheet default |
|---|---|---|---|---|
| `pd.prot_otp_threshold` | OTP_THRESHOLD | 19h [2:0] | 155, 165, 175, 185 degC | 175 degC |
| `pd.prot_otw1_threshold` | OTW1_THRESHOLD | 19h [5:3] | off, 105 to 165 degC in steps of 10 degC | 135 degC |
| `pd.prot_otw2_threshold` | OTW2_THRESHOLD | 2Dh [3:1] | off, 105 to 165 degC in steps of 10 degC | 155 degC |
| `pd.prot_cc_blank_time` | CC_BLANK_TIMER | 22h [5:4] | 0, 2, 16, 32 ms | 16 ms |
| `pd.prot_peak_limit` | PEAK_CL | 2Eh [7:6] | 8, 12, 16, 20 A | 20 A |
| `pd.prot_vin_low1_threshold` | VBATT_LOW_THLD1 | 2Bh [7:4] | off, 12.6 to 7.0 V in steps of 0.4 V | 11.4 V |
| `pd.prot_vin_low2_threshold` | VBATT_LOW_THLD2 | 2Bh [3:0] | off, 11.8 to 6.2 V in steps of 0.4 V | 9.0 V |
| `pd.prot_vin_low3_threshold` | VBATT_LOW_THLD3 | 2Ch [7:4] | off, 9.8 to 4.2 V in steps of 0.4 V | 6.2 V |
| `pd.prot_vin_low_blank_time` | VBATT_LOW_BLK | 2Ch [3:2] | 10, 160, 320, 640 ms | 320 ms |
| `pd.prot_vin_low1_power` | VBATT_LOW1_PDP | 23h | 0.5 W per step | 45 W |
| `pd.prot_vin_low2_power` | VBATT_LOW2_PDP | 25h | 0.5 W per step | 15 W |
| `pd.prot_otw1_power` | OTW1_PDP | 27h | 0.5 W per step | 45 W |
| `pd.prot_otw2_power` | OTW2_NTC_PDP | 29h | 0.5 W per step | 30 W |

The VBATT_* fields are the register names of the datasheet. They are thresholds on the supply input of the controller, which on this board is the 18 V rail of the mains supply. Below threshold 1 and 2 the controller reduces the advertised power to the given value. Below threshold 3 it shuts down. The thresholds have 800 mV hysteresis, the temperature warnings 20 degC. The controller waits 16 s before it restores the power (datasheet).

The defaults in the table are those of the datasheet for the generic part. The values of the fitted MPQ4242GVE-0001 are in its factory configuration, and the firmware reads them from the controller: `pd.prot_copy` takes them over into the stored settings. The stored settings start with the datasheet defaults and are not written to a controller until `pd.prot_mode` is set to 1.

Protection of the controller that the firmware does not offer, with the reason:

| Item | Reason |
|---|---|
| Output current limit IOUT_LIM (1Ch, 1 to 6.35 A) | Not a setting of its own: it is part of the output control above and follows the selected object. It takes effect only while I2C_CTL_VOUT_EN = 1 |
| Objects advertised below an input voltage or above a temperature threshold (PDO_SELECT, 24h, 26h, 28h, 2Ah) | Part of the power profile, not a protection threshold |
| NTC settings (NTC_MODE, NTC_HYSTERESIS, NTC_CTL_RP) | Depend on the fitted NTC circuit; the factory configuration matches the board |
| VBUS under-voltage threshold of PPS (PPS_MIN_SEL) | Selects between two fixed thresholds defined by the PD specification |
| Input over-voltage protection | Factory trim only, not a register. The MPQ4242-0001 has it: about 22 V rising, about 20 V falling |
| Output over-voltage protection (117 % of the reference, absolute about 25 V), input under-voltage lockout (4.3 V), hiccup after over-current | Fixed in the controller |

Not verified on hardware: writing a protection setting and its effect.

Current sense: the MPQ4242 measures the output current across the shunt in the USB ground return (ISENS+ / ISENS-). All its current values (IOUT_LIM, the IMON output) are scaled for RSENS = 10 mOhm, an OTP setting. Hardware 1.0.0 is reworked to 12 mOhm shunts (R93, R115, R137, R159, Isabellenhuette SMS-R012-1.0; `CFG_PD_SHUNT_UOHM`). The rework was needed because the 4-pad footprint did not connect the sense pads of the 2-terminal resistors first fitted. With 12 mOhm the converter limits at 10/12 of its setting. The output control therefore writes IOUT_LIM = limit x 12/10 (a 3 A limit is 48h, 3.6 A in the register), and `pd.iout_limit`, the event log, `pd.fault_setpoint` and the fault log give the limit in effect, IOUT_LIM x 10/12 (3.6 A becomes 3.0 A). The limit holds only while the whole return current of the sink flows through the shunt. A second ground connection between the sink and the PDNode bypasses it: on the bench, the PC connection of a USB-C tester (FNIRSI FNB-C2) between port and sink together with the management USB of the PDNode on the same PC carried about a third of the current, the sense voltage at 2 A was 15.9 mV instead of 24 mV and the limit acted correspondingly higher. Without that connection 24.6 mV were measured at 2 A (TP807/TP808, port 1).

Source capabilities: the MPQ4242 sends Source_Capabilities 17 times over about 2.6 s after a device attaches and then stops (reported for the EVQ4242-VE-00B on the MPS forum, thread 4915). USB PD allows 50 messages 100 to 200 ms apart, 5 to 10 s. The Raspberry Pi 5 answers only after about 5.2 s. While a device is attached without a contract, the power task therefore sets CTL_SYS1.SEND_SRC_CAP every `CFG_PD_CAPS_RESEND_PERIOD_MS` (200 ms, at most once per poll) from 3 s after attachment (`CFG_PD_CAPS_RESEND_START_MS`, after the controller's own offers) until at most 20 s after attachment (`CFG_PD_CAPS_RESEND_WINDOW_MS`). After a hard reset (the first profile write after a controller start, or `pd.hard_reset`) both times count again from the hard reset, so the repeated offers do not interrupt the new negotiation. A device that negotiates within the first 3 s is not affected. The event log records "contract after n repeated offers" or "no contract after n repeated offers".

Observed on the board (2026-12-16, PD-Port2, firmware before the hard reset was added): the stored 100 W profile was in the registers 00h..15h, the controller reported a 5 A cable (FW_REV.CABLE_CAP), and a 20 V 5 A decoy stayed at PDO1 (5 V, no capability mismatch) after the capabilities were sent again. Not verified on hardware: the hard reset after the first profile write and the contract that follows, that driving the enable input low restores the factory configuration, and operation above 45 W. For the last point the datasheet names an item that belongs to the electrical validation and is not handled by the firmware: an external high-side MOSFET "can be added to improve system efficiency, especially for PD applications exceeding 45W". The constant-current limit (IOUT_LIM, default 3.6 A) is set by the output control above. The datasheet describes no change of IOUT_LIM by the PD engine: with `CFG_PD_OUTPUT_I2C_CONTROL` = 0 the limit is the value of the factory configuration for every contract. The firmware reads the factory contents of the registers 00h..15h of the fitted MPQ4242-0001 from the device at run time (`pd.advertised<k>`) and does not assume them.

## 2. TCA9548A

| Function | Capability |
|---|---|
| `tca9548a_init()` | Checks that the switch answers; pulses the reset line when it does not; disconnects all channels |
| `tca9548a_select()` | Connects a set of channels and reads the control register back |
| `tca9548a_reset()` | Hardware reset; releases a downstream bus that a device holds low |

## 3. MCP23017

Used with the power-on register layout (IOCON.BANK = 0).

| Function | Capability |
|---|---|
| `mcp23017_init()` | Sets outputs and their levels; the output latches are written before the direction registers, so outputs go straight to the requested level |
| `mcp23017_write()` | Changes selected output pins of one port |
| `mcp23017_read_latch()`, `mcp23017_read_pins()` | Read the output latch or the pin levels |

The firmware resets the expander at start-up only when it fails to answer. The expander keeps its outputs while the MCU restarts, so a firmware restart does not interrupt enabled PD ports.

## 4. PAC1720

Register map: Microchip PAC1710/20 datasheet DS20005386C. The driver writes the configuration of a channel and reads it back. It scales the readings by the sampling configuration in the device: source voltage with 40 V full scale, sense voltage signed with width and range from the sampling configuration register.

| Function | Capability |
|---|---|
| `pac1720_identify()` | Checks product and manufacturer ID |
| `pac1720_measure()` | Bus voltage in mV and shunt current in mA of one channel, with the full scale of the range in use |
| `pac1720_configure()` | Writes sampling time, averaging and range of the current measurement, sampling time and averaging of the voltage measurement, the four limits and the alert mask of one channel, and reads them back |
| `pac1720_read_limit_status()` | Reads the high and low limit status registers (cleared by reading) and returns the violated limits per channel |
| `pac1720_read_reg()` | Register read for diagnostics |
| `pac1720_config_valid()` and the conversion functions in `pac1720_conv.c` | Check of a channel configuration and conversion between physical units and register codes; no bus access, tested on the PC |

Configuration range: current sampling time 2.5 to 320 ms, voltage sampling time 2.5 to 20 ms, averaging off or 2, 4, 8 samples, sense range +/-10, 20, 40 or 80 mV (0.5, 1, 2 or 4 A with the 20 milliohm shunt). Voltage limits have a resolution of 156.25 mV, current limits of 1/127 of the range. The defaults in `CONFIG.h` are the power-on values of the device.

Board-specific correction: the 100 ohm series resistors in the sense lines shift the current reading by about -0.5 A. `services/usba_ports` adds `CFG_PAC_CURRENT_OFFSET_MA` (500 mA, measured during bring-up) while the port is on. The calibration is applied after this correction. The correction is not applied to the limits: the PAC1720 compares a current limit with its own, uncorrected reading.

The service `services/usba_ports` writes the stored configuration at start-up, after every change and whenever the PAC1720 answers again after a failure, and reports violated limits (`usba.limit_status`, health flag `usba_limit`). It does not switch a port off.

## 5. KSZ8081RNA

Independent of the MCU: register access through two MDIO callbacks. `port/mx_phy1.c` connects the driver to the PHY interface that the generated LwIP Ethernet code expects, performs the hardware reset and drives the link LED.

| Function | Capability |
|---|---|
| `ksz8081_init()` | Checks the PHY identifier, starts auto-negotiation |
| `ksz8081_get_link()` | Link state, speed (10/100) and duplex from PHY Control 1 |
| `ksz8081_set_power_down()` | Power-down mode |
| `ksz8081_read_reg()` | Register read for diagnostics |

Registers 0..5 follow IEEE 802.3 clause 22. The operation-mode decoding of register 0x1E was exercised during bring-up. Checked against the KSZ8081RNA datasheet (DS00002199A) on 2026-12-16: register numbers, the BMCR and BMSR bits, the interrupt enables of 0x1B (bit 10 link down, bit 8 link up) and the operation-mode codes of 0x1E. 0x1F is defined but not used.

Link state handed to the network stack (`port/mx_phy1.c`): the link monitor thread of the generated Ethernet code reads it every 100 ms and passes every change to LwIP (link up or down, MAC speed and duplex). A link that comes up, or changes speed or duplex, is passed on at once. A link loss is passed on only when the PHY has read "down" for `CFG_ETH_LINK_LOSS_CONFIRM_MS` (300 ms); a failed MDIO read counts as "down" (and sets the health flag `phy` for that read). Shorter interruptions - contact bounce while a cable is plugged in, a single failed read - are ignored and logged as "NET: n link interruption(s) shorter than 300 ms ignored", at most once per `CFG_ETH_LINK_LOG_INTERVAL_MS` (5 s). Without this delay every interruption would reach LwIP, which drops outgoing frames while the link is down and restarts its mDNS announcement when it returns. The link LED and `net.link` show the state handed to the stack.

When LwIP reports the link up again, `services/net/net.c` sends the waiting data of every TCP connection at once and restarts its retransmission back-off (`tcp_rexmit_rto()`, `nrtx` 0). Without this the retransmission time-out doubles with every attempt while the cable is out, and replies, handshakes and connection ends wait up to many seconds after the cable is back. Link changes are logged by the same callback when they happen ("NET: link down", "NET: link up, 100 Mbit/s full duplex"); the network task logs only address changes. The PC-side test `phy` covers the debounce; the TCP part and the behaviour with a real cable are not verified on hardware.

## 6. AT24C256C

| Function | Capability |
|---|---|
| `at24c256_probe()` | Checks that the device acknowledges |
| `at24c256_read()` | Reads a range |
| `at24c256_write()` | Writes a range across page boundaries (64-byte pages) and waits for the write cycle after each page |

The HAL counts the entire transfer against one deadline. The higher-priority power task can interrupt a console or HTTP transfer for about 56 ms while sampling both current channels. I2C1 data transfers, including EEPROM and port expander accesses, therefore use `CFG_I2C_TIMEOUT_MS` (100 ms). Address probes retain a 25 ms timeout. The EEPROM's internal write cycle is checked separately by polling for an acknowledgement after each page.

Data layout: see EEPROM memory map.

## 7. W25Q128JV

Commands: 0x9F JEDEC ID, 0x05 status, 0x06 write enable, 0x20 4 KB sector erase, 0xD8 64 KB block erase, 0x02 page program, 0x0B fast read with 8 dummy cycles. All functions take a mutex and can be called from any task. The calling task sleeps between status polls of an erase.

| Function | Capability |
|---|---|
| `w25q_probe()` | Reads and checks the JEDEC ID (EF 40 18) |
| `w25q_read()` | Reads a range |
| `w25q_program()` | Programs erased memory across page boundaries |
| `w25q_erase()` | Erases a range in 4 KB units, using 64 KB erases where possible |

The driver uses fast read because the generated XSPI clock is 72 MHz. Erase and program time-outs in `CONFIG.h` section C8 were entered without a local copy of the datasheet and are marked accordingly.

## 8. Board support package

| Module | Peripheral | Notes |
|---|---|---|
| `bsp_system` | time base, reset cause, unique ID, IWDG, CRS, RNG, CRC | CRC-32/MPEG-2 on the CRC unit; random numbers from the RNG |
| `bsp_gpio` | discrete signals | logical states, polarity from `CONFIG.h` |
| `bsp_i2c` | I2C1 | recursive bus mutex, error counter |
| `bsp_smbus` | I2C2 as SMBus host | blocking read/write byte on top of the interrupt-driven HAL2 driver |
| `bsp_adc` | ADC3 | channel selection, averaging, scaling to mV |
| `bsp_can` | FDCAN1 | start, bit rates, receive queue, Classic and FD transmission with or without bit-rate switching, status, bus-off recovery |
| `bsp_can_timing` | - | calculation of a bit timing (prescaler, segments) for a bit rate and a sample point from the kernel clock; no hardware access, tested on the PC |
| `bsp_xspi` | XSPI1 | single commands in indirect mode |
| `bsp_heartbeat` | TIM2 channel 4 | on/off or PWM, see `CFG_HEARTBEAT_PWM_HZ` |

### CAN bit rates

The STM32CubeMX2 configuration supplies the defaults (500 kbit/s nominal, 2 Mbit/s data at a kernel clock of 144 MHz) while the stored bit rates are 0. The nominal bit has 288 time quanta, with a sample point of 79.86%. The nominal synchronisation jump width is 58 quanta, equal to nominal segment 2. This applies to Classic CAN and the nominal phase of CAN FD. The FD data phase uses 36 quanta per bit, a 75% sample point and a jump width of 9 data quanta (125 ns), equal to data segment 2.

For another bit rate `bsp_can_set_bitrates()` calculates a timing that gives the rate exactly, with the smallest prescaler and the sample point nearest to the generated one. It caps each jump width at the new segment 2 length of that phase. A rate that cannot be reached exactly is rejected when it is written.

| Limit | Value | Reason |
|---|---|---|
| Nominal bit rate | up to 1 Mbit/s | Arbitration phase of ISO 11898-1 |
| Data bit rate | up to 8 Mbit/s, not below the nominal rate | Transceiver TCAN1044AV; value not checked against a local datasheet |
| Time of effect | at the next start (decision 10, README) | HAL2 accepts a new bit timing only while the FDCAN driver is in the idle state, before it is started |

The generated project does not enable the transmitter delay compensation. Data bit rates above the generated 2 Mbit/s have not been validated. Whether they work depends on the loop delay of the transceiver and the bus. When a stored rate cannot be set at the start, the generated timing is used and `can.bitrate_fallback` is 1.
