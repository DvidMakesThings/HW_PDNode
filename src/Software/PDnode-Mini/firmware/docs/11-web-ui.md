# PDNode-Mini - Web UI

The web interface is the primary management interface. Its files are in `firmware/web/`. The build embeds them into the firmware in gzip-compressed form, and `firmware/interfaces/http/http_server.c` serves them on TCP port 80. The pages load nothing from other servers: no CDN, fonts, scripts or images from outside the device.

Open `http://<address>/` or, where mDNS is available and switched on, `http://<host name>.local/` (default `pdnode-mini.local`).

## 1. Structure

| File | Content | Size | Compressed |
|---|---|---:|---:|
| `index.html` | Frame: side menu with supply input and network, top bar, login form | 3164 | 1132 |
| `app.css` | Style sheet | 13906 | 3903 |
| `app.js` | Core: requests, formatting, input fields, login, navigation, refresh, side menu, history CSV download, colour set | 44900 | 13331 |
| `dashboard.js` | Outputs page | 22777 | 7212 |
| `ports.js` | Port setup page | 34115 | 8938 |
| `system.js` | Settings page | 7547 | 2681 |
| `maintenance.js` | Maintenance page | 7229 | 2561 |
| `diagnostics.js` | Diagnostics page | 17215 | 5736 |
| `advanced.js` | Advanced options page | 8626 | 2844 |

Source sizes in bytes as of 2026-12-08; gzip sizes are indicative (the build substitutes its asset tag). The script files include their documentation comments.

The browser loads the frame, the style sheet and the core. The script of a page is loaded when the page is opened for the first time. Because the device answers one request at a time, a failed load is repeated twice after a short pause. A remaining failure is shown with its reason ("the file could not be read from the device" or "a script error"). The address of each file holds a tag (`/app.js?v=<tag>`) that the build calculates from the content of all files. The server marks the files as unchangeable, so a browser loads each file once per firmware version. The frame itself is checked at every load and answered with `304 Not Modified` while it is unchanged.

### Data acquisition

Only the page that is shown reads data, and only the values it shows. A page requests whole groups (`pd.*`) only where it shows them, in the Ports and Interfaces views of the Diagnostics page. A page names the parameters it shows and its refresh period. The core requests exactly these parameters with `GET /api/params?p=<selection>` (section 10), and the descriptions of the same parameters once with `GET /api/meta?p=<selection>`. The core adds the parameters of the header and the side menu (unit label, faults, markers, supply input and network) to every request. It requests nothing while the browser tab is hidden, and it starts a request only after the previous one has been answered.

The server answers one request at a time, but keeps up to four connections open between requests (HTTP/1.1 keep-alive, `CFG_HTTP_MAX_CLIENTS`) and watches them together. A connection the browser opens in advance and does not use yet therefore delays no other request. A generated reply is sent in chunks (`Transfer-Encoding: chunked`) as it is formed, each one sent at once without waiting for the acknowledgement of the previous one (`TCP_NODELAY`). A connection is closed after 10 s without a first request (`CFG_HTTP_IDLE_TIMEOUT_MS`), after 20 s without a further request (`CFG_HTTP_KEEPALIVE_MS`), after a firmware upload, or when the client asks for it. When all four are open, the connection idle for the longest time is closed for a new one.

| Page | Refresh period | Parameters requested |
|---|---|---|
| Outputs | 0.5 s, after the preceding refresh completes; the graphs at most once per second, all channels with one request | State and values of the outputs, CAN and USB: about 50 parameters |
| Port setup | 3 s | Profiles tab: the profile library and the profile settings of the PD ports. Port tab: the settings and states the tab shows for the port kind that is shown (PD or USB-A); for a PD port also the names of the library profiles |
| Settings | 5 s | Settings of unit, password protection, network, SNMP and CAN |
| Maintenance | 2 s, 1 s while an update runs | Firmware update and calibration |
| Diagnostics | 2 s | The parameters of the view that is shown; the views Registers, Event log and Parameters read their data on request only |
| Advanced options | 3 s | Protection settings of the PD port or measurement settings of the USB-A port that is shown |

The device measures the outputs every 250 ms (`CFG_POWER_POLL_PERIOD_MS`). Persistent logging records one cached snapshot per second, independently of the browser.

With the values of the PC-side test (section 12) an Outputs page reply has about 1.4 KB; a reply with all parameters has about 9 KB.

## 2. Layout

The side menu shows the label of the unit, the six pages, the state of the connection (online, offline, login required) and the number of active faults. The names of the active faults are shown below the fault count. The marker "not saved" is shown while configuration changes wait to be stored. The marker "restart required" is shown while a changed setting waits for a restart (`sys.restart_required`). The side menu also holds the Log out button and, in the same box on every page, the network (address in use, link), the supply input (state of the internal supply rails; voltage, current and power side by side), the **Download CSV** button of the supply history and the **Clear** button. After a confirmation, **Clear** erases the measurement history of all ports and the supply input in the device (`sys.clear_meas_history`, see [Persistent measurement logging](19-measurement-logging.md)). While the device clears (`sys.meas_clearing`), the button shows "Clearing..." and the graphs stay empty. The side menu fits without scrolling in windows from about 710 px high.

A periodic read that is not answered within 2.5 s is given up, a write within 5 s. The connection is shown as offline only after three failed refreshes in a row. Because the device answers one request at a time, a single request can be late. The page then keeps the values shown and repeats the request with the next refresh. A switch shows its new state as soon as it is clicked; the next refresh shows the state the device reports. A read that was under way while a write was sent or answered is not shown, so a switch does not jump back to its old state. The top bar shows the page title, the sun/moon button that switches between the dark and the light colour set, and "All outputs OFF". On a narrow screen the side menu opens with the menu button.

The colours follow dmt-hw.com: graphite and warm off-white with a teal accent. Without a choice the colour set follows the browser or operating system setting (`prefers-color-scheme`). The sun/moon button overrides it. The browser keeps the choice (`localStorage`, key `pdnmTheme`), so each browser remembers its own. A short script in the head of `index.html` applies it before the page is drawn. Both sets are defined as variables at the top of `app.css`. The graphs read their line colours from the same variables and are redrawn when the set changes. Colour marks state: green for on and normal, amber for warnings, red for faults and for "All outputs OFF". The teal accent marks the selected page, primary buttons and input focus. A state is shown as a framed label only when it is a warning or a fault ("1 fault", "off after a fault"). A normal state ("online", "normal", "set") is plain text. Text appears on a page only for an exception, for example a controller that cannot be read or an interrupted connection.

Ports are named the same on every page: PD-Port1 to PD-Port4 and USBA-Port1, USBA-Port2. A name the user gives a port is shown next to it. A stored name that only repeats the port name (including "USB-C 1" of an earlier firmware) is not shown.

| Page | Purpose |
|---|---|
| Outputs | The PD ports two by two and the USB-A ports side by side, each in a box with its switch, voltage, current, power and state; CAN and USB in two boxes at the bottom |
| Port setup | Profiles tab: the profile library. One tab per port: name, behaviour at power-up and after a fault; PD: the voltages the port offers; USB-A: warning limits |
| Settings | Two columns: unit (label, identification, password protection) and SNMP with the Prometheus endpoint on the left, network and CAN on the right; a bar at the bottom of the window with Save settings, Restart and Factory reset |
| Maintenance | Firmware update and calibration |
| Diagnostics | Low-level information: device, fault history with causes, complete port state, interface counters, register read-out, event log, parameter list |
| Advanced options | Settings that rarely need a change: protection settings of the PD ports, measurement settings of the USB-A ports |

Component part numbers, register contents, fault bits, memory figures and raw parameter names appear on the Diagnostics page only. The page that is shown is kept in the address (`#ports`), so a reload shows the same page.

### Measured, negotiated and unavailable values

| Kind | Source | On the page |
|---|---|---|
| Measured | ADC of the MCU (supply, output voltage of the PD ports, CAN supply current, management VBUS) or the power monitor of the USB-A ports | Value boxes on the Outputs page |
| Negotiated | Contract values the controller of a PD port reports | Separate row "Negotiated contract" with its own value boxes and the selected object ("PDO 2, fixed"); never in the place of a measurement |
| Read back | Level of an output pin | Diagnostics |

A value the device reports as not available (`null` in `/api/params`) is shown as "--", "-" or "not available". It is never shown as 0. A port whose output is off (switched off, or held off after a fault) reports 0 V, 0 A and 0 W. Its values are not logged. On hardware 1.0.0 the output current and power of a PD port (`pd.measured_current`, `pd.measured_power`) are not available while the port is on, because the port outputs have no current measurement.

`CFG_PD_CURRENT_SOURCE` in `CONFIG.h` selects at build time which current the graph of a PD port shows; the device reports the selection as `pd.current_source`. With `CFG_PD_CURRENT_TOTAL` (hardware 1.0.0) the graph has no port current (amber). It has a third, red line with the logged total supply input current of the unit. This line is drawn only for the seconds in which the port itself was logged, that is while the port was on. With this selection the measured row of a PD port shows the voltage only. Its current and power boxes are not shown (the page still fills them). `CFG_PD_CURRENT_PORT` is meant for a revision with a current measurement per port and shows no total line.

The current and power fields of the PD CSV stay empty. The value boxes show a current as a magnitude; the graphs and the CSV show it with its sign.

## 3. Outputs

| Element | Content | Parameters |
|---|---|---|
| PD port (one card per port) | Status dot, port name and given name, switch; row "Measured": voltage, and current and power where the hardware measures them (not on hardware 1.0.0); row "Negotiated contract": number and type of the selected object, voltage, current and power of the contract ("--" and "none" without a contract; the voltage is "--" for a PPS contract); state (off, no device connected, device connected, port not responding, port not available), followed by the constant-current limit setting of the converter ("current limit 3.00 A") while the port is on and answers; status labels: current limit, device wants more power, hot, profile not applied, output not set, fault, off after a fault, waiting for retry | `pd.name`, `pd.enable`, `pd.state`, `pd.present`, `pd.comm_ok`, `pd.attached`, `pd.measured_*`, `pd.current_source`, `pd.contract_*`, `pd.pdo`, `pd.pps`, `pd.current_limit`, `pd.mismatch`, `pd.temp_warning`, `pd.profile_state`, `pd.output_control`, `pd.output_state`, `pd.iout_limit`, `pd.fault`, `pd.fault_state` |
| USB-A port (one card per port) | Status dot, port name and given name, switch, measured voltage, current and power, state, status labels: fault, outside warning limits, off after a fault, waiting for retry | `usba.name`, `usba.enable`, `usba.state`, `usba.voltage`, `usba.current`, `usba.power`, `usba.fault`, `usba.fault_state`, `usba.limit_status`, `usba.monitor_ok` |
| CAN | Bus state, switches of the connector supply and the termination | `can.bus_off`, `can.error_*`, `can.peer`, `can.supply`, `can.termination` |
| USB | Active port, memory stick, front port supply | `usb.role`, `usb.stick`, `usb.front_fault` |

A switch writes the requested state; the Diagnostics page shows the state of the output itself. "All outputs OFF" switches all PD and USB-A outputs off with one request, after a confirmation.

Each output card also shows a rolling five-minute graph, 85 px high (`HISTORY_HEIGHT` in `dashboard.js`, the same value in `app.css`). Voltage is on the left axis and current on an independently scaled right axis. The unit is written after the top value of each axis. The graph of a PD port also shows the total current of the unit in red on the current axis (see `CFG_PD_CURRENT_SOURCE`); for this line the page also reads the supply history. Only the graph uses a trailing five-second average. Missing samples break the line.

While a port is off, nothing is logged for it. Its graph is cleared and shows "Port off". When the port is switched on again, the graph starts empty and does not bring back the samples from before (they stay in the CSV). When a graph is opened, it loads the logged samples and then requests new ones. All graphs are read with one request (`GET /api/history/batch`), at most once per second and apart from the refresh of the values, so a slow history read does not hold the values back. A read that fails or finds the store busy is not repeated at once; the next read continues from the same positions. Measurement and logging continue while the page is closed. The status next to the CSV button of a port stays empty while its graph is current. It shows only late samples ("Waiting for latest samples") or missed samples and storage errors.

If a history request fails (for example a dropped connection), the graphs keep the curves already shown and their read positions. One note next to the "PD ports" heading then reads "Connection interrupted; graphs show the last data, retrying" (while the device clears: "Clearing the history..."). The next refresh fetches the samples logged meanwhile, so the graph catches up. Samples of earlier boots are in the CSV. The graph shows the current boot only, because the time between two boots is not known.

Each output card has a **Download history CSV** button; the **Download CSV** button of the supply input is in the side menu. The browser requests the CSV in chunks, which the firmware converts from the binary records, and joins them into one file in chronological order. The download can be cancelled. The columns are a timestamp relative to the boot, the boot ID, the uptime in s, voltage in V, current in A and power in W. Missing measurements are empty fields. The device has no wall-clock service, so these timestamps are not calendar dates. See [Persistent measurement logging](19-measurement-logging.md) for retention, binary format, API cursors and error behaviour.

## 4. Port setup

Tabs at the top select the profile library or one port. Only the parameters of the selected tab are requested. A field is written when it is changed.

### Power profiles and offered voltages

A profile table has seven rows (power data objects). Columns: type (Off, Fixed, PPS), voltage in V, max current in A, the offer of the row ("20 V  5 A  100 W", for PPS "3.3-21 V  3 A  63 W") and, for a port, what the port offers now. Row 1 is always fixed 5 V. A PPS row offers every voltage from 3.3 V up to its voltage. The lowest voltage is not entered; the page always writes 3.3 V. Save writes each changed row with one request, in the order type 0, voltage, lowest voltage, current, type. The device checks the object at the last step. A row above 100 W (or the limit of the parameter description) is not sent.

While the device sets output voltage and current limit of the PD ports (`pd.output_control` 1, `CFG_PD_OUTPUT_I2C_CONTROL`), the ports offer fixed voltages only. A note above each profile table says so, and the offer of a PPS row ends with "not offered". PPS cannot be selected as the type of a row, and saving a row of type PPS is refused. A PPS object stored earlier stays in the profile and is offered again in a firmware built with `CFG_PD_OUTPUT_I2C_CONTROL` = 0. "Offered now" and, for the factory profile, the table show the objects the controller offers, that is without its PPS objects.

| Tab / card | Content | Parameters |
|---|---|---|
| Profiles | One button per profile in use and "+ New profile" while fewer than four exist; name and table of the selected profile, Save profile, Delete profile; the PD ports with a check box each and the profile they use now, Apply to the selected ports | `pdlib.*`, `pd.profile_source`, `pd.profile_mode`, `pd.profile_apply`, `pd.output_control` |
| PD port: general | Name, state at power-up, fault recovery (manual or automatic), retries, delay, fault recovery state; buttons Clear fault, Renegotiate (USB PD hard reset to the device) and Restart port; link "Protection" to the Advanced options page | `pd.name`, `pd.startup`, `pd.fault_recovery`, `pd.fault_retry_limit`, `pd.fault_retry_delay`, `pd.fault_state`, `pd.fault_retries`, `pd.fault_clear`, `pd.hard_reset`, `pd.restart` |
| PD port: offered voltages | "The port offers": Factory profile (45 W), one of the library profiles, or Own table; state, markers "saved, not sent to the port", "edited, not saved" and "above 45 W: not validated"; highest power set and offered; the table; Save and apply, Fill the table from the port. Only Own table can be edited. For a library profile the table is a copy of the profile. For the factory profile it shows the objects the controller offers, or the factory profile of the MPQ4242-0001 while the controller cannot be read | `pd.profile_mode`, `pd.profile_source`, `pd.profile_state`, `pd.profile_modified`, `pd.profile_max_power`, `pd.advertised_max_power`, `pd.pdo<k>_*`, `pd.advertised<k>`, `pd.profile_apply`, `pd.profile_copy`, `pd.output_control` |
| USB-A port: general | Name, state at power-up, fault recovery, retries, delay, fault recovery state; button Clear fault; link "Measurement" to the Advanced options page | `usba.name`, `usba.startup`, `usba.fault_recovery`, `usba.fault_retry_limit`, `usba.fault_retry_delay`, `usba.fault_state`, `usba.fault_retries`, `usba.fault_clear` |
| USB-A port: warning limits | Limits that raise a warning, upper and lower voltage limit in V, upper and lower current limit in A | `usba.alert_enable`, `usba.voltage_high`, `usba.voltage_low`, `usba.current_high`, `usba.current_low` |

Choosing what a port offers asks for confirmation and applies the choice at once. Factory profile writes `pd.profile_mode` 0, a library profile writes `pd.profile_source` n, and Own table writes `pd.profile_source` 0 and `pd.profile_mode` 1. Each is followed by `pd.profile_apply`.

At first start only the profile "Default" exists. A profile without a name is not in use and is not offered anywhere. Save profile decides by the name. A name that an existing profile has (letter case ignored) replaces that profile; when it is not the profile shown, the page asks for confirmation first. A new name adds a profile in the first free place (at most four). The page writes every row, then the name (`pdlib.name`). Saving asks whether the ports that use the profile get the change now (`pdlib.apply`). Delete profile writes an empty name; ports that used the profile keep its voltages as their own table. The list "The port offers" of a PD port shows only the profiles in use.

Apply to the selected ports writes `pd.profile_source` and `pd.profile_apply` for every newly selected port. For a port that is no longer selected it writes `pd.profile_source` 0; that port keeps its voltages as a table of its own.

USB-A current warnings default to 0.70 A above and -0.05 A below. The upper threshold is limited to 0 through 0.80 A. Each edit preserves the other threshold and must keep the lower value at least -0.05 A and strictly below the upper value. Both values must fit the selected measurement range. A violated limit raises `usba_limit`. The hardware switch handles overcurrent protection independently.

## 5. Settings

| Section | Content | Parameters |
|---|---|---|
| Unit | Label; firmware version, hardware revision, serial number, operating time; password protection, see section 9 | `sys.label`, `sys.fw_version`, `sys.hw_version`, `sys.serial`, `sys.uptime`, `auth.*` |
| Network | DHCP, static address, netmask, gateway, host name, mDNS; address in use, MAC address | `net.dhcp`, `net.ip`, `net.mask`, `net.gateway`, `net.hostname`, `net.mdns`, `net.active_ip`, `net.mac` |
| SNMP and metrics | SNMP agent, read and write community, Prometheus metrics | `snmp.enable`, `snmp.community_ro`, `snmp.community_rw`, `net.metrics` |
| CAN | Node address, CAN FD frames, bit-rate switching, nominal and data bit rate, period of the status message; bit rates in use | `can.node_id`, `can.tx_fd`, `can.tx_brs`, `can.nominal_bitrate`, `can.data_bitrate`, `can.status_period`, `can.active_nominal_bitrate`, `can.active_data_bitrate`, `can.bitrate_fallback` |
| Bar at the bottom | Save settings, Restart, Factory reset (Restart and Factory reset ask for confirmation); stays visible while the page is scrolled | `sys.save`, `sys.reboot`, `sys.factory_reset` |

Changes are stored automatically after a short delay. Save settings stores them at once. Address settings, host name, mDNS and the CAN bit rates take effect after a restart. The marker "restart required" shows that such a change is waiting. The refresh does not overwrite a field that is being edited.

## 6. Maintenance

| Card | Content | Parameters |
|---|---|---|
| Update status | State (idle, receiving, verifying, copying, installing), progress, last result, running version, bootloader version | `fw.state`, `fw.progress`, `fw.result_text`, `sys.fw_version`, `fw.boot_version` |
| Upload image | Choose file and Upload into the download slot (`POST /api/fw/upload`); version of the uploaded image; Install and restart | `fw.slot_version` (slot 1), `fw.install` |
| Calibration | Per channel: raw value, calibrated value, gain, offset; Restore factory calibration | `cal.channel`, `cal.raw`, `cal.value`, `cal.gain`, `cal.offset`, `cal.factory_present`, `cal.restore_factory` |

Install asks for confirmation. The device then checks the image, keeps the running firmware in the rollback slot and restarts. The bootloader replaces the application with the image and verifies it. The page loses the connection during that time and shows the result after the restart. The other slots (rollback, factory) stay reachable through `fw.install` and `fw.capture` on every interface. See Firmware update specification and Calibration specification.

## 7. Diagnostics

Buttons select a view; only the parameters of the view that is shown are requested.

| View | Content | Parameters |
|---|---|---|
| Device | Device identification; reset cause, watchdog, I2C and SMBus error counters, uptime | `sys.reset_cause`, `sys.watchdog`, `sys.i2c_errors`, `sys.smbus_errors`, `sys.uptime`, `sys.fw_version`, `sys.hw_version`, `sys.serial`, `net.mac`, `net.hostname`, `fw.boot_version` |
| Fault history | Every health flag, active ones first, then the ones that occurred: name, what it means and what to do, the recorded cause ("Cause: PD-Port4 over-current"), state (active, occurred, never), times set, time of the last setting and clearing; Clear history | `sys.health`, `sys.fault_*`, `sys.clear_fault_history` |
| Ports | Complete state of all PD and USB-A ports, one column per port. For a PD port also who sets output voltage and current limit ("controller (PD engine)", or "device" with "applied", "waiting" or "failed") and the settings in the VOUT and IOUT_LIM registers | `pd.*`, `usba.*` |
| Interfaces | CAN: address, frame format, bit rates and sample points in use, bus state, frame and error counters, requested state and read-back of supply and termination, supply current and power. USB: role, VBUS of the management port, console, memory stick, front port power switch | `can.*`, `usb.*` |
| Registers | Register read-out of a PD port controller, the USB-A power monitor or the Ethernet PHY (`GET /api/registers`). One row per register: address, name as in the datasheet, content in hexadecimal and binary, and its meaning (values in V, A, W, codes as text). For a PD port controller a summary comes first: sink attached, contract, cable rating and the seven power data objects as written in the controller. The plain hexadecimal dump follows, folded, for copying. Reading clears the latched status registers of the device (MPQ4242 STATUS1/STATUS2, PAC1720 limit status, PHY 15h and 1Bh) | |
| Event log | Messages of the device since the last restart, newest first (`GET /api/log`); read when the view is opened and with Refresh | |
| Parameters | Every parameter with name, unit, access, number of instances, CAN group and item and SNMP numbers; built from `GET /api/meta`, so it always matches the firmware | |

## 8. Advanced options

Buttons select a port; Port setup opens this page with the port shown there.

| Port | Content | Parameters |
|---|---|---|
| PD port | Protection: mode (factory settings or the settings below), power reduction in two steps and switch-off when the port gets hot or the input voltage drops, blanking times, peak current limit; state of the settings; Fill from the port | `pd.prot_mode`, `pd.prot_*`, `pd.prot_state`, `pd.prot_copy` |
| USB-A port | Measurement: sampling time, averaging and range of the current, sampling time and averaging of the voltage; largest current that can be measured; marker "in effect" | `usba.current_sample_time`, `usba.current_averaging`, `usba.current_range`, `usba.voltage_sample_time`, `usba.voltage_averaging`, `usba.full_scale`, `usba.config_applied` |

## 9. Password protection

Off on a new unit. When it is switched on:

- The page shows a login form; nothing else is delivered without a login. All API requests, the firmware upload and the metrics endpoint are refused with `401`.
- A login creates a session in an HttpOnly, SameSite=Strict cookie. The session ends with Log out, after 15 minutes without a request, with a password change and with a restart of the device. Up to 4 sessions can be open at the same time.
- After a wrong password, further attempts are refused for 2 s.
- Setting the first password needs no current password; changing it needs the current one. Passwords have 8 to 63 characters.
- The protection can only be switched on when a password has been set. Switching it off keeps the password for later use.
- Only a salted hash is stored (PBKDF2-HMAC-SHA-256, 16-byte random salt), in an EEPROM record of its own that survives restarts, firmware updates and factory resets.
- A forgotten password is replaced on the USB command line, which needs physical access (see below).

### Factory reset and the password

A factory reset (`sys.factory_reset`, the button on the Settings page, the command `factory` on the command line) restores the user configuration and the calibration. It keeps the password record and the state of the protection, so that a reset cannot be used to remove the login.

### Recovery over USB

Connect the management USB-C port to a PC, open the serial console and use:

| Command | Effect |
|---|---|
| `auth status` | Shows whether the protection is on and whether a password is set |
| `auth off` | Switches the protection off; the password stays stored |
| `passwd <new password>` | Sets a new password without asking for the old one |
| `auth on` | Switches the protection on again |

The command line of the USB console is not protected by the password: access to the USB connector is treated as physical access to the unit.

### Limit

The connection is plain HTTP. The password is sent unencrypted at login and can be read by anyone who can observe the network traffic. The protection guards against casual access in a trusted network. It does not replace network separation.

## 10. HTTP API used by the page

| Request | Function |
|---|---|
| `GET /`, `GET /app.css`, `GET /app.js`, `GET /<page>.js` | Files of the web interface, gzip-compressed (`Content-Encoding: gzip`). A client that does not send `Accept-Encoding: gzip` gets `406`; with curl use `--compressed`. `ETag` holds the tag of the files; a request with this tag in `If-None-Match` is answered with `304` |
| `GET /api/params` | All readable parameters as JSON: `{"name": value, ...}`; per-port parameters are arrays; a value that is not available is `null` |
| `GET /api/params?p=<selection>` | The selected parameters only. A selection holds lists separated by `;`. A list is a group name, a dot and item names separated by `,`. An item that ends with `*` selects every item that starts with the text in front of it. Example: `p=in.voltage,current;pd.name,contract_*` |
| `GET /api/meta`, `GET /api/meta?p=<selection>` | Array describing every, or every selected, parameter: `name`, `id`, `unit`, `type`, `flags`, `count`, `min`, `max` |
| `GET /api/history` | Authenticated bounded history JSON, with `channel`, `cursor`, `end`, `recent` query fields; see Measurement logging |
| `GET /api/history.csv` | Authenticated CSV chunks with next/end cursor headers; composed into one file by the Outputs page |
| `GET /api/history/batch?c=<channel>:<cursor>,...` | Authenticated: the next page of every listed channel in one reply, as `/api/history?recent=1` gives it per channel; used by the graphs. See Measurement logging |
| `GET /api/log` | Array of log entries: `seq`, `t` (uptime in s), `level` (0 info, 1 warning, 2 error), `text` |
| `POST /api/set` | Body `name=value&name=value` (URL-encoded): write parameters. The pairs are processed in the order given; processing stops at the first value that is rejected |
| `GET /api/registers?dev=<device>` | Register read-out for the diagnostics; device `pd1`..`pd4`, `pac` or `phy`. Answer `{"dev":"..","regs":[[address,value],...]}`; the value of a register that could not be read is `null` |
| `POST /api/fw/upload` | Body = image file, `Content-Length` required |
| `GET /api/auth` | `{"enabled":..,"password_set":..,"authenticated":..}` |
| `POST /api/login` | Body `password=...`; sets the session cookie |
| `POST /api/logout` | Ends the session |
| `POST /api/auth/password` | Body `current=...&new=...` |
| `POST /api/auth/enable` | Body `enable=0` or `enable=1` |
| `GET /metrics` | Prometheus metrics; `404` while the endpoint is switched off (`net.metrics`) |

Answers to POST requests: `{"ok":true}` or `{"ok":false,"error":"<reason>","name":"<parameter or field>"}` with a matching HTTP status (400 invalid, 401 login required, 403 wrong current password, 404, 405, 409 update busy, 413, 429 too many attempts, 431).

Requests are answered one at a time, but connections stay open between requests (HTTP/1.1 keep-alive, up to four, see section 1). A generated reply is sent with `Transfer-Encoding: chunked`, a file of the page with `Content-Length`. The connection is closed after the reply for an HTTP/1.0 request, a request with `Connection: close`, a request followed by further bytes (pipelining), a firmware upload and a request whose body is not read (413, 405). A request other than the firmware upload has to fit into the request buffer of 1460 bytes, including its header. For this reason the page writes the power data objects one per request and keeps the selections of the pages below 600 characters.

The API can be used by scripts directly, for example:

```bash
curl http://pdnode-mini.local/api/params
curl "http://pdnode-mini.local/api/params?p=in.*;pd.measured_voltage"
curl -d "pd.enable.2=0" http://pdnode-mini.local/api/set
```

## 11. Changing the page

Edit the files in `firmware/web/` and rebuild. CMake replaces the text `@WEB_TAG@` by the tag of the files, compresses every file (gzip) and converts the result into byte arrays (`web_<file>.inc`) that `interfaces/http/web_assets.c` includes. No additional tool is needed. A new page needs its script file in the file list of `firmware/cmake/firmware.cmake`, an entry in the table of `web_assets.c` and its title and hint in `PAGE_TITLES` and `PAGE_HINTS` of `app.js`. The script registers the page with `registerPage(name, { period, needs, build, render })`. Another page can open it with `openPage(name, args)`, and the page reads the arguments from `pageArgs[name]`. The scripts follow the same documentation rules as the C sources (`firmware/tools/check_style.py`).

## 12. Verification state

The PC-side tests cover the server side (files, cache handling, selection of parameters, API, metrics, login, sessions, register read-out, connections kept open, chunked replies, the history batch request). `tests/host/test_outputs.py` runs the real Outputs page in Chromium against a simulated API (Firmware verification, 2026-12-16): the graphs read all channels with one request, values follow twice a second and graphs at most once a second, and a switch shows its new state when it is clicked. The decoded register view was checked once in Chromium with a register dump read from a PD port controller on the board (2026-12-16): no script error, no horizontal scrolling at 390 px width; this check is not part of the test files. The pages were run in Chrome (desktop width and narrow width) against a program on a PC. This program serves the files of `firmware/web/` and imitates the API of the device with the parameters of the parameter table and invented values, including values that are not available and negative currents. In this test:

- All six pages are built and filled without a script error, and were checked visually.
- The Profiles tab stores a changed row in the documented order and sends `pdlib.apply` after the confirmation.
- Apply to the selected ports, the choice of what a PD port offers and the Protection link send or show what is documented.
- The fault history shows the recorded cause.

Nothing has been tested against the device: the login, the firmware upload and the behaviour on the hardware are not verified.
