# PDNode-Mini integration test requirements

`PDNode_DMT-HW-PDNM-RQIT-V100` defines the commands, inputs and expected board responses for automated integration tests of the PDNode-Mini.

## Test setup and acceptance

- Record the hardware revision, firmware version, node ID, active bit rates, IP address and starting configuration. Test all four USB-C Power Delivery (PD) ports and both rear USB-A outputs.
- Use an isolated CAN bus with an acknowledging peer, Ethernet, a management USB host and a front USB memory stick as needed. Use a controlled supply, suitable sinks, loads and independent instruments for electrical checks. Record the fixture limits before testing. The firmware's parameter ranges do not specify measurement accuracy.
- Start output tests with all loads and the CAN connector supply off. Use a dedicated test board for resets, credential changes, manufacturing writes, history erasure and firmware replacement. Preserve needed data first. On completion or interruption, verify outputs off and restore the test configuration. Redact passwords, cookies and communities from reports.
- The test software shall evaluate each command and applicable instance separately. A case passes only when the reply and the observed effect match the required result.

## Shared parameter access

The test software shall obtain the parameter names, IDs, units, limits, instance counts and access flags from `GET /api/meta`. For each parameter, test the supported operations on every applicable interface. A count of 0 identifies a scalar. Otherwise, test instances 1 through `count`.

The high byte of `id` is the group and the low byte is the item. For example, PD2 enable is `pd.enable.2`, CAN group/item/instance `3/2/2` and SNMP object `1.3.6.1.4.1.68013.1.3.2.2`. The access flags are `0x01` read, `0x02` write, `0x04` secret, `0x08` action and `0x10` excluded from SNMP.

| ID | Input or operation | Required result |
|---|---|---|
| IT-P01 | Read every readable parameter, including all indexed entries | Decode each value using its registered type and unit. Use instance 0 for scalars and 1 through count for indexed values. Compare stable values across interfaces within the same operating state. |
| IT-P02 | Write each writable item with a valid value | Read back through a second interface and check the affected output or service. Unrelated instances retain their values. Verify stored settings after restart. |
| IT-P03 | Unknown ID, bad index, write to read-only item, malformed or out-of-range value | Report the corresponding error and leave the rejected item unchanged. Check earlier accepted items separately in multi-write requests. |
| IT-P04 | Write a Boolean action with 0, then 1 | Zero leaves the action idle. One triggers the specified operation. Verify completion separately from acceptance. Firmware slot actions take a slot number instead. |
| IT-P05 | Remove a measurement source while its output remains on | For an unavailable reading expect JSON `null`, CLI `not available`, CAN status 6, SNMPv2c `noSuchInstance` or v1 `noSuchName`, and no metric sample. Restore the source and verify recovery. |

## Classic CAN and CAN FD

For node `n`, use standard 11-bit IDs `0x100+n` for requests, `0x180+n` for replies and `0x200+n` for status. The default node is 1. Default rates are 500 kbit/s nominal and 2 Mbit/s data. Use CAN FD only with FD-capable equipment.

Send one request at a time. Parameter requests start with command, group, item and instance. Expect one reply with bit 7 set on the command, status, group and item. Multi-byte integers are little-endian. Status codes are 0 success, 1 unknown parameter, 2 invalid instance, 3 access denied, 4 invalid value, 5 operation failed and 6 unavailable.

| ID | Command or stimulus | Required result |
|---|---|---|
| IT-C01 | `GET 0x01` for a number, Boolean or IPv4 parameter | Return four value bytes on success, first octet first for IPv4. For text return status 4. Ignore value bytes on errors. |
| IT-C02 | `SET 0x02` with four value bytes | Apply the value and return the four-byte header. Reject a short value or a text target with status 4. |
| IT-C03 | `GET_TEXT 0x03` with byte offset, starting at 0 | Reassemble the formatted value in pieces of up to 4 Classic or 60 FD characters. Ignore FD zero padding. At or beyond the end return an empty piece. |
| IT-C04 | `SET_TEXT 0x04` with offset and text | Start at 0 and advance by the accepted length. Commit on a piece shorter than 3 Classic or 59 FD bytes, including an empty final piece. Ignore padding after the first zero. Reject a gap or mismatched continuation with status 4. |
| IT-C05 | Wrong node, extended ID, remote frame or fewer than four request bytes | Send no command reply. An unsupported opcode with a known parameter returns status 3. A subsequent valid request succeeds. |
| IT-C06 | Change `can.node_id` within 1..127, `can.tx_fd` and `can.tx_brs` | Acknowledge using the previous settings. Subsequent traffic uses the new ID and selected transmit format regardless of request format. Bit-rate switching applies only to FD. Verify an FD text reply longer than eight bytes. |
| IT-C07 | Set `can.status_period` to 1000 ms, then 0 | Observe periodic eight-byte status, then silence on the status ID. Decode low 16 health bits, voltage in mV, signed current in mA, enable and attachment masks. Bit 0 represents PD1. Missing voltage/current use `0xFFFF`/`0x8000`. |
| IT-C08 | Set `can.nominal_bitrate` and `can.data_bitrate` | Reject unrealizable pairs or data below nominal. Accepted changes set `sys.restart_required`. After restart verify communication, active rates and sample points. Zero selects generated timing for that phase. |
| IT-C09 | Toggle `can.supply` and `can.termination` independently on a suitable fixture | Check pin feedback, connector supply, current and power, and the switched 120 Ohm termination. Confirm the other control is unchanged. |
| IT-C10 | Observe over Ethernet while starting and stopping peer traffic. Exercise controlled bus-off and recovery | Check frame counters, `can.peer` with its 3000 ms timeout, warning, passive and bus-off states, error counts and recovery count. Verify communication resumes. |

## SNMP

Use UDP port 161. Test v1 and v2c with the configured communities. Append group, item and instance to `1.3.6.1.4.1.68013.1`. Match the request ID in each reply.

| ID | Command or stimulus | Required result |
|---|---|---|
| IT-S01 | `GET` under `1.3.6.1.2.1.1` | Verify `sysDescr.0`, `sysObjectID.0`, `sysUpTime.0` and `sysName.0` against product, enterprise root, uptime in hundredths of a second and hostname. |
| IT-S02 | `GET` each exposed object | Return INTEGER for Boolean/signed values, Gauge32 for unsigned values, OCTET STRING for text and IpAddress for IPv4. Hide secrets, actions and entries with flag `0x10`. |
| IT-S03 | `GETNEXT` from before, inside and after the tree | Return the next readable, available object in increasing identifier order. At the end expect v2c `endOfMibView` or v1 `noSuchName`. |
| IT-S04 | `GETBULK` with non-repeaters and repeating columns | In v2c compare returned values to successive walks within the 484-byte message limit. Skip unavailable entries. Drop v1 bulk requests. |
| IT-S05 | `SET` with the write community, including several bindings | Verify changes in order. On a later error identify the failing one-based index, retain earlier successful writes and skip remaining bindings. |
| IT-S06 | Unknown object or bad instance. Try a read-only write, wrong type and invalid value | In v2c expect `noSuchObject` or `noSuchInstance` on reads and `notWritable`, `wrongType` or `wrongValue` on writes. In v1 expect `noSuchName` for missing or read-only objects and `badValue` for type or range errors. |
| IT-S07 | Change `snmp.community_ro`, `snmp.community_rw` and `snmp.enable` | Both valid communities can read. Only the write community can set. Drop unknown communities, read-community writes and malformed packets. When disabled, remain silent until re-enabled through another interface. |

## Ethernet, HTTP API and monitoring

Use TCP port 80. Send `Content-Length` with POST requests. Encode form fields as URL-encoded name/value pairs and send firmware images as raw bytes. Successful form requests return HTTP 200 with `ok=true`. On rejection, check the HTTP status, `error` and any failing `name`.

| ID | Command or stimulus | Required result |
|---|---|---|
| IT-H01 | Set `net.dhcp`, `net.ip`, `net.mask`, `net.gateway`, `net.dns`, `net.hostname` and `net.mdns` | Mark restart required. After reboot check static settings or the DHCP lease against active values. Verify name resolution and HTTP service discovery with mDNS enabled and absence of the announcement when disabled. |
| IT-H02 | Disconnect and reconnect Ethernet | Verify `net.link`, speed, duplex and link indication against the peer. Confirm the MAC remains stable and HTTP and SNMP resume. Check network heap and packet-buffer counters during repeated connections. |
| IT-H03 | `GET /` and referenced assets | Load the dashboard with gzip support. Expect 304 for a matching ETag and 406 without gzip support. Exercise port controls and confirm API readback. |
| IT-H04 | `GET /api/auth` before and after login | Return `enabled`, `password_set` and `authenticated` for the caller. With protection enabled, require a valid session or HTTP Basic password for protected routes. Otherwise return 401. |
| IT-H05 | `POST /api/login` with `password` | Issue a `pdnm_session` cookie on success. A wrong password returns 401. An immediate retry within 2000 ms returns 429. After more than 900 s idle the session no longer grants access. |
| IT-H06 | `POST /api/logout` | Expire the cookie and reject reuse of the logged-out session on protected routes. |
| IT-H07 | `POST /api/auth/password` with `new` and, if already set, `current` | Accept 8..63 printable ASCII characters, invalidate existing sessions and verify the new password. Reject an incorrect current password with 403 and an invalid new length with 400. |
| IT-H08 | `POST /api/auth/enable` with `enable=1` or `enable=0` | Reject enable without a password with 400. Check access after each change. Disabling protection closes existing sessions. Confirm the setting through `auth.enabled` after reboot. |
| IT-H09 | `GET /api/meta` with and without `?p=in.voltage,current;pd.contract_*` | Return unique names and IDs, units, types, flags, counts and limits. Include actions. Filtered entries shall match their unfiltered descriptors and contain only the selected names. |
| IT-H10 | `GET /api/params` with the same selections | Return only readable matches. Scalars are single values. Array element 0 represents instance 1. Check unavailable entries in place. |
| IT-H11 | `POST /api/set` with `sys.label=Rack+3&pd.enable.2=0` | Decode the label and switch PD2 off. Repeat with an invalid second pair. Expect 400 naming that pair, retain the first change and skip later pairs. |
| IT-H12 | `GET /api/log` | Return oldest first with `seq`, `t`, `level` and `text`. Match a known event to the USB log. |
| IT-H13 | `GET /api/registers?dev=pd1`, then `pd2` through `pd4`, `pac` and `phy` | Return the selected device and address/value pairs. Expect `null` on a failed read and 400 for an unknown device. Compare PD STATUS1 and STATUS2 to the cached poll values. |
| IT-H14 | `GET /metrics` with `net.metrics` on and off | When enabled return Prometheus text 0.0.4 with identity, health flags, numeric gauges and counters. Check instance labels and conversion of mV, mA, mW and ms to base units. Omit secrets and unavailable samples. Expect 401 with a Basic challenge when protected and 404 when disabled. |
| IT-H15 | Unknown authorized path, unsupported method, oversized header or ordinary POST exceeding the receive buffer | Expect 404, 405, 431 or 413 respectively. Confirm a fresh valid request succeeds even with another idle client connected. |

### Measurement history

Use channels 0..3 for PD1..4, 4..5 for rear USB-A1..2 and 6 for input supply. Check the recorded values against the applied load.

| ID | Command or stimulus | Required result |
|---|---|---|
| IT-L01 | Change a load, turn the port off and on, then restart | Capture at one-second deadlines without a connected client. Skip off ports, continue supply logging and retain committed samples across restart with a new boot ID. |
| IT-L02 | `GET /api/history?channel=6&cursor=0` | Return up to 64 records with boot ID, uptime, mV, mA and mW. Follow `next` with the original `end` until complete. Verify chronological data, null fields and gap, drop and error counts. Test `recent=1` for the latest page. |
| IT-L03 | `GET /api/history/batch?c=0:0,4:0,6:0` | Match each `ch` entry to its recent single-channel page. Reject duplicate channels with 400. If the first read is busy return 503. If a later read is busy mark the affected entries `busy`. |
| IT-L04 | `GET /api/history.csv?channel=6&cursor=0` | Use `X-History-Next`, `X-History-End` and `X-History-Gaps` to assemble one export. Only the initial chunk has a header. Match JSON data in V, A and W to three decimals, with empty unavailable fields. |
| IT-L05 | Invalid channel 7, cursor above nonzero end or invalid `recent` value | Return 400. During an active update or erase expect 503 for a valid history read. Retry after completion. |
| IT-L06 | Write `sys.clear_meas_history=1` | Observe `sys.meas_clearing` until completion. All seven channels lose old records. New records continue in the same boot session. Firmware slots remain intact. |

## Management USB and serial commands

Verify `usb.role=1`, attachment, VBUS and console state with a management host attached. With the host removed, verify host mode (`usb.role=2`) and front-stick detection over Ethernet. Allow for 200 ms debounce and the 50 ms poll interval. Check `usb.front_fault` and pool statistics across role changes.

On the management USB serial console, send one case-sensitive line at a time, consume the echo and read through the next `> ` prompt or expected reset. Test CR, LF and CRLF.

| ID | Command | Required result |
|---|---|---|
| IT-U01 | `help` | List commands and parameter syntax. Unknown commands direct the caller to help. |
| IT-U02 | `status` | Show system, input, PD enable, attachment, measured and contract data, rear USB-A and active network values. |
| IT-U03 | `list [prefix]` | List all or only prefix matches, with instances, units, writable markers and action entries. |
| IT-U04 | `get <name>[.<instance>]` | Print one value or all instances when the suffix is omitted. Report `unknown parameter` for a missing name. |
| IT-U05 | `set <name>[.<instance>] <value>` | Preserve spaces within text. Return `ok` or the parameter error. Missing values and unknown names return usage. |
| IT-U06 | `log` | Print sequence, uptime, severity and message in chronological order. |
| IT-U07 | `save`, `reboot`, `factory` | Execute `sys.save`, `sys.reboot` and `sys.factory_reset` respectively. Verify IT-B02 through IT-B04. |
| IT-U08 | `pdreg <port> <reg>` | Read one MPQ4242 byte using a decimal or hexadecimal address. Check the hexadecimal reply or read failure. |
| IT-U09 | `regs pd<port>`, `regs pac`, `regs phy` | Report one result per register, with 8-bit PD/PAC or 16-bit PHY values. Compare stable registers with IT-H13. |
| IT-U10 | `passwd <password>` | Set a single-word web password of 8..63 characters without the old password. Reject extra words and invalid lengths. Verify login. |
| IT-U11 | `auth status`, `auth on`, `auth off` | Report password presence and protection state, enable only with a password and disable access control for the web interface. Verify each change over HTTP. |
| IT-U12 | `mfg hwrev <revision>` | Store a valid 1..7 character revision. Check `sys.hw_version` after restart and rejection of an overlong revision. |
| IT-U13 | `mfg calstore` | Save the active coefficients as factory calibration. Change one coefficient and verify restoration with IT-B06. |
| IT-U14 | `testmode PDNM-HARDWARE-TEST <password>` | Refuse an incorrect activation string, absent password or wrong password. With valid credentials restart once into the installed hardware-test image. |

## Board functions

For indexed writes append the instance, for example `pd.profile_apply.2=1`. For queued operations, verify completion on subsequent polls before evaluating the final state.

| ID | Command or stimulus | Required result |
|---|---|---|
| IT-B01 | Read `sys.*` on startup and during activity | Match identity and versions to the board and images. Confirm uptime advances, reset cause matches the last reset and heap, task, watchdog and bus error fields reflect the running system. |
| IT-B02 | Change `sys.label`, wait, then repeat with `sys.save=1` | `sys.unsaved` indicates pending changes. Automatic saving starts after 2 s without changes. Explicit save requests the next write without that delay. Verify persistence. |
| IT-B03 | `sys.reboot=1` with pending changes | Receive acknowledgement, reconnect, verify restarted uptime and saved values, and check that restart-required changes took effect. |
| IT-B04 | `sys.factory_reset=1` | After restart verify defaults, factory calibration or unity gain and zero offset, retained factory identity and web authentication. Allow for the default PD outputs to turn on. |
| IT-B05 | Vary the input and read `in.*`, `can.current`, `can.power` and `usb.mgmt_vbus` | Compare voltage, reference, current magnitude and calculated power to the fixture. Verify power-good and input health flags below 16000 and above 21000 mV using controlled stimuli. |
| IT-B06 | Read `cal.channel`, `cal.raw` and `cal.value`. Write `cal.gain`, `cal.offset` and `cal.restore_factory=1` | For each of the 12 channels, verify `cal.value` equals `cal.raw * cal.gain / 1000000` truncated toward zero plus `cal.offset`. Check persistence and restoration of factory values or unity gain and zero offset if `cal.factory_present=0`. |
| IT-B07 | Set `pd.name`, `usba.name`, `pd.startup` and `usba.startup` | Retain names. On restart verify modes 0 off, 1 on and 2 last stored enable setting for each port. |
| IT-B08 | Toggle `pd.enable` and `usba.enable` | Check requested enable, actual `state` and physical output independently. With the output off, live voltage, current and power read zero. Verify isolation of adjacent ports. |
| IT-B09 | Attach, reverse and detach a PD sink. Request fixed and programmable power supply (PPS) contracts | Check controller identity, communication, attachment, orientation, cable, selected power data object (PDO), mismatch and contract fields against the analyzer. PPS contract voltage is unavailable. Check measured VBUS separately. |
| IT-B10 | Read `pd.measured_current`, `pd.measured_power` and `pd.current_source` while on | Current and power are unavailable in this implementation. With source 0 the graph labels the additional trace as total input current. |
| IT-B11 | Edit `pd.pdo1_current` and each `pd.pdo2_*` through `pd.pdo7_*` | For objects 2..7 set type 0, edit voltage, minimum voltage and current, then select fixed (1) or PPS (2). Verify stored values, maximum power and modified state before application. Reject invalid combinations. |
| IT-B12 | Set `pd.profile_mode`, then `pd.profile_apply=1` | Mode 1 applies stored objects. Compare `pd.advertised1` through `pd.advertised7`, maximum power, state and write count to controller readback. Mode 0 restores factory operation. |
| IT-B13 | `pd.profile_copy=1` | Copy valid advertised objects into local storage and clear the library association. Fail if no valid readback exists. |
| IT-B14 | Write `pdlib.name`, `pdlib.pdo1_current`, `pdlib.pdo2_*` through `pdlib.pdo7_*` and `pd.profile_source` | Test all four entries. A named source copies the profile and selects stored mode. Reject an unused source. Clearing a name detaches followers while preserving their local objects. |
| IT-B15 | Edit a library profile and set `pdlib.apply=1` on it | Check `pdlib.max_power`. Only linked ports in stored mode receive the updated objects. Verify a local PDO edit detaches that port. |
| IT-B16 | Write `pd.prot_copy=1`, edit each `pd.prot_*` code, then set `pd.prot_mode` | Copy controller codes. In mode 1 verify threshold, blanking, peak and power fields (items 100..112) by register readback and `pd.prot_state`. In mode 0 restart the port to restore controller defaults. |
| IT-B17 | `pd.restart=1` and `pd.hard_reset=1` on an enabled port | The first holds controller enable low for at least 1000 ms, then restores the requested state. The second sends a PD hard reset to the attached sink. Verify renegotiation and continued operation of other ports. |
| IT-B18 | Set `usba.current_sample_time`, `usba.voltage_sample_time`, `usba.current_averaging`, `usba.voltage_averaging` and `usba.current_range` | Confirm `usba.config_applied`, `usba.full_scale` and monitor readback. Compare voltage, corrected current and power to the load. Reject an incompatible range and limit pair. |
| IT-B19 | Set `usba.voltage_low`, `usba.voltage_high`, `usba.current_low`, `usba.current_high` and `usba.alert_enable` | After 1000 ms on, cross each enabled threshold. Check `usba.limit_status` masks 1/2/4/8 for high/low voltage and high/low current, event count and monitor alert. Distinguish switch faults from limit indications. |
| IT-B20 | Exercise a PD fault and a rear USB-A switch fault | Verify event counts and affected port. Check PD fault registers, phase, setpoint, voltage and time. A transient PD event is recorded. Ten consecutive fault polls qualify it for recovery. |
| IT-B21 | Set `pd.fault_recovery` and `usba.fault_recovery` to 0. Use `pd.fault_clear=1` and `usba.fault_clear=1` | A qualifying fault latches only the affected output off. Clearing the fault resets its retry count and restores its requested state. |
| IT-B22 | Select recovery mode 1. Set `pd.fault_retry_delay`, `pd.fault_retry_limit`, `usba.fault_retry_delay` and `usba.fault_retry_limit` | Wait the configured seconds, retry and latch on a further fault after the limit. Zero means unlimited retries. Check the count resets after 60 fault-free seconds. |
| IT-B23 | Raise and clear a health condition, then use `sys.clear_fault_history=1` | Compare live and historical masks, count, detail and times at bit number + 1. Clear resolved entries. Active entries retain cause and set time with count 1. Check event log and heartbeat response. |

## Firmware update and recovery

Use a PDNode-Mini update image with a known version. Verify `fw.state`, `fw.progress`, `fw.result`, `fw.result_text` and `fw.boot_version`. When idle, read `fw.slot_version` for slots 1 (download), 2 (rollback), 3 (factory) and 4 (spare). An empty version indicates no valid image header.

Each CAN firmware reply shall contain eight bytes. Byte 0 carries the command with bit 7 set. Bytes 1, 2 and 3 carry the result, the next expected sequence number and a reserved zero. Bytes 4..7 carry the accepted byte count in little-endian order.

Firmware result codes are 0 success, 1 busy, 2 invalid argument, 3 invalid size, 4 external flash error, 5 invalid header, 6 checksum error, 7 installation mark error, 8 internal flash error, 9 verification failure, 10 boot failure and 11 sequence error.

| ID | Command or stimulus | Required result |
|---|---|---|
| IT-F01 | `FW_BEGIN 0x10`, three zeros and total file length including header | Start reception with sequence and count zero. Reject a short request or invalid size. A new complete begin replaces an active CAN transfer. |
| IT-F02 | `FW_DATA 0x11`, sequence, byte count and data | Accept 1..5 Classic or 1..61 FD bytes. Advance sequence modulo 256 and add only declared bytes. For a duplicate or skipped sequence return result 11 with unchanged counters. Resume at the reported position. |
| IT-F03 | `FW_END 0x12` plus three zeros | Flush the final block and verify length, product, header and payload checksum. Only a valid transfer succeeds and stages slot 1. The running version stays unchanged. |
| IT-F04 | `FW_ABORT 0x13` plus three zeros, or no CAN update commands for over 10000 ms | Discard an active reception and release the service. Further data or end returns 11 until a new begin. |
| IT-F05 | `POST /api/fw/upload` with the binary file as body | Return 200 after verification, 400 on invalid image, 409 when another transfer owns the service. Disconnect mid-body and verify a new transfer can start. |
| IT-F06 | Insert a FAT stick with `PDNMINI_Firmware_v<digits>.bin` in the root, management host absent | Select the highest valid header version among the first four matching files, once per insertion. Skip a header identical to the download slot. A valid new image automatically installs in this build. |
| IT-F07 | `fw.capture=<slot>` | Copy the running application into the selected expendable slot, verify version after completion and confirm no restart. |
| IT-F08 | `fw.install=<slot>` | Reject an empty slot. For a valid image verify the reboot, result 0, running version, settings, calibration, identity and authentication. Verify the prior image in slot 2 except when installing slot 2. |
| IT-F09 | Install slot 2 after an upgrade, then a previously captured slot 3 | Verify explicit rollback and factory-image installation by running version. Check the bootloader and test image remain usable. |
| IT-F10 | Wrong product, bad checksum, truncation or interrupted copy on a recovery fixture | Reject invalid images before application erase. After an interrupted marked installation verify the bootloader retries on reset, then check running version and recorded result. |

## Hardware-test console

After the `testmode` command restarts the board, use the hardware-test USB console. Each `test` command shall return `RESULT <name>` followed by `PASS`, `FAIL` or `ERROR` and any diagnostic detail once the test finishes. Verify the physical effect where specified. The watchdog test requires a second command after reset.

| ID | Command | Required result |
|---|---|---|
| IT-T01 | `help`, `info` | List commands and test names. Identify test firmware, versions, reset cause and authorization state. |
| IT-T02 | `auth <password>` | Correct application password sets authorization. Missing or wrong password clears it. Verify refusal of unauthorized `reg mpq` writes, `test eeprom-write` and `test xspi-write`. |
| IT-T03 | `init` | Reset the I2C switch and initialize the expander with PD outputs disabled. Report failure if either device fails. |
| IT-T04 | `test all` | Run the 17 sequence tests in IT-T05 through IT-T12. Reconcile `SUMMARY` counts with results. Exclude both write tests and watchdog. |
| IT-T05 | `test tca`, `test mcp` | Check all eight switch channels and compare expander output pins with masked latches on both banks. |
| IT-T06 | `test mux`, `test adc`, `test ina` | Report conversions for 16 multiplexer inputs and each ADC input. Check sense and reference readings, supply voltage and input and CAN currents against the fixture. |
| IT-T07 | `test pac`, `test mpq` | Identify the PAC1720 and measure both channels. Identify every PD controller and read its attachment, fault and contract data. |
| IT-T08 | `test eeprom`, `test xspi` | Read eight EEPROM header bytes and the external flash identification without programming either device. |
| IT-T09 | `test phy`, `test can` | Check PHY identity and link. With a second node acknowledge Classic ID `0x7F0` (8 bytes) and FD with switching ID `0x7F1` (16 bytes). Check transmission counts and received frames. |
| IT-T10 | `test canterm`, `test cansupply` | Check both output levels for termination and supply. Verify current sensing and final off state. |
| IT-T11 | `test cdc`, `test msc` | Verify serial access. Before `test msc` or `test all`, disconnect management USB, mount a stick and reconnect. Verify the remembered mount. |
| IT-T12 | `test gpio`, `test tim2` | Read every signal and verify power-good. Observe heartbeat brightness steps 0, 500, 1000 and 0 per mille, one second each. |
| IT-T13 | `test eeprom-write`, `test xspi-write` after authorization | Verify patterns and final erased state only within EEPROM `0x7F00..0x7FFF` and flash `0xFFF000..0xFFFFFF`. Preserve production data. |
| IT-T14 | `test wdg` | Expect watchdog reset and return to the test image. Repeat the command to verify the reset cause. |
| IT-T15 | `reg mpq <port> rd <reg>`, `reg mpq <port> wr <reg> <value>` | On a powered port read the byte or verify authorized write by readback. Reject an unauthorized write or invalid port. |
| IT-T16 | `reg pac rd <reg>`, `reg phy rd <reg>` | Return an 8-bit monitor value or a 16-bit PHY value after PHY initialization. Report a failed read. |
| IT-T17 | `reg mcp rd <bank>`, `reg mcp wr <bank> <mask> <value>`, `reg tca <mask>` | Read pins on bank A or B, change only masked outputs and select the requested switch channels. |
| IT-T18 | `meas [count] [period_ms]` | Return the requested supply samples including validity and power-good, then `OK`. Defaults are one sample and 500 ms delay between samples. |
| IT-T19 | `out gpio <signal> <0 or 1>`, `out pd <port> <0 or 1>`, `out hb <permille>` | Verify the selected output and heartbeat duty in 0..1000. Reject an invalid target, port or duty. |
| IT-T20 | `exit` | Disable test outputs, reset and confirm return to the application with configured startup states. |
