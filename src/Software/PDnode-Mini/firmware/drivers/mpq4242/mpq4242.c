/**
 * @file    mpq4242.c
 * @brief   Driver for the MPS MPQ4242 USB Type-C / USB-PD source controller.
 */

#include "mpq4242.h"

#include <string.h>

#include <stddef.h>

#include "CONFIG.h"
#include "bsp_i2c.h"
#include "bsp_system.h"

/** @name STATUS1 bits
 *  @{ */
#define STATUS1_ATTACHED     0x80U
#define STATUS1_NTC2_ENTER   0x40U
#define STATUS1_POL          0x20U
#define STATUS1_SHORT_VBATT  0x10U
#define STATUS1_FAULT        0x08U
#define STATUS1_CC_CV        0x02U
#define STATUS1_NTC_ENTER    0x01U
/** @} */

/** @name STATUS2 bits
 *  @{ */
#define STATUS2_VBATT_LOW1   0x80U
#define STATUS2_VBATT_LOW2   0x40U
#define STATUS2_OTW1         0x20U
#define STATUS2_OTW2         0x10U
#define STATUS2_PDO_INDEX_SHIFT 1U
#define STATUS2_PDO_INDEX_MASK  0x07U
#define STATUS2_PDO_TYPE     0x01U
/** @} */

/** @name FW_REV bits
 *  @{ */
#define FW_REV_MISMATCH      0x80U
#define FW_REV_GIVEBACK      0x40U
#define FW_REV_CABLE_CAP     0x20U
#define FW_REV_REVISION_MASK 0x1FU
/** @} */

#define CONTRACT_POWER_MW_PER_LSB  500U   /**< STATUS3 unit. */
#define MAX_REQ_CUR_MA_PER_LSB     20U    /**< MAX_REQ_CUR unit. */
#define VOUT_MV_PER_LSB            MPQ4242_VOUT_STEP_MV    /**< VOUT resolution. */
#define VOUT_OFFSET_MV             MPQ4242_VOUT_OFFSET_MV  /**< VOUT = V / 100 + 2.5 V (datasheet equation 2). */
#define VOUT_L_MASK                0x07U  /**< VOUT_L D2..D0 = VOUT[2:0]; D7..D3 reserved. */
#define VOUT_CODE_MAX              2047U  /**< VOUT[10:0]. */
#define IOUT_LIM_MASK              0x7FU  /**< IOUT_LIM D6..D0; D7 reserved. */
#define CTL_SYS0_GO_BIT            0x01U  /**< CTL_SYS0 D0: apply VOUT / IOUT_LIM; cleared by the controller. */
#define CTL_SYS2_I2C_CTL_VOUT_EN   0x02U  /**< CTL_SYS2 D1: VOUT and IOUT_LIM follow the I2C registers. */
#define CTL_SYS1_SEND_SRC_CAP       0x80U  /**< CTL_SYS1 D7: send the source capabilities again. */
#define PD_CTL2_HDRST               0x80U  /**< PD_CTL2 D7: send a hard reset; cleared by the controller. */
#define CTL_SYS17_VBUS_VOLTAGE_MASK 0x03U  /**< CTL_SYS17 D1..D0: voltage of PDO1, 5.00 V + code x 50 mV. */
#define PDO_SET_MASK               0x3FU  /**< Bits of PDO_SET1/PDO_SET2 in use; D7..D6 are reserved. */
#define PWR_CTL1_LINE_DROP_MASK    0x03U  /**< PWR_CTL1.LINE_DROP_COMP at bit 0. */
#define PWR_CTL1_LINE_DROP_SHIFT   1U     /**< PWR_CTL1 D2..D1. */
#define CTL_SYS5_PPS_3A_5A         0x40U  /**< CTL_SYS5 D6: APDO current after power reduction, 0 = 3 A, 1 = 5 A. */

/**
 * @brief  Read one register of the reachable controller.
 * @param  reg    Register address.
 * @param  value  Receives the register content.
 * @return true on success.
 */
bool mpq4242_read_reg(uint8_t reg, uint8_t *value)
{
  return (value != NULL) && bsp_i2c_read_reg(CFG_MPQ4242_I2C_ADDR, reg, value, 1U);
}

/**
 * @brief  Switch the digital clock of the reachable controller on. Registers
 *         cannot be modified while the clock is off, which is the case when
 *         no sink is attached.
 * @param  None
 * @return true when the write was acknowledged.
 */
static bool clock_on(void)
{
  uint8_t one = 1U;

  return bsp_i2c_write_reg(CFG_MPQ4242_I2C_ADDR, MPQ4242_REG_CLK_ON, &one, 1U);
}

/**
 * @brief  Write one register of the reachable controller.
 *
 * Without a sink attached the device clock is stopped; CLK_ON is written
 * first so that the register write is accepted.
 *
 * @param  reg    Register address.
 * @param  value  Value to write.
 * @return true on success.
 */
bool mpq4242_write_reg(uint8_t reg, uint8_t value)
{
  (void)clock_on();
  return bsp_i2c_write_reg(CFG_MPQ4242_I2C_ADDR, reg, &value, 1U);
}

/**
 * @brief  Check manufacturer and device ID of the reachable controller.
 * @param  None
 * @return true when an MPQ4242 answered with the expected IDs.
 */
bool mpq4242_identify(void)
{
  uint8_t mfr = 0U;
  uint8_t dev = 0U;

  return mpq4242_read_reg(MPQ4242_REG_MFR_ID, &mfr) &&
         mpq4242_read_reg(MPQ4242_REG_DEV_ID, &dev) &&
         (mfr == MPQ4242_MFR_ID) && (dev == MPQ4242_DEV_ID);
}

/**
 * @brief  Read the OTP identification of the reachable controller.
 * @param  otp_suffix    Receives ID1: 0 = MPQ4242-0000, 1 = MPQ4242-0001.
 * @param  otp_revision  Receives ID2: revision of the OTP content.
 * @return true on success.
 */
bool mpq4242_read_identity(uint8_t *otp_suffix, uint8_t *otp_revision)
{
  return (otp_suffix != NULL) && (otp_revision != NULL) &&
         mpq4242_read_reg(MPQ4242_REG_ID1, otp_suffix) &&
         mpq4242_read_reg(MPQ4242_REG_ID2, otp_revision);
}

/**
 * @brief  Read and decode the status registers of the reachable controller.
 *
 * STATUS1 and STATUS2 hold latched events that the device clears when they
 * are read; an event is therefore reported by exactly one call.
 *
 * @param  status  Receives the decoded state.
 * @return true on success.
 */
bool mpq4242_read_status(mpq4242_status_t *status)
{
  uint8_t status1 = 0U;
  uint8_t status2 = 0U;
  uint8_t status3 = 0U;
  uint8_t fw_rev = 0U;
  uint8_t max_cur = 0U;
  uint8_t vout_l = 0U;
  uint8_t vout_h = 0U;
  uint8_t iout_lim = 0U;
  uint8_t sys2 = 0U;
  uint32_t vout_code;

  if (status == NULL)
  {
    return false;
  }
  (void)memset(status, 0, sizeof(*status));

  if (!mpq4242_read_reg(MPQ4242_REG_STATUS1, &status1) ||
      !mpq4242_read_reg(MPQ4242_REG_STATUS2, &status2) ||
      !mpq4242_read_reg(MPQ4242_REG_STATUS3, &status3) ||
      !mpq4242_read_reg(MPQ4242_REG_FW_REV, &fw_rev) ||
      !mpq4242_read_reg(MPQ4242_REG_MAX_REQ_CUR, &max_cur) ||
      !mpq4242_read_reg(MPQ4242_REG_VOUT_L, &vout_l) ||
      !mpq4242_read_reg(MPQ4242_REG_VOUT_H, &vout_h) ||
      !mpq4242_read_reg(MPQ4242_REG_IOUT_LIM, &iout_lim) ||
      !mpq4242_read_reg(MPQ4242_REG_CTL_SYS2, &sys2))
  {
    return false;
  }

  status->attached      = (status1 & STATUS1_ATTACHED) != 0U;
  status->cc2_selected  = (status1 & STATUS1_POL) != 0U;
  status->fault         = (status1 & STATUS1_FAULT) != 0U;
  status->short_vbatt   = (status1 & STATUS1_SHORT_VBATT) != 0U;
  status->current_limit = (status1 & STATUS1_CC_CV) != 0U;
  status->ntc_event     = (status1 & (STATUS1_NTC_ENTER | STATUS1_NTC2_ENTER)) != 0U;

  status->vin_low1      = (status2 & STATUS2_VBATT_LOW1) != 0U;
  status->vin_low2      = (status2 & STATUS2_VBATT_LOW2) != 0U;
  status->otw1          = (status2 & STATUS2_OTW1) != 0U;
  status->otw2          = (status2 & STATUS2_OTW2) != 0U;
  status->pdo_index     = (uint8_t)((status2 >> STATUS2_PDO_INDEX_SHIFT) & STATUS2_PDO_INDEX_MASK);
  status->pdo_is_pps    = (status2 & STATUS2_PDO_TYPE) != 0U;

  status->contract_mw   = (uint32_t)status3 * CONTRACT_POWER_MW_PER_LSB;

  status->mismatch      = (fw_rev & FW_REV_MISMATCH) != 0U;
  status->giveback      = (fw_rev & FW_REV_GIVEBACK) != 0U;
  status->cable_5a      = (fw_rev & FW_REV_CABLE_CAP) != 0U;
  status->firmware_rev  = (uint8_t)(fw_rev & FW_REV_REVISION_MASK);

  /* Datasheet, MAX_REQ_CUR: "only valid when GIVEBACK_FLAG = 0 and fixed PDO
     is selected"; it is the current requested with the mismatch bit set. */
  status->max_request_ma    = (uint32_t)max_cur * MAX_REQ_CUR_MA_PER_LSB;
  status->max_request_valid = status->mismatch && !status->giveback && !status->pdo_is_pps &&
                              (status->pdo_index != 0U);

  vout_code = ((uint32_t)vout_h << 3) | ((uint32_t)vout_l & 0x07U);
  status->vout_register_mv = (vout_code * VOUT_MV_PER_LSB) + VOUT_OFFSET_MV;
  /* Datasheet, IOUT_LIM: D[6:0] in 50 mA units. */
  status->iout_limit_ma = ((uint32_t)iout_lim & IOUT_LIM_MASK) * MPQ4242_IOUT_LIM_STEP_MA;
  status->vout_i2c_control = (sys2 & CTL_SYS2_I2C_CTL_VOUT_EN) != 0U;

  status->raw[0] = status1;
  status->raw[1] = status2;
  status->raw[2] = status3;
  status->raw[3] = fw_rev;
  return true;
}

/**
 * @brief  Read the registers 00h..15h of the reachable controller.
 * @param  image  Receives MPQ4242_PDO_IMAGE_BYTES bytes.
 * @return true on success.
 */
bool mpq4242_read_pdo_image(uint8_t *image)
{
  if (image == NULL)
  {
    return false;
  }
  for (uint8_t reg = 0U; reg < MPQ4242_PDO_IMAGE_BYTES; reg++)
  {
    if (!mpq4242_read_reg(reg, &image[reg]))
    {
      return false;
    }
  }
  return true;
}

/**
 * @brief  Write the power data objects of the reachable controller and read
 *         them back.
 *
 * Order: clock on, voltage and current registers, type register, enable
 * register. HOST_SET (02h) and the reserved bits of 00h and 01h are not
 * changed. The new objects are advertised to an attached sink only after
 * mpq4242_send_source_capabilities().
 *
 * @param  image  MPQ4242_PDO_IMAGE_BYTES bytes, see mpq4242_pdo_encode().
 * @return true when all registers were written and read back with the
 *         requested content.
 */
bool mpq4242_write_pdo_image(const uint8_t *image)
{
  uint8_t current[MPQ4242_PDO_IMAGE_BYTES];
  uint8_t set1;
  uint8_t set2;

  if ((image == NULL) || !clock_on() || !mpq4242_read_pdo_image(current))
  {
    return false;
  }

  for (uint8_t reg = MPQ4242_REG_PDO_I1; reg < MPQ4242_PDO_IMAGE_BYTES; reg++)
  {
    if ((current[reg] != image[reg]) && !bsp_i2c_write_reg(CFG_MPQ4242_I2C_ADDR, reg, &image[reg], 1U))
    {
      return false;
    }
  }

  set2 = (uint8_t)((current[MPQ4242_REG_PDO_SET2] & (uint8_t)~PDO_SET_MASK) | (image[MPQ4242_REG_PDO_SET2] & PDO_SET_MASK));
  set1 = (uint8_t)((current[MPQ4242_REG_PDO_SET1] & (uint8_t)~PDO_SET_MASK) | (image[MPQ4242_REG_PDO_SET1] & PDO_SET_MASK));
  if (!bsp_i2c_write_reg(CFG_MPQ4242_I2C_ADDR, MPQ4242_REG_PDO_SET2, &set2, 1U) ||
      !bsp_i2c_write_reg(CFG_MPQ4242_I2C_ADDR, MPQ4242_REG_PDO_SET1, &set1, 1U))
  {
    return false;
  }

  return mpq4242_read_pdo_image(current) && mpq4242_pdo_image_equal(current, image);
}

/**
 * @brief  Read all protection settings of the reachable controller.
 * @param  codes  Receives MPQ4242_PROTECTION_COUNT codes.
 * @return true when every register was read.
 */
bool mpq4242_read_protection(uint8_t *codes)
{
  uint8_t value;

  if (codes == NULL)
  {
    return false;
  }
  for (uint8_t field = 0U; field < MPQ4242_PROTECTION_COUNT; field++)
  {
    if (!mpq4242_read_reg(mpq4242_protection_reg(field), &value))
    {
      return false;
    }
    codes[field] = mpq4242_protection_get(field, value);
  }
  return true;
}

/**
 * @brief  Write the protection settings that differ to the reachable
 *         controller and read them back. The registers are volatile: the
 *         controller loads its own values when it starts.
 * @param  codes    MPQ4242_PROTECTION_COUNT codes.
 * @param  written  Set to true when a register was written.
 * @return true when the controller holds all codes.
 */
bool mpq4242_write_protection(const uint8_t *codes, bool *written)
{
  uint8_t value;
  uint8_t wanted;

  if ((codes == NULL) || (written == NULL))
  {
    return false;
  }
  for (uint8_t field = 0U; field < MPQ4242_PROTECTION_COUNT; field++)
  {
    uint8_t reg = mpq4242_protection_reg(field);

    if (!mpq4242_protection_valid(field, codes[field]) || !mpq4242_read_reg(reg, &value))
    {
      return false;
    }
    if (mpq4242_protection_get(field, value) != codes[field])
    {
      wanted = mpq4242_protection_put(field, value, codes[field]);
      *written = true;
      if (!mpq4242_write_reg(reg, wanted) || !mpq4242_read_reg(reg, &value) || (value != wanted))
      {
        return false;
      }
    }
  }
  return true;
}

/**
 * @brief  Make the reachable controller send its source capabilities again
 *         (CTL_SYS1.SEND_SRC_CAP). The other bits of the register, which
 *         include the I2C address, are kept.
 * @param  None
 * @return true on success.
 */
bool mpq4242_send_source_capabilities(void)
{
  uint8_t value = 0U;

  if (!clock_on() || !mpq4242_read_reg(MPQ4242_REG_CTL_SYS1, &value))
  {
    return false;
  }
  value |= CTL_SYS1_SEND_SRC_CAP;
  return bsp_i2c_write_reg(CFG_MPQ4242_I2C_ADDR, MPQ4242_REG_CTL_SYS1, &value, 1U);
}

/**
 * @brief  Send a USB PD hard reset to the attached device
 *         (PD_CTL2.HDRST). The other bits of the register are kept; the
 *         controller clears HDRST when the message is sent.
 * @param  None
 * @return true on success.
 */
bool mpq4242_send_hard_reset(void)
{
  uint8_t value = 0U;

  if (!mpq4242_read_reg(MPQ4242_REG_PD_CTL2, &value))
  {
    return false;
  }
  return mpq4242_write_reg(MPQ4242_REG_PD_CTL2, (uint8_t)(value | PD_CTL2_HDRST));
}

/**
 * @brief  Set or clear CTL_SYS5.PPS_3A_5A of the reachable controller: the
 *         maximum APDO current after power sharing, low input voltage, OTW or
 *         NTC power reduction (0 = 3 A, 1 = 5 A with a 5 A cable). The other
 *         bits of the register are kept.
 * @param  enable   true = 5 A.
 * @param  written  Set to true when the register was written.
 * @return true when the controller holds the requested value.
 */
bool mpq4242_set_pps_5a(bool enable, bool *written)
{
  uint8_t value = 0U;
  uint8_t wanted;

  if ((written == NULL) || !mpq4242_read_reg(MPQ4242_REG_CTL_SYS5, &value))
  {
    return false;
  }
  wanted = enable ? (uint8_t)(value | CTL_SYS5_PPS_3A_5A) : (uint8_t)(value & (uint8_t)~CTL_SYS5_PPS_3A_5A);
  if (wanted == value)
  {
    return true;
  }
  *written = true;
  return mpq4242_write_reg(MPQ4242_REG_CTL_SYS5, wanted) && mpq4242_read_reg(MPQ4242_REG_CTL_SYS5, &value) &&
         (value == wanted);
}

/**
 * @brief  Set the line drop compensation of the reachable controller
 *         (PWR_CTL1.LINE_DROP_COMP). The other bits of the register are kept.
 * @param  code     0 = off, 1 = 150 mV, 2 = 300 mV, 3 = 600 mV at 3 A.
 * @param  written  Set to true when the register was written.
 * @return true when the controller holds the requested value.
 */
bool mpq4242_set_line_drop(uint8_t code, bool *written)
{
  uint8_t value = 0U;
  uint8_t wanted;

  if ((written == NULL) || (code > PWR_CTL1_LINE_DROP_MASK) || !mpq4242_read_reg(MPQ4242_REG_PWR_CTL1, &value))
  {
    return false;
  }
  wanted = (uint8_t)((value & (uint8_t)~(PWR_CTL1_LINE_DROP_MASK << PWR_CTL1_LINE_DROP_SHIFT)) |
                     (uint8_t)(code << PWR_CTL1_LINE_DROP_SHIFT));
  if (wanted == value)
  {
    return true;
  }
  *written = true;
  return mpq4242_write_reg(MPQ4242_REG_PWR_CTL1, wanted) && mpq4242_read_reg(MPQ4242_REG_PWR_CTL1, &value) &&
         (value == wanted);
}

/**
 * @brief  Write one register of the reachable controller whose clock is on.
 * @param  reg    Register address.
 * @param  value  Value to write.
 * @return true when the write was acknowledged.
 */
static bool write_clocked(uint8_t reg, uint8_t value)
{
  return bsp_i2c_write_reg(CFG_MPQ4242_I2C_ADDR, reg, &value, 1U);
}

/** Step at which the last mpq4242_set_output() failed, NULL after a success. */
static const char *s_output_error;
/** Register value that belongs to s_output_error. */
static uint8_t s_output_value;
/** Whether s_output_value is meaningful. */
static bool s_output_value_valid;

/**
 * @brief  Note the step at which mpq4242_set_output() failed.
 * @param  text   Description of the step.
 * @param  valid  Whether value is meaningful.
 * @param  value  Register value read at that step.
 * @return false, for the return of mpq4242_set_output().
 */
static bool output_fail(const char *text, bool valid, uint8_t value)
{
  s_output_error = text;
  s_output_value_valid = valid;
  s_output_value = value;
  return false;
}

/**
 * @brief  Step at which the last mpq4242_set_output() failed.
 * @param  value  Receives the register value read at that step; may be NULL.
 * @param  valid  Receives whether *value is meaningful; may be NULL.
 * @return Description of the step, "" after a success.
 */
const char *mpq4242_output_error(uint8_t *value, bool *valid)
{
  if (value != NULL)
  {
    *value = s_output_value;
  }
  if (valid != NULL)
  {
    *valid = (s_output_error != NULL) && s_output_value_valid;
  }
  return (s_output_error != NULL) ? s_output_error : "";
}

/**
 * @brief  Set output voltage and constant-current limit of the reachable
 *         controller over I2C and leave CTL_SYS2.I2C_CTL_VOUT_EN set.
 *
 * Sequence: write VOUT_L, VOUT_H and IOUT_LIM; set I2C_CTL_VOUT_EN when it is
 * not set yet (the registers already hold the new values when the controller
 * takes over VOUT); set CTL_SYS0.GO_BIT; wait up to CFG_MPQ4242_GO_TIMEOUT_MS
 * until the controller has completed the change and cleared GO_BIT; read
 * VOUT_H/VOUT_L, IOUT_LIM and CTL_SYS2 back. Reserved bits and the other bits
 * of the registers are kept.
 *
 * GO_BIT is always set from 0: a GO_BIT that is still set (a change the
 * controller did not complete, e.g. GO_BIT written during a hard reset) is
 * cleared before the new change, and GO_BIT is cleared after a time-out.
 * Writing 1 over a set GO_BIT does not start a change.
 *
 * After a time-out I2C_CTL_VOUT_EN is cleared as well: while it is set, the
 * PD engine does not change VOUT, and the output would keep its voltage over
 * every later contract.
 *
 * @param  output  Voltage, MPQ4242_VOUT_OFFSET_MV..MPQ4242_VOLTAGE_MAX_MV, and
 *                 current limit, MPQ4242_IOUT_LIM_MIN_MA..MPQ4242_IOUT_LIM_MAX_MA.
 *                 Both are rounded down to the register resolution.
 * @return true when GO_BIT was cleared and the registers read back with the
 *         requested values and I2C_CTL_VOUT_EN set.
 */
bool mpq4242_set_output(const mpq4242_output_t *output)
{
  uint32_t vout_code;
  uint8_t vout_h;
  uint8_t vout_l = 0U;
  uint8_t limit = 0U;
  uint8_t sys2 = 0U;
  uint8_t sys0 = 0U;
  uint8_t check = 0U;
  bool done = false;

  s_output_error = NULL;
  if ((output == NULL) || (output->vout_mv < VOUT_OFFSET_MV) || (output->vout_mv > MPQ4242_VOLTAGE_MAX_MV) ||
      (output->limit_ma < MPQ4242_IOUT_LIM_MIN_MA) || (output->limit_ma > MPQ4242_IOUT_LIM_MAX_MA))
  {
    return output_fail("out of range", false, 0U);
  }
  vout_code = (output->vout_mv - VOUT_OFFSET_MV) / VOUT_MV_PER_LSB;
  if (vout_code > VOUT_CODE_MAX)
  {
    return output_fail("out of range", false, 0U);
  }
  vout_h = (uint8_t)(vout_code >> 3);

  if (!clock_on() || !mpq4242_read_reg(MPQ4242_REG_VOUT_L, &vout_l) ||
      !mpq4242_read_reg(MPQ4242_REG_IOUT_LIM, &limit) || !mpq4242_read_reg(MPQ4242_REG_CTL_SYS2, &sys2) ||
      !mpq4242_read_reg(MPQ4242_REG_CTL_SYS0, &sys0))
  {
    return output_fail("I2C read", false, 0U);
  }
  vout_l = (uint8_t)((vout_l & (uint8_t)~VOUT_L_MASK) | (uint8_t)(vout_code & VOUT_L_MASK));
  limit = (uint8_t)((limit & (uint8_t)~IOUT_LIM_MASK) | (uint8_t)(output->limit_ma / MPQ4242_IOUT_LIM_STEP_MA));

  if (!write_clocked(MPQ4242_REG_VOUT_L, vout_l) || !write_clocked(MPQ4242_REG_VOUT_H, vout_h) ||
      !write_clocked(MPQ4242_REG_IOUT_LIM, limit))
  {
    return output_fail("I2C write VOUT/IOUT_LIM", false, 0U);
  }
  if (((sys2 & CTL_SYS2_I2C_CTL_VOUT_EN) == 0U) &&
      !write_clocked(MPQ4242_REG_CTL_SYS2, (uint8_t)(sys2 | CTL_SYS2_I2C_CTL_VOUT_EN)))
  {
    return output_fail("I2C write CTL_SYS2", false, 0U);
  }
  if (((sys0 & CTL_SYS0_GO_BIT) != 0U) &&
      !write_clocked(MPQ4242_REG_CTL_SYS0, (uint8_t)(sys0 & (uint8_t)~CTL_SYS0_GO_BIT)))
  {
    return output_fail("I2C write CTL_SYS0", false, 0U);
  }
  sys0 &= (uint8_t)~CTL_SYS0_GO_BIT;
  if (!write_clocked(MPQ4242_REG_CTL_SYS0, (uint8_t)(sys0 | CTL_SYS0_GO_BIT)))
  {
    return output_fail("I2C write CTL_SYS0", false, 0U);
  }

  for (uint32_t waited = 0U; !done && (waited <= CFG_MPQ4242_GO_TIMEOUT_MS); waited++)
  {
    if (!mpq4242_read_reg(MPQ4242_REG_CTL_SYS0, &check))
    {
      return output_fail("I2C read CTL_SYS0", false, 0U);
    }
    done = (check & CTL_SYS0_GO_BIT) == 0U;
    if (!done)
    {
      bsp_delay_ms(1U);
    }
  }
  if (!done)
  {
    /* Cleared so that the next attempt sets GO_BIT from 0. */
    (void)write_clocked(MPQ4242_REG_CTL_SYS0, sys0);
    /* VOUT back to the PD engine, so that it follows the next contract. */
    (void)write_clocked(MPQ4242_REG_CTL_SYS2, (uint8_t)(sys2 & (uint8_t)~CTL_SYS2_I2C_CTL_VOUT_EN));
    return output_fail("GO_BIT stuck, CTL_SYS0", true, check);
  }

  if (!mpq4242_read_reg(MPQ4242_REG_VOUT_L, &check) || ((check & VOUT_L_MASK) != (vout_l & VOUT_L_MASK)))
  {
    return output_fail("read-back VOUT_L", true, check);
  }
  if (!mpq4242_read_reg(MPQ4242_REG_VOUT_H, &check) || (check != vout_h))
  {
    return output_fail("read-back VOUT_H", true, check);
  }
  if (!mpq4242_read_reg(MPQ4242_REG_IOUT_LIM, &check) || ((check & IOUT_LIM_MASK) != (limit & IOUT_LIM_MASK)))
  {
    return output_fail("read-back IOUT_LIM", true, check);
  }
  if (!mpq4242_read_reg(MPQ4242_REG_CTL_SYS2, &check) || ((check & CTL_SYS2_I2C_CTL_VOUT_EN) == 0U))
  {
    return output_fail("read-back CTL_SYS2", true, check);
  }
  return true;
}

/**
 * @brief  Give the control of VOUT back to the PD engine of the reachable
 *         controller: clear CTL_SYS2.I2C_CTL_VOUT_EN. The other bits of the
 *         register are kept.
 * @param  None
 * @return true when I2C_CTL_VOUT_EN reads back as 0.
 */
bool mpq4242_release_output(void)
{
  uint8_t value = 0U;

  if (!mpq4242_read_reg(MPQ4242_REG_CTL_SYS2, &value))
  {
    return false;
  }
  if ((value & CTL_SYS2_I2C_CTL_VOUT_EN) == 0U)
  {
    return true;
  }
  return mpq4242_write_reg(MPQ4242_REG_CTL_SYS2, (uint8_t)(value & (uint8_t)~CTL_SYS2_I2C_CTL_VOUT_EN)) &&
         mpq4242_read_reg(MPQ4242_REG_CTL_SYS2, &value) && ((value & CTL_SYS2_I2C_CTL_VOUT_EN) == 0U);
}

/**
 * @brief  Read the voltage of PDO1 of the reachable controller
 *         (CTL_SYS17.VBUS_VOLTAGE).
 * @param  code  Receives the field: 0 = 5.00 V, 1 = 5.05 V, 2 = 5.10 V, 3 = 5.15 V.
 * @return true on success.
 */
bool mpq4242_get_pdo1_voltage(uint8_t *code)
{
  uint8_t value = 0U;

  if ((code == NULL) || !mpq4242_read_reg(MPQ4242_REG_CTL_SYS17, &value))
  {
    return false;
  }
  *code = value & CTL_SYS17_VBUS_VOLTAGE_MASK;
  return true;
}

/**
 * @brief  Set the voltage of PDO1 of the reachable controller
 *         (CTL_SYS17.VBUS_VOLTAGE). The other bits of the register are kept.
 *         Takes effect with the next source capabilities.
 * @param  code  0 = 5.00 V, 1 = 5.05 V, 2 = 5.10 V, 3 = 5.15 V.
 * @return true when written and read back.
 */
bool mpq4242_set_pdo1_voltage(uint8_t code)
{
  uint8_t value = 0U;

  if ((code > CTL_SYS17_VBUS_VOLTAGE_MASK) || !mpq4242_read_reg(MPQ4242_REG_CTL_SYS17, &value))
  {
    return false;
  }
  value = (uint8_t)((value & (uint8_t)~CTL_SYS17_VBUS_VOLTAGE_MASK) | code);
  return mpq4242_write_reg(MPQ4242_REG_CTL_SYS17, value) && mpq4242_read_reg(MPQ4242_REG_CTL_SYS17, &value) &&
         ((value & CTL_SYS17_VBUS_VOLTAGE_MASK) == code);
}
