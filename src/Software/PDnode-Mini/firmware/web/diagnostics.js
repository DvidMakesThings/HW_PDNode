/**
 * @file   diagnostics.js
 * @brief  Advanced diagnostics page of the PDNode-Mini web interface. It holds the low-level information in
 *         views that are selected with buttons: device identification, fault history, the complete state of
 *         the ports, the interfaces, register read-out, event log and the list of all parameters. Only the
 *         parameters of the view that is shown are requested.
 */
'use strict';

/** Texts of the bits in usba.limit_status. */
const LIMITS = ['voltage above limit', 'voltage below limit', 'current above limit', 'current below limit'];
/** Texts of the bits in sys.reset_cause. */
const RESET_CAUSES = ['power-on', 'reset pin', 'software', 'watchdog', 'low-power entry'];
/** Texts of the bits in pd.temp_warning. */
const TEMP_WARNINGS = ['warning 1', 'warning 2'];
/** Texts of the bits in pd.input_low. */
const INPUT_LOW = ['below threshold 1', 'below threshold 2'];
/** Texts of pd.output_state. */
const OUTPUT_STATES = ['controller (PD engine)', 'device, applied', 'device, waiting', 'device, failed'];
/** Rows of the System card on the Diagnostics page: [label, parameter name, texts of the bits]. */
const DIAG_SYS = [['Reset cause', 'sys.reset_cause', RESET_CAUSES], ['Watchdog enabled', 'sys.watchdog'],
  ['I2C errors', 'sys.i2c_errors'], ['SMBus errors', 'sys.smbus_errors']];
/** Rows of the USB-C PD table on the Diagnostics page: [label, parameter name, texts of the bits or a function
 *  that converts the value to text]. */
const DIAG_PD = [['Controller', 'pd.controller'], ['Controller answers', 'pd.comm_ok'],
  ['Enable output on (read back)', 'pd.state'], ['Device attached', 'pd.attached'],
  ['Selected object', 'pd.pdo'], ['PPS contract', 'pd.pps'], ['Contract voltage', 'pd.contract_voltage'],
  ['Contract current', 'pd.contract_current'], ['Contract power', 'pd.contract_power'],
  ['Current requested with capability mismatch', 'pd.sink_max_current'],
  ['Output voltage and current limit set by', 'pd.output_state', value => regPick(OUTPUT_STATES, value)],
  ['Output voltage register (setting)', 'pd.vout_register'],
  ['Current limit in effect (setting)', 'pd.iout_limit'], ['Measured voltage', 'pd.measured_voltage'],
  ['Measured current', 'pd.measured_current'], ['Measured power', 'pd.measured_power'],
  ['Age of the measurement', 'pd.measured_age'], ['Current limit active', 'pd.current_limit'],
  ['Fault', 'pd.fault'], ['Fault events', 'pd.fault_events'], ['Last fault: registers', 'pd.fault_registers'],
  ['Last fault: phase', 'pd.fault_phase'], ['Last fault: VBUS', 'pd.fault_vbus'],
  ['Last fault: uptime', 'pd.fault_time'], ['Last fault: settings', 'pd.fault_setpoint'],
  ['Cable for 5 A', 'pd.cable_5a'],
  ['Capability mismatch', 'pd.mismatch'], ['Plug flipped', 'pd.plug_flipped'],
  ['Over-temperature warning', 'pd.temp_warning', TEMP_WARNINGS], ['NTC event', 'pd.ntc_event'],
  ['Input voltage low', 'pd.input_low', INPUT_LOW], ['Short to supply', 'pd.short_to_supply'],
  ['Status registers', 'pd.status_raw'], ['Age of the status', 'pd.age'],
  ['Profile written since the start', 'pd.profile_writes']];
/** Rows of the USB-A table on the Diagnostics page: [label, parameter name, texts of the bits]. */
const DIAG_UA = [['Enable output on (read back)', 'usba.state'], ['Fault output of the switch', 'usba.fault'],
  ['Fault events', 'usba.fault_events'], ['Measured voltage', 'usba.voltage'], ['Measured current', 'usba.current'],
  ['Measured power', 'usba.power'], ['Age of the measurement', 'usba.age'],
  ['Limits', 'usba.limit_status', LIMITS], ['Limit events', 'usba.limit_events'],
  ['Full scale of the current measurement', 'usba.full_scale'],
  ['Monitor configuration written', 'usba.config_applied']];
/** Texts of the USB roles in usb.role. */
const USB_ROLES = ['stopped', 'device (management port)', 'host (front port)'];
/** Letters of the log levels 0..2; also the class names of the log lines. */
const LOG_LEVELS = 'IWE';
/** Views of the page: name, title and the parameters the view shows. */
const DIAG_VIEWS = [
  ['system', 'Device', ['sys.reset_cause,watchdog,i2c_errors,smbus_errors,uptime,fw_version,hw_version,serial',
    'net.mac,hostname', 'fw.boot_version']],
  ['faults', 'Fault history', ['sys.fault_*']],
  ['ports', 'Ports', ['pd.*', 'usba.*']],
  ['interfaces', 'Interfaces', ['can.*', 'usb.*']],
  ['registers', 'Registers', []],
  ['log', 'Event log', []],
  ['params', 'Parameters', []]];
/** Rows of the Device card: [label, parameter name]. */
const DIAG_DEVICE = [['Firmware version', 'sys.fw_version'], ['Bootloader version', 'fw.boot_version'],
  ['Hardware revision', 'sys.hw_version'], ['Serial number', 'sys.serial'], ['Host name', 'net.hostname'],
  ['MAC address', 'net.mac']];
/** Name of the view that is shown. */
let diagView = 'system';
/** Descriptions of all parameters; read when the Parameters view is opened for the first time. */
let meta = [];

/**
 * @brief  Build the rows of the table of automation data definitions in the Parameters view: one row per parameter
 *         with its name, unit, access, number of instances, its group and item bytes on CAN and its numbers
 *         below the device prefix in the SNMP tree. The table is built from the parameter descriptions of the
 *         device, so it always matches the firmware.
 * @param  None
 * @return HTML text of the table rows.
 */
function automationRowsHtml() {
  let html = '<tr><th>Name</th><th>Unit</th><th>Access</th><th>Instances</th><th>CAN group, item</th>' +
    '<th>SNMP</th></tr>';
  meta.forEach(item => {
    const group = item.id >> 8;
    const number = item.id & 255;
    let access = 'read';
    if (item.flags & FLAG_ACTION) {
      access = 'action';
    } else if (item.flags & FLAG_WRITE) {
      access = item.flags & FLAG_READ ? 'read, write' : 'write';
    }
    const snmp = item.flags & FLAG_NOSNMP ? '-' : '.' + group + '.' + number + (item.count ? '.&lt;n&gt;' : '.0');
    html += '<tr><td>' + item.name + '</td><td>' + item.unit + '</td><td>' + access + '</td><td>' +
      (item.count ? '1..' + item.count : '-') + '</td><td>' + group + ', ' + number + '</td><td>' + snmp + '</td></tr>';
  });
  return html;
}

/* Register decoding. Each device has a table of its registers: address, name as in the datasheet and a function
   that turns the content into text. The function receives the content and all registers of the read-out (indexed
   by address; null = not read), because some values span several registers. The decoding follows the datasheets in
   docs/Datasheets: MPQ4242GVE-AEC1 (Rev. 1.0), PAC1710-PAC1720 (DS20005386C), KSZ8081RNA (DS00002199A). */

/**
 * @brief  Field of a register value.
 * @param  value  Register content.
 * @param  high   Highest bit of the field.
 * @param  low    Lowest bit of the field.
 * @return Value of the field.
 */
function regBits(value, high, low) {
  return (value >> low) & ((1 << (high - low + 1)) - 1);
}

/**
 * @brief  Text of a code from a list; a code without text is shown as reserved.
 * @param  texts  Texts indexed by the code.
 * @param  code   Code.
 * @return Text.
 */
function regPick(texts, code) {
  return texts[code] !== undefined ? texts[code] : 'reserved (' + code + ')';
}

/**
 * @brief  Names of the bits that are set.
 * @param  value  Register content.
 * @param  list   [bit, name] pairs.
 * @return The names separated by commas, or "none".
 */
function regFlags(value, list) {
  const set = list.filter(item => (value >> item[0]) & 1).map(item => item[1]);
  return set.length ? set.join(', ') : 'none';
}

/**
 * @brief  Signed value of a two's complement field.
 * @param  value  Unsigned content.
 * @param  bits   Width of the field.
 * @return Signed value.
 */
function regSigned(value, bits) {
  return value >= (1 << (bits - 1)) ? value - (1 << bits) : value;
}

/** MPQ4242: voltage in 100 mV units, current in 20 mA (fixed) or 50 mA (PPS) units, power in 0.5 W units. */
const mpqVolt = value => (value / 10).toFixed(1) + ' V';
const mpqAmp = (value, pps) => (value * (pps ? 0.05 : 0.02)).toFixed(2) + ' A';
const mpqWatt = value => (value / 2).toFixed(1) + ' W';
/** MPQ4242: PDO1 voltage selected by CTL_SYS17 VBUS_VOLTAGE. */
const MPQ_PDO1_VOLT = ['5.00 V', '5.05 V', '5.10 V', '5.15 V'];
/** MPQ4242: temperature codes of OTW1_THRESHOLD and OTW2_THRESHOLD. */
const MPQ_OTW = ['off', '105 \u00b0C', '115 \u00b0C', '125 \u00b0C', '135 \u00b0C', '145 \u00b0C', '155 \u00b0C', '165 \u00b0C'];
/** MPQ4242: objects of a *_PDO_SELECT register, bit 7 first (Table 4); 5 V fixed is always offered. */
const MPQ_SELECT = ['9 V', '12 V', '15 V', '20 V', 'PPS 3.3-5.9 V', 'PPS 3.3-11 V', 'PPS 3.3-16 V', 'PPS 3.3-21 V'];

/**
 * @brief  MPQ4242: objects selected by a *_PDO_SELECT register.
 * @param  value  Register content.
 * @return Text.
 */
function mpqSelect(value) {
  return '5 V, ' + MPQ_SELECT.filter((text, index) => (value >> (7 - index)) & 1).join(', ');
}

/**
 * @brief  MPQ4242: voltage threshold of VBATT_LOW_THLD1..3. Code 0 switches the threshold off; code 1 is the
 *         highest voltage, every further code 0.4 V lower.
 * @param  code   Field value.
 * @param  first  Voltage of code 1.
 * @return Text.
 */
function mpqThreshold(code, first) {
  return code ? (first - (code - 1) * 0.4).toFixed(1) + ' V' : 'off';
}

/**
 * @brief  MPQ4242: describe one power data object from the registers 00h..15h and 2Eh.
 * @param  regs    Registers of the read-out, indexed by address.
 * @param  number  Object number 1..7.
 * @return { offered, pps, text, power } or null when a register is missing.
 */
function mpqPdo(regs, number) {
  if (number == 1) {
    if (regs[0x03] === null || regs[0x2E] === null) {
      return null;
    }
    const volt = [5, 5.05, 5.1, 5.15][regBits(regs[0x2E], 1, 0)];
    return { offered: true, pps: false, text: MPQ_PDO1_VOLT[regBits(regs[0x2E], 1, 0)] + ', ' + mpqAmp(regs[0x03]),
      power: volt * regs[0x03] * 0.02 };
  }
  const bit = number - 2;
  const base = 0x04 + bit * 3;
  if ([0x00, 0x01, base, base + 1, base + 2].some(address => regs[address] === null)) {
    return null;
  }
  const pps = ((regs[0x01] >> bit) & 1) == 1;
  const current = mpqAmp(regs[base + 2], pps);
  const amps = regs[base + 2] * (pps ? 0.05 : 0.02);
  return { offered: ((regs[0x00] >> bit) & 1) == 1, pps,
    text: pps ? mpqVolt(regs[base]) + ' to ' + mpqVolt(regs[base + 1]) + ', ' + current :
      mpqVolt(regs[base]) + ', ' + current,
    power: (pps ? regs[base + 1] : regs[base]) / 10 * amps };
}

/**
 * @brief  MPQ4242: decoder of one register of a power data object (04h..15h).
 * @param  number  Object number 2..7.
 * @param  part    0 = PDOx_V_L, 1 = PDOx_V_H, 2 = PDOx_I.
 * @return Decoder function (value, regs) => text.
 */
function mpqPdoReg(number, part) {
  return (value, regs) => {
    const pps = regs[0x01] !== null && ((regs[0x01] >> (number - 2)) & 1) == 1;
    const name = 'PDO' + number + (pps ? ' PPS' : ' fixed');
    if (part == 0) {
      return name + (pps ? ': lowest voltage ' : ': voltage ') + mpqVolt(value);
    }
    if (part == 1) {
      return pps ? name + ': highest voltage ' + mpqVolt(value) : name + ': not used';
    }
    return name + ': current ' + mpqAmp(value, pps) + (value * (pps ? 0.05 : 0.02) > 3 ?
      ' (above 3 A offered only with a 5 A cable)' : '');
  };
}

/** MPQ4242 registers: [address, name, decoder]. */
const MPQ_REGS = [
  [0x00, 'PDO_SET1', value => 'Offered: PDO1 (always)' +
    [2, 3, 4, 5, 6, 7].filter(n => (value >> (n - 2)) & 1).map(n => ', PDO' + n).join('')],
  [0x01, 'PDO_SET2', value => {
    const pps = [2, 3, 4, 5, 6, 7].filter(n => (value >> (n - 2)) & 1).map(n => 'PDO' + n);
    return pps.length ? 'PPS: ' + pps.join(', ') + '; the others fixed' : 'All objects fixed';
  }],
  [0x02, 'HOST_SET', value => 'Product type ' +
    regPick(['undefined', 'PDUSB hub', 'PDUSB host', 'power brick'], regBits(value, 6, 5)) +
    '; USB communication ' + (value & 0x80 ? 'capable' : 'not capable') + '; host capability ' +
    regBits(value, 4, 2) + '; port number ' + regBits(value, 1, 0)],
  [0x03, 'PDO_I1', (value, regs) => 'PDO1 fixed ' +
    (regs[0x2E] === null ? '5 V' : MPQ_PDO1_VOLT[regBits(regs[0x2E], 1, 0)]) + ': current ' + mpqAmp(value) +
    (value * 0.02 > 3 ? ' (above 3 A offered only with a 5 A cable)' : '')]];
for (let number = 2; number <= 7; number++) {
  const base = 0x04 + (number - 2) * 3;
  MPQ_REGS.push([base, 'PDO_V' + number + '_L', mpqPdoReg(number, 0)], [base + 1, 'PDO_V' + number + '_H',
    mpqPdoReg(number, 1)], [base + 2, 'PDO_I' + number, mpqPdoReg(number, 2)]);
}
MPQ_REGS.push(
  [0x16, 'PD_CTL1', value => 'Legacy charging: ' + (value & 0x80 ? 'CDP only' :
    regPick(['all DCP modes', 'Apple and BC1.2', 'BC1.2 only', 'BC1.2 only'], regBits(value, 6, 5))) +
    '; USB communication ' + (value & 0x10 ? 'supported' : 'not supported') +
    '; after NTC/OTW: ' + (value & 0x08 ? 'Type-C 1.5 A' : 'Type-C 1.5 A only below 15 W') +
    '; touch temperature ' + regBits(value, 2, 1) + '; Type-C current ' + (value & 0x01 ? '1.5 A' : '3 A')],
  [0x17, 'PD_CTL2', value => (value & 0x80 ? 'Hard reset being sent; ' : '') + 'USB suspend ' +
    (value & 0x40 ? 'supported' : 'not supported') + '; touch current ' + regBits(value, 5, 3) +
    '; compliance ' + regBits(value, 2, 0)],
  [0x18, 'PWR_CTL1', value => 'Converter ' + (value & 0x80 ? 'enabled' : 'off (I2C EN = 0)') + '; ' +
    (value & 0x40 ? 'forced PWM' : 'auto PFM/PWM') + '; ' +
    regPick(['250 kHz', '420 kHz'], regBits(value, 5, 4)) + '; dither ' + (value & 0x08 ? 'on' : 'off') +
    '; line drop compensation ' + regPick(['off', '150 mV', '300 mV', '600 mV'], regBits(value, 2, 1)) +
    (regBits(value, 2, 1) ? ' at 3 A' : '') + '; slew rate ' +
    (value & 0x01 ? '0.08 mV/\u00b5s' : '0.4 mV/\u00b5s rising')],
  [0x19, 'PWR_CTL2', value => 'Output ' + (value & 0x80 ? 'forced on without a sink' : 'controlled by Type-C') +
    '; lowest PPS voltage ' + (value & 0x40 ? '3.3 V' : '5 V') + '; OTW1 ' + MPQ_OTW[regBits(value, 5, 3)] +
    '; over-temperature shutdown ' + regPick(['155 \u00b0C', '165 \u00b0C', '175 \u00b0C', '185 \u00b0C'], regBits(value, 2, 0))],
  [0x1A, 'VOUT_L', (value, regs) => regs[0x1B] === null ? 'Low bits of VOUT' : 'VOUT setting ' +
    ((((regs[0x1B] << 3) | (value & 7)) / 100) + 2.5).toFixed(2) + ' V (with 1Bh)'],
  [0x1B, 'VOUT_H', () => 'High bits of VOUT, see 1Ah'],
  [0x1C, 'IOUT_LIM', value => 'Constant-current limit setting ' + ((value & 0x7F) * 0.05).toFixed(2) +
    ' A (scaled for RSENS = 10 m\u03a9)'],
  [0x1D, 'CTL_SYS0', value => value & 1 ? 'GO_BIT: VOUT/IOUT_LIM change running' : 'GO_BIT idle'],
  [0x1E, 'CTL_SYS1', value => (value & 0x80 ? 'Source capabilities being sent; a' : 'A') +
    'dditional line drop compensation ' + (value & 0x40 ? 'on' : 'off') + '; EN off delay ' +
    ['none', '20 min', '40 min', '120 min'][regBits(value, 5, 4)] + '; I2C address ' +
    formatHex(0x60 | (value & 0x0F), 2) + 'h'],
  [0x1F, 'CTL_SYS2', value => 'GPIO1: ' + regPick(['power share 1', 'gate driver', 'fault output', 'NTC2',
    'attach/fault output', 'attach/fault output', undefined, 'current monitor (IMON)'], regBits(value, 7, 5)) +
    '; GPIO2: ' + regPick([undefined, 'polarity output', 'NTC', 'VCONN input', 'LED PWM', 'attach output',
      'power share 2'], regBits(value, 4, 2)) + '; output set by I2C (VOUT/IOUT_LIM) ' +
    (value & 0x02 ? 'on' : 'off')],
  [0x20, 'CTL_SYS3', value => 'Power sharing: ' + mpqWatt(value) + ' (only while a power-share GPIO or NTC2 is active)'],
  [0x21, 'CTL_SYS4', value => 'Power sharing: offers ' + mpqSelect(value)],
  [0x22, 'CTL_SYS5', value => 'PPS current after a power reduction ' + (value & 0x40 ? '5 A (5 A cable)' : '3 A') +
    '; CC blank time ' + ['none', '2 ms', '16 ms', '32 ms'][regBits(value, 5, 4)] + '; peak current ' +
    ['not supported', '1', '1 and 2', '1, 2 and 3'][regBits(value, 1, 0)] + ' in the extended capabilities'],
  [0x23, 'CTL_SYS6', value => 'Input low 1: ' + mpqWatt(value)],
  [0x24, 'CTL_SYS7', value => 'Input low 1: offers ' + mpqSelect(value)],
  [0x25, 'CTL_SYS8', value => 'Input low 2: ' + mpqWatt(value)],
  [0x26, 'CTL_SYS9', value => 'Input low 2: offers ' + mpqSelect(value)],
  [0x27, 'CTL_SYS10', value => 'OTW1: ' + mpqWatt(value)],
  [0x28, 'CTL_SYS11', value => 'OTW1: offers ' + mpqSelect(value)],
  [0x29, 'CTL_SYS12', value => 'OTW2 or NTC: ' + mpqWatt(value)],
  [0x2A, 'CTL_SYS13', value => 'OTW2 or NTC: offers ' + mpqSelect(value)],
  [0x2B, 'CTL_SYS14', value => 'Input low 1 below ' + mpqThreshold(regBits(value, 7, 4), 12.6) +
    '; input low 2 below ' + mpqThreshold(regBits(value, 3, 0), 11.8) + ' (falling, 0.8 V hysteresis)'],
  [0x2C, 'CTL_SYS15', value => 'Shutdown below ' + mpqThreshold(regBits(value, 7, 4), 9.8) + '; input low blank time ' +
    ['10 ms', '160 ms', '320 ms', '640 ms'][regBits(value, 3, 2)]],
  [0x2D, 'CTL_SYS16', value => 'External high-side FET ' +
    regPick(['not used', '5 m\u03a9', '7.5 m\u03a9', '10 m\u03a9', '12.5 m\u03a9'], regBits(value, 6, 4)) + '; OTW2 ' +
    MPQ_OTW[regBits(value, 3, 1)]],
  [0x2E, 'CTL_SYS17', value => 'Boost peak current limit ' + ['8 A', '12 A', '16 A', '20 A'][regBits(value, 7, 6)] +
    '; NTC hysteresis ' + (value & 0x10 ? '20 %' : '10 %') + '; NTC: ' +
    (value & 0x08 ? 'reduce power to OTW2_NTC_PDP' : 'shut down') + '; PDO1 voltage ' +
    MPQ_PDO1_VOLT[regBits(value, 1, 0)]],
  [0x2F, 'CTL_SYS18', value => (value & 0x80 ? 'OTP programming running; ' : '') + 'LED PWM duty ' +
    (value & 0x7F) + ' %'],
  [0x30, 'STATUS1', value => (value & 0x80 ? 'Sink attached, ' + (value & 0x20 ? 'CC2' : 'CC1') : 'No sink') +
    '; events: ' + regFlags(value, [[6, 'NTC2'], [4, 'short to supply'], [3, 'fault'], [1, 'current limit (CC)'],
      [0, 'NTC']]) + '; OTP page ' + ((value >> 2) & 1)],
  [0x31, 'STATUS2', value => (regBits(value, 3, 1) ? 'Contract PDO' + regBits(value, 3, 1) +
    (value & 0x01 ? ' (PPS)' : ' (fixed)') : 'No PD contract') + '; flags: ' +
    regFlags(value, [[7, 'input low 1'], [6, 'input low 2'], [5, 'OTW1'], [4, 'OTW2']])],
  [0x32, 'STATUS3', (value, regs) => mpqWatt(value) + (regs[0x31] !== null && !regBits(regs[0x31], 3, 1) ?
    ' (no contract: Type-C current level)' : ' contracted')],
  [0x33, 'ID1', value => 'OTP variant MPQ4242-' + formatHex(value, 4)],
  [0x34, 'ID2', value => 'OTP revision ' + value],
  [0x35, 'FW_REV', value => 'Capability mismatch ' + (value & 0x80 ? 'yes' : 'no') + '; give-back ' +
    (value & 0x40 ? 'yes' : 'no') + '; cable ' + (value & 0x20 ? '5 A' : '3 A') + '; PD firmware revision ' +
    (value & 0x1F)],
  [0x36, 'MAX_REQ_CUR', (value, regs) => regs[0x35] !== null && (regs[0x35] & 0xC0) == 0x80 ?
    'Sink would need ' + mpqAmp(value) : 'Not valid (no capability mismatch)'],
  [0x37, 'MFR_ID', value => value == 0x09 ? 'MPS' : 'Unexpected (09h expected)'],
  [0x38, 'DEV_ID', value => value == 0x58 ? 'MPQ4242' : 'Unexpected (58h expected)'],
  [0x39, 'CLK_ON', () => 'Write-only: 1 starts the clock; reads as 0']);

/** MPQ4242 groups of the register table: [first address, last address, heading]. */
const MPQ_SECTIONS = [[0x00, 0x15, 'Power data objects'], [0x16, 0x1F, 'Port and converter'],
  [0x20, 0x2A, 'Power reduction'], [0x2B, 0x2F, 'Protection'],
  [0x30, 0x36, 'Status (STATUS1 and STATUS2 clear their events when read)'], [0x37, 0x39, 'Identification']];

/**
 * @brief  MPQ4242: summary above the register table: the state of the port and the objects in the registers.
 * @param  regs  Registers of the read-out, indexed by address.
 * @return HTML text.
 */
function mpqSummaryHtml(regs) {
  const state = [];
  if (regs[0x30] !== null) {
    state.push(regs[0x30] & 0x80 ? 'sink attached' : 'no sink');
  }
  if (regs[0x31] !== null) {
    const pdo = regBits(regs[0x31], 3, 1);
    state.push(pdo ? 'contract PDO' + pdo + (regs[0x32] !== null ? ', ' + mpqWatt(regs[0x32]) : '') :
      'no PD contract');
  }
  if (regs[0x35] !== null) {
    state.push('cable ' + (regs[0x35] & 0x20 ? '5 A' : '3 A'));
    if (regs[0x35] & 0x80) {
      state.push('capability mismatch' + (regs[0x36] !== null && !(regs[0x35] & 0x40) ?
        ', sink would need ' + mpqAmp(regs[0x36]) : ''));
    }
  }
  let rows = '';
  for (let number = 1; number <= 7; number++) {
    const pdo = mpqPdo(regs, number);
    rows += pdo === null ? '<tr><td>PDO' + number + '</td><td colspan="3">not read</td></tr>' :
      '<tr' + (pdo.offered ? '' : ' class="quiet"') + '><td>PDO' + number + '</td><td>' +
      (pdo.pps ? 'PPS' : 'fixed') + '</td><td class="mono">' + pdo.text + '</td><td class="mono">' +
      (pdo.offered ? pdo.power.toFixed(1) + ' W' : 'not offered') + '</td></tr>';
  }
  return '<div class="hint">' + escapeHtml(state.join(' \u00b7 ')) + '</div>' +
    '<div class="scroll"><table class="regsum"><tr><th>Object</th><th>Type</th><th>Voltage, current</th>' +
    '<th>Power</th></tr>' + rows + '</table></div>' +
    '<div class="hint">Objects as written in the controller. Above 3 A the controller offers only 3 A unless the ' +
    'cable is rated for 5 A. Power reduction (input low, OTW, NTC) and power sharing lower the offer further.</div>';
}

/** PAC1720: shunt of the USB-A ports in mOhm (CFG_PAC_SHUNT_UOHM). */
const PAC_SHUNT_MOHM = 20;
/** PAC1720: sample times of VSOURCE and VSENSE. */
const PAC_SRC_TIME = ['2.5 ms', '5 ms', '10 ms', '20 ms'];
const PAC_SENSE_TIME = ['2.5 ms', '5 ms', '10 ms', '20 ms', '40 ms', '80 ms', '160 ms', '320 ms'];
/** PAC1720: averaging codes. */
const PAC_AVG = ['no averaging', 'average of 2', 'average of 4', 'average of 8'];

/**
 * @brief  PAC1720: full-scale sense voltage in mV of the channel's VSENSE configuration.
 * @param  config  Content of 0Bh or 0Ch.
 * @return Sense range in mV.
 */
function pacRangeMv(config) {
  return 10 << (config & 0x03);
}

/**
 * @brief  PAC1720: text of a sense voltage as mV and as current through the shunt.
 * @param  millivolt  Sense voltage in mV.
 * @return Text.
 */
function pacSenseText(millivolt) {
  return millivolt.toFixed(3) + ' mV = ' + (millivolt / PAC_SHUNT_MOHM).toFixed(3) + ' A at ' + PAC_SHUNT_MOHM +
    ' m\u03a9';
}

/**
 * @brief  PAC1720: decoder of a VSENSE result (high byte; the low byte follows), as pac1720_sense_ma().
 * @param  config  Address of the channel's VSENSE configuration.
 * @return Decoder function.
 */
function pacSense(config) {
  return (value, regs, address) => {
    if (regs[address + 1] === null || regs[config] === null) {
      return 'High byte of the sense voltage';
    }
    const select = regBits(regs[config], 6, 4);
    const bits = select < 5 ? 6 + select : 11;
    const code = Math.trunc(regSigned((value << 8) | regs[address + 1], 16) / (1 << (16 - (bits + 1))));
    return 'Sense voltage ' + pacSenseText(code * pacRangeMv(regs[config]) / ((1 << bits) - 1)) + ' (with ' +
      formatHex(address + 1, 2) + 'h)';
  };
}

/**
 * @brief  PAC1720: decoder of a VSOURCE result (high byte; the low byte follows), as pac1720_source_mv().
 * @return Decoder function.
 */
function pacSource() {
  return (value, regs, address) => regs[address + 1] === null ? 'High byte of the source voltage' :
    'Source voltage ' + ((((value << 8) | regs[address + 1]) >> 5) * 40 / 2048).toFixed(3) + ' V (with ' +
    formatHex(address + 1, 2) + 'h)';
}

/**
 * @brief  PAC1720: decoder of a sense voltage limit: signed, 16 of the 2047 steps of the range per bit.
 * @param  config  Address of the channel's VSENSE configuration.
 * @param  text    "high" or "low".
 * @return Decoder function.
 */
function pacSenseLimit(config, text) {
  return (value, regs) => regs[config] === null ? 'Current ' + text + ' limit' : 'Current ' + text + ' limit ' +
    pacSenseText(regSigned(value, 8) * 16 * pacRangeMv(regs[config]) / 2047);
}

/** PAC1720 registers: [address, name, decoder]. */
const PAC_REGS = [
  [0x00, 'Configuration', value => 'Measurement off: ' + regFlags(value, [[4, 'CH2 current'], [3, 'CH2 voltage'],
    [1, 'CH1 current'], [0, 'CH1 voltage']]) + '; ALERT ' + (value & 0x20 ? 'masked' : 'on limits') +
    (value & 0x40 ? ', pulses after each conversion' : '') + '; SMBus timeout ' + (value & 0x04 ? 'on' : 'off')],
  [0x01, 'Conversion Rate', value => ['1 per second', '2 per second', '4 per second', 'Continuous'][value & 3]],
  [0x02, 'One-Shot', () => 'A write starts one conversion cycle'],
  [0x03, 'Channel Mask', value => 'Limits that do not drive ALERT: ' + regFlags(value, [[3, 'CH2 current'],
    [2, 'CH2 voltage'], [1, 'CH1 current'], [0, 'CH1 voltage']])],
  [0x04, 'High-Limit Status', value => (value & 0x80 ? 'Conversion done; a' : 'A') + 'bove high limit: ' +
    regFlags(value, [[3, 'CH2 current'], [2, 'CH2 voltage'], [1, 'CH1 current'], [0, 'CH1 voltage']])],
  [0x05, 'Low-Limit Status', value => 'Below low limit: ' + regFlags(value, [[3, 'CH2 current'], [2, 'CH2 voltage'],
    [1, 'CH1 current'], [0, 'CH1 voltage']])],
  [0x0A, 'VSOURCE Sampling', value => 'CH1 ' + PAC_SRC_TIME[regBits(value, 3, 2)] + ', ' +
    PAC_AVG[regBits(value, 1, 0)] + '; CH2 ' + PAC_SRC_TIME[regBits(value, 7, 6)] + ', ' +
    PAC_AVG[regBits(value, 5, 4)]],
  [0x0B, 'CH1 VSENSE Sampling', value => PAC_SENSE_TIME[regBits(value, 6, 4)] + ', ' +
    PAC_AVG[regBits(value, 3, 2)] + ', range \u00b1' + pacRangeMv(value) + ' mV (\u00b1' +
    (pacRangeMv(value) / PAC_SHUNT_MOHM).toFixed(1) + ' A)'],
  [0x0C, 'CH2 VSENSE Sampling', value => PAC_SENSE_TIME[regBits(value, 6, 4)] + ', ' +
    PAC_AVG[regBits(value, 3, 2)] + ', range \u00b1' + pacRangeMv(value) + ' mV (\u00b1' +
    (pacRangeMv(value) / PAC_SHUNT_MOHM).toFixed(1) + ' A)'],
  [0x0D, 'CH1 Sense Voltage High', pacSense(0x0B)], [0x0E, 'CH1 Sense Voltage Low', () => 'See 0Dh'],
  [0x0F, 'CH2 Sense Voltage High', pacSense(0x0C)], [0x10, 'CH2 Sense Voltage Low', () => 'See 0Fh'],
  [0x11, 'CH1 VSOURCE High', pacSource()], [0x12, 'CH1 VSOURCE Low', () => 'See 11h'],
  [0x13, 'CH2 VSOURCE High', pacSource()], [0x14, 'CH2 VSOURCE Low', () => 'See 13h'],
  [0x15, 'CH1 Power Ratio High', (value, regs) => regs[0x16] === null ? 'High byte of the power ratio' :
    'Power ' + ((((value << 8) | regs[0x16]) / 65535) * 100).toFixed(2) + ' % of full scale (with 16h)'],
  [0x16, 'CH1 Power Ratio Low', () => 'See 15h'],
  [0x17, 'CH2 Power Ratio High', (value, regs) => regs[0x18] === null ? 'High byte of the power ratio' :
    'Power ' + ((((value << 8) | regs[0x18]) / 65535) * 100).toFixed(2) + ' % of full scale (with 18h)'],
  [0x18, 'CH2 Power Ratio Low', () => 'See 17h'],
  [0x19, 'CH1 Sense High Limit', pacSenseLimit(0x0B, 'high')],
  [0x1A, 'CH2 Sense High Limit', pacSenseLimit(0x0C, 'high')],
  [0x1B, 'CH1 Sense Low Limit', pacSenseLimit(0x0B, 'low')],
  [0x1C, 'CH2 Sense Low Limit', pacSenseLimit(0x0C, 'low')],
  [0x1D, 'CH1 VSOURCE High Limit', value => 'Voltage high limit ' + (value * 40 / 256).toFixed(2) + ' V'],
  [0x1E, 'CH2 VSOURCE High Limit', value => 'Voltage high limit ' + (value * 40 / 256).toFixed(2) + ' V'],
  [0x1F, 'CH1 VSOURCE Low Limit', value => 'Voltage low limit ' + (value * 40 / 256).toFixed(2) + ' V'],
  [0x20, 'CH2 VSOURCE Low Limit', value => 'Voltage low limit ' + (value * 40 / 256).toFixed(2) + ' V'],
  [0xFD, 'Product ID', value => regPick({ 0x57: 'PAC1710', 0x58: 'PAC1720' }, value)],
  [0xFE, 'Manufacturer ID', value => value == 0x5D ? 'Microchip (SMSC)' : 'Unexpected (5Dh expected)'],
  [0xFF, 'Revision', value => 'Revision ' + formatHex(value, 2) + 'h']];

/** PAC1720 groups of the register table. Channel n is USBA-Port n. */
const PAC_SECTIONS = [[0x00, 0x05, 'Configuration and status (status clears when read)'],
  [0x0A, 0x0C, 'Sampling'], [0x0D, 0x18, 'Results (CH1 = USBA-Port1, CH2 = USBA-Port2)'], [0x19, 0x20, 'Limits'],
  [0xFD, 0xFF, 'Identification']];

/** KSZ8081: abilities of the advertisement and link partner registers (4h, 5h). */
const PHY_ABILITIES = [[9, '100BASE-T4'], [8, '100BASE-TX full'], [7, '100BASE-TX half'], [6, '10BASE-T full'],
  [5, '10BASE-T half']];

/**
 * @brief  KSZ8081: decoder of the advertisement and link partner registers.
 * @param  prefix  Text in front.
 * @return Decoder function.
 */
function phyAbility(prefix) {
  return value => prefix + regFlags(value, PHY_ABILITIES) + '; pause ' +
    ['none', 'symmetric', 'asymmetric', 'symmetric and asymmetric'][regBits(value, 11, 10)] +
    (value & 0x2000 ? '; remote fault' : '') + (value & 0x8000 ? '; next page' : '');
}

/** KSZ8081: interrupt bits of register 1Bh, status byte (the enable bits are the same, 8 higher). */
const PHY_INTERRUPTS = [[7, 'jabber'], [6, 'receive error'], [5, 'page received'], [4, 'parallel detect fault'],
  [3, 'partner acknowledge'], [2, 'link down'], [1, 'remote fault'], [0, 'link up']];

/** KSZ8081 registers: [address, name, decoder]. */
const PHY_REGS = [
  [0x00, 'Basic Control', value => (value & 0x1000 ? 'Auto-negotiation on' : 'Forced ' +
    (value & 0x2000 ? '100' : '10') + ' Mbit/s ' + (value & 0x0100 ? 'full' : 'half') + ' duplex') +
    '; ' + regFlags(value, [[15, 'reset'], [14, 'loopback'], [11, 'power-down'], [10, 'isolate'],
      [9, 'restart auto-negotiation'], [7, 'collision test']]).replace(/^none$/, 'normal operation')],
  [0x01, 'Basic Status', value => 'Link ' + (value & 0x04 ? 'up' : 'down (latched until read)') +
    '; auto-negotiation ' + (value & 0x20 ? 'complete' : 'not complete') + '; ' +
    regFlags(value, [[4, 'remote fault'], [1, 'jabber']]).replace(/^none$/, 'no faults')],
  [0x02, 'PHY Identifier 1', value => value == 0x0022 ? 'Microchip (Micrel)' : 'OUI bits'],
  [0x03, 'PHY Identifier 2', value => 'Model ' + formatHex(regBits(value, 9, 4), 2) + 'h, revision ' +
    regBits(value, 3, 0) + (regBits(value, 15, 4) == 0x156 ? ' (KSZ8081)' : '')],
  [0x04, 'Auto-Negotiation Advertisement', phyAbility('Offers: ')],
  [0x05, 'Link Partner Ability', phyAbility('Partner: ')],
  [0x06, 'Auto-Negotiation Expansion', value => regFlags(value, [[4, 'parallel detection fault'],
    [3, 'partner next page able'], [2, 'next page able'], [1, 'page received'], [0, 'partner auto-negotiation able']])],
  [0x07, 'Auto-Negotiation Next Page', () => 'Next page message'],
  [0x08, 'Link Partner Next Page', () => 'Next page message of the partner'],
  [0x10, 'Digital Reserved Control', value => 'PLL off in energy-detect power-down ' + (value & 0x10 ? 'on' : 'off')],
  [0x11, 'AFE Control 1', value => 'Slow oscillator ' + (value & 0x20 ? 'on' : 'off')],
  [0x15, 'RXER Counter', value => value + ' receive errors (clears when read)'],
  [0x16, 'Operation Mode Strap Override', value => 'Overrides: ' + regFlags(value, [[15, 'factory test mode'],
    [9, 'PHY address 0 not broadcast'], [6, 'RMII back-to-back'], [5, 'NAND tree'], [1, 'RMII']])],
  [0x17, 'Operation Mode Strap Status', value => 'PHY address ' + regBits(value, 15, 13) + '; RMII strap ' +
    (value & 0x02 ? 'set' : 'not set')],
  [0x18, 'Expanded Control', value => 'Energy-detect power-down ' + (value & 0x0800 ? 'off' : 'on')],
  [0x1B, 'Interrupt Control/Status', value => 'Enabled: ' + regFlags(value >> 8, PHY_INTERRUPTS) +
    '; occurred (clears when read): ' + regFlags(value, PHY_INTERRUPTS)],
  [0x1D, 'LinkMD Control/Status', value => (value & 0x8000 ? 'Cable test running' : 'Cable test: ' +
    ['normal', 'open', 'short', 'failed'][regBits(value, 14, 13)]) + (value & 0x1000 ? '; short cable (<10 m)' : '') +
    '; fault distance ' + (regBits(value, 8, 0) * 0.38).toFixed(1) + ' m (valid only after a fault)'],
  [0x1E, 'PHY Control 1', value => regPick(['auto-negotiation running', '10BASE-T half duplex',
    '100BASE-TX half duplex', undefined, undefined, '10BASE-T full duplex', '100BASE-TX full duplex'],
  regBits(value, 2, 0)) + '; link ' + (value & 0x0100 ? 'up' : 'down') + '; ' + (value & 0x20 ? 'MDI-X' : 'MDI') +
    (value & 0x80 ? '; polarity reversed' : '') + '; energy ' + (value & 0x10 ? 'detected' : 'not detected') +
    (value & 0x0200 ? '; flow control' : '') + (value & 0x08 ? '; isolated' : '')],
  [0x1F, 'PHY Control 2', value => 'Auto MDI/MDI-X ' + (value & 0x2000 ? 'off, ' + (value & 0x4000 ? 'MDI-X' : 'MDI') :
    'on') + '; RMII clock ' + (value & 0x80 ? '50 MHz' : '25 MHz') + '; LED0 ' +
    regPick(['link/activity', 'link'], regBits(value, 5, 4)) + '; interrupt active ' + (value & 0x0200 ? 'high' : 'low') +
    '; ' + regFlags(value, [[11, 'forced link'], [10, 'power saving'], [3, 'transmitter off'], [2, 'remote loopback'],
      [0, 'scrambler off']]).replace(/^none$/, 'normal operation')]];

/** KSZ8081 groups of the register table. */
const PHY_SECTIONS = [[0x00, 0x08, 'IEEE 802.3 registers (link status in 1h latches a loss until read)'],
  [0x09, 0x1F, 'Vendor registers (15h and 1Bh clear when read)']];

/**
 * @brief  Build the decoded register table of a read-out.
 * @param  pairs     [[address, content], ...] as /api/registers gives them; content null = not read.
 * @param  table     Register table of the device: [address, name, decoder].
 * @param  sections  Groups: [first address, last address, heading].
 * @param  digits    Hexadecimal digits of a register (2 or 4).
 * @return HTML text.
 */
function regTableHtml(pairs, table, sections, digits) {
  const regs = [];
  pairs.forEach(pair => { regs[pair[0]] = pair[1]; });
  const names = {};
  table.forEach(entry => { names[entry[0]] = entry; });
  let html = '<div class="scroll"><table class="regs"><tr><th>Addr</th><th>Register</th><th>Hex</th><th>Bits</th>' +
    '<th>Meaning</th></tr>';
  let section = -1;
  for (const [address, value] of pairs) {
    const group = sections.findIndex(item => address >= item[0] && address <= item[1]);
    if (group != section && group >= 0) {
      section = group;
      html += '<tr class="regsec"><td colspan="5">' + escapeHtml(sections[group][2]) + '</td></tr>';
    }
    const entry = names[address];
    let meaning = 'Reserved';
    if (value === null) {
      meaning = 'Not read';
    } else if (entry) {
      try {
        meaning = entry[2](value, regs, address);
      } catch (error) {
        meaning = '-';
      }
    }
    const bits = value === null ? '' : value.toString(2).padStart(digits * 4, '0').replace(/(.{4})(?=.)/g, '$1 ');
    html += '<tr><td class="mono">' + formatHex(address, 2) + 'h</td><td class="mono">' +
      escapeHtml(entry ? entry[1] : '-') + '</td><td class="mono">' +
      (value === null ? '-'.repeat(digits) : formatHex(value, digits)) + '</td><td class="mono">' + bits +
      '</td><td>' + escapeHtml(meaning) + '</td></tr>';
  }
  return html + '</table></div>';
}

/**
 * @brief  Hexadecimal dump of a read-out: eight registers per line, each as address and content; a register that
 *         could not be read is shown as dashes. The text can be copied as it is.
 * @param  pairs   [[address, content], ...].
 * @param  digits  Hexadecimal digits of a register.
 * @return Text.
 */
function regDump(pairs, digits) {
  let text = '';
  pairs.forEach((pair, position) => {
    text += formatHex(pair[0], 2) + ':' + (pair[1] === null ? '-'.repeat(digits) : formatHex(pair[1], digits)) +
      (position % 8 == 7 ? '\n' : '   ');
  });
  return text;
}

/**
 * @brief  Read the registers of the device selected in the Registers view and show them decoded: for the PD
 *         controllers first the state of the port and the objects in the registers, then for every device one
 *         row per register with address, name, content in hexadecimal and binary and its meaning. The plain
 *         hexadecimal dump follows, folded. A failed request is reported.
 * @param  None
 * @return Promise without a value.
 */
async function readRegisters() {
  try {
    const reply = await api('/api/registers?dev=' + byId('dDev').value);
    if (!reply.regs) {
      showToast(reply.error, true);
      return;
    }
    const digits = reply.dev == 'phy' ? 4 : 2;
    const regs = [];
    reply.regs.forEach(pair => { regs[pair[0]] = pair[1]; });
    let html = '';
    if (reply.dev.startsWith('pd')) {
      html = mpqSummaryHtml(regs) + regTableHtml(reply.regs, MPQ_REGS, MPQ_SECTIONS, digits);
    } else if (reply.dev == 'pac') {
      html = regTableHtml(reply.regs, PAC_REGS, PAC_SECTIONS, digits);
    } else {
      html = regTableHtml(reply.regs, PHY_REGS, PHY_SECTIONS, digits);
    }
    byId('dRegs').innerHTML = html + '<details><summary>Hex dump</summary><pre>' +
      escapeHtml(regDump(reply.regs, digits)) + '</pre></details>';
  } catch (error) {
    if (error.message != 'login') {
      showToast('Registers could not be read', true);
    }
  }
}

/**
 * @brief  Read the event log from the device and show it with the newest entry first. A line holds the sequence
 *         number, the uptime, the level letter and the text. A failed request is reported.
 * @param  None
 * @return Promise without a value.
 */
async function loadLog() {
  try {
    const entries = await api('/api/log');
    const box = byId('log');
    box.innerHTML = '';
    for (const entry of entries.slice().reverse()) {
      const line = document.createElement('div');
      const level = LOG_LEVELS[entry.level] || 'I';
      line.className = level;
      line.textContent = String(entry.seq).padStart(5) + '  ' + formatUptime(entry.t).padStart(14) + '  ' + level +
        '  ' + entry.text;
      box.appendChild(line);
    }
  } catch (error) {
    showToast('Log could not be read', true);
  }
}

/**
 * @brief  Show a view: mark its button, show its elements and read its data. The event log is read when its
 *         view is opened, the parameter list when its view is opened for the first time.
 * @param  name  Name of the view, see DIAG_VIEWS.
 * @return Promise without a value.
 */
async function diagShow(name) {
  diagView = name;
  for (const button of byId('dgSel').children) {
    button.classList.toggle('sel', button.dataset.view == name);
  }
  for (const view of DIAG_VIEWS) {
    byId('dg-' + view[0]).hidden = view[0] != name;
  }
  if (name == 'log') {
    loadLog();
  } else if (name == 'params' && !meta.length) {
    try {
      meta = await api('/api/meta');
      byId('autoCount').textContent = meta.length;
      byId('tAuto').innerHTML = automationRowsHtml();
    } catch (error) {
      showToast('The parameter list could not be read', true);
    }
  }
  refresh();
}

/**
 * @brief  Click handler of a view button. Shows the view named in the data-view attribute.
 * @param  event  Click event of the button.
 * @return None
 */
function onDiagSelect(event) {
  diagShow(event.currentTarget.dataset.view);
}

/**
 * @brief  Create the elements of the page: the view buttons and the elements of every view.
 * @param  root  Element of the page.
 * @return None
 */
function diagBuild(root) {
  const table = (id, head) => '<div class="scroll"><table>' + (head ? '<thead><tr>' + head.map(text => '<th>' +
    text + '</th>').join('') + '</tr></thead><tbody id="' + id + '"></tbody>' : '<tbody id="' + id + '"></tbody>') +
    '</table></div>';
  let devices = '';
  for (let number = 1; number <= params['pd.count']; number++) {
    devices += '<option value="pd' + number + '">' + portLabel('pd', number) + ' controller (MPQ4242)</option>';
  }
  devices += '<option value="pac">USB-A power monitor (PAC1720)</option><option value="phy">Ethernet PHY</option>';
  root.innerHTML = '<div class="btns" id="dgSel" style="margin-top:0">' + DIAG_VIEWS.map(view =>
    '<button class="btn" data-view="' + view[0] + '">' + view[1] + '</button>').join('') + '</div>' +
    '<div id="dg-system" style="margin-top:14px"><div class="grid two"><div>' +
    cardHtml('Device', '<div class="row"><span>Microcontroller</span><span class="mono">STM32C5A3VGT6</span></div>' +
      rowsHtml('ddR', DIAG_DEVICE) + '<div class="row"><span>Uptime</span><span class="mono" id="dgUp">-</span></div>') +
    '</div>' + cardHtml('State', rowsHtml('dsR', DIAG_SYS)) + '</div></div>' +
    '<div id="dg-faults" style="margin-top:14px">' + cardHtml('Faults since the start', table('dFaults',
      ['Fault', 'State', 'Times', 'Last set (uptime)', 'Last cleared (uptime)']) + '<div class="btns">' +
      '<button class="btn" data-act="sys.clear_fault_history" data-confirm="Clear the fault history? Active faults ' +
      'stay listed.">Clear history</button></div>') + '</div>' +
    '<div id="dg-ports" style="margin-top:14px">' + cardHtml('PD ports', '<div class="scroll"><table id="tPd">' +
      '</table></div>') + cardHtml('USB-A ports', '<div class="scroll"><table id="tUa"></table></div>') + '</div>' +
    '<div id="dg-interfaces" style="margin-top:14px"><div class="grid two">' + cardHtml('CAN', table('dCan')) +
    cardHtml('USB', table('dUsb')) + '</div></div>' +
    '<div id="dg-registers" style="margin-top:14px">' + cardHtml('Register read-out', '<select id="dDev">' + devices +
      '</select> <button class="btn" id="dRead">Read</button><div id="dRegs"></div>') + '</div>' +
    '<div id="dg-log" style="margin-top:14px"><div class="card"><div class="sec"><h2>Event log</h2>' +
    '<button class="btn" id="lRef">Refresh</button></div><div id="log"></div></div></div>' +
    '<div id="dg-params" style="margin-top:14px">' + cardHtml('Parameters', '<div class="hint" ' +
      'style="margin-bottom:8px"><span id="autoCount">-</span> parameters</div>' +
      '<div class="scroll"><table id="tAuto"></table></div>') + '</div>';
  for (const button of byId('dgSel').children) {
    button.onclick = onDiagSelect;
  }
  byId('dRead').onclick = readRegisters;
  byId('lRef').onclick = loadLog;
  diagShow(diagView);
}

/**
 * @brief  Fill a table body with rows of a label and a value.
 * @param  id    Id of the table body.
 * @param  rows  Array of [label, text] pairs.
 * @return None
 */
function diagFill(id, rows) {
  byId(id).innerHTML = rows.map(row => '<tr><td>' + row[0] + '</td><td class="mono">' + escapeHtml(String(row[1])) +
    '</td></tr>').join('');
}

/**
 * @brief  Show the Device view: identification and the rows of DIAG_SYS.
 * @param  None
 * @return None
 */
function diagRenderSystem() {
  renderRows('ddR', DIAG_DEVICE, 0);
  renderRows('dsR', DIAG_SYS, 0);
  byId('dgUp').textContent = formatUptime(params['sys.uptime']);
}

/**
 * @brief  Show the Fault history view. Active faults come first, then faults that occurred since the start, then
 *         the others. Every fault shows what it means and, once it occurred, the cause the device recorded the
 *         last time (which port, what happened). A time the device reports as not available is shown as "-".
 * @param  None
 * @return None
 */
function diagRenderFaults() {
  const rows = [];
  params['sys.fault_name'].forEach((name, bit) => {
    if (name) {
      const active = !!(params['sys.health'] & (1 << bit));
      const count = params['sys.fault_count'][bit];
      rows.push({ bit, name, active, count, rank: active ? 0 : count ? 1 : 2 });
    }
  });
  rows.sort((a, b) => a.rank - b.rank || a.bit - b.bit);
  let html = '';
  for (const row of rows) {
    const detail = (params['sys.fault_detail'] || [])[row.bit] || '';
    const state = row.active ? '<span class="pill bad">active</span>' : row.count ?
      '<span class="pill warn">occurred</span>' : '<span class="pill">never</span>';
    html += '<tr class="' + (row.rank == 2 ? 'quiet' : '') + '"><td><b>' + escapeHtml(HEALTH[row.bit] || row.name) +
      '</b>' + (row.count && detail ? '<div class="cause">' + (row.active ? 'Cause: ' : 'Last cause: ') +
      escapeHtml(detail) + '</div>' : '') + '<div class="hint">' + (HEALTH_INFO[row.bit] || '') + '</div></td><td>' +
      state + '</td><td class="mono">' + row.count + '</td><td class="mono">' +
      formatOrDash(params['sys.fault_set_time'][row.bit], formatUptime) + '</td><td class="mono">' +
      formatOrDash(params['sys.fault_clear_time'][row.bit], formatUptime) + '</td></tr>';
  }
  byId('dFaults').innerHTML = html;
}

/**
 * @brief  Show the Interfaces view: the complete state of the CAN interface (address, frame format, bit rates and
 *         sample points in use, bus state, counters, connector supply, termination) and of the USB interface.
 * @param  None
 * @return None
 */
function diagRenderInterfaces() {
  const value = name => params['can.' + name];
  let bus = 'active';
  if (value('bus_off')) {
    bus = 'bus-off';
  } else if (value('error_passive')) {
    bus = 'error passive';
  } else if (value('error_warning')) {
    bus = 'error warning';
  }
  diagFill('dCan', [['Node address', value('node_id')],
    ['Transmit format', value('tx_fd') ? 'CAN FD, ' + (value('tx_brs') ? 'with' : 'without') +
      ' bit-rate switching' : 'Classic CAN'],
    ['Bit rates in use (nominal / data)', value('active_nominal_bitrate') + ' / ' + value('active_data_bitrate') +
      ' bit/s' + (value('bitrate_fallback') ? ' (stored rate not possible, generated timing used)' : '')],
    ['Sample points (nominal / data)', (value('nominal_sample_point') / 10).toFixed(1) + ' / ' +
      (value('data_sample_point') / 10).toFixed(1) + ' %'],
    ['Bus state', bus], ['CAN device detected', value('peer') ? 'yes' : 'no'],
    ['Frames RX / TX', value('rx_frames') + ' / ' + value('tx_frames')],
    ['Error counters TX / RX', value('tx_errors') + ' / ' + value('rx_errors')],
    ['Bus-off recoveries / dropped RX frames', value('recoveries') + ' / ' + value('rx_dropped')],
    ['Connector supply requested / output read back', (value('supply') ? 'on' : 'off') + ' / ' +
      (value('supply_state') ? 'on' : 'off')],
    ['Termination requested / output read back', (value('termination') ? 'on' : 'off') + ' / ' +
      (value('termination_state') ? 'on' : 'off')],
    ['Supply current (measured)', formatOrDash(value('current'), formatAmp)],
    ['Supply power (calculated from the input voltage)', formatOrDash(value('power'), formatWatt)]]);
  diagFill('dUsb', [['Role', USB_ROLES[params['usb.role']] || '-'],
    ['Management port VBUS', formatOrDash(params['usb.mgmt_vbus'], formatVolt)],
    ['Console (CDC)', params['usb.console'] ? 'open' : 'closed'],
    ['Memory stick', params['usb.stick'] ? 'mounted' : 'none'],
    ['Front port power switch', params['usb.front_fault'] ? 'fault' : 'ok']]);
}

/**
 * @brief  Show the values of the view that is selected. The Registers, Event log and Parameters views are filled
 *         by their own requests.
 * @param  None
 * @return None
 */
function diagRender() {
  if (diagView == 'system') {
    diagRenderSystem();
  } else if (diagView == 'faults') {
    diagRenderFaults();
  } else if (diagView == 'ports') {
    renderParamTable(byId('tPd'), DIAG_PD, params['pd.name'].map((name, index) => portLabel('pd', index + 1)));
    renderParamTable(byId('tUa'), DIAG_UA, params['usba.name'].map((name, index) => portLabel('usba', index + 1)));
  } else if (diagView == 'interfaces') {
    diagRenderInterfaces();
  }
}

registerPage('diagnostics', { period: 2000, needs: () => DIAG_VIEWS.find(view => view[0] == diagView)[2],
  build: diagBuild, render: diagRender });
