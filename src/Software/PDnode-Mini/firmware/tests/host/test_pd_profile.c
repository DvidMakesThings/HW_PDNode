/**
 * @file    test_pd_profile.c
 * @brief   Exercise the port manager across fast controller restarts and
 *          failed writes with a simulated MPQ4242.
 */
#include <stdbool.h>
#include <stdint.h>

/* Give the unused hardware entry points internal linkage so the compiler
   can omit them and their BSP dependencies in this translation unit. */
/** @brief Start the ports. @param None @return Whether startup succeeded. */
static bool pd_ports_start(void);
/** @brief Poll all ports. @param None @return None */
static void pd_ports_poll(void);
/**
 * @brief  Control the output via the expander.
 * @param  port    Port number.
 * @param  enable  Requested output state.
 * @return Whether the change succeeded.
 */
static bool pd_ports_set_enable(uint8_t port, bool enable);
/** @brief Apply the stored profile. @param port Port number. @return Whether accepted. */
static bool pd_ports_profile_apply(uint8_t port);
/** @brief Copy the advertised profile. @param port Port number. @return Whether copied. */
static bool pd_ports_profile_copy(uint8_t port);
#include "pd_ports.c"

static unsigned attempts, errors, failures;
static uint8_t last_written[MPQ4242_PDO_IMAGE_BYTES];
static bool reject_write;
static unsigned bus_accesses;
static uint8_t channels;
static unsigned output_writes;
static unsigned caps_sent;
static bool output_ok = true;
static unsigned releases;
static uint8_t line_drop = 0U;
static unsigned line_drop_calls;
static bool line_drop_accept = true;
static bool release_ok = true;
static mpq4242_output_t output_last;

#define CHECK(name, ok) do { int pass = (ok); failures += !pass; printf("%s %s\n", pass ? "PASS" : "FAIL", name); } while (0)

/** @brief Count bus accesses. @param None @return true */
bool bsp_i2c_lock(void)
{
  bus_accesses++;
  return true;
}

/** @brief Release the simulated bus. @param None @return None */
void bsp_i2c_unlock(void)
{
}

/** @brief Connect selected ports. @param channel_mask Switch mask. @return true */
bool tca9548a_select(uint8_t channel_mask)
{
  channels = channel_mask;
  return true;
}

/** @brief Disconnect all ports. @param None @return None */
void tca9548a_reset(void)
{
  channels = 0;
}

/**
 * @brief  Simulate the controller on PD2.
 * @param  reg    Register address.
 * @param  value  Destination.
 * @return Whether the switch selected PD2.
 */
bool mpq4242_read_reg(uint8_t reg, uint8_t *value)
{
  *value = 42;
  return channels == 2;
}

/**
 * @brief  Simulate the programmed voltage.
 * @param  code  Destination of the voltage code.
 * @return true
 */
bool mpq4242_get_pdo1_voltage(uint8_t *code)
{
  *code = CFG_PD_PDO1_VOLTAGE_CODE;
  return true;
}

/**
 * @brief  Count writes even when the controller rejects them.
 * @param  image  Requested PDOs.
 * @return Whether the write succeeded.
 */
bool mpq4242_write_pdo_image(const uint8_t *image)
{
  attempts++;
  memcpy(last_written, image, MPQ4242_PDO_IMAGE_BYTES);
  return !reject_write;
}

/**
 * @brief  Accept the configured voltage.
 * @param  code  Requested voltage code.
 * @return Whether the code matches the configuration.
 */
bool mpq4242_set_pdo1_voltage(uint8_t code)
{
  return code == CFG_PD_PDO1_VOLTAGE_CODE;
}

/**
 * @brief  Simulate successful advertisement.
 * @param  None
 * @return true
 */
bool mpq4242_send_source_capabilities(void)
{
  caps_sent++;
  return true;
}

/**
 * @brief  No sink is attached in this test.
 * @param  None
 * @return false
 */
bool mpq4242_send_hard_reset(void)
{
  return false;
}

/**
 * @brief  Record an output setting applied with GO_BIT.
 * @param  output  Voltage and current limit.
 * @return output_ok
 */
bool mpq4242_set_output(const mpq4242_output_t *output)
{
  output_writes++;
  output_last = *output;
  return output_ok;
}

/**
 * @brief  Count how often VOUT was given back to the PD engine.
 * @param  None
 * @return release_ok
 */
bool mpq4242_release_output(void)
{
  releases++;
  return release_ok;
}

/**
 * @brief  Line drop compensation of the simulated controller.
 * @param  code     Requested code.
 * @param  written  Set when the code changes.
 * @return line_drop_accept
 */
bool mpq4242_set_line_drop(uint8_t code, bool *written)
{
  line_drop_calls++;
  if (!line_drop_accept)
  {
    return false;
  }
  *written = line_drop != code;
  line_drop = code;
  return true;
}

/**
 * @brief  Step of the last failed output setting.
 * @param  value  Receives 1.
 * @param  valid  Receives true.
 * @return Text of a GO_BIT time-out.
 */
const char *mpq4242_output_error(uint8_t *value, bool *valid)
{
  *value = 1U;
  *valid = true;
  return "GO_BIT stuck, CTL_SYS0";
}

/**
 * @brief  Read back the programmed image.
 * @param  image  Destination of the read.
 * @return true
 */
bool mpq4242_read_pdo_image(uint8_t *image)
{
  memcpy(image, s_active_profile[1], MPQ4242_PDO_IMAGE_BYTES);
  return true;
}

/**
 * @brief  Count profile errors.
 * @param  level   Message severity.
 * @param  format  Message format.
 * @return None
 */
void syslog_write(syslog_level_t level, const char *format, ...)
{
  errors += level == SYSLOG_ERROR;
}

/**
 * @brief  Reproduce IT-H03 followed by IT-H11, then exercise the retry timer.
 * @param  None
 * @return Nonzero on failure.
 */
int main(void)
{
  uint8_t image[MPQ4242_PDO_IMAGE_BYTES] = {0};
  uint32_t writes = 0;
  uint32_t now = 100U;
  uint8_t value = 0;
  s_hardware_ok = true;
  s_ports[1].comm_ok = true;
  CHECK("disabled PD2 skips bus and stale status", !pd_ports_read_reg(2, 0, &value) &&
        !pd_ports_read_reg(2, MPQ4242_REG_STATUS1, &value) && bus_accesses == 0);
  s_work[1].output_on = true;
  CHECK("enabled PD2 diagnostic read", pd_ports_read_reg(2, 0, &value) && value == 42 &&
        channels == 0 && bus_accesses == 1);
  CHECK("status is still read from cache", pd_ports_read_reg(2, MPQ4242_REG_STATUS1, &value) &&
        value == 0 && bus_accesses == 1);
  s_active_mode[1] = PD_PROFILE_MODE_CUSTOM;
  s_active_profile[1][MPQ4242_REG_PDO_I1] = 1U;
  CHECK("PD2 initial profile", profile_step(1, now, false, image, &writes) == PD_PROFILE_STATE_APPLIED && writes == 1);
  memset(image, 0, sizeof(image));
  now += CFG_PD_RESTART_OFF_MS;
  CHECK("PD2 restart after success", profile_step(1, now, false, image, &writes) == PD_PROFILE_STATE_APPLIED &&
        attempts == 2 && writes == 2 && errors == 0);

  now += CFG_PD_PROFILE_RETRY_MS;
  memset(image, 0, sizeof(image));
  reject_write = true;
  unsigned before = attempts;
  CHECK("real write failure", profile_step(1, now, false, image, &writes) == PD_PROFILE_STATE_FAILED &&
        attempts == before + 1 && errors == 1);
  now += CFG_PD_PROFILE_RETRY_MS;
  CHECK("no early retry", profile_step(1, now - 1, false, image, &writes) == PD_PROFILE_STATE_FAILED &&
        attempts == before + 1);
  CHECK("retry without duplicate log", profile_step(1, now, false, image, &writes) == PD_PROFILE_STATE_FAILED &&
        attempts == before + 2 && errors == 1);
  reject_write = false;
  CHECK("another failure renews the delay", profile_step(1, now + 1, false, image, &writes) == PD_PROFILE_STATE_FAILED &&
        attempts == before + 2);
  s_work[1].apply_request = true;
  CHECK("explicit apply can recover immediately", profile_step(1, now + 2, false, image, &writes) == PD_PROFILE_STATE_APPLIED &&
        attempts == before + 3);
  memset(image, 0, sizeof(image));
  CHECK("recovery clears retry delay", profile_step(1, now + CFG_PD_RESTART_OFF_MS, false, image, &writes) == PD_PROFILE_STATE_APPLIED &&
        attempts == before + 4);

  /* APDOs are switched off while the MCU controls VOUT. */
  now += CFG_PD_PROFILE_RETRY_MS;
  memset(image, 0, sizeof(image));
  image[MPQ4242_REG_PDO_I1] = 150U;
  image[MPQ4242_REG_PDO_SET1] = 0x03U;      /* PDO2 fixed, PDO3 APDO. */
  image[MPQ4242_REG_PDO_SET2] = 0x02U;
  s_active_mode[1] = PD_PROFILE_MODE_FACTORY;
  before = attempts;
  CHECK("factory profile: APDO switched off, fixed PDOs kept",
        profile_step(1, now, false, image, &writes) == PD_PROFILE_STATE_FACTORY &&
        attempts == before + 1 && last_written[MPQ4242_REG_PDO_SET1] == 0x01U &&
        last_written[MPQ4242_REG_PDO_SET2] == 0x02U && last_written[MPQ4242_REG_PDO_I1] == 150U);
  image[MPQ4242_REG_PDO_SET1] = 0x01U;
  CHECK("factory profile without APDO: nothing written",
        profile_step(1, now, false, image, &writes) == PD_PROFILE_STATE_FACTORY && attempts == before + 1);
  s_active_mode[1] = PD_PROFILE_MODE_CUSTOM;
  memcpy(s_active_profile[1], image, MPQ4242_PDO_IMAGE_BYTES);
  s_active_profile[1][MPQ4242_REG_PDO_SET1] = 0x03U;  /* PDO2 fixed, PDO3 APDO. */
  s_active_profile[1][MPQ4242_REG_PDO_SET2] = 0x02U;
  s_work[1].apply_request = true;
  CHECK("custom profile: written without its APDO",
        profile_step(1, now, false, image, &writes) == PD_PROFILE_STATE_APPLIED &&
        attempts == before + 2 && last_written[MPQ4242_REG_PDO_SET1] == 0x01U);
  CHECK("no sink: only the objects written, no Source_Capabilities", caps_sent == 0U);
  s_work[1].apply_request = true;
  CHECK("sink attached: profile written and Source_Capabilities sent",
        profile_step(1, now, true, image, &writes) == PD_PROFILE_STATE_APPLIED &&
        attempts == before + 3 && caps_sent == 1U);

  /* Output control: registers that already hold the target (written by the
     controller during the negotiation) are applied with GO_BIT all the same. */
  mpq4242_pdo_t pdo = { MPQ4242_PDO_FIXED, 12000U, 0U, 3000U };
  mpq4242_status_t status;
  memset(image, 0, sizeof(image));
  memset(&status, 0, sizeof(status));
  mpq4242_pdo_encode(image, 1, &(mpq4242_pdo_t){ MPQ4242_PDO_FIXED, 5000U, 0U, 3000U });
  mpq4242_pdo_encode(image, 3, &pdo);
  status.attached = true;
  status.contract_mw = 15000U;
  CHECK("output: sink attached without a contract -> nothing written",
        output_step(1, now, &status, image) == PD_OUTPUT_STATE_PENDING && output_writes == 0);
  status.attached = false;
  CHECK("output: no sink -> nothing written",
        output_step(1, now, &status, image) == PD_OUTPUT_STATE_PENDING && output_writes == 0);
  status.attached = true;
  status.pdo_index = 3U;
  status.contract_mw = 36000U;
  status.vout_i2c_control = true;
  status.vout_register_mv = 12000U;
  status.iout_limit_ma = 3600U;
  output_ok = false;
  CHECK("output: failed write reported", output_step(1, now, &status, image) == PD_OUTPUT_STATE_FAILED &&
        output_writes == 1);
  output_ok = true;
  CHECK("output: registers holding the target are not taken as applied",
        output_step(1, now + 1U, &status, image) == PD_OUTPUT_STATE_FAILED && output_writes == 1);
  CHECK("output: 12 V 3 A with 12 mOhm shunt -> IOUT_LIM 3600 mA (3.0 A in effect)",
        pd_ports_limit_in_effect_ma(3600U) == 3000U);
  CHECK("output: applied with GO_BIT after the retry delay",
        output_step(1, now + CFG_PD_OUTPUT_RETRY_MS, &status, image) == PD_OUTPUT_STATE_APPLIED &&
        output_writes == 2 && output_last.vout_mv == 12000U && output_last.limit_ma == 3600U);
  CHECK("output: applied setting not written again",
        output_step(1, now + CFG_PD_OUTPUT_RETRY_MS + 1U, &status, image) == PD_OUTPUT_STATE_APPLIED &&
        output_writes == 2);
  status.iout_limit_ma = 1800U;
  CHECK("output: register changed by the controller -> written again",
        output_step(1, now + CFG_PD_OUTPUT_RETRY_MS + 2U, &status, image) == PD_OUTPUT_STATE_APPLIED &&
        output_writes == 3);
  status.iout_limit_ma = 3600U;
  status.pdo_index = 2U;
  status.contract_mw = 27000U;
  pdo.voltage_mv = 9000U;
  mpq4242_pdo_encode(image, 2, &pdo);
  status.vout_register_mv = 9000U;
  CHECK("output: new contract with matching registers -> applied with GO_BIT",
        output_step(1, now + CFG_PD_OUTPUT_RETRY_MS + 3U, &status, image) == PD_OUTPUT_STATE_APPLIED &&
        output_writes == 4 && output_last.vout_mv == 9000U);
  status.pdo_index = 0U;
  status.attached = false;
  release_ok = false;
  CHECK("output: detach, VOUT not given back -> failed",
        output_step(1, now + CFG_PD_OUTPUT_RETRY_MS + 4U, &status, image) == PD_OUTPUT_STATE_FAILED &&
        output_writes == 4 && releases == 1);
  release_ok = true;
  CHECK("output: detach -> no setting written, VOUT given back to the controller",
        output_step(1, now + CFG_PD_OUTPUT_RETRY_MS + 4U, &status, image) == PD_OUTPUT_STATE_PENDING &&
        output_writes == 4 && releases == 2);
  status.vout_i2c_control = false;
  status.attached = true;
  CHECK("output: sink without a contract, for example QC or FCP -> controller keeps VOUT, no write",
        output_step(1, now + CFG_PD_OUTPUT_RETRY_MS + 4U, &status, image) == PD_OUTPUT_STATE_PENDING &&
        output_writes == 4 && releases == 2);
  status.attached = true;
  status.pdo_index = 2U;
  CHECK("output: same contract after a new attach -> applied with GO_BIT again",
        output_step(1, now + CFG_PD_OUTPUT_RETRY_MS + 5U, &status, image) == PD_OUTPUT_STATE_APPLIED &&
        output_writes == 5);

  /* PDO1 as the first contract: the controller does not complete a GO_BIT, so
     VOUT stays with the PD engine until another object is selected. */
  now += CFG_PD_OUTPUT_RETRY_MS + 6U;
  status.pdo_index = 0U;
  (void)output_step(1, now, &status, image);
  releases = 0U;
  status.vout_i2c_control = true; /* still set by an earlier firmware run, for example. */
  status.pdo_index = 1U;
  status.contract_mw = 15000U;
  release_ok = false;
  CHECK("output: PDO1 first, VOUT not given back -> failed",
        output_step(1, now, &status, image) == PD_OUTPUT_STATE_FAILED && output_writes == 5 && releases == 1);
  release_ok = true;
  CHECK("output: PDO1 first -> nothing set, I2C control left from an earlier sink given back",
        output_step(1, now + 1U, &status, image) == PD_OUTPUT_STATE_ENGINE && output_writes == 5 && releases == 2);
  status.vout_i2c_control = false;
  CHECK("output: PDO1 first, PD engine in control -> nothing written",
        output_step(1, now + 2U, &status, image) == PD_OUTPUT_STATE_ENGINE && output_writes == 5 && releases == 2);
  status.pdo_index = 3U;
  status.contract_mw = 36000U;
  CHECK("output: 5 V first, then 12 V -> control taken at 12 V",
        output_step(1, now + 3U, &status, image) == PD_OUTPUT_STATE_APPLIED && output_writes == 6 &&
        output_last.vout_mv == 12000U);
  status.vout_i2c_control = true;
  status.vout_register_mv = 12000U;
  status.pdo_index = 1U;
  status.contract_mw = 15000U;
  CHECK("output: back to PDO1 after a setting -> set like any other object",
        output_step(1, now + 4U, &status, image) == PD_OUTPUT_STATE_APPLIED && output_writes == 7 &&
        output_last.vout_mv == 5000U + (50U * CFG_PD_PDO1_VOLTAGE_CODE) && releases == 2);

  /* The sink restarts with PDO1 between two polls: no poll reads "no contract". */
  status.pdo_index = 3U;
  status.contract_mw = 36000U;
  (void)output_step(1, now + 5U, &status, image);
  status.pdo_index = 1U;
  status.contract_mw = 15000U;
  before = errors;
  output_ok = false;
  s_ports[1].vbus_valid = true;
  s_ports[1].vbus_mv = 11900U; /* Measured before the restart. */
  CHECK("output: PDO1 cannot be set -> VBUS decides at the next poll, nothing reported yet",
        output_step(1, now + 6U, &status, image) == PD_OUTPUT_STATE_PENDING && output_writes == 9 && errors == before);
  s_ports[1].vbus_mv = 5050U;
  status.vout_i2c_control = false; /* Cleared by the driver after the time-out. */
  CHECK("output: VBUS at 5 V -> sink restarted, VOUT left to the PD engine, no error",
        output_step(1, now + 7U, &status, image) == PD_OUTPUT_STATE_ENGINE && output_writes == 9 && errors == before);
  output_ok = true;
  status.pdo_index = 3U;
  status.contract_mw = 36000U;
  CHECK("output: next object after the restart -> control taken",
        output_step(1, now + 8U, &status, image) == PD_OUTPUT_STATE_APPLIED && output_writes == 10);
  status.pdo_index = 1U;
  status.contract_mw = 15000U;
  output_ok = false;
  (void)output_step(1, now + 9U, &status, image);
  s_ports[1].vbus_mv = 11900U;
  CHECK("output: PDO1 cannot be set and VBUS stays high -> failure reported",
        output_step(1, now + 10U, &status, image) == PD_OUTPUT_STATE_FAILED && errors == before + 1U);
  output_ok = true;

  /* Line drop compensation: checked when the PDO registers were read. */
  before = errors;
  CHECK("line drop: nothing done between two checks", line_drop_step(1, false) && line_drop_calls == 0U);
  CHECK("line drop: set to CFG_PD_LINE_DROP_COMP", line_drop_step(1, true) && line_drop == CFG_PD_LINE_DROP_COMP);
  line_drop = 0U;
  CHECK("line drop: written again after a controller start", line_drop_step(1, true) &&
        line_drop == CFG_PD_LINE_DROP_COMP);
  line_drop_accept = false;
  CHECK("line drop: failure reported and logged once, kept until the next check",
        !line_drop_step(1, true) && !line_drop_step(1, true) && !line_drop_step(1, false) && errors == before + 1U);
  line_drop_accept = true;
  CHECK("line drop: failure cleared", line_drop_step(1, true) && line_drop_step(1, false));

  /* Over-current disables the port at the first poll, without the fault
     recovery; another fault goes through the fault recovery after
     CFG_PD_FAULT_CONFIRM_POLLS polls in a row. */
  memset(&status, 0, sizeof(status));
  status.fault = true;
  status.current_limit = true;
  CHECK("fault: over-current (FAULT with CC_CV) -> port disabled at the first poll, no fault recovery",
        over_current(&status) && !fault_trip(&status, (uint8_t)CFG_PD_FAULT_CONFIRM_POLLS));
  status.current_limit = false;
  CHECK("fault: other fault, first poll -> not yet off", !over_current(&status) && !fault_trip(&status, 1U));
  CHECK("fault: other fault, CFG_PD_FAULT_CONFIRM_POLLS polls -> off",
        fault_trip(&status, (uint8_t)CFG_PD_FAULT_CONFIRM_POLLS));
  status.fault = false;
  status.current_limit = true;
  CHECK("fault: current limit without FAULT -> stays on", !over_current(&status) && !fault_trip(&status, 0U));
  return failures != 0;
}
