/**
 * @file    test_phy.c
 * @brief   PC-side test of the link state that port/mx_phy1.c hands to the
 *          Ethernet interface: a link that comes up or changes its mode is
 *          reported at once, a link loss only after
 *          CFG_ETH_LINK_LOSS_CONFIRM_MS, and shorter interruptions are logged
 *          (at most once per CFG_ETH_LINK_LOG_INTERVAL_MS) and otherwise
 *          ignored.
 *
 * port/mx_phy1.c is included as source text, so that the test calls its
 * static function phy1_get_link_mode() as the link monitor thread does, every
 * 100 ms of simulated time. The KSZ8081 driver, the GPIO, the clock, the
 * health flags and the event log are replaced by the stand-ins in this file.
 *
 * Every check prints one line "PASS <name>" or "FAIL <name>". The exit code
 * is the number of failed checks.
 */

#include <stdarg.h>
#include <stdio.h>
#include <string.h>

#include "mx_phy1.c"

/** Number of failed checks. */
static int fails;

/** Print the result line of a check and count a failure. */
#define CHECK(n, c)                              \
  do                                             \
  {                                              \
    int ok_ = (c) ? 1 : 0;                       \
    printf("%s %s\n", ok_ ? "PASS" : "FAIL", n); \
    if (!ok_)                                    \
    {                                            \
      fails++;                                   \
    }                                            \
  } while (0)

/** Value returned by bsp_millis(). */
static uint32_t g_now = 1000U;
/** Link state the simulated PHY reports. */
static ksz8081_link_t g_phy;
/** false: the simulated MDIO read of the link state fails. */
static bool g_answers = true;
/** Last level written to the link LED. */
static bool g_led;
/** Last state of the PHY health flag. */
static bool g_phy_fault;
/** Number of event log entries and the text of the last one. */
static int g_logs;
static char g_log[128];

/**
 * @brief  Stand-in for the KSZ8081 driver: report the simulated link.
 * @param  phy   Driver instance; not used.
 * @param  link  Receives the link state.
 * @return ::KSZ8081_OK, or ::KSZ8081_ERR_BUS while g_answers is false.
 */
ksz8081_status_t ksz8081_get_link(const ksz8081_t *phy, ksz8081_link_t *link)
{
  (void)phy;
  (void)memset(link, 0, sizeof(*link));
  if (!g_answers)
  {
    return KSZ8081_ERR_BUS;
  }
  *link = g_phy;
  return KSZ8081_OK;
}

/**
 * @brief  Stand-in for the KSZ8081 driver: the PHY is always found.
 * @param  phy  Driver instance; not used.
 * @return ::KSZ8081_OK.
 */
ksz8081_status_t ksz8081_init(const ksz8081_t *phy)
{
  (void)phy;
  return KSZ8081_OK;
}

/**
 * @brief  Stand-in for the KSZ8081 driver: no effect.
 * @param  phy   Driver instance; not used.
 * @param  down  Power-down state; not used.
 * @return ::KSZ8081_OK.
 */
ksz8081_status_t ksz8081_set_power_down(const ksz8081_t *phy, bool down)
{
  (void)phy;
  (void)down;
  return KSZ8081_OK;
}

/**
 * @brief  Stand-in for the KSZ8081 driver: every register reads 0.
 * @param  phy    Driver instance; not used.
 * @param  reg    Register address; not used.
 * @param  value  Receives 0.
 * @return ::KSZ8081_OK.
 */
ksz8081_status_t ksz8081_read_reg(const ksz8081_t *phy, uint8_t reg, uint16_t *value)
{
  (void)phy;
  (void)reg;
  *value = 0U;
  return KSZ8081_OK;
}

/**
 * @brief  Stand-in for the HAL: handle of ETH1.
 * @param  None
 * @return A dummy handle.
 */
hal_eth_handle_t *mx_eth1_gethandle(void)
{
  static hal_eth_handle_t handle;

  return &handle;
}

/**
 * @brief  Stand-in for the HAL: MDIO read, not used by this test.
 * @param  heth      Handle; not used.
 * @param  phy_addr  PHY address; not used.
 * @param  reg       Register address; not used.
 * @param  value     Receives 0.
 * @return ::HAL_OK.
 */
hal_status_t HAL_ETH_MDIO_C22ReadData(hal_eth_handle_t *heth, uint32_t phy_addr, uint32_t reg, uint16_t *value)
{
  (void)heth;
  (void)phy_addr;
  (void)reg;
  *value = 0U;
  return HAL_OK;
}

/**
 * @brief  Stand-in for the HAL: MDIO write, not used by this test.
 * @param  heth      Handle; not used.
 * @param  phy_addr  PHY address; not used.
 * @param  reg       Register address; not used.
 * @param  value     Value; not used.
 * @return ::HAL_OK.
 */
hal_status_t HAL_ETH_MDIO_C22WriteData(hal_eth_handle_t *heth, uint32_t phy_addr, uint32_t reg, uint16_t value)
{
  (void)heth;
  (void)phy_addr;
  (void)reg;
  (void)value;
  return HAL_OK;
}

/**
 * @brief  Stand-in for the GPIO driver: record the link LED.
 * @param  signal  Signal.
 * @param  active  Level.
 * @return None
 */
void bsp_gpio_set(bsp_signal_t signal, bool active)
{
  if (signal == BSP_SIG_PHY_LINK_LED)
  {
    g_led = active;
  }
}

/**
 * @brief  Stand-in for the clock: simulated time.
 * @param  None
 * @return g_now.
 */
uint32_t bsp_millis(void)
{
  return g_now;
}

/**
 * @brief  Stand-in for the delay: no effect.
 * @param  ms  Time; not used.
 * @return None
 */
void bsp_delay_ms(uint32_t ms)
{
  (void)ms;
}

/**
 * @brief  Stand-in for the health flags: record the PHY flag.
 * @param  flag    Flag.
 * @param  active  State.
 * @return None
 */
void health_set(health_flag_t flag, bool active)
{
  if (flag == HEALTH_PHY)
  {
    g_phy_fault = active;
  }
}

/**
 * @brief  Stand-in for the event log: count the entries, keep the last text.
 * @param  level   Level; not used.
 * @param  format  printf-style format string, followed by its arguments.
 * @return None
 */
void syslog_write(syslog_level_t level, const char *format, ...)
{
  va_list args;

  (void)level;
  va_start(args, format);
  (void)vsnprintf(g_log, sizeof(g_log), format, args);
  va_end(args);
  g_logs++;
}

/**
 * @brief  Advance the simulated time by one period of the link monitor
 *         thread (100 ms) and read the link mode as the thread does.
 * @param  None
 * @return The link mode handed to the Ethernet interface.
 */
static mx_phy_link_mode_t poll(void)
{
  mx_phy_link_mode_t mode;

  g_now += 100U;
  phy1_get_link_mode(&mode);
  return mode;
}

/**
 * @brief  Set the simulated PHY state.
 * @param  up       Link up.
 * @param  speed    ::KSZ8081_SPEED_10 or ::KSZ8081_SPEED_100.
 * @param  full     Full duplex.
 * @return None
 */
static void phy_set(bool up, ksz8081_speed_t speed, bool full)
{
  g_phy.link_up = up;
  g_phy.speed = up ? speed : KSZ8081_SPEED_NONE;
  g_phy.full_duplex = up && full;
}

/**
 * @brief  Run the checks: link up at once, confirmed loss, ignored short
 *         interruption with its log entry and the limit of these entries,
 *         failed MDIO read, change of speed, link that never came up,
 *         status reporting and LED.
 * @param  None
 * @return Number of failed checks.
 */
int main(void)
{
  mx_phy_link_mode_t mode;
  uint32_t speed = 0U;
  bool full = false;
  int logs;

  (void)mx_phy1_init();

  /* No link from the start: reported down at once, nothing logged. */
  phy_set(false, KSZ8081_SPEED_NONE, false);
  mode = poll();
  CHECK("no link: reported down", (mode.status == MX_PHY_LINK_DOWN) && !g_led && (g_logs == 0));

  /* Link comes up: reported in the same poll, with speed and duplex. */
  phy_set(true, KSZ8081_SPEED_100, true);
  mode = poll();
  CHECK("link up: reported at once", (mode.status == MX_PHY_LINK_UP) && (mode.speed == MX_PHY_LINK_SPEED_100) &&
        (mode.duplex == MX_PHY_LINK_FULL_DUPLEX) && g_led);
  CHECK("link up: status for the other tasks",
        mx_phy1_link_state(&speed, &full) && (speed == 100U) && full);

  /* Cable pulled: still up for less than CFG_ETH_LINK_LOSS_CONFIRM_MS, then down. */
  phy_set(false, KSZ8081_SPEED_NONE, false);
  mode = poll();
  CHECK("loss: kept up in the first poll", (mode.status == MX_PHY_LINK_UP) && (mode.speed == MX_PHY_LINK_SPEED_100));
  mode = poll();
  CHECK("loss: kept up after 100 ms", mode.status == MX_PHY_LINK_UP);
  mode = poll();
  mode = poll();
  CHECK("loss: reported down after the confirmation time", (mode.status == MX_PHY_LINK_DOWN) && !g_led &&
        !mx_phy1_link_state(NULL, NULL));
  CHECK("loss: nothing logged by the PHY binding", g_logs == 0);

  /* Cable back. */
  phy_set(true, KSZ8081_SPEED_100, true);
  mode = poll();
  CHECK("return: reported at once", (mode.status == MX_PHY_LINK_UP) && g_led);

  /* Contact bounce: 200 ms down, never passed on, one log entry. */
  phy_set(false, KSZ8081_SPEED_NONE, false);
  (void)poll();
  mode = poll();
  CHECK("bounce: still up while down for 200 ms", mode.status == MX_PHY_LINK_UP);
  phy_set(true, KSZ8081_SPEED_100, true);
  mode = poll();
  CHECK("bounce: never reported down", (mode.status == MX_PHY_LINK_UP) && g_led);
  CHECK("bounce: logged", (g_logs == 1) && (strstr(g_log, "1 link interruption(s)") != NULL));

  /* Two more bounces within CFG_ETH_LINK_LOG_INTERVAL_MS: not logged; the
     next one after the interval is logged with the count of both. */
  logs = g_logs;
  for (int i = 0; i < 2; i++)
  {
    phy_set(false, KSZ8081_SPEED_NONE, false);
    (void)poll();
    phy_set(true, KSZ8081_SPEED_100, true);
    (void)poll();
  }
  CHECK("bounce: log entries limited", g_logs == logs);
  g_now += CFG_ETH_LINK_LOG_INTERVAL_MS;
  phy_set(false, KSZ8081_SPEED_NONE, false);
  (void)poll();
  phy_set(true, KSZ8081_SPEED_100, true);
  (void)poll();
  CHECK("bounce: next entry counts the ignored ones", (g_logs == logs + 1) &&
        (strstr(g_log, "3 link interruption(s)") != NULL));

  /* One failed MDIO read: health flag for that read, link kept. */
  g_answers = false;
  mode = poll();
  CHECK("MDIO failure: link kept, PHY flag set", (mode.status == MX_PHY_LINK_UP) && g_phy_fault);
  g_answers = true;
  mode = poll();
  CHECK("MDIO failure: flag cleared, link still up", (mode.status == MX_PHY_LINK_UP) && !g_phy_fault);

  /* A PHY that stops answering is reported down after the confirmation time. */
  g_answers = false;
  for (int i = 0; i < 4; i++)
  {
    mode = poll();
  }
  CHECK("MDIO lost: reported down", (mode.status == MX_PHY_LINK_DOWN) && g_phy_fault);
  g_answers = true;

  /* Change of speed and duplex while the link is up: reported at once. */
  phy_set(true, KSZ8081_SPEED_100, true);
  (void)poll();
  phy_set(true, KSZ8081_SPEED_10, false);
  mode = poll();
  CHECK("mode change: reported at once", (mode.status == MX_PHY_LINK_UP) && (mode.speed == MX_PHY_LINK_SPEED_10) &&
        (mode.duplex == MX_PHY_LINK_HALF_DUPLEX) && mx_phy1_link_state(&speed, &full) && (speed == 10U) && !full);

  /* Power-down of the interface clears the state. */
  (void)mx_phy1_deinit();
  CHECK("deinit: link reported down", !mx_phy1_link_state(NULL, NULL) && !g_led);

  printf("%d failed\n", fails);
  return fails;
}
