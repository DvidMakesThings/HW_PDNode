/**
 * @file    test_mpq4242.c
 * @brief   Register access of the MPQ4242 driver (drivers/mpq4242/mpq4242.c)
 *          against a simulated controller: output voltage and current limit
 *          over I2C (I2C_CTL_VOUT_EN, VOUT_H/VOUT_L, IOUT_LIM, GO_BIT) and
 *          CTL_SYS5.PPS_3A_5A.
 */
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#include "CONFIG.h"
#include "bsp_i2c.h"
#include "bsp_system.h"
#include "mpq4242.h"

static int fails;

#define CHECK(name, cond)                        \
  do                                             \
  {                                              \
    bool ok_ = (cond);                           \
    printf("%s %s\n", ok_ ? "PASS" : "FAIL", name); \
    if (!ok_)                                    \
    {                                            \
      fails++;                                   \
    }                                            \
  } while (0)

/** Simulated registers. */
static uint8_t regs[MPQ4242_REG_LAST + 1U];
/** Register writes in order, CLK_ON left out. */
static uint8_t trace_reg[64];
static uint8_t trace_val[64];
static unsigned trace_len;
/** Register whose write is not acknowledged, 0xFF = none. */
static uint8_t nak_reg;
/** IOUT_LIM, VOUT_H and VOUT_L in effect: taken over when GO_BIT goes from 0 to 1 while
 *  I2C_CTL_VOUT_EN is set. */
static uint8_t applied_iout;
static uint8_t applied_vout_h;
static uint8_t applied_vout_l;
/** Reads of CTL_SYS0 that still return GO_BIT set. */
static unsigned go_busy_reads;
/** Calls of bsp_delay_ms(). */
static unsigned delays;

/** @brief Unused. @param addr7 Address. @param data Data. @param len Length. @return false */
bool bsp_i2c_write(uint8_t addr7, const uint8_t *data, size_t len)
{
  (void)addr7; (void)data; (void)len;
  return false;
}

/**
 * @brief  Write to the simulated controller.
 * @param  addr7  Address, must be the MPQ4242.
 * @param  reg    Register.
 * @param  data   One byte.
 * @param  len    1.
 * @return false for a register that does not acknowledge.
 */
bool bsp_i2c_write_reg(uint8_t addr7, uint8_t reg, const uint8_t *data, size_t len)
{
  if ((addr7 != CFG_MPQ4242_I2C_ADDR) || (len != 1U) || (reg > MPQ4242_REG_LAST) || (reg == nak_reg))
  {
    return false;
  }
  if (reg == MPQ4242_REG_CLK_ON)
  {
    return true;
  }
  if (trace_len < sizeof trace_reg)
  {
    trace_reg[trace_len] = reg;
    trace_val[trace_len] = data[0];
    trace_len++;
  }
  if ((reg == MPQ4242_REG_CTL_SYS0) && ((data[0] & 0x01U) != 0U) && ((regs[reg] & 0x01U) == 0U) &&
      ((regs[MPQ4242_REG_CTL_SYS2] & 0x02U) != 0U))
  {
    applied_iout = regs[MPQ4242_REG_IOUT_LIM];
    applied_vout_h = regs[MPQ4242_REG_VOUT_H];
    applied_vout_l = regs[MPQ4242_REG_VOUT_L];
  }
  regs[reg] = data[0];
  return true;
}

/**
 * @brief  Read from the simulated controller. GO_BIT clears after
 *         go_busy_reads reads of CTL_SYS0.
 * @param  addr7  Address, must be the MPQ4242.
 * @param  reg    Register.
 * @param  data   Receives one byte.
 * @param  len    1.
 * @return true
 */
bool bsp_i2c_read_reg(uint8_t addr7, uint8_t reg, uint8_t *data, size_t len)
{
  if ((addr7 != CFG_MPQ4242_I2C_ADDR) || (len != 1U) || (reg > MPQ4242_REG_LAST))
  {
    return false;
  }
  if ((reg == MPQ4242_REG_CTL_SYS0) && ((regs[reg] & 0x01U) != 0U))
  {
    if (go_busy_reads == 0U)
    {
      regs[reg] &= (uint8_t)~0x01U;
    }
    else
    {
      go_busy_reads--;
    }
  }
  data[0] = regs[reg];
  return true;
}

/** @brief Count the waits; no time passes. @param ms Unused. @return None */
void bsp_delay_ms(uint32_t ms)
{
  (void)ms;
  delays++;
}

/**
 * @brief  Power-on values of the registers involved, with reserved bits set
 *         where the test checks that they are kept.
 * @param  None
 * @return None
 */
static void reset(void)
{
  memset(regs, 0, sizeof regs);
  regs[MPQ4242_REG_VOUT_L] = 0xA2U;      /* VOUT[2:0] = 2, reserved D7..D3 = 10100b. */
  regs[MPQ4242_REG_VOUT_H] = 0x1FU;      /* 250 = 5.00 V. */
  regs[MPQ4242_REG_IOUT_LIM] = 0xC8U;    /* reserved D7 = 1, 0x48 = 3.6 A. */
  regs[MPQ4242_REG_CTL_SYS0] = 0x80U;    /* reserved D7 = 1. */
  regs[MPQ4242_REG_CTL_SYS2] = 0x48U;    /* GPIO1 = 010b, GPIO2 = 010b, I2C_CTL_VOUT_EN = 0. */
  regs[MPQ4242_REG_CTL_SYS5] = 0x23U;    /* Configuration of the board. */
  trace_len = 0U;
  nak_reg = 0xFFU;
  applied_iout = 0x48U;
  applied_vout_h = 0x1FU;
  applied_vout_l = 0x02U;
  go_busy_reads = 0U;
  delays = 0U;
}

/**
 * @brief  Position of the first write to a register in the trace.
 * @param  reg   Register.
 * @param  from  First position to look at.
 * @return Position, or trace_len when there is none.
 */
static unsigned write_at(uint8_t reg, unsigned from)
{
  for (unsigned i = from; i < trace_len; i++)
  {
    if (trace_reg[i] == reg)
    {
      return i;
    }
  }
  return trace_len;
}

/**
 * @brief  Set the output of the simulated controller.
 * @param  vout_mv   Voltage.
 * @param  limit_ma  Current limit.
 * @return Result of mpq4242_set_output().
 */
static bool set_output(uint32_t vout_mv, uint32_t limit_ma)
{
  mpq4242_output_t output = { vout_mv, limit_ma };

  return mpq4242_set_output(&output);
}

/**
 * @brief  Output voltage and current limit over I2C: register values, order,
 *         kept bits, take-over of VOUT control, GO_BIT handling and errors.
 * @param  None
 * @return None
 */
static void test_output(void)
{
  unsigned vout_l;
  unsigned vout_h;
  unsigned iout;
  unsigned enable;
  unsigned go;

  reset();
  CHECK("take over at 12 V / 3 A", set_output(12000, 3000));
  vout_l = write_at(MPQ4242_REG_VOUT_L, 0);
  vout_h = write_at(MPQ4242_REG_VOUT_H, 0);
  iout = write_at(MPQ4242_REG_IOUT_LIM, 0);
  enable = write_at(MPQ4242_REG_CTL_SYS2, 0);
  go = write_at(MPQ4242_REG_CTL_SYS0, 0);
  CHECK("order: VOUT_L, VOUT_H, IOUT_LIM, I2C_CTL_VOUT_EN, GO_BIT",
        vout_l < vout_h && vout_h < iout && iout < enable && enable < go && go < trace_len);
  CHECK("12 V: VOUT code 950 = VOUT_H 0x76, VOUT_L 6, reserved D7..D3 kept",
        regs[MPQ4242_REG_VOUT_H] == 0x76U && regs[MPQ4242_REG_VOUT_L] == 0xA6U);
  CHECK("3 A: IOUT_LIM 0x3C, reserved D7 kept", regs[MPQ4242_REG_IOUT_LIM] == 0xBCU);
  CHECK("I2C_CTL_VOUT_EN set, GPIO bits kept", regs[MPQ4242_REG_CTL_SYS2] == 0x4AU);
  CHECK("GO_BIT written with reserved D7 kept", trace_val[go] == 0x81U);
  CHECK("controller applied 12 V / 3 A", applied_vout_h == 0x76U && (applied_vout_l & 0x07U) == 6U &&
        (applied_iout & 0x7FU) == 0x3CU);

  trace_len = 0U;
  CHECK("change to 20 V / 5 A", set_output(20000, 5000));
  CHECK("20 V: VOUT code 1750 = VOUT_H 0xDA, VOUT_L 6; 5 A: IOUT_LIM 0x64",
        applied_vout_h == 0xDAU && (applied_vout_l & 0x07U) == 6U && (applied_iout & 0x7FU) == 0x64U);
  CHECK("I2C_CTL_VOUT_EN stays set: CTL_SYS2 not written again",
        write_at(MPQ4242_REG_CTL_SYS2, 0) == trace_len && (regs[MPQ4242_REG_CTL_SYS2] & 0x02U) != 0U);
  trace_len = 0U;
  CHECK("change to 20 V / 3 A", set_output(20000, 3000) && (applied_iout & 0x7FU) == 0x3CU && applied_vout_h == 0xDAU);

  reset();
  go_busy_reads = 10U;
  CHECK("wait until GO_BIT is cleared", set_output(9000, 3000) && delays == 10U &&
        (regs[MPQ4242_REG_CTL_SYS0] & 0x01U) == 0U);
  reset();
  go_busy_reads = 1000U;
  CHECK("GO_BIT not cleared within the time-out: failure", !set_output(9000, 3000) &&
        delays == CFG_MPQ4242_GO_TIMEOUT_MS + 1U);
  {
    uint8_t value = 0U;
    bool valid = false;
    const char *step = mpq4242_output_error(&value, &valid);
    CHECK("time-out reported as GO_BIT stuck with CTL_SYS0", strcmp(step, "GO_BIT stuck, CTL_SYS0") == 0 &&
          valid && (value & 0x01U) != 0U);
  }
  CHECK("GO_BIT cleared after the time-out, reserved D7 kept", regs[MPQ4242_REG_CTL_SYS0] == 0x80U);
  CHECK("VOUT back to the PD engine after the time-out, GPIO bits kept", regs[MPQ4242_REG_CTL_SYS2] == 0x48U);
  go_busy_reads = 0U;
  applied_vout_h = 0U;
  applied_iout = 0U;
  CHECK("next attempt after a time-out applies the setting",
        set_output(9000, 3000) && applied_vout_h == 0x51U && (applied_iout & 0x7FU) == 0x3CU);

  reset();
  regs[MPQ4242_REG_CTL_SYS0] = 0x81U; /* GO_BIT left set by a change that did not complete. */
  go_busy_reads = 1U;                  /* still set when read before the write */
  trace_len = 0U;
  CHECK("GO_BIT found set: cleared, then set from 0, setting applied",
        set_output(12000, 3000) && trace_reg[write_at(MPQ4242_REG_CTL_SYS0, 0)] == MPQ4242_REG_CTL_SYS0 &&
        trace_val[write_at(MPQ4242_REG_CTL_SYS0, 0)] == 0x80U && applied_vout_h == 0x76U);

  reset();
  nak_reg = MPQ4242_REG_IOUT_LIM;
  CHECK("IOUT_LIM not acknowledged: failure before control is taken",
        !set_output(9000, 3000) && (regs[MPQ4242_REG_CTL_SYS2] & 0x02U) == 0U &&
        write_at(MPQ4242_REG_CTL_SYS0, 0) == trace_len);
  CHECK("NAK reported as I2C write", strcmp(mpq4242_output_error(NULL, NULL), "I2C write VOUT/IOUT_LIM") == 0);
  nak_reg = 0xFFU;
  CHECK("success clears the reported step", set_output(9000, 3000) && mpq4242_output_error(NULL, NULL)[0] == 0);

  reset();
  CHECK("limit outside 1.00 A..6.35 A refused without bus access",
        !set_output(5000, 950) && !set_output(5000, 6400) && trace_len == 0U);
  CHECK("voltage outside 2.5 V..22.5 V refused without bus access",
        !set_output(2400, 3000) && !set_output(22600, 3000) && trace_len == 0U);
  CHECK("lowest and highest limit: 0x14 and 0x7F",
        set_output(5000, 1000) && (applied_iout & 0x7FU) == 0x14U &&
        set_output(5000, 6350) && (applied_iout & 0x7FU) == 0x7FU);
  CHECK("PDO1 5.15 V: code 265", set_output(5150, 3000) && regs[MPQ4242_REG_VOUT_H] == 33U &&
        (regs[MPQ4242_REG_VOUT_L] & 0x07U) == 1U);

  reset();
  {
    mpq4242_status_t status;

    regs[MPQ4242_REG_CTL_SYS2] = 0x4AU;
    CHECK("status reports I2C_CTL_VOUT_EN, VOUT and IOUT_LIM",
          mpq4242_read_status(&status) && status.vout_i2c_control && status.vout_register_mv == 5000U &&
          status.iout_limit_ma == 3600U);
  }
}

/**
 * @brief  Control of VOUT given back to the PD engine.
 * @param  None
 * @return None
 */
static void test_release(void)
{
  reset();
  CHECK("release: I2C_CTL_VOUT_EN already clear, no write", mpq4242_release_output() && trace_len == 0U);
  regs[MPQ4242_REG_CTL_SYS2] = 0x4AU;
  CHECK("release: only I2C_CTL_VOUT_EN cleared", mpq4242_release_output() && trace_len == 1U &&
        regs[MPQ4242_REG_CTL_SYS2] == 0x48U);
  regs[MPQ4242_REG_CTL_SYS2] = 0x4AU;
  nak_reg = MPQ4242_REG_CTL_SYS2;
  CHECK("release: write not acknowledged: failure", !mpq4242_release_output());
}

/**
 * @brief  Line drop compensation, PWR_CTL1.LINE_DROP_COMP.
 * @param  None
 * @return None
 */
static void test_line_drop(void)
{
  bool written = false;

  reset();
  regs[MPQ4242_REG_PWR_CTL1] = 0xD9U; /* EN, forced PWM, 420 kHz, dither, read from the board. */
  CHECK("line drop 300 mV: 0xD9 -> 0xDD, only PWR_CTL1 written", mpq4242_set_line_drop(2U, &written) && written &&
        regs[MPQ4242_REG_PWR_CTL1] == 0xDDU && trace_len == 1U && trace_reg[0] == MPQ4242_REG_PWR_CTL1);
  written = false;
  trace_len = 0U;
  CHECK("line drop already set: no write", mpq4242_set_line_drop(2U, &written) && !written && trace_len == 0U);
  CHECK("line drop off: 0xDD -> 0xD9", mpq4242_set_line_drop(0U, &written) && regs[MPQ4242_REG_PWR_CTL1] == 0xD9U);
  CHECK("line drop code out of range refused", !mpq4242_set_line_drop(4U, &written));
  nak_reg = MPQ4242_REG_PWR_CTL1;
  CHECK("line drop write not acknowledged: failure", !mpq4242_set_line_drop(2U, &written));
}

/**
 * @brief  CTL_SYS5.PPS_3A_5A.
 * @param  None
 * @return None
 */
static void test_pps_5a(void)
{
  bool written = false;

  reset();
  CHECK("PPS 5 A set: 0x23 -> 0x63", mpq4242_set_pps_5a(true, &written) && written &&
        regs[MPQ4242_REG_CTL_SYS5] == 0x63U);
  written = false;
  trace_len = 0U;
  CHECK("already set: no write", mpq4242_set_pps_5a(true, &written) && !written && trace_len == 0U);
  CHECK("PPS 3 A: 0x63 -> 0x23", mpq4242_set_pps_5a(false, &written) && written &&
        regs[MPQ4242_REG_CTL_SYS5] == 0x23U);
  reset();
  nak_reg = MPQ4242_REG_CTL_SYS5;
  CHECK("write not acknowledged: failure", !mpq4242_set_pps_5a(true, &written));
  reset();
  trace_len = 0U;
  (void)mpq4242_set_pps_5a(true, &written);
  CHECK("only CTL_SYS5 is written", trace_len == 1U && trace_reg[0] == MPQ4242_REG_CTL_SYS5);
}

/**
 * @brief  Run the checks.
 * @param  None
 * @return Number of failed checks.
 */
int main(void)
{
  test_output();
  test_release();
  test_line_drop();
  test_pps_5a();
  printf("failures: %d\n", fails);
  return fails;
}
