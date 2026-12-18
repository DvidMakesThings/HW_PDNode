# PDNode-Mini - Persistent measurement logging

Code: `services/measurement_log/`, `app/app_main.c`, `interfaces/http/http_server.c`, `web/dashboard.js`. Flash regions: [XSPI memory map](05-xspi-memory-map.md).

## 1. Acquisition

The power task is the only source of the logged values. After `power_mon_poll()`, `pd_ports_poll()` and `usba_ports_poll()`, the logger copies the cached values of these services once per second. It calls no ADC, I2C, SMBus or PD register function. All seven channels of a sample have the same acquisition time. The queued values are the calibrated values without the smoothing of the graphs. PD and USB-A values older than 2 s (`CFG_MEAS_MAX_AGE_MS`) and invalid supply values are marked not available.

A port channel is logged only while the port is on: switched on, with its enable output read back high (`pd_port_output_on()`, `usba_port_output_on()`). A port that is switched off or held off by fault recovery is off. For a port that is off, the capture marks the channel with a flag in RAM and the logger writes nothing for it: no record, no erase, no sector used. The flag is not written to the flash and is not part of the binary format. The live parameters of a port that is off (`pd.measured_voltage`, `pd.measured_current`, `pd.measured_power`, `usba.voltage`, `usba.current`, `usba.power`) read 0 on every interface (web, SNMP, CAN, metrics), not a residual or unavailable value. The supply channel is always logged.

On hardware 1.0.0 a PD sample holds the measured voltage only; the validity bits of current and power stay clear whatever contract is negotiated. USB-A and supply samples hold the measured voltage and current and the power calculated from them.

The `measure-log` task runs at priority 4, below all measurement and communication tasks, with a 640-word stack. It takes samples from a queue of 64 samples (`CFG_MEAS_QUEUE_DEPTH`), writes each channel separately and yields between channels. The power task does not wait when it puts a sample into the queue. Logging needs no web page, session or network connection.

## 2. Sharing the flash with the firmware update

The flash mutex serialises the logger and the firmware update. The logger does not pause for a whole upload, because an upload has no time limit; it writes between update operations or while the sender waits. The queue holds 64 s of samples. Erasing a 1 MB slot takes at most 32 s (16 blocks of at most 2 s, `CFG_W25Q_BLOCK_ERASE_MS`). While the update service is active, history reads answer HTTP 503 and the client can repeat them.

A flash operation that has started completes before the next user of the flash continues. A sector erase of the logger holds the flash for up to 400 ms (`CFG_W25Q_SECTOR_ERASE_MS`). The logger sleeps while it polls the busy status. The external flash is on XSPI1, so the logger holds no bus that the measurement uses. The flash presence check of the power task returns `W25Q_ERR_LOCK` at once when the mutex or the device is busy.

Read, program and erase operations wait until the device is ready before they send a command, also after an MCU reset that left the flash busy. Addresses, slots, installation marks and image checks of the firmware store are described in [Firmware update](12-firmware-update.md). The capture and the installation of a firmware run in the power task. While they run, no samples are taken, and the logger does not fill in samples for that time.

## 3. Errors and loss of power

Missed one-second deadlines, queue overflows and flash failures are reported in the history responses and on the Outputs page. Flash write failures are also written to the event log. When a hardware fault, or a task that does not get processor time for long, fills the queue, the logger reports a gap. It does not block the measurement and does not fill in samples. A loss of power loses the samples that are still in RAM; records committed to the flash are kept.

## 4. Flash regions and retention

The firmware store occupies 0x000000 - 0x3FFFFF. Seven rings of 1 MB occupy 0x400000 - 0xAFFFFF, in the order PD1, PD2, PD3, PD4, USB-A1, USB-A2, supply. The reserved 5 MB above them end with the 4 KB test sector. Compile-time checks keep the rings inside their region and aligned to sectors.

Each ring has 256 sectors of 4096 bytes. A sector holds one 32-byte header and 127 records of 32 bytes. A channel holds at most 32512 samples, 9 h 1 min 52 s at one sample per second. A port channel uses capacity only while the port is on, so its history spans a longer time when the port is off part of the time. When a ring is full, its oldest whole sector is reused, so the capacity varies by up to 126 samples. A restart leaves the unused rest of the current sector empty; frequent restarts reduce the number of samples kept.

One sector is erased when a new sector starts, also at a new boot. There is no erase per record, no chip erase, no periodically rewritten index, no EEPROM counter and no metadata sector. With a port that is on all the time, each sector of its ring is erased about once every nine hours. Erases and writes stay inside the region of the channel.

## 5. Clearing the history

`sys.clear_meas_history` erases the history of all seven channels. In the web interface it is the Clear button in the side menu, which asks for a confirmation. SNMP, CAN and the command line can also set it. The request only sets a flag; the `measure-log` task does the clear:

1. The store refuses appends and reads. History requests answer 503 (busy), and the counters of dropped samples and errors restart at 0.
2. The 112 blocks of 64 KB of the rings (0x400000 - 0xAFFFFF) are read and erased one by one; blocks that are already blank are skipped. The flash lock is released between blocks, so the firmware update service waits for at most one block erase (2 s). The firmware store and the test sector are outside the erased range (block alignment checked at compile time).
3. The rings are recovered as empty. The running boot session keeps its boot ID, so new samples continue it. Samples captured before the request are not written.

A clear of completely used rings takes about 20 s (datasheet maximum about 4 min). Samples captured in that time wait in the queue; samples beyond its 64 s are counted as missed. `sys.meas_clearing` is 1 until the clear is complete. The web interface then empties all graphs and shows "Clearing the history...". A graph or reader that holds a cursor from before the clear restarts at the new history. A CSV export that runs during a clear fails. After a loss of power during a clear, the next start recovers the sectors that were not yet erased; they stay readable until the clear is repeated.

## 6. Binary format, version 1

All fields are little endian. No C structure is stored as it is laid out in memory. Headers and records occupy 32 bytes each and do not cross a 256-byte programming page.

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

All samples in one sector belong to the boot ID of its header. At recovery, the new boot ID is one greater than the highest committed boot ID in a header of any channel. Each channel counts its own generation. The physical sector is `(generation - 1) % 256`. The counters do not wrap: when the highest boot ID is 0xFFFFFFFF, the recovery fails and nothing is logged; a channel whose generation is 0xFFFFFFFF starts no new sector.

The firmware has no real-time clock service. CSV timestamps therefore have the form `boot-N+Ss`, together with the numeric `boot_id` and `uptime_s`. They are not UTC dates, and the time while the power is off is not known. The graph shows the current boot only; earlier boots are in the CSV download. The browser clock is not used as the time of a sample.

## 7. Commit and recovery

1. Erase the next sector only when needed and check that every byte is erased.
2. Program the first 28 bytes of a header (payload and CRC), then read them back.
3. Program the separate four-byte commit word and check the whole header.
4. Write each record with the same sequence: payload, read back, commit word, read back.
5. A failed or uncertain record write uses up its slot. The slot is never programmed again.
6. On restart, read all 1792 sector headers, check magic, location, channel, CRC and commit word, then recover the highest generation of each ring. Nothing is written during this scan. The next append starts a new sector; old sector tails are read, never continued.

Readers accept only headers of exactly the expected generation and committed records with a matching CRC. Partial headers, partial records, empty slots, damaged records and reused generations are skipped. A flash transfer error ends the page; it is not reported as an empty record. A failed recovery does not erase the rings and is repeated by the logger.

An interrupted erase can only affect the oldest sector, which is being reused anyway. Other sectors stay readable. Because a reader checks the generation, a sector that is reused during an export is reported as a gap and is not read as part of the older snapshot. The PC-side tests simulate these cases; the behaviour at a real loss of power has not been tested on the board.

## 8. Graphs and download protocol

The Outputs page shows the history of every output card as a five-minute graph and offers a CSV download per channel; the page is described in [Web UI](11-web-ui.md), section 3. The graphs read all channels with one request (`/api/history/batch`), at most once per second and separately from the refresh of the values (every 0.5 s). When the page is opened, up to six such requests fill five minutes (64 samples per channel and request). A channel whose store is busy keeps its read position and is read with the next request. The five-second mean of the graphs is calculated in the browser only; it restarts at a value that is not available and at a gap longer than 2 s. Gaps are not bridged, and data of different boots is not joined. The flash and the CSV hold the values without smoothing, and currents keep their sign in the graph and in the export.

Both endpoints use the normal web authentication and `Cache-Control: no-store`:

| Endpoint | Response |
|---|---|
| `GET /api/history?channel=0&cursor=0&end=0&recent=1` | JSON: `next`, `end`, current `boot`, `now` uptime seconds, `dropped`, `errors`, `gaps`, and `records` |
| `GET /api/history.csv?channel=0&cursor=0&end=0` | Firmware-converted CSV chunk, with `X-History-Next`, `X-History-End`, `X-History-Gaps` response headers |
| `GET /api/history/batch?c=6:0,0:0,1:0` | JSON: `ch`, one entry per listed channel in the order given (`c`, `next`, `end`, `gaps`, `records`), then `boot`, `now`, `dropped`, `errors`. Each channel is read as by `/api/history` with `recent=1` and no fixed end. A channel whose store is busy is listed as `{"c":n,"busy":true}`, and so are the channels after it; busy at the first channel gives `503` |

Channels are zero-based in the order of section 4. A cursor is `generation * 128 + slot`, with data slots 1..127. Cursor 0 starts a request. End 0 takes the current tail. To export a fixed snapshot, pass the returned `end` in the following requests and stop when `next >= end`. A page scans at most 64 cursor positions. `recent=1` limits the catch-up of a graph to the last 384 positions, also after the browser was away for a long time. Empty, damaged and expired positions count in `gaps`; the positions of sector headers do not.

JSON records are `[boot_id, uptime_s, voltage_mV, current_mA, power_mW]`, with JSON `null` for each quantity that is not available. The CSV starts with `timestamp,boot_id,uptime_s,voltage_V,current_A,power_W`; only the response to cursor 0 includes this header line. Values have three decimal places, and fields that are not available are empty. The browser joins the CSV chunks into one file in chronological order, yields between requests and allows the download to be cancelled. The device answers one request at a time, so a request can be late or cut while it serves another one (for example the parameter refresh). The browser repeats such a request up to five times with a growing pause before it reports a failure, and up to twelve times after a 503 answer. A repeated request gives the same result, because every request names its cursor and the fixed snapshot end. The browser reports skipped positions, so a history with gaps is not shown as complete.

No flash mutex is held during a network send. A copied page is taken from the FreeRTOS heap and released after conversion. The browser holds the graph arrays and the assembled download. When a client disconnects, the output stops; the logger is not affected.

## 9. RAM

The state of the store and of the logger takes about 92 bytes of static RAM including alignment. The figures of the whole application are in [RAM budget](17-ram-budget.md).

From the 98304-byte FreeRTOS heap the logger takes 7424 bytes for 64 samples of 116 bytes, the 2560-byte stack, a 112-byte task control block, an 84-byte queue structure and an 84-byte mutex, plus the alignment and headers of the allocator: about 10.1 KB in all. A history request takes a further 1576 bytes plus allocation overhead until it is answered. When an allocation fails, measurement and output control continue. The Diagnostics page shows the free and the smallest free heap and the stack high-water mark of `measure-log`.

## 10. Verification state

The PC-side tests `measurement`, `measurement_service`, `log_flash` and `http` ([Firmware verification](15-firmware-verification.md), section 2) check:

- independent rings
- full capacity and erase frequency
- ring wrap in chronological order and recovery after a restart
- an interruption at every program step of a record or header
- a partly erased sector during the wrap
- rejection of a wrong CRC
- empty CSV fields as opposed to a valid 0
- untouched firmware store, reserved range and test sector
- pages of a fixed snapshot
- old measurements and queue overflow
- that the channel of a port that is off is marked at capture and not written, that the supply is still logged, and that logging resumes when the port is switched on
- HTTP authentication and malformed cursors

The Chromium test `test_outputs.py` covers the graphs reading all channels with one request (five requests for five minutes), values twice a second with graphs at most once a second, the six port graphs, the supply box and download in the side menu, a port that is off (values 0, not logged), graphs kept through an interrupted connection, smoothing and gaps, the output controls, the complete CSV assembly and the narrow layout.

Not verified on the board: operation without web clients; comparison of exported values with the live measurements; loss of power during programming and during the reuse of a sector; a firmware upload while logging with CAN, USB and PD in use; operation for longer than nine hours, so that the rings wrap; stack and heap minimums under combined load, including the logger and parallel downloads. The PC-side tests do not cover these timing, stack and electrical checks.
