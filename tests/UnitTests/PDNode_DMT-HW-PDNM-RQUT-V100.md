# PDNode-Mini unit test requirements

`PDNode_DMT-HW-PDNM-RQUT-V100` defines the required behavior of individual PDNode-Mini firmware functions and command handlers.

## Acceptance criteria

The test software shall exercise each unit in isolation with controlled inputs and observable outputs. Simulate external dependencies such as clocks, buses, sockets, flash and reset signals where needed.

Each test shall check the returned value or encoded reply, resulting state and service calls. Evaluate each listed command separately. For ranges, check both limits and the nearest invalid values. For timed behavior, check immediately before, at and after the threshold and across tick wrap where applicable.

## Parameter registry and command routing

For each parameter, the test software shall verify the mapping between its name, numeric ID, instance and service operation. The high byte of the ID identifies the group and the low byte identifies the item. Use known input values and expected results independent of the unit under test.

| ID | Unit and input | Required result |
|---|---|---|
| UT-P01 | `param_count`, `param_at`, `param_by_id`, `param_by_name` | IDs are unique and increasing. Each name and ID select the same descriptor. Parse a decimal instance suffix and reject unknown names, malformed suffixes and indices beyond the table. |
| UT-P02 | `param_instances`, `param_get`, `param_set` | Accept scalar instance 0 and indexed instances 1..count. Distinguish unknown, invalid instance, denied access, invalid value, failed operation and unavailable data. Never dispatch a rejected access. |
| UT-P03 | `param_set_text`, `param_get_text`, `param_value_to_text` | Round-trip signed and unsigned integers, IPv4 and strings. Accept decimal, hexadecimal and octal integers and Boolean pairs `0/1`, `off/on`, `false/true`. Emit decimal integers and `0/1`. Reject trailing junk, Boolean 2 and IPv4 octets above 255. |
| UT-P04 | String fields and `net.hostname` | Enforce per-field lengths and printable ASCII. Reject double quotes and backslashes. Hostnames allow letters, digits and interior hyphens only. Invalid input leaves storage unchanged. |
| UT-P05 | `param_table_read` for every readable item | Return the correct field, type and instance from a known snapshot. Reads initiate no new power acquisition. Preserve the difference between a valid zero and a missing source. |
| UT-P06 | `param_table_write` for each setting and action | Check service, index, argument and call count. Boolean action 0 has no effect, 1 invokes the operation once. Convert external firmware slots 1..4 to internal 0..3. Propagate service failures where the handler reports them. |

## Interface handlers

### CAN and CAN FD

The CAN handler shall produce the expected response bytes for Classic CAN and CAN FD. Test FD responses with bit-rate switching enabled and disabled.

| ID | Unit and input | Required result |
|---|---|---|
| UT-C01 | Request dispatch, wrong ID, extended ID, short frame and unknown opcode | Filter unaddressed and sub-four-byte requests. For known parameters reject an unsupported opcode with status 3. Preserve command response bit, group and item. Round FD lengths to a legal frame size with zero padding. |
| UT-C02 | `GET` and `SET` | Decode and encode four little-endian bytes, including negative values and IPv4 octets. Append a value only on successful GET. Reject binary text access and short SET with status 4. |
| UT-C03 | `GET_TEXT` at start, middle, end and beyond | Return the requested slice of the formatted value, capped at 4 or 60 characters according to transmit mode. At or beyond length return only the response header. |
| UT-C04 | `SET_TEXT` with full, short, empty and padded pieces | Offset 0 starts a value. Accumulate in order, ignore bytes after the first zero and write once on a short final piece. Reset on mismatched ID, instance, offset or buffer overflow. |
| UT-C05 | Status encoding and period | Check the low health word, port masks, unavailable markers and disabled period. Saturate valid voltage at 65534 mV and signed current at -32767..32767 mA. Exclude attachments without communication. |
| UT-C06 | `FW_BEGIN`, `FW_DATA` | Reset counters on begin. Accept only nonzero counts fitting the frame. Check flush at 256 bytes, sequence 255 to 0, rejected duplicates and exact accepted byte count. A failed flush stops reception. |
| UT-C07 | `FW_END`, `FW_ABORT` and inactivity | Flush remaining bytes before finish. Abort only an active CAN transfer on cancellation or elapsed time above 10000 ms. Reject data and end outside reception with firmware result 11. |
| UT-C08 | `bsp_can_timing_solve` and rate configuration | At 144 MHz reproduce 500000 and 2000000 bit/s with sample points 798 and 750 per mille. Reject inexact rates, invalid segments, nominal rates above 1 Mbit/s, data rates above 8 Mbit/s and data below nominal. A configured zero selects generated timing. |
| UT-C09 | `can_bus_start`, `can_bus_supervise`, supply and termination setters | Check timing fallback flag, dropped-frame accounting and bus-off recovery. Received traffic sets peer presence until elapsed time exceeds 3000 ms. Check supply and termination independently. The indicator stays on with a peer, toggles every 500 ms with supply only and stays off with neither. |

### SNMP, HTTP and USB

For each request, verify the decoded arguments, service calls and encoded response. Rejecting a write shall leave that item unchanged.

| ID | Unit and input | Required result |
|---|---|---|
| UT-S01 | SNMP message decoder and community checks | Drop truncated encodings, invalid lengths, unsupported versions, unknown communities and read-only writes. Preserve version and request ID on valid replies. |
| UT-S02 | `GET` for system and device objects | Check object identifiers, type tags, signed and unsigned extremes, text and IP encoding. Hide secrets, actions and excluded descriptors. Check v1 errors and v2c exceptions for missing or unavailable objects. |
| UT-S03 | `GETNEXT` and v2c `GETBULK` | Advance in identifier order across instance and group boundaries. Skip hidden and unavailable items. Check non-repeaters, repetition limits and end of tree. Bound replies to 484 bytes and test `tooBig` on an oversized ordinary reply. |
| UT-S04 | `SET` with mixed-validity bindings | Validate type and value before dispatch. Stop at the first failure, return the one-based error index and retain earlier accepted changes. Map wrong type/value to v1 `badValue`. |
| UT-H01 | HTTP request parsing and static assets | Test fragmented input, 1460-byte receive capacity, connection close, keep-alive and idle expiry. Validate gzip, ETag and 304 handling. Separate header overflow, oversized form, unknown route and unsupported method. |
| UT-H02 | `GET /api/meta`, `GET /api/params` | Filter exact names, comma-separated items, multiple groups and trailing wildcards. Include actions only in metadata. Check arrays, escaping, numeric values and unavailable entries. |
| UT-H03 | `POST /api/set` | Decode plus signs and percent escapes. Process pairs in order, return the first bad name and error, and make no later calls. Preserve the successful prefix. |
| UT-H04 | `GET /api/auth`, `POST /api/login`, `POST /api/logout` | Verify state fields, cookie issuance and expiry. Reject absent or invalid credentials on protected routes. Accept a valid session or Basic password. Check throttled login separately. |
| UT-H05 | `POST /api/auth/password`, `POST /api/auth/enable` | Require the current password for replacement, distinguish invalid current and new values and propagate enable failure when no password exists. |
| UT-H06 | `GET /api/log`, `GET /api/registers` | Serialize chronological escaped events and device-specific address/value pairs. Distinguish unknown device from failed register read. Use cached PD STATUS1 and STATUS2 without consuming events. |
| UT-H07 | `GET /api/history`, `GET /api/history.csv`, `GET /api/history/batch` | Check channel and cursor parsing, duplicate rejection, fixed export end, CSV header only at cursor zero and per-channel cursors. Distinguish invalid query, busy first read and busy later reads. |
| UT-H08 | `GET /metrics` | Check disabled and protected responses. Verify metric names, type, labels, signed scaling and units. Exclude actions, secrets, IPv4 and missing samples. Check identity and health metrics separately. |
| UT-H09 | `POST /api/fw/upload` | Include bytes already buffered with the header, stream only the declared length and finish once. Abort on disconnect. Map busy to 409 and validation failure to 400. Close after upload. |
| UT-H10 | Web dashboard with simulated API responses | Verify per-port controls, measured and negotiated labels, graph reset when off, cursor recovery after reconnect and ordered CSV assembly. Cancelled exports produce no partial download. |
| UT-U01 | USB role selection, CDC read/write and disconnect | Debounce management attachment for 200 ms. Stop the previous role before switching. Test device-only builds without host support, disconnected reads, the 200 ms write timeout and clearing a partial console line on reconnection. |
| UT-U02 | CLI line editor, `help`, `status`, `list`, `get`, `set`, `log` | Check 159 characters, backspace, delete and single execution on CRLF. Verify command case, prefix filtering, instance expansion, preservation of spaces, status text and prompt. |
| UT-U03 | `save`, `reboot`, `factory`, `pdreg`, `regs` | Map aliases to their system actions. Check device, port and register parsing, read failures and two- versus four-digit hexadecimal output. |
| UT-U04 | `passwd`, `auth`, `mfg hwrev`, `mfg calstore`, `testmode` | Dispatch password, protection and factory operations independently. Reject multiword CLI password setup. Request test boot only for `PDNM-HARDWARE-TEST` and a verified password. |
| UT-U05 | Test image command dispatcher and `test all` | Match named handlers and result counts. Exclude `eeprom-write`, `xspi-write` and `wdg` from `test all`. Reject unauthorized EEPROM and external flash write tests and MPQ register writes. Verify output shutdown before reset on `exit`. |
| UT-U06 | Test console `help`, `info`, `auth` and `init` | Derive the test list from the dispatcher. Verify reported versions and reset cause, revoked authorization on a bad password and switch reset before expander initialization. |
| UT-U07 | Test console `reg` and `out` | Verify target selection, register width, masked expander writes, PD port-to-bit mapping and heartbeat duty limits. Reject invalid PD port and PHY register indices. |
| UT-U08 | Test console `meas` and individual `test` handlers | For a count of three verify three polls, two delays and final `OK`. For each hardware-test handler, simulate success and the applicable mismatch, missing device or reset cause. Check result and address bounds. |

## Power, ports and fault handling

Use known register values and controlled ADC, I2C and SMBus responses to check conversions, port selection and fault handling.

| ID | Unit and input | Required result |
|---|---|---|
| UT-B01 | ADC and `power_mon_mux_read_mv` | Check zero, full scale, averaging and failed conversions. Select channels 7, 6, 5, 4 for PD1..4 and 12 for input, allow 30 ms settling and scale by 11. Reject a channel above 15. |
| UT-B02 | `power_mon_poll` with positive, negative and zero sense differences | Use the measured reference, gain 25 and shunts 1000/12000 microohms for input/CAN. Apply calibration before taking magnitude. At 18000 mV and 800 mA expect 14400 mW. Mark failed acquisition invalid. |
| UT-B03 | Supply thresholds and `calibration_apply` | Set low below 16000 mV and high above 21000 mV. Test power-good independently. Truncate `raw * gain_ppm / 1000000` toward zero before adding offset. Retain the raw and corrected values separately. |
| UT-B04 | `calibration_set`, factory store and restore | Accept gains 500000..2000000 ppm and offsets -100000..100000 in channel units. Isolate all 12 channels. Restore factory coefficients or unity and zero if absent. Failed writes preserve the prior valid record. |
| UT-B05 | Expander, I2C switch and PD access | Change only masked latch bits. Map port 1..4 to its switch channel, release the bus after success or failure and propagate a missing device. Count transfer errors on the affected bus. |
| UT-B06 | `mpq4242_pdo_encode` and `mpq4242_pdo_decode` | Keep PDO1 fixed at 5000 mV. Test disabled, fixed and programmable objects 2..7. Quantize down in 100 mV and 20/50 mA fixed/programmable steps. At 20000 mV, 2250 mA encodes as 2240 mA. |
| UT-B07 | Invalid PDO and profile comparisons | Reject fixed voltages below 5000 mV, programmable minimum below 3300 mV or at least the maximum, voltage above 22500 mV, current above 5000 mA and enabled objects above 100000 mW. Failed edits preserve the image. Ignore reserved bits when comparing profiles. |
| UT-B08 | `mpq4242_contract` and controller status | Check no contract, fixed, programmable and missing register images. Preserve reported power. For programmable contracts omit requested voltage. Decode orientation, mismatch, temperature, input flags and fault bits independently. |
| UT-B09 | PD enable, startup, restart and hard reset | Apply off, on and stored startup policies to the selected bit. Track requested and read-back states separately. On restart hold enable low until 1000 ms elapse. A hard reset sends the controller command instead. Suppress fabricated current or power on enabled PD ports. |
| UT-B10 | Attached PD sink without a contract | Repeat capabilities from 3000 ms until before 20000 ms, at most once per poll and at least 200 ms apart after successful sends. Stop on negotiation or detach. |
| UT-B11 | Profile edit, source, copy, apply and delete | Validate the entire object before commit. Reject an unnamed source. Verify local edits and copy detach the port, deletion preserves local data and library apply updates only linked stored-mode ports. Check waiting, readback and failed-write states. |
| UT-B12 | Protection field get/put, copy and mode | Round-trip every valid field, preserve neighboring bits and reject reserved codes. Verify copy from the controller, no enforcement in factory mode and stored-mode checks at 2000 ms intervals. |
| UT-B13 | PAC1720 conversions and configuration | Test signed extremes, sampling resolution, range and averaging codes. Check full scale with a 20000 microohm shunt. Reject low limits at or above high limits and current limits outside the selected range. |
| UT-B14 | USB-A measurement, limit registers and alert mask | Add 500 mA before calibration and magnitude. Subtract 500 mA and clamp when encoding current limits. Suppress disabled limit kinds and checks before 1000 ms on. Count entry into a limit violation once until it clears. |
| UT-B15 | PD fault polling and USB-A switch faults | Capture PD status and phase before recovery. Nine consecutive PD fault polls do not trigger recovery. The tenth qualifies. Check interruption of the sequence and independent USB-A switch fault edges. |
| UT-B16 | `fault_recovery_step`, `fault_recovery_clear` | Check manual latch, timed retry, finite and unlimited limits, switch to manual while waiting and counter reset after 60000 ms without a new fault. Clear returns to idle with zero retries. |

## Storage, supervision and network

| ID | Unit and input | Required result |
|---|---|---|
| UT-D01 | EEPROM and external flash drivers | Check first and last legal addresses, out-of-bounds requests, page splits, timeout and read failure. Respect 64-byte EEPROM and 256-byte flash programming pages. Do not start a flash command while the device is busy. |
| UT-D02 | `nvm_store_load`, `nvm_store_save` | Alternate copies and verify each write before accepting its sequence. Reject corrupt headers, invalid sizes and bad checksums. Recover the previous copy after interruption and load supported older records with defaults for missing fields. |
| UT-D03 | `settings_process`, save, restart and factory reset | Avoid writes while clean. Restart the 2000 ms delay on edits and bypass it on explicit save. Report a failed write through health and log. Reset user settings and restore calibration while preserving identity and password records. |
| UT-D04 | `identity_derive` and revision storage | Verify six serial digits including leading zeros. For 123456 expect `SN123456` and `02:50:44:12:34:56`. Check fallback revision, valid replacement and invalid input. |
| UT-D05 | SHA-256, HMAC, PBKDF2 and password storage | Compare known-answer vectors. Check 8..63 character limits, random salt failure, EEPROM failure and absence of plaintext in stored records. Reject enabling protection without a password. |
| UT-D06 | Login, session validation and logout | Test the 2000 ms failed-attempt delay, four sessions and replacement of the longest-idle session when full. Refresh on valid use, expire after more than 900 idle seconds and invalidate sessions on password change or protection disable. |
| UT-D07 | `health_set`, `health_history_clear`, `syslog_read` | Count rising edges once, keep clear times and last detail, preserve active faults on clear and discard resolved history. Wrap the 32-entry log and return retained entries oldest first. |
| UT-D08 | Supervisor, task progress and heartbeat | Stop watchdog refresh when a supervised task exceeds 30000 ms without progress. Exclude unsupervised tasks. Check 5000 ms stack scans and heartbeat periods of 2000 ms normally and 200 ms for a masked fault. |
| UT-D09 | PHY link, network configuration and service switches | Report link-up and mode changes immediately. Confirm loss after 300 ms, aggregate short interruptions at 5000 ms log intervals and flag management read failures. Defer address and mDNS changes to restart. Apply SNMP and metrics switches immediately. |
| UT-D10 | Measurement capture and queue | At each one-second deadline queue one cached snapshot. Reject port samples older than 2000 ms. Skip off ports and retain supply. Report missed periods and a full 64-sample queue without blocking acquisition. |
| UT-D11 | `meas_store_append`, `meas_store_recover`, `meas_store_read` | Check seven independent rings, sector rollover after 127 records, generation and boot IDs, checksum and commit word. Ignore torn or recycled entries. Distinguish transport errors from missing records. |
| UT-D12 | `measurement_log_page`, `meas_record_csv`, clear requests | Visit at most 64 positions per page. Freeze the export end and preserve gaps and missing values. During clear reject reads, erase only ring blocks and discard pre-clear samples. Resume with the same boot ID. |

## Firmware update and boot selection

After each simulated internal or external flash failure, verify the result code, addresses written and validity of the stored image.

| ID | Unit and input | Required result |
|---|---|---|
| UT-F01 | Image header and payload validation | Check the 64-byte header, product `PDNode-Mini`, load address `0x08008000`, header CRC and payload CRC. Reject zero-length payloads, payloads above 851904 bytes, lengths not divisible by 16 and mismatched file lengths. |
| UT-F02 | `fw_update_begin`, `fw_update_write`, `fw_update_finish`, `fw_update_abort` | Enforce transfer order and size, flash block boundaries and progress. Refuse concurrent reception. Reject incomplete data and invalidate the download on abort or failed verification. |
| UT-F03 | USB file selection and insertion tracking | Accept case-insensitive `PDNMINI_Firmware_v<digits>.bin` names with at least one decimal digit. Consider the first four matching regular files. Choose by valid header version, skip an identical staged header and process each insertion once. |
| UT-F04 | `fw_update_request_capture`, `fw_update_request_install`, `fw_update_process` | Reject invalid slots, competing queued operations and installation without a valid header. Capture the running image and preserve rollback before installation except when installing rollback itself. |
| UT-F05 | `fw_install_slot` and bootloader copy | Verify image before marking and verify the marked checksum again before erase. Restrict writes to the application partition. Verify copied bytes before committing the descriptor. Inject mark, erase, program and readback failures. |
| UT-F06 | Pending installation, reset and image selection | Attempt installation at most three times per boot. Check retry after interruption and result reporting. Honor a valid one-shot test request. Otherwise select a valid application, fall back to a valid test image or select neither if both fail. |
