# Persistent measurement logging

Implemented for the PDNode-Mini firmware on 2026-12-08. Sources: `services/measurement_log/`, `app/app_main.c`, `interfaces/http/http_server.c`, and `web/dashboard.js`.

## Acquisition and scheduling

The power task is still the only acquisition path. After `power_mon_poll()`, `pd_ports_poll()` and `usba_ports_poll()`, the logger copies those services' cached snapshots at one-second deadlines. It does not call ADC, I2C, SMBus or PD register functions. All seven channels share the acquisition timestamp. The original calibrated values are queued without graph smoothing. PD and USB-A cache readings older than two seconds are marked unavailable. Invalid supply snapshots are also marked unavailable.

Measurement and logging are only relevant while a port is on. A port counts as on when it is switched on and its enable output reads back high (`pd_port_output_on()`, `usba_port_output_on()`). A port that is switched off or held off by fault recovery is off. For a port that is off, the capture marks its channel with an in-RAM flag and the worker writes nothing for it: no record, no flash wear, no sector consumed. The flag is not stored in flash, so the binary format is unchanged. The live parameters of an off port (`pd.measured_voltage`, `pd.measured_current`, `pd.measured_power`, `usba.voltage`, `usba.current`, `usba.power`) read 0 on every interface (web, SNMP, CAN, metrics) instead of a residual or unavailable value. The supply channel is always logged.

On hardware 1.0.0, PD snapshots contain only measured voltage. Current and power validity bits stay clear whatever contract is negotiated. USB-A and supply snapshots contain measured voltage and current and the power calculated from these measured values.

The `measure-log` task runs at priority 4, below all acquisition and communication tasks, with a 640-word stack. It takes samples from a queue of 64 complete samples, commits each channel separately and yields between channels. The power task does not wait when it sends to the queue. No page, session or network connection is needed for logging.

The flash mutex serializes logger and firmware update operations. The logger does not pause for a whole upload, because an upload has no time limit. It runs between update operations or while the sender waits. The queue covers a 1 MiB block erase at the configured maximum timing (16 blocks x 2 seconds), with margin. During update activity, history reads return HTTP 503, and the client can retry. A flash operation that has started completes before the next user of the flash continues. A logger sector erase can hold the shared flash for up to the configured 400 ms. It sleeps while it polls for busy and uses the independent XSPI bus, so it does not hold acquisition buses. The power task's flash presence probe returns `W25Q_ERR_LOCK` immediately when the mutex or device is busy.

Read, program and erase operations wait for ready before they send commands, also after an MCU reset that left the external chip busy. Firmware store addresses, slots, marks and update validation are unchanged. The firmware capture and installation code still runs in the power task. While it suspends acquisition, no samples are invented for that period.

Missed acquisition deadlines, queue overflows and flash failures are reported in history responses and on the Outputs page. Flash write failures also enter the event log. If a hardware fault or long task starvation fills the queue, logging reports a gap. It does not block acquisition or invent samples. A power cut can lose samples that are still in RAM. Committed flash records survive.

## Flash regions and retention

The unchanged firmware store occupies `0x000000..0x3FFFFF`. Seven independent 1 MiB rings occupy `0x400000..0xAFFFFF`, in order: PD1, PD2, PD3, PD4, USB-A1, USB-A2, supply. The remaining 5 MiB keeps the existing 4 KiB test sector reservation at its end. Compile-time checks enforce separation and sector alignment.

Each ring contains 256 sectors of 4096 bytes. A sector has one 32-byte header and 127 fixed-size 32-byte records. Maximum capacity is 32,512 samples per channel, or 9 h 1 min 52 s at 1 Hz. A port channel only consumes capacity while the port is on, so its history covers a longer time span when the port is off part of the time. Recycling retires the oldest entire sector. Capacity therefore varies by up to 126 samples within a sector cycle. Reboots abandon the unused tail of the previous sector, so frequent reboots reduce the number of retained samples.

One sector is erased when a new sector starts, also at a new boot. There is no per-record erase, chip erase, periodically rewritten index, EEPROM counter or dedicated metadata hot spot. During uninterrupted logging (port permanently on) each physical sector is erased about once every nine hours. Erases and writes stay inside the selected channel's region.

## Clearing the history

`sys.clear_meas_history` erases the history of all seven channels. In the web interface it is the **Clear** button under Supply history in the side menu, after a confirmation. SNMP, CAN and CLI can also set it. The request only sets a flag. The `measure-log` task does the clear:

1. The store refuses appends and reads. History requests answer 503 (busy), and the dropped/error counters restart at 0.
2. The 112 blocks of 64 KiB of the rings (`0x400000..0xAFFFFF`) are read and erased one by one, skipping blocks that are blank already. The flash lock is released between blocks, so the firmware update service is never blocked for more than one block erase (at most 2 s). The firmware store and the test sector are outside the erased range (compile-time checked block alignment).
3. The rings are recovered as empty. The running boot session keeps its boot ID, so new samples continue it. Samples captured before the request are not written.

A typical clear of fully used rings takes about 20 s (data-sheet maximum about 4 min). Samples captured in that time wait in the queue. Samples beyond its 64 s capacity are counted as missed. `sys.meas_clearing` is 1 until the clear is complete. The web interface then empties all graphs and shows "Clearing the history...". A graph or reader that still holds a cursor from before the clear restarts at the new history. A CSV export running during a clear fails. If the power is lost during a clear, the next start recovers whatever is left. Remaining old sectors stay readable until the clear is repeated.

## Binary format, version 1

All fields are little endian. Native C structure padding is not stored. Headers and records each occupy 32 bytes and cannot cross a 256-byte programming page.

| Offset | Sector header | Sample record |
|---:|---|---|
| 0 | Magic `0x31474C4D` (`MLG1`) | Acquisition uptime, uint32 seconds |
| 4 | Channel, uint32 (0..6) | Measured voltage, uint32 mV |
| 8 | Sector generation, uint32, starts at 1 | Measured current, int32 mA |
| 12 | Persistent boot ID, uint32, starts at 1 | Measured power, uint32 mW |
| 16 | Reserved zero | Validity bits: voltage=1, current=2, power=4 |
| 20 | Reserved zero | Reserved zero |
| 24 | CRC32/ISO-HDLC over bytes 0..23 | CRC32/ISO-HDLC over bytes 0..23 |
| 28 | Commit word `0x434F4D54` | Commit word `0x434F4D54` |

All samples in one sector belong to its header's boot ID. At recovery, the new boot ID is one greater than the highest committed header boot ID across all channels. Each channel advances its own generation independently. The physical sector is `(generation - 1) % 256`. Counter exhaustion fails closed instead of wrapping identity or chronology.

This firmware has no wall-clock synchronization service. CSV timestamps therefore use the form `boot-N+Ss`, together with the numeric `boot_id` and `uptime_s`. They are not UTC dates, and the time while the power is off is unknown. The graph displays the current boot only. Older boots remain downloadable. The browser clock is not stored as the acquisition clock.

## Commit and recovery

1. Erase the next sector only when needed and verify every byte is erased.
2. Program a header's first 28 bytes (payload plus CRC), then read them back.
3. Program the separate four-byte commit word and verify the whole header.
4. For each record, use the same payload/read-back/commit/read-back sequence.
5. A failed or ambiguous record write consumes its slot. The slot is never reprogrammed.
6. On restart, read all 1792 sector headers, validate magic, location, channel, CRC and commit, then recover the highest generation in each ring. Do not write during scanning. The next append starts a fresh sector. Uncertain old tails are only read, never resumed.

Readers accept only exact-generation headers and committed records with matching CRC. Partial headers, partial records, empty slots, corrupt records and recycled generations are skipped. A flash transport error aborts the page. It is not reported as an empty record. A failed recovery does not erase the rings and is retried by the worker.

An interrupted erase can affect the oldest sector being retired, which is the intended overwrite unit. Other sectors remain readable. Generation checks prevent concurrent wraparound from substituting a newer record into an older export snapshot. Software simulation checks these invariants. Physical brownout behavior still has to be tested on the board.

## Graphs and download protocol

The Outputs page keeps its card styles, controls and measured/negotiated sections, with smaller value text. Each output card has a five-minute canvas graph, independently scaled voltage and current axes, availability text, and a CSV download button. The supply input is shown in the side menu on every page, with its own CSV download button. It has no graph of its own. While `CFG_PD_CURRENT_SOURCE` is `CFG_PD_CURRENT_TOTAL`, its logged current is drawn in red in the graph of each PD port that is on, for the seconds that port was logged. While a port is off, its graph is cleared and shows "Port off". When the port is switched on again, the graph starts empty and does not bring back the samples from before. They stay in the CSV. A trailing five-second mean is computed only in the browser. Smoothing resets on unavailable readings or gaps longer than two seconds. Gaps are not bridged and data from different boots is not joined. If a history request fails (for example a dropped connection), the graphs keep the curves already shown and their read positions. One note on the page reports "Connection interrupted; graphs show the last data, retrying". The next refresh fetches the samples logged meanwhile, so the graph catches up. Original values remain unchanged in flash and CSV. Currents keep their sign in the graph and in the export.

Both endpoints use the normal web authentication and `Cache-Control: no-store`:

| Endpoint | Response |
|---|---|
| `GET /api/history?channel=0&cursor=0&end=0&recent=1` | JSON: `next`, `end`, current `boot`, `now` uptime seconds, `dropped`, `errors`, `gaps`, and `records` |
| `GET /api/history.csv?channel=0&cursor=0&end=0` | Firmware-converted CSV chunk, with `X-History-Next`, `X-History-End`, `X-History-Gaps` response headers |

Channels are zero-based in the order listed above. A cursor is `generation * 128 + slot`, with data slots 1..127. Cursor zero begins a request. End zero captures the current tail. To export a fixed snapshot, pass the returned `end` in the following requests and stop when `next >= end`. A page scans at most 64 cursor positions. `recent=1` limits the graph's catch-up to the last 384 positions, also after the browser was away for a long time. Empty, corrupt and expired positions count in `gaps`. Ordinary sector header positions do not.

JSON records are `[boot_id, uptime_s, voltage_mV, current_mA, power_mW]`, with JSON null for each unavailable quantity. CSV starts with `timestamp,boot_id,uptime_s,voltage_V,current_A,power_W`. Only the initial cursor-zero response includes the header. Values use three decimal places and unavailable fields are empty. The browser combines the bounded CSV chunks into a single downloadable file in chronological order, yields between requests and allows cancellation. The device serves one connection at a time, so a request can be refused or cut while it serves another one (for example the parameter refresh). The browser repeats such a request up to five times with a growing pause before it reports a failure. After a 503 answer it repeats the request up to twelve times. Repeating is safe: every request names its cursor and the fixed snapshot end. The browser reports skipped positions, so a history with gaps is not shown as uninterrupted.

No flash mutex is held during a network send. A copied page is taken from the FreeRTOS heap and released after conversion. The browser stores the graph arrays and the assembled download. When a client disconnects, the output stops and the logger is not affected.

## RAM review and validation

The 2026-12-08 release ELF reserves 261648 bytes of SRAM including the existing 512-byte C heap and 1024-byte main stack. With the 16-byte boot request reservation, 480 bytes are unassigned. No original stack, heap or middleware pool was reduced. The new ring and service state uses about 92 static bytes, including alignment.

Permanent use of the existing 98304-byte FreeRTOS heap: 7424 bytes for 64 x 116-byte samples, 2560-byte worker stack, a 112-byte task control block, an 84-byte queue control structure and an 84-byte mutex, plus allocator alignment and headers. The total is about 10.1 KiB. A history request temporarily uses a further 1576 bytes plus allocation overhead. Allocation failures are handled without disabling acquisition or output control. The existing diagnostics show free and minimum heap and the `measure-log` stack high-water mark.

The host tests check:

- independent rings;
- full capacity and wear cadence;
- chronological wrap and reboot recovery;
- every record/header program interruption boundary;
- partial sector erase during wrap;
- CRC rejection;
- empty CSV fields versus valid zero;
- unchanged firmware/future/test regions;
- snapshot pagination;
- stale acquisition and queue overflow;
- HTTP authentication and malformed cursors.

The Chromium test covers the six port graphs, the side-menu supply box and download, a port that is off (values 0, not logged), graphs kept through an interrupted connection, smoothing and gaps, original controls, full CSV assembly, and mobile layout. The host logger test checks that an off port's channel is marked at capture and never appended, that the supply is still logged, and that logging resumes when the port is switched on. The application, bootloader and test firmware build without errors.

Remaining board validation: program the reviewed firmware, run without web clients, compare exported raw values with central measurements, remove power during programming and sector rotation, upload firmware while logging and monitoring CAN/USB/PD, and run beyond nine hours to exercise physical wrap. Record task/heap minimums under combined load, including the logger and concurrent downloads. The host tests do not cover these timing, stack and electrical checks. This change has not been flashed to the board.
