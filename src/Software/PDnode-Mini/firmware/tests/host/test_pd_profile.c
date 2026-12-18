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
static bool reject_write;
static unsigned bus_accesses;
static uint8_t channels;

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
  return failures != 0;
}
