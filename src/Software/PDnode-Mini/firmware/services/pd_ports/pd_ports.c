/**
 * @file    pd_ports.c
 * @brief   USB-PD port manager: enable control, start-up behaviour, power
 *          profiles and status of the MPQ4242 source controllers.
 */

#include "pd_ports.h"

#include <stddef.h>
#include <stdio.h>
#include <string.h>

#include "CONFIG.h"
#include "bsp_i2c.h"
#include "bsp_system.h"
#include "calibration.h"
#include "health.h"
#include "mcp23017.h"
#include "power_mon.h"
#include "settings.h"
#include "syslog.h"
#include "tca9548a.h"
#include "FreeRTOS.h"
#include "semphr.h"

/** MCP23017 port B pins that drive enable inputs of managed ports. */
#define ENABLE_PIN_MASK  ((uint8_t)((1U << CFG_PD_PORT_COUNT) - 1U))

/** Working data of one port. Written by the power task, except for the
 *  request flags and, in pd_ports_set_enable(), output_on and on_since_ms;
 *  other tasks write under s_mutex. The members are single machine words. */
typedef struct
{
  bool     ready;           /**< The controller was identified and answers. */
  bool     output_on;       /**< Level last written to the enable output. */
  uint32_t on_since_ms;     /**< bsp_millis() when the enable output was driven high. */
  uint32_t image_ms;        /**< bsp_millis() of the last read-back of the PDO registers. */
  uint32_t failed_write_ms; /**< bsp_millis() of the last failed profile write. */
  bool     write_failed;    /**< A profile write failed and the error was logged. */
  bool     apply_request;   /**< Write the profile at the next poll, also when it matches. */
  bool     fresh_start;     /**< The controller (re)started and has not received the stored profile yet: it
                                 advertised its factory objects, and an attached sink negotiated with those. */
  bool     restart_request; /**< Restart of the controller requested. */
  bool     hard_reset_request; /**< USB PD hard reset to the device requested. */
  uint16_t caps_resends;    /**< Source capabilities sent again since the device attached without a contract. */
  uint32_t caps_ms;         /**< bsp_millis() when the source capabilities were last sent again. */
  bool     restart_active;  /**< The enable output is held low for a restart. */
  uint32_t restart_ms;      /**< bsp_millis() when the restart drove the output low. */
  bool     absence_logged;  /**< The missing controller was written to the log. */
  bool     clear_request;   /**< Clearing of the fault requested. */
  bool     protection_copy; /**< Copy of the protection settings from the controller requested. */
  uint8_t  protection_state; /**< State of the protection settings, ::pd_profile_state_t. */
  uint32_t protection_ms;   /**< bsp_millis() of the last check of the protection settings. */
  fault_recovery_t recovery; /**< Fault recovery of the port. */
  bool     ocp_off;         /**< The port was disabled by an over-current and not enabled since: keeps the
                                 pd_fault health flag set. */
  const char *fault_cause;  /**< Cause of the last fault the controller reported, NULL = none yet. */
  bool     attached;        /**< The sink was attached at the last successful poll. */
  uint32_t attach_ms;       /**< bsp_millis() when the sink attached. */
  uint32_t negotiate_ms;    /**< bsp_millis() when the sink attached or the last hard reset was sent: the start
                                 of the negotiation that caps_resend_step() waits for. */
  uint8_t  pdo_index;       /**< Selected object at the last successful poll. */
  uint8_t  previous_pdo;    /**< Selected object before the last change. */
  uint32_t change_ms;       /**< bsp_millis() of the last change of the selected object. */
  uint8_t  fault_polls;     /**< Successful polls in a row that read the fault bit. */
  uint8_t  logged_pdo;      /**< Selected object last written to the event log, 0 = none. */
  bool     line_drop_failed; /**< The last attempt to set PWR_CTL1.LINE_DROP_COMP failed and was logged. */
  bool     pps_failed;      /**< The last attempt to set CTL_SYS5.PPS_3A_5A failed and was logged. */
  bool     output_failed;   /**< The last output setting could not be applied; logged once. */
  uint32_t output_failed_ms; /**< bsp_millis() of the last failed output setting. */
  mpq4242_output_t output_failed_target; /**< Output setting that failed last. */
  bool     output_applied;  /**< output_applied_target was applied with GO_BIT since the controller answers. */
  mpq4242_output_t output_applied_target; /**< Output setting last applied with GO_BIT. */
  bool     output_taken;    /**< An output setting was applied since the first contract of the attached sink. */
  bool     output_check;    /**< PDO1 could not be set: VBUS decides at the next poll whether the sink restarted. */
  bool     output_engine;   /**< VOUT is left to the PD engine: PDO1 is the first contract (logged). */
  uint32_t logged_mw;       /**< Contract power last written to the event log. */
} port_work_t;

/** Result of one pass over all ports, for the health flags. */
typedef struct
{
  bool comm_fault;                         /**< An enabled controller does not answer. */
  bool fault;                              /**< A controller reports a fault or a port is held off. */
  bool profile_fault;                      /**< A profile or protection settings could not be written. */
  char comm_text[HEALTH_DETAIL_MAX];       /**< Cause of comm_fault. */
  char fault_text[HEALTH_DETAIL_MAX];      /**< Cause of fault. */
  char profile_text[HEALTH_DETAIL_MAX];    /**< Cause of profile_fault. */
} poll_summary_t;

/** Port states, protected by s_mutex. */
static pd_port_info_t s_ports[CFG_PD_PORT_COUNT];
/** Working data of the ports. */
static port_work_t s_work[CFG_PD_PORT_COUNT];
/** Profile mode in effect for each port (::pd_profile_mode_t). Taken from the
 *  settings at start and by pd_ports_profile_apply(); protected by s_mutex. */
static uint8_t s_active_mode[CFG_PD_PORT_COUNT];
/** Profile in effect for each port, in register form. Same rules as
 *  s_active_mode. */
static uint8_t s_active_profile[CFG_PD_PORT_COUNT][MPQ4242_PDO_IMAGE_BYTES];
/** Multiplexer input of each port's VBUS divider. */
static const uint8_t s_vbus_mux_channel[CFG_PD_PORT_MAX] = CFG_MUX_CH_PD_VBUS;
/** true when expander and switch are usable. */
static bool s_hardware_ok;
/** bsp_millis() of the last attempt to bring expander and switch back. */
static uint32_t s_hardware_retry_ms;
/** Mutex protecting s_ports and the request flags, statically allocated. */
static StaticSemaphore_t s_mutex_storage;
static SemaphoreHandle_t s_mutex;

/**
 * @brief  Take the I2C bus and connect it to the controller of one port.
 *
 * The bus stays locked until port_close(), so no other task can select a
 * different channel during the transfers that follow. When the switch does
 * not accept the selection it is reset once and the selection is repeated.
 *
 * @param  index  Port index 0..CFG_PD_PORT_COUNT-1.
 * @return true when the channel is connected; the bus is then locked. false
 *         when the bus or the switch is not available; the bus is not locked.
 */
static bool port_open(uint8_t index)
{
  uint8_t channel_mask = (uint8_t)(1U << index);

  if (!bsp_i2c_lock())
  {
    return false;
  }
  if (tca9548a_select(channel_mask))
  {
    return true;
  }
  tca9548a_reset();
  if (tca9548a_select(channel_mask))
  {
    return true;
  }
  bsp_i2c_unlock();
  return false;
}

/**
 * @brief  Disconnect all channels of the switch and release the I2C bus.
 * @param  None
 * @return None
 */
static void port_close(void)
{
  (void)tca9548a_select(0U);
  bsp_i2c_unlock();
}

/**
 * @brief  Enable state of a port at start-up, from its start-up behaviour
 *         and the state it was last switched to.
 * @param  settings  Configuration.
 * @param  index     Port index.
 * @return true when the port starts enabled.
 */
static bool startup_state(const settings_t *settings, uint8_t index)
{
  switch (settings->pd_startup[index])
  {
    case PORT_STARTUP_OFF:
      return false;
    case PORT_STARTUP_ON:
      return true;
    default:
      return ((settings->pd_enable_mask >> index) & 1U) != 0U;
  }
}

/**
 * @brief  Initialise expander and switch and drive the enable outputs to the
 *         requested states.
 *
 * Port A: multiplexer select lines as outputs, multiplexer disabled. Port B:
 * enable outputs of the managed ports. The expander keeps its latches over an
 * MCU restart, so ports that stay on are not interrupted.
 *
 * @param  enable_mask  Requested enable states, bit0 = port 1.
 * @return true when both devices answered.
 */
static bool hardware_start(uint8_t enable_mask)
{
  return mcp23017_init(CFG_MCP_GPA_OUTPUT_MASK, (uint8_t)(1U << CFG_MCP_GPA_MUX_NEN_BIT), ENABLE_PIN_MASK,
                       enable_mask) &&
         tca9548a_init();
}

/**
 * @brief  Record that expander or switch stopped answering: set the health
 *         flag, mark all controllers as not reachable and write a log entry.
 * @param  None
 * @return None
 */
static void hardware_lost(void)
{
  s_hardware_ok = false;
  s_hardware_retry_ms = bsp_millis();
  health_set(HEALTH_EXPANDER, true);

  (void)xSemaphoreTake(s_mutex, portMAX_DELAY);
  for (uint8_t i = 0U; i < CFG_PD_PORT_COUNT; i++)
  {
    s_ports[i].comm_ok = false;
    s_ports[i].output_valid = false;
    s_ports[i].advertised_valid = false;
    s_ports[i].contract.valid = false;
    s_ports[i].vbus_valid = false;
    s_work[i].ready = false;
  }
  (void)xSemaphoreGive(s_mutex);
  syslog_write(SYSLOG_ERROR, "PD: port expander or I2C switch does not answer");
}

/**
 * @brief  Try to bring expander and switch back after they stopped
 *         answering. The enable outputs are driven to the requested states
 *         again. Attempts are spaced by CFG_PD_HW_RETRY_MS.
 * @param  now  bsp_millis().
 * @return None
 */
static void hardware_recover(uint32_t now)
{
  uint8_t enable_mask = 0U;

  if ((now - s_hardware_retry_ms) < CFG_PD_HW_RETRY_MS)
  {
    return;
  }
  s_hardware_retry_ms = now;

  (void)xSemaphoreTake(s_mutex, portMAX_DELAY);
  for (uint8_t i = 0U; i < CFG_PD_PORT_COUNT; i++)
  {
    if (s_ports[i].enabled && !s_work[i].restart_active)
    {
      enable_mask |= (uint8_t)(1U << i);
    }
  }
  (void)xSemaphoreGive(s_mutex);

  tca9548a_reset();
  if (hardware_start(enable_mask))
  {
    for (uint8_t i = 0U; i < CFG_PD_PORT_COUNT; i++)
    {
      s_work[i].output_on = ((enable_mask >> i) & 1U) != 0U;
      s_work[i].on_since_ms = now;
    }
    s_hardware_ok = true;
    health_set(HEALTH_EXPANDER, false);
    syslog_write(SYSLOG_INFO, "PD: port expander and I2C switch answer again");
  }
}

/**
 * @brief  Drive the enable output of one port and remember the level.
 * @param  index  Port index.
 * @param  on     true = enable input of the controller high.
 * @param  now    bsp_millis().
 * @return true when the expander accepted the write.
 */
static bool output_write(uint8_t index, bool on, uint32_t now)
{
  uint8_t bit = (uint8_t)(1U << index);

  if (!mcp23017_write(MCP23017_PORT_B, bit, on ? bit : 0U))
  {
    return false;
  }
  if (on && !s_work[index].output_on)
  {
    s_work[index].on_since_ms = now;
  }
  s_work[index].output_on = on;
  return true;
}

/**
 * @brief  Write a log entry when the fault recovery of a port changed its
 *         state.
 * @param  index    Port index.
 * @param  before   State before the poll, ::fault_recovery_state_t.
 * @param  delay_s  Retry delay in s.
 * @return None
 */
static void recovery_log(uint8_t index, uint8_t before, uint16_t delay_s)
{
  const fault_recovery_t *recovery = &s_work[index].recovery;
  unsigned port = (unsigned)index + 1U;

  if (recovery->state == before)
  {
    return;
  }
  switch (recovery->state)
  {
    case FAULT_RECOVERY_WAITING:
      syslog_write(SYSLOG_WARNING, "PD port %u: fault, output off, retry %u in %u s", port,
                   (unsigned)recovery->retries + 1U, (unsigned)delay_s);
      break;
    case FAULT_RECOVERY_LATCHED:
      syslog_write(SYSLOG_ERROR, "PD port %u: fault, output off until the fault is cleared", port);
      break;
    default:
      syslog_write(SYSLOG_INFO, "PD port %u: output on again after a fault, retry %u", port,
                   (unsigned)recovery->retries);
      break;
  }
}

/**
 * @brief  Run the restart sequence of one port: enable output low for
 *         CFG_PD_RESTART_OFF_MS, then back to the requested state.
 * @param  index      Port index.
 * @param  requested  Requested enable state of the port.
 * @param  now        bsp_millis().
 * @return None
 */
static void restart_step(uint8_t index, bool requested, uint32_t now)
{
  port_work_t *work = &s_work[index];
  bool start;

  (void)xSemaphoreTake(s_mutex, portMAX_DELAY);
  start = work->restart_request;
  work->restart_request = false;
  (void)xSemaphoreGive(s_mutex);

  if (start && !work->restart_active)
  {
    if (output_write(index, false, now))
    {
      work->restart_active = true;
      work->restart_ms = now;
      work->ready = false;
      syslog_write(SYSLOG_INFO, "PD port %u: controller restart", (unsigned)(index + 1U));
    }
  }
  else if (work->restart_active && ((now - work->restart_ms) >= CFG_PD_RESTART_OFF_MS))
  {
    if (output_write(index, requested, now))
    {
      work->restart_active = false;
    }
  }
  else
  {
    /* No restart in progress, or the off time has not elapsed. */
  }
}

/**
 * @brief  Send a requested USB PD hard reset to the device on a port. The
 *         bus must be open on the port and the controller must answer.
 * @param  index  Port index.
 * @return None
 */
static void hard_reset_step(uint8_t index)
{
  port_work_t *work = &s_work[index];
  bool start;

  (void)xSemaphoreTake(s_mutex, portMAX_DELAY);
  start = work->hard_reset_request;
  work->hard_reset_request = false;
  (void)xSemaphoreGive(s_mutex);

  if (start)
  {
    bool ok = mpq4242_send_hard_reset();

    if (ok)
    {
      work->negotiate_ms = bsp_millis();
    }
    syslog_write(ok ? SYSLOG_INFO : SYSLOG_ERROR, "PD port %u: hard reset %s", (unsigned)(index + 1U),
                 ok ? "sent" : "could not be sent");
  }
}

/**
 * @brief  Keep offering the source capabilities to a device that is attached
 *         without a contract. The MPQ4242 sends them for about 2.6 s after
 *         attachment and then stops; USB PD allows up to 50 messages 100 to
 *         200 ms apart, and some sinks (Raspberry Pi 5: after about 5.2 s)
 *         answer later. From CFG_PD_CAPS_RESEND_START_MS after attachment,
 *         when the controller has stopped, the capabilities are sent again
 *         every CFG_PD_CAPS_RESEND_PERIOD_MS until a contract exists, at most
 *         until CFG_PD_CAPS_RESEND_WINDOW_MS after attachment. The bus must be
 *         open on the port.
 * @param  index   Port index.
 * @param  status  Status read in this poll.
 * @param  now     bsp_millis().
 * @return None
 */
static void caps_resend_step(uint8_t index, const mpq4242_status_t *status, uint32_t now)
{
  port_work_t *work = &s_work[index];
  /* work->attached and work->negotiate_ms are updated after this step for a
     new attachment. After a hard reset the sink negotiates from the start. */
  uint32_t attached_for = work->attached ? (now - work->negotiate_ms) : 0U;

  if (!status->attached || (status->pdo_index != 0U) || (attached_for >= CFG_PD_CAPS_RESEND_WINDOW_MS))
  {
    if ((work->caps_resends != 0U) && status->attached)
    {
      syslog_write(SYSLOG_INFO, "PD port %u: %s after %u repeated offers", (unsigned)(index + 1U),
                   (status->pdo_index != 0U) ? "contract" : "no contract", (unsigned)work->caps_resends);
    }
    work->caps_resends = 0U;
    return;
  }
  /* The controller sends its own offers first; a device that negotiates in
     that time is never interrupted. */
  if ((attached_for < CFG_PD_CAPS_RESEND_START_MS) ||
      ((work->caps_resends != 0U) && ((now - work->caps_ms) < CFG_PD_CAPS_RESEND_PERIOD_MS)))
  {
    return;
  }
  if (mpq4242_send_source_capabilities())
  {
    work->caps_ms = now;
    if (work->caps_resends < UINT16_MAX)
    {
      work->caps_resends++;
    }
  }
}

/**
 * @brief  Keep the power data objects of a controller in line with the
 *         configuration of its port. The bus must be open on the port.
 *
 * Factory mode: nothing is written. Custom mode: the profile in effect is
 * written when the registers differ from it or when an application was
 * requested, followed by the command to send the source capabilities again.
 * After a failed attempt the next one waits CFG_PD_PROFILE_RETRY_MS.
 *
 * With CFG_PD_OUTPUT_I2C_CONTROL the MCU sets VOUT and cannot follow a PPS
 * voltage: APDOs are switched off in both modes. In custom mode they are
 * left out of the profile that is written; in factory mode the enable bits
 * of the APDOs the controller advertises are cleared and the other objects
 * are kept.
 *
 * The first write after the controller started is different when a sink is
 * attached. The controller starts with its factory objects (45 W), and a
 * sink that is already plugged in negotiates with those within a few hundred
 * milliseconds, before the first poll can write the stored profile. Sending
 * the capabilities again is not enough for every sink: some keep the
 * contract they chose (observed: a 20 V 5 A decoy stays at PDO1 5 V). That
 * write is therefore followed by a USB PD hard reset, so the sink negotiates
 * again from the start with the stored objects. Its supply drops for a moment,
 * less than a second after it was switched on. Later writes (an application
 * of a changed profile) only send the capabilities again.
 *
 * @param  index       Port index.
 * @param  now         bsp_millis().
 * @param  attached    A sink is attached (status read in this poll).
 * @param  advertised  Registers 00h..15h read from the controller; updated
 *                     when the profile was written.
 * @param  writes      Incremented when the profile was written.
 * @return ::pd_profile_state_t of the port.
 */
static uint8_t profile_step(uint8_t index, uint32_t now, bool attached, uint8_t *advertised, uint32_t *writes)
{
  port_work_t *work = &s_work[index];
  uint8_t profile[MPQ4242_PDO_IMAGE_BYTES];
  uint8_t pdo1_code = 0U;
  bool custom;
  bool requested;
  bool renegotiate;

  (void)xSemaphoreTake(s_mutex, portMAX_DELAY);
  custom = s_active_mode[index] == (uint8_t)PD_PROFILE_MODE_CUSTOM;
  (void)memcpy(profile, s_active_profile[index], sizeof(profile));
  requested = work->apply_request;
  work->apply_request = false;
  (void)xSemaphoreGive(s_mutex);

  if (!custom)
  {
    if ((CFG_PD_OUTPUT_I2C_CONTROL == 0U) || !mpq4242_pdo_image_has_pps(advertised))
    {
      work->write_failed = false;
      work->fresh_start = false;
      return (uint8_t)PD_PROFILE_STATE_FACTORY;
    }
    /* Factory objects without the APDOs. */
    (void)memcpy(profile, advertised, sizeof(profile));
    mpq4242_pdo_image_disable_pps(profile);
    requested = false;
  }
  else if (CFG_PD_OUTPUT_I2C_CONTROL != 0U)
  {
    mpq4242_pdo_image_disable_pps(profile);
  }
  else
  {
    /* The profile is written as stored. */
  }
  if (!custom)
  {
    pdo1_code = CFG_PD_PDO1_VOLTAGE_CODE;
  }
  else if (!mpq4242_get_pdo1_voltage(&pdo1_code))
  {
    pdo1_code = UINT8_MAX;
  }
  if (mpq4242_pdo_image_equal(advertised, profile) && (pdo1_code == CFG_PD_PDO1_VOLTAGE_CODE) && !requested)
  {
    /* The controller already holds the profile (it kept running, for
       example over a restart of the MCU): the sink negotiated with it. */
    work->write_failed = false;
    work->fresh_start = false;
    return (uint8_t)PD_PROFILE_STATE_APPLIED;
  }
  /* A restart can restore factory PDOs immediately after a successful write. */
  if (!requested && work->write_failed && ((now - work->failed_write_ms) < CFG_PD_PROFILE_RETRY_MS))
  {
    return (uint8_t)PD_PROFILE_STATE_FAILED;
  }

  /* Without a sink only the objects are written: the controller offers them
     when a sink attaches. */
  renegotiate = work->fresh_start && attached;
  if (mpq4242_write_pdo_image(profile) && (!custom || mpq4242_set_pdo1_voltage(CFG_PD_PDO1_VOLTAGE_CODE)) &&
      (!attached || (renegotiate ? mpq4242_send_hard_reset() : mpq4242_send_source_capabilities())) &&
      mpq4242_read_pdo_image(advertised))
  {
    (*writes)++;
    work->write_failed = false;
    work->fresh_start = false;
    if (renegotiate)
    {
      work->negotiate_ms = now;
    }
    if (custom)
    {
      syslog_write(SYSLOG_INFO, "PD port %u: power profile written (%lu mW max, PDO1 %lu mV)%s",
                   (unsigned)(index + 1U), (unsigned long)mpq4242_pdo_image_max_power_mw(profile),
                   (unsigned long)(5000U + (50U * CFG_PD_PDO1_VOLTAGE_CODE)),
                   renegotiate ? ", hard reset: the device negotiates again" : "");
      return (uint8_t)PD_PROFILE_STATE_APPLIED;
    }
    syslog_write(SYSLOG_INFO, "PD port %u: PPS objects of the factory profile switched off%s", (unsigned)(index + 1U),
                 renegotiate ? ", hard reset: the device negotiates again" : "");
    return (uint8_t)PD_PROFILE_STATE_FACTORY;
  }
  work->failed_write_ms = now;
  if (!work->write_failed)
  {
    work->write_failed = true;
    syslog_write(SYSLOG_ERROR, "PD port %u: power profile could not be written", (unsigned)(index + 1U));
  }
  return (uint8_t)PD_PROFILE_STATE_FAILED;
}

/**
 * @brief  Keep CTL_SYS5.PPS_3A_5A of a controller in line with the objects it
 *         advertises: set when an enabled APDO exceeds 3 A, so that the
 *         controller keeps up to 5 A for PPS after power reduction (with a
 *         5 A cable). Checked whenever the PDO registers were read or written.
 *         The register is volatile. The bus must be open on the port. Not
 *         touched while the firmware sets the output (CFG_PD_OUTPUT_I2C_CONTROL
 *         = 1): no APDO is advertised then.
 * @param  index       Port index.
 * @param  advertised  Registers 00h..15h of the controller.
 * @param  image_read  advertised was read or written in this poll.
 * @return false while PPS_3A_5A could not be set.
 */
static bool pps_step(uint8_t index, const uint8_t *advertised, bool image_read)
{
  port_work_t *work = &s_work[index];
  unsigned port = (unsigned)index + 1U;
  bool pps_5a;
  bool written = false;

  if (CFG_PD_OUTPUT_I2C_CONTROL != 0U)
  {
    return true;
  }
  if (!image_read)
  {
    return !work->pps_failed;
  }
  pps_5a = mpq4242_pps_5a_required(advertised);
  if (!mpq4242_set_pps_5a(pps_5a, &written))
  {
    if (!work->pps_failed)
    {
      work->pps_failed = true;
      syslog_write(SYSLOG_ERROR, "PD port %u: PPS_3A_5A could not be set", port);
    }
    return false;
  }
  work->pps_failed = false;
  if (written)
  {
    syslog_write(SYSLOG_INFO, "PD port %u: PPS current after power reduction up to %s", port, pps_5a ? "5 A" : "3 A");
  }
  return true;
}

/**
 * @brief  Keep the line drop compensation of a controller at
 *         CFG_PD_LINE_DROP_COMP. Checked whenever the PDO registers were read:
 *         at the first contact and every CFG_PD_PROFILE_CHECK_MS. The register
 *         is volatile. The bus must be open on the port.
 * @param  index       Port index.
 * @param  image_read  The PDO registers were read in this poll.
 * @return false while the compensation could not be set.
 */
static bool line_drop_step(uint8_t index, bool image_read)
{
  port_work_t *work = &s_work[index];
  unsigned port = (unsigned)index + 1U;
  bool written = false;

  if (!image_read)
  {
    return !work->line_drop_failed;
  }
  if (!mpq4242_set_line_drop((uint8_t)CFG_PD_LINE_DROP_COMP, &written))
  {
    if (!work->line_drop_failed)
    {
      work->line_drop_failed = true;
      syslog_write(SYSLOG_ERROR, "PD port %u: line drop compensation could not be set", port);
    }
    return false;
  }
  work->line_drop_failed = false;
  if (written)
  {
    syslog_write(SYSLOG_INFO, "PD port %u: line drop compensation %u mV at 3 A", port,
                 150U * (unsigned)CFG_PD_LINE_DROP_COMP);
  }
  return true;
}

/**
 * @brief  Current limit in effect for an IOUT_LIM setting: the setting is
 *         scaled for RSENS (CFG_MPQ4242_RSENS_UOHM, OTP), the board has
 *         CFG_PD_SHUNT_UOHM.
 * @param  iout_lim_ma  IOUT_LIM in mA as the register states it.
 * @return Current limit in effect in mA.
 */
uint32_t pd_ports_limit_in_effect_ma(uint32_t iout_lim_ma)
{
  return (uint32_t)(((uint64_t)iout_lim_ma * CFG_MPQ4242_RSENS_UOHM) / CFG_PD_SHUNT_UOHM);
}

/**
 * @brief  Keep output voltage and constant-current limit of a controller at
 *         the selected fixed PDO (CFG_PD_OUTPUT_I2C_CONTROL). The bus must be
 *         open on the port.
 *
 * The target follows mpq4242_output_target(): voltage of the selected PDO and
 * its effective advertised current (after cable rating and power reduction).
 * Without a contract (no sink, a sink that has not negotiated yet, or one that
 * uses QC or FCP instead of USB PD) no setting is written and I2C_CTL_VOUT_EN
 * is cleared: while it is set the controller acknowledges a QC or FCP request
 * but does not change VBUS (measured on the board, 2026-12-21).
 *
 * Control is taken at the first contract with another object than PDO1. When
 * PDO1 is the first contract, the controller does not complete a GO_BIT
 * (observed on the board: GO_BIT stays set at 5150 mV and at every setting
 * after it until the sink is removed), and with I2C_CTL_VOUT_EN set the PD
 * engine does not change VOUT either: the output stays at 5.1 V. VOUT is
 * therefore left to the PD engine, I2C_CTL_VOUT_EN is cleared when it is
 * still set from an earlier sink, and the engine makes the first change of
 * the voltage. Once a setting was applied, PDO1 is set like any other object.
 *
 * A sink can restart with PDO1 between two polls (a short interruption of the
 * connection, a hard reset); PDO1 then is a first contract again although no
 * poll read "no contract", and setting it fails. When PDO1 could not be set,
 * the next poll therefore looks at the measured VBUS: up to
 * CFG_PD_PDO1_VBUS_MAX_MV the sink restarted and VOUT is left to the PD
 * engine, above it the failure is reported.
 *
 * VOUT_H/VOUT_L, IOUT_LIM and CTL_SYS2 are read with every status poll; when
 * the target is not the setting last applied with GO_BIT, or the registers differ from it,
 * or I2C_CTL_VOUT_EN is not set, mpq4242_set_output() writes them, applies
 * them with GO_BIT and leaves I2C_CTL_VOUT_EN set. Registers that hold the
 * target are not taken as applied: the controller changes VOUT_H/VOUT_L and
 * IOUT_LIM itself during a negotiation, and only GO_BIT changes the output. A setting
 * that could not be applied is tried again after CFG_PD_OUTPUT_RETRY_MS, a
 * different one at once.
 *
 * Control is taken only while the controller advertises no APDO, so that no
 * PPS contract can exist (see profile_step()). A PPS contract leaves the
 * output as it is.
 *
 * @param  index       Port index.
 * @param  now         bsp_millis().
 * @param  status      Status read in this poll.
 * @param  advertised  Registers 00h..15h of the controller, NULL when not known.
 * @return ::pd_output_state_t of the port.
 */
static uint8_t output_step(uint8_t index, uint32_t now, const mpq4242_status_t *status, const uint8_t *advertised)
{
  port_work_t *work = &s_work[index];
  unsigned port = (unsigned)index + 1U;
  mpq4242_output_t target;
  uint8_t pdo1_code = 0U;
  uint32_t limit_ma;

  if (CFG_PD_OUTPUT_I2C_CONTROL == 0U)
  {
    return (uint8_t)PD_OUTPUT_STATE_ENGINE;
  }
  if (status->pdo_index == 0U)
  {
    /* No contract: the controller sets VOUT, also for QC and FCP. The next
       contract is applied with GO_BIT even when the registers already hold it. */
    work->output_applied = false;
    work->output_failed = false;
    work->output_taken = false;
    work->output_check = false;
    work->output_engine = false;
    if (status->vout_i2c_control && !mpq4242_release_output())
    {
      return (uint8_t)PD_OUTPUT_STATE_FAILED;
    }
    return (uint8_t)PD_OUTPUT_STATE_PENDING;
  }
  if (work->output_check && (status->pdo_index == 1U) && s_ports[index].vbus_valid &&
      (s_ports[index].vbus_mv <= CFG_PD_PDO1_VBUS_MAX_MV))
  {
    /* VBUS is at 5 V although PDO1 could not be set: the sink restarted. */
    work->output_taken = false;
  }
  if ((status->pdo_index == 1U) && !work->output_taken)
  {
    /* PDO1 is the first contract: the PD engine keeps VOUT. */
    work->output_check = false;
    if (status->vout_i2c_control && !mpq4242_release_output())
    {
      return (uint8_t)PD_OUTPUT_STATE_FAILED;
    }
    work->output_failed = false;
    if (!work->output_engine)
    {
      work->output_engine = true;
      syslog_write(SYSLOG_INFO, "PD port %u: first contract PDO1, VOUT left to the controller", port);
    }
    return (uint8_t)PD_OUTPUT_STATE_ENGINE;
  }
  if ((advertised == NULL) || mpq4242_pdo_image_has_pps(advertised) ||
      ((status->pdo_index == 1U) && !mpq4242_get_pdo1_voltage(&pdo1_code)) ||
      !mpq4242_output_target(status, advertised, pdo1_code, &target))
  {
    /* PPS objects not switched off yet, PPS contract, or the registers do not
       describe the selected PDO yet. */
    return (uint8_t)(work->output_failed ? PD_OUTPUT_STATE_FAILED : PD_OUTPUT_STATE_PENDING);
  }
  target.vout_mv -= (target.vout_mv - MPQ4242_VOUT_OFFSET_MV) % MPQ4242_VOUT_STEP_MV;
  /* IOUT_LIM is scaled for RSENS (OTP); with the shunt of the board the
     converter limits at IOUT_LIM x RSENS / shunt. The register therefore gets
     the limit x shunt / RSENS, rounded down so that the limit in effect does
     not exceed the advertised current. */
  target.limit_ma = (uint32_t)(((uint64_t)target.limit_ma * CFG_PD_SHUNT_UOHM) / CFG_MPQ4242_RSENS_UOHM);
  target.limit_ma -= target.limit_ma % MPQ4242_IOUT_LIM_STEP_MA;
  if (target.limit_ma < MPQ4242_IOUT_LIM_MIN_MA)
  {
    target.limit_ma = MPQ4242_IOUT_LIM_MIN_MA;
  }
  if (target.limit_ma > MPQ4242_IOUT_LIM_MAX_MA)
  {
    target.limit_ma = MPQ4242_IOUT_LIM_MAX_MA;
  }
  limit_ma = pd_ports_limit_in_effect_ma(target.limit_ma);
  if (work->output_applied && (work->output_applied_target.vout_mv == target.vout_mv) &&
      (work->output_applied_target.limit_ma == target.limit_ma) && status->vout_i2c_control &&
      (status->vout_register_mv == target.vout_mv) && (status->iout_limit_ma == target.limit_ma))
  {
    work->output_failed = false;
    return (uint8_t)PD_OUTPUT_STATE_APPLIED;
  }
  if (work->output_failed && (work->output_failed_target.vout_mv == target.vout_mv) &&
      (work->output_failed_target.limit_ma == target.limit_ma) &&
      ((now - work->output_failed_ms) < CFG_PD_OUTPUT_RETRY_MS))
  {
    return (uint8_t)PD_OUTPUT_STATE_FAILED;
  }

  work->output_applied = false;
  if (!mpq4242_set_output(&target))
  {
    if ((status->pdo_index == 1U) && !work->output_check && !work->output_failed)
    {
      work->output_check = true;
      return (uint8_t)PD_OUTPUT_STATE_PENDING;
    }
    /* Logged once per setting; a retry of the same setting is not logged. */
    if (!work->output_failed || (work->output_failed_target.vout_mv != target.vout_mv) ||
        (work->output_failed_target.limit_ma != target.limit_ma))
    {
      uint8_t value = 0U;
      bool valid = false;
      const char *step = mpq4242_output_error(&value, &valid);

      if (valid)
      {
        syslog_write(SYSLOG_ERROR, "PD port %u: output %lu mV / %lu mA failed: %s %02Xh", port,
                     (unsigned long)target.vout_mv, (unsigned long)limit_ma, step, (unsigned)value);
      }
      else
      {
        syslog_write(SYSLOG_ERROR, "PD port %u: output %lu mV / %lu mA failed: %s", port,
                     (unsigned long)target.vout_mv, (unsigned long)limit_ma, step);
      }
    }
    work->output_failed = true;
    work->output_failed_ms = now;
    work->output_failed_target = target;
    return (uint8_t)PD_OUTPUT_STATE_FAILED;
  }
  work->output_failed = false;
  work->output_check = false;
  work->output_applied = true;
  work->output_taken = true;
  work->output_engine = false;
  work->output_applied_target = target;
  syslog_write(SYSLOG_INFO, "PD port %u: output %lu mV / %lu mA (PDO%u)%s", port, (unsigned long)target.vout_mv,
               (unsigned long)limit_ma, (unsigned)status->pdo_index,
               status->vout_i2c_control ? "" : ", VOUT control taken over");
  return (uint8_t)PD_OUTPUT_STATE_APPLIED;
}

/**
 * @brief  Keep the protection settings of one port. In stored mode the
 *         settings are compared with the controller every
 *         CFG_PD_PROFILE_CHECK_MS and written where they differ. The port is
 *         open and the controller answers.
 * @param  index  Port index.
 * @param  now    bsp_millis().
 * @return State of the protection settings, ::pd_profile_state_t.
 */
static uint8_t protection_step(uint8_t index, uint32_t now)
{
  port_work_t *work = &s_work[index];
  uint8_t codes[MPQ4242_PROTECTION_COUNT];
  const settings_t *settings;
  settings_t *edit;
  unsigned port = (unsigned)index + 1U;
  bool written = false;
  bool stored;
  bool copy;
  bool ok;

  (void)xSemaphoreTake(s_mutex, portMAX_DELAY);
  copy = work->protection_copy;
  work->protection_copy = false;
  (void)xSemaphoreGive(s_mutex);

  if (copy)
  {
    if (mpq4242_read_protection(codes))
    {
      edit = settings_edit();
      (void)memcpy(edit->pd_protection[index], codes, sizeof(codes));
      settings_unlock(true);
      syslog_write(SYSLOG_INFO, "PD port %u: protection settings copied from the controller", port);
    }
    else
    {
      syslog_write(SYSLOG_WARNING, "PD port %u: protection settings could not be read", port);
    }
  }
  else if ((now - work->protection_ms) < CFG_PD_PROFILE_CHECK_MS)
  {
    return work->protection_state;
  }
  else
  {
    /* Time for the next check. */
  }
  work->protection_ms = now;

  settings = settings_lock();
  stored = (settings->pd_protection_mode[index] != 0U);
  (void)memcpy(codes, settings->pd_protection[index], sizeof(codes));
  settings_unlock(false);
  if (!stored)
  {
    work->protection_state = (uint8_t)PD_PROFILE_STATE_FACTORY;
    return work->protection_state;
  }

  ok = mpq4242_write_protection(codes, &written);
  if (ok && written)
  {
    syslog_write(SYSLOG_INFO, "PD port %u: protection settings written", port);
  }
  if (!ok && (work->protection_state != (uint8_t)PD_PROFILE_STATE_FAILED))
  {
    syslog_write(SYSLOG_ERROR, "PD port %u: protection settings could not be written", port);
  }
  work->protection_state = (uint8_t)(ok ? PD_PROFILE_STATE_APPLIED : PD_PROFILE_STATE_FAILED);
  return work->protection_state;
}

/**
 * @brief  Append the cause of one port to a health flag cause text, for
 *         example "PD-Port2 over-current".
 * @param  text   Cause text of HEALTH_DETAIL_MAX bytes; extended, cut when full.
 * @param  index  Port index.
 * @param  cause  Cause of the port.
 * @return None
 */
static void detail_append(char *text, uint8_t index, const char *cause)
{
  size_t used = strlen(text);

  if (used < (HEALTH_DETAIL_MAX - 1U))
  {
    (void)snprintf(&text[used], HEALTH_DETAIL_MAX - used, "%sPD-Port%u %s", (used > 0U) ? "; " : "",
                   (unsigned)(index + 1U), cause);
  }
}

/**
 * @brief  Cause of a fault the controller reports, from the status bits that
 *         were read together with STATUS1.FAULT. STATUS1.FAULT itself only
 *         says that one of OCP, OTP or a pin short to the supply occurred;
 *         STATUS1.CC_CV says that the output was in its constant-current
 *         limit at some time since the last read, which a capacitive sink
 *         also causes for a moment. Neither proves an over-current.
 * @param  status  Status with the fault bit set.
 * @return Constant text.
 */
static const char *fault_cause(const mpq4242_status_t *status)
{
  if (status->short_vbatt)
  {
    return "pin shorted to supply";
  }
  if (status->ntc_event || status->otw2)
  {
    return "FAULT while hot";
  }
  if (status->current_limit)
  {
    return "FAULT, CC limit seen";
  }
  return "FAULT, no cause bit";
}

/**
 * @brief  Decide whether a poll read an over-current: STATUS1.FAULT with
 *         STATUS1.CC_CV, the converter was in its current limit. The port is
 *         then disabled at this poll, so that the sink does not get the
 *         supply back after the hard reset of the controller.
 * @param  status  Status read in this poll.
 * @return true for an over-current.
 */
static bool over_current(const mpq4242_status_t *status)
{
  return status->fault && status->current_limit;
}

/**
 * @brief  Decide whether a fault other than an over-current switches the
 *         output of a port off through the fault recovery: after
 *         CFG_PD_FAULT_CONFIRM_POLLS polls in a row.
 * @param  status  Status read in this poll.
 * @param  polls   Polls in a row that read STATUS1.FAULT, this one included.
 * @return true when the output is to be switched off.
 */
static bool fault_trip(const mpq4242_status_t *status, uint8_t polls)
{
  return status->fault && !status->current_limit && (polls >= CFG_PD_FAULT_CONFIRM_POLLS);
}

/**
 * @brief  Describe when a fault was reported.
 * @param  fault  Recorded fault.
 * @param  text   Receives the text.
 * @param  size   Size of the buffer.
 * @return None
 */
void pd_ports_fault_phase_text(const pd_fault_snapshot_t *fault, char *text, size_t size)
{
  switch (fault->phase)
  {
    case PD_FAULT_PHASE_ATTACH:
      (void)snprintf(text, size, "attach +%lums, no contract", (unsigned long)fault->attach_ms);
      break;
    case PD_FAULT_PHASE_NEGOTIATION:
      (void)snprintf(text, size, "negotiation, attach +%lums", (unsigned long)fault->attach_ms);
      break;
    case PD_FAULT_PHASE_TRANSITION:
      (void)snprintf(text, size, "PDO%u>PDO%u +%lums", (unsigned)fault->previous_pdo, (unsigned)fault->pdo_index,
                     (unsigned long)fault->change_ms);
      break;
    case PD_FAULT_PHASE_CONTRACT:
      (void)snprintf(text, size, "contract PDO%u +%lums", (unsigned)fault->pdo_index, (unsigned long)fault->change_ms);
      break;
    default:
      (void)snprintf(text, size, "no sink, on +%lums", (unsigned long)fault->enable_ms);
      break;
  }
}

/**
 * @brief  Record the state of a port in the poll that read STATUS1.FAULT,
 *         before the firmware reacts to it. VBUS is added by the caller after
 *         its measurement.
 * @param  work    Working data of the port, already updated with this poll.
 * @param  port    State of the port; still holds the status of the previous
 *                 poll. Receives the record.
 * @param  status  Status read in this poll.
 * @param  now     bsp_millis().
 * @return None
 */
static void fault_capture(const port_work_t *work, pd_port_info_t *port, const mpq4242_status_t *status, uint32_t now)
{
  pd_fault_snapshot_t *fault = &port->last_fault;

  fault->valid = true;
  (void)memcpy(fault->status, status->raw, sizeof(fault->status));
  fault->previous[0] = port->comm_ok ? port->status.raw[0] : 0U;
  fault->previous[1] = port->comm_ok ? port->status.raw[1] : 0U;
  fault->pdo_index = status->pdo_index;
  fault->previous_pdo = work->previous_pdo;
  fault->enable_ms = now - work->on_since_ms;
  fault->attach_ms = status->attached ? (now - work->attach_ms) : 0U;
  fault->change_ms = now - work->change_ms;
  fault->uptime_s = bsp_uptime_s();
  fault->consecutive = work->fault_polls;
  fault->vout_set_mv = status->vout_register_mv;
  fault->iout_limit_ma = (uint32_t)(((uint64_t)status->iout_limit_ma * CFG_MPQ4242_RSENS_UOHM) / CFG_PD_SHUNT_UOHM);
  (void)xSemaphoreTake(s_mutex, portMAX_DELAY);
  fault->custom_profile = s_active_mode[work - s_work] == (uint8_t)PD_PROFILE_MODE_CUSTOM;
  (void)xSemaphoreGive(s_mutex);
  fault->vbus_valid = false;
  if (!status->attached)
  {
    fault->phase = (uint8_t)PD_FAULT_PHASE_NO_SINK;
  }
  else if (status->pdo_index == 0U)
  {
    fault->phase = (uint8_t)((fault->attach_ms < CFG_PD_FAULT_PHASE_MS) ? PD_FAULT_PHASE_ATTACH
                                                                       : PD_FAULT_PHASE_NEGOTIATION);
  }
  else
  {
    fault->phase = (uint8_t)((fault->change_ms < CFG_PD_FAULT_PHASE_MS) ? PD_FAULT_PHASE_TRANSITION
                                                                       : PD_FAULT_PHASE_CONTRACT);
  }
}

/**
 * @brief  Write a recorded fault to the event log: registers and phase, then
 *         the interpretation, VBUS, the output voltage and current limit
 *         settings, the profile in effect and the number of polls in a row.
 * @param  index  Port index.
 * @param  fault  Recorded fault, with VBUS.
 * @param  cause  Interpretation of the status bits.
 * @return None
 */
static void fault_log(uint8_t index, const pd_fault_snapshot_t *fault, const char *cause)
{
  char phase[32];

  pd_ports_fault_phase_text(fault, phase, sizeof(phase));
  syslog_write(SYSLOG_WARNING, "PD%u FAULT S1 %02X S2 %02X S3 %02X, %s", (unsigned)(index + 1U),
               (unsigned)fault->status[0], (unsigned)fault->status[1], (unsigned)fault->status[2], phase);
  syslog_write(SYSLOG_WARNING, "PD%u %s, VBUS %lumV, set %lumV %lumA, %s %ux", (unsigned)(index + 1U), cause,
               fault->vbus_valid ? (unsigned long)fault->vbus_mv : 0UL, (unsigned long)fault->vout_set_mv,
               (unsigned long)fault->iout_limit_ma, fault->custom_profile ? "own" : "factory",
               (unsigned)fault->consecutive);
}

/**
 * @brief  Format a value in thousandths with two decimals, for example
 *         9000 -> "9.00". The event log has no floating-point formatting.
 * @param  milli  Value in mV, mA or mW.
 * @param  text   Receives the text.
 * @param  size   Size of text.
 * @return text
 */
static const char *milli_text(uint32_t milli, char *text, size_t size)
{
  (void)snprintf(text, size, "%lu.%02lu", (unsigned long)(milli / 1000U), (unsigned long)((milli % 1000U) / 10U));
  return text;
}

/**
 * @brief  Write a change of the attachment or of the contract of a port to
 *         the event log: device connected, device removed, the contract with
 *         the selected object, its voltage (fixed objects only), current and
 *         power, and the end of a contract while the device stays connected.
 * @param  index         Port index.
 * @param  work          Work state of the port; logged_pdo and logged_mw are updated.
 * @param  was_attached  The device was attached at the previous poll.
 * @param  status        Status read in this poll.
 * @param  contract      Contract derived from status.
 * @return None
 */
static void contract_log(uint8_t index, port_work_t *work, bool was_attached, const mpq4242_status_t *status,
                         const mpq4242_contract_t *contract)
{
  unsigned port = (unsigned)(index + 1U);
  char volt[12];
  char amp[12];
  char watt[12];

  if (status->attached && !was_attached)
  {
    syslog_write(SYSLOG_INFO, "PD port %u: device connected", port);
  }
  else if (!status->attached && was_attached)
  {
    syslog_write(SYSLOG_INFO, "PD port %u: device removed", port);
  }
  if (!contract->valid || !status->attached)
  {
    if ((work->logged_pdo != 0U) && status->attached)
    {
      syslog_write(SYSLOG_INFO, "PD port %u: contract ended", port);
    }
    work->logged_pdo = 0U;
    work->logged_mw = 0U;
    return;
  }
  if ((status->pdo_index == work->logged_pdo) && (contract->power_mw == work->logged_mw))
  {
    return;
  }
  work->logged_pdo = status->pdo_index;
  work->logged_mw = contract->power_mw;
  if (contract->voltage_valid)
  {
    syslog_write(SYSLOG_INFO, "PD port %u: contract PDO%u fixed %s V %s A %s W", port, (unsigned)status->pdo_index,
                 milli_text(contract->voltage_mv, volt, sizeof(volt)), milli_text(contract->current_ma, amp, sizeof(amp)),
                 milli_text(contract->power_mw, watt, sizeof(watt)));
  }
  else
  {
    syslog_write(SYSLOG_INFO, "PD port %u: contract PDO%u %s, up to %s A %s W", port, (unsigned)status->pdo_index,
                 status->pdo_is_pps ? "PPS" : "fixed", milli_text(contract->current_ma, amp, sizeof(amp)),
                 milli_text(contract->power_mw, watt, sizeof(watt)));
  }
}

/**
 * @brief  Poll the controller of one port and update its state.
 * @param  index         Port index.
 * @param  now           bsp_millis().
 * @param  pins          Levels of the expander port B pins.
 * @param  summary       Collects the conditions for the health flags and
 *                       their causes: an enabled controller that does not
 *                       answer after its start time, a fault, a profile or
 *                       protection settings that could not be written.
 * @return true when the I2C switch could be used; false = switch failure.
 */
static bool poll_port(uint8_t index, uint32_t now, uint8_t pins, poll_summary_t *summary)
{
  port_work_t *work = &s_work[index];
  pd_port_info_t port;
  mpq4242_status_t status;
  const settings_t *settings;
  bool requested;
  bool output_high = ((pins >> index) & 1U) != 0U;
  bool comm_ok = false;
  bool switch_ok = true;
  bool first_contact = false;
  uint32_t vbus_mv = 0U;
  bool vbus_ok = false;
  bool captured = false;
  bool image_read = false;
  bool pps_ok = true;
  bool line_drop_ok = true;
  bool was_attached;
  fault_recovery_config_t recovery;
  uint8_t recovery_before;
  bool on;

  (void)xSemaphoreTake(s_mutex, portMAX_DELAY);
  port = s_ports[index];
  if (work->clear_request)
  {
    work->clear_request = false;
    fault_recovery_clear(&work->recovery);
  }
  (void)xSemaphoreGive(s_mutex);
  /* An output that is held off after a fault is handled like a port that is
     switched off. */
  requested = port.enabled && (work->recovery.state == (uint8_t)FAULT_RECOVERY_IDLE);

  restart_step(index, requested, now);

  (void)memset(&status, 0, sizeof(status));
  if (work->output_on && output_high)
  {
    if (!port_open(index))
    {
      switch_ok = false;
    }
    else
    {
      if (!work->ready)
      {
        if (mpq4242_identify() && mpq4242_read_identity(&port.otp_suffix, &port.otp_revision))
        {
          work->ready = true;
          /* A controller that was not answering has started again with its
             factory objects, unless it kept running (see profile_step()). */
          work->fresh_start = true;
          work->image_ms = now - CFG_PD_PROFILE_CHECK_MS;
          first_contact = !port.present;
          port.present = true;
        }
      }
      if (work->ready)
      {
        comm_ok = mpq4242_read_status(&status);
      }
      if (comm_ok && ((now - work->image_ms) >= CFG_PD_PROFILE_CHECK_MS))
      {
        work->image_ms = now;
        port.advertised_valid = mpq4242_read_pdo_image(port.advertised);
        comm_ok = port.advertised_valid;
        image_read = comm_ok;
      }
      if (comm_ok && port.advertised_valid)
      {
        uint32_t writes = port.profile_writes;

        port.profile_state = profile_step(index, now, status.attached, port.advertised, &port.profile_writes);
        pps_ok = pps_step(index, port.advertised, image_read || (port.profile_writes != writes));
      }
      if (comm_ok)
      {
        line_drop_ok = line_drop_step(index, image_read);
        port.output_state = output_step(index, now, &status, port.advertised_valid ? port.advertised : NULL);
      }
      if (comm_ok)
      {
        port.protection_state = protection_step(index, now);
        hard_reset_step(index);
        caps_resend_step(index, &status, now);
      }
      port_close();
    }
  }

  if (!comm_ok)
  {
    bool custom;

    (void)xSemaphoreTake(s_mutex, portMAX_DELAY);
    custom = s_active_mode[index] == (uint8_t)PD_PROFILE_MODE_CUSTOM;
    (void)xSemaphoreGive(s_mutex);
    work->ready = false;
    work->attached = false;
    work->pdo_index = 0U;
    work->logged_pdo = 0U;
    work->logged_mw = 0U;
    work->fault_polls = 0U;
    work->protection_ms = now - CFG_PD_PROFILE_CHECK_MS;
    if (port.protection_state == (uint8_t)PD_PROFILE_STATE_APPLIED)
    {
      /* The controller loads its own values when it starts again. */
      port.protection_state = (uint8_t)PD_PROFILE_STATE_PENDING;
      work->protection_state = port.protection_state;
    }
    port.advertised_valid = false;
    work->output_applied = false;
    work->output_taken = false;
    work->output_check = false;
    work->output_engine = false;
    port.output_state = (uint8_t)((CFG_PD_OUTPUT_I2C_CONTROL != 0U) ? PD_OUTPUT_STATE_PENDING
                                                                   : PD_OUTPUT_STATE_ENGINE);
    port.contract.valid = false;
    port.contract.voltage_valid = false;
    if (port.profile_state != (uint8_t)PD_PROFILE_STATE_FAILED)
    {
      port.profile_state = (uint8_t)(custom ? PD_PROFILE_STATE_PENDING : PD_PROFILE_STATE_FACTORY);
    }
    /* A controller whose enable input is low has no I2C interface: that is
       not a fault. One that is enabled gets its start time first. */
    if (switch_ok && work->output_on && output_high && ((now - work->on_since_ms) >= CFG_PD_CONTROLLER_START_MS))
    {
      summary->comm_fault = true;
      detail_append(summary->comm_text, index, "no answer");
      if (!work->absence_logged)
      {
        work->absence_logged = true;
        syslog_write(SYSLOG_WARNING, "PD port %u: controller does not answer", (unsigned)(index + 1U));
      }
    }
  }
  else
  {
    work->absence_logged = false;
    was_attached = work->attached;
    if (status.attached && !work->attached)
    {
      work->attach_ms = now;
      /* A hard reset sent in this poll started the negotiation already. */
      if ((now - work->negotiate_ms) > CFG_POWER_POLL_PERIOD_MS)
      {
        work->negotiate_ms = now;
      }
    }
    work->attached = status.attached;
    if (status.pdo_index != work->pdo_index)
    {
      work->previous_pdo = work->pdo_index;
      work->pdo_index = status.pdo_index;
      work->change_ms = now;
    }
    if (status.fault)
    {
      port.fault_events++;
      work->fault_cause = fault_cause(&status);
      if (work->fault_polls < UINT8_MAX)
      {
        work->fault_polls++;
      }
      /* Before port.status is replaced: the record keeps the previous poll. */
      fault_capture(work, &port, &status, now);
      captured = true;
    }
    else
    {
      work->fault_polls = 0U;
    }
    port.status = status;
    port.status_ms = now;
    mpq4242_contract(&status, port.advertised_valid ? port.advertised : NULL, &port.contract);
    contract_log(index, work, was_attached, &status, &port.contract);
    if (first_contact)
    {
      syslog_write(SYSLOG_INFO, "PD port %u: MPQ4242-%04X found, OTP revision %u", (unsigned)(index + 1U),
                   (unsigned)port.otp_suffix, (unsigned)port.otp_revision);
    }
  }
  if ((port.profile_state == (uint8_t)PD_PROFILE_STATE_FAILED) ||
      (port.protection_state == (uint8_t)PD_PROFILE_STATE_FAILED) || !pps_ok || !line_drop_ok ||
      (port.output_state == (uint8_t)PD_OUTPUT_STATE_FAILED))
  {
    summary->profile_fault = true;
    detail_append(summary->profile_text, index,
                  (port.profile_state == (uint8_t)PD_PROFILE_STATE_FAILED)      ? "profile not written"
                  : (port.protection_state == (uint8_t)PD_PROFILE_STATE_FAILED) ? "protection not written"
                  : (port.output_state == (uint8_t)PD_OUTPUT_STATE_FAILED)      ? "output not set"
                  : !line_drop_ok                                               ? "line drop comp. not set"
                                                                                : "PPS_3A_5A not set");
  }

  if (s_vbus_mux_channel[index] <= 15U)
  {
    vbus_ok = power_mon_mux_read_mv(s_vbus_mux_channel[index], &vbus_mv);
    if (vbus_ok && (index < SETTINGS_CAL_PD_CHANNELS))
    {
      int32_t calibrated = calibration_apply((cal_channel_t)((uint32_t)CAL_PD1_VOLTAGE + index), (int32_t)vbus_mv);

      vbus_mv = (calibrated > 0) ? (uint32_t)calibrated : 0U;
    }
  }
  if (captured)
  {
    port.last_fault.vbus_valid = vbus_ok;
    port.last_fault.vbus_mv = vbus_mv;
    fault_log(index, &port.last_fault, work->fault_cause);
  }

  /* An over-current disables the port, as if it was switched off by the user:
     no fault recovery, no latch; the port stays off until it is enabled
     again. Only if that fails it goes through the fault recovery. */
  if (port.enabled && over_current(&status))
  {
    syslog_write(SYSLOG_ERROR, "PD port %u: over-current, port disabled", (unsigned)(index + 1U));
    if (pd_ports_set_enable((uint8_t)(index + 1U), false))
    {
      port.enabled = false;
      work->ocp_off = true;
    }
  }

  /* Fault recovery for the other faults, once read in
     CFG_PD_FAULT_CONFIRM_POLLS polls in a row (see fault_trip()); the stored
     settings decide when the output is switched on again. */
  settings = settings_lock();
  recovery.mode = settings->pd_fault_recovery[index];
  recovery.retry_limit = settings->pd_fault_retry_limit[index];
  recovery.retry_delay_s = settings->pd_fault_retry_delay_s[index];
  settings_unlock(false);
  recovery_before = work->recovery.state;
  on = fault_recovery_step(&work->recovery, &recovery,
                           port.enabled && (over_current(&status) || fault_trip(&status, work->fault_polls)),
                           now);
  (void)xSemaphoreTake(s_mutex, portMAX_DELAY);
  on = on && s_ports[index].enabled;
  (void)xSemaphoreGive(s_mutex);
  if (!work->restart_active && ((work->output_on != on) || (output_high != on)))
  {
    (void)output_write(index, on, now);
  }
  recovery_log(index, recovery_before, recovery.retry_delay_s);
  /* The flag stays set while the port is off after a fault: held off by the
     fault recovery, or disabled by an over-current until it is enabled again. */
  if (status.fault || work->ocp_off || (work->recovery.state != (uint8_t)FAULT_RECOVERY_IDLE))
  {
    summary->fault = true;
    if (work->ocp_off && !status.fault)
    {
      detail_append(summary->fault_text, index, "over-current, port disabled");
    }
    else if (status.fault || (work->fault_cause != NULL))
    {
      detail_append(summary->fault_text, index, work->fault_cause);
    }
    else
    {
      detail_append(summary->fault_text, index, "off after a fault");
    }
  }

  settings = settings_lock();
  (void)xSemaphoreTake(s_mutex, portMAX_DELAY);
  port.profile_modified = (settings->pd_profile_mode[index] != s_active_mode[index]) ||
                          (memcmp(settings->pd_profile[index], s_active_profile[index], MPQ4242_PDO_IMAGE_BYTES) != 0);
  (void)xSemaphoreGive(s_mutex);
  settings_unlock(false);

  (void)xSemaphoreTake(s_mutex, portMAX_DELAY);
  port.enabled = s_ports[index].enabled;
  port.fault_state = work->recovery.state;
  port.fault_retries = work->recovery.retries;
  port.output_valid = true;
  port.output_high = output_high;
  port.comm_ok = comm_ok;
  port.vbus_valid = vbus_ok;
  if (vbus_ok)
  {
    port.vbus_mv = vbus_mv;
    port.vbus_ms = now;
  }
  s_ports[index] = port;
  (void)xSemaphoreGive(s_mutex);

  return switch_ok;
}

/**
 * @brief  Create the data mutex. Must be called before the scheduler starts.
 * @param  None
 * @return None
 */
void pd_ports_init(void)
{
  s_mutex = xSemaphoreCreateMutexStatic(&s_mutex_storage);
}

/**
 * @brief  Bring up the port expander and the I2C switch and set the enable
 *         outputs according to the start-up behaviour of each port. Called
 *         once from the power task. The controllers are contacted by
 *         pd_ports_poll().
 * @param  None
 * @return true when expander and switch answered.
 */
bool pd_ports_start(void)
{
  uint32_t now = bsp_millis();
  uint8_t enable_mask = 0U;
  uint8_t stored_mask;
  settings_t *settings;

  settings = settings_edit();
  stored_mask = settings->pd_enable_mask;
  for (uint8_t i = 0U; i < CFG_PD_PORT_COUNT; i++)
  {
    if (startup_state(settings, i))
    {
      enable_mask |= (uint8_t)(1U << i);
    }
  }
  /* The stored state follows the state the ports start with, so "last state"
     means the same thing after the next start. */
  settings->pd_enable_mask = (uint8_t)((stored_mask & (uint8_t)~ENABLE_PIN_MASK) | enable_mask);
  (void)xSemaphoreTake(s_mutex, portMAX_DELAY);
  for (uint8_t i = 0U; i < CFG_PD_PORT_COUNT; i++)
  {
    s_active_mode[i] = settings->pd_profile_mode[i];
    (void)memcpy(s_active_profile[i], settings->pd_profile[i], MPQ4242_PDO_IMAGE_BYTES);
  }
  (void)xSemaphoreGive(s_mutex);
  settings_unlock(settings->pd_enable_mask != stored_mask);

  s_hardware_ok = hardware_start(enable_mask);
  s_hardware_retry_ms = now;
  health_set(HEALTH_EXPANDER, !s_hardware_ok);

  (void)xSemaphoreTake(s_mutex, portMAX_DELAY);
  (void)memset(s_ports, 0, sizeof(s_ports));
  (void)memset(s_work, 0, sizeof(s_work));
  for (uint8_t i = 0U; i < CFG_PD_PORT_COUNT; i++)
  {
    s_ports[i].enabled = ((enable_mask >> i) & 1U) != 0U;
    s_work[i].output_on = s_ports[i].enabled;
    s_work[i].on_since_ms = now;
    s_ports[i].output_state = (uint8_t)((CFG_PD_OUTPUT_I2C_CONTROL != 0U) ? PD_OUTPUT_STATE_PENDING
                                                                         : PD_OUTPUT_STATE_ENGINE);
  }
  (void)xSemaphoreGive(s_mutex);

  if (!s_hardware_ok)
  {
    syslog_write(SYSLOG_ERROR, "PD: port expander or I2C switch not found");
  }
  return s_hardware_ok;
}

/**
 * @brief  One pass over all ports: read back the enable outputs, poll the
 *         controllers, measure VBUS, keep the power profiles applied, try to
 *         recover expander and switch, and update the health flags. Called
 *         periodically from the power task.
 * @param  None
 * @return None
 */
void pd_ports_poll(void)
{
  /* Static: called from the power task only, too large for its stack. */
  static poll_summary_t summary;
  uint32_t now = bsp_millis();
  uint8_t pins = 0U;

  (void)memset(&summary, 0, sizeof(summary));
  if (!s_hardware_ok)
  {
    hardware_recover(now);
    if (!s_hardware_ok)
    {
      return;
    }
  }

  if (!mcp23017_read_pins(MCP23017_PORT_B, &pins))
  {
    hardware_lost();
    return;
  }

  for (uint8_t i = 0U; i < CFG_PD_PORT_COUNT; i++)
  {
    if (!poll_port(i, now, pins, &summary))
    {
      hardware_lost();
      return;
    }
  }

  if (summary.comm_fault)
  {
    health_set_detail(HEALTH_PD_COMM, summary.comm_text);
  }
  if (summary.fault)
  {
    health_set_detail(HEALTH_PD_FAULT, summary.fault_text);
  }
  if (summary.profile_fault)
  {
    health_set_detail(HEALTH_PD_PROFILE, summary.profile_text);
  }
  health_set(HEALTH_PD_COMM, summary.comm_fault);
  health_set(HEALTH_PD_FAULT, summary.fault);
  health_set(HEALTH_PD_PROFILE, summary.profile_fault);
}

/**
 * @brief  Number of ports managed (CFG_PD_PORT_COUNT).
 * @param  None
 * @return Port count.
 */
uint8_t pd_ports_count(void)
{
  return (uint8_t)CFG_PD_PORT_COUNT;
}

/**
 * @brief  Copy the state of one port.
 * @param  port  Port number 1..pd_ports_count().
 * @param  out   Receives the state.
 * @return true when the port exists.
 */
bool pd_ports_get(uint8_t port, pd_port_info_t *out)
{
  if ((out == NULL) || (port < 1U) || (port > CFG_PD_PORT_COUNT))
  {
    return false;
  }
  (void)xSemaphoreTake(s_mutex, portMAX_DELAY);
  *out = s_ports[port - 1U];
  (void)xSemaphoreGive(s_mutex);
  return true;
}

/**
 * @brief  Switch a port on or off and store the new state in the settings.
 * @param  port    Port number 1..pd_ports_count().
 * @param  enable  true = port enabled.
 * @return true when the enable output was changed.
 */
bool pd_ports_set_enable(uint8_t port, bool enable)
{
  settings_t *settings;
  uint8_t index;
  uint8_t bit;
  bool restart_active;
  bool changed;

  if ((port < 1U) || (port > CFG_PD_PORT_COUNT) || !s_hardware_ok)
  {
    return false;
  }
  index = (uint8_t)(port - 1U);
  bit = (uint8_t)(1U << index);

  (void)xSemaphoreTake(s_mutex, portMAX_DELAY);
  restart_active = s_work[index].restart_active;
  (void)xSemaphoreGive(s_mutex);

  /* During a restart the output stays low; the sequence ends in the state
     requested here. */
  if (!restart_active && !mcp23017_write(MCP23017_PORT_B, bit, enable ? bit : 0U))
  {
    return false;
  }

  (void)xSemaphoreTake(s_mutex, portMAX_DELAY);
  s_ports[index].enabled = enable;
  s_work[index].clear_request = true;
  if (enable)
  {
    /* Clears the pd_fault flag of an over-current that disabled the port. */
    s_work[index].ocp_off = false;
  }
  if (!restart_active)
  {
    if (enable && !s_work[index].output_on)
    {
      s_work[index].on_since_ms = bsp_millis();
    }
    s_work[index].output_on = enable;
  }
  (void)xSemaphoreGive(s_mutex);

  settings = settings_edit();
  changed = ((settings->pd_enable_mask & bit) != 0U) != enable;
  settings->pd_enable_mask = (uint8_t)(enable ? (settings->pd_enable_mask | bit)
                                              : (settings->pd_enable_mask & (uint8_t)~bit));
  settings_unlock(changed);

  syslog_write(SYSLOG_INFO, "PD port %u %s", (unsigned)port, enable ? "enabled" : "disabled");
  return true;
}

/**
 * @brief  Restart the controller of a port: its enable input is driven low
 *         for CFG_PD_RESTART_OFF_MS and then returns to the requested state.
 *         The sequence runs in pd_ports_poll(); this function only requests
 *         it.
 * @param  port  Port number 1..pd_ports_count().
 * @return true when the request was accepted.
 */
bool pd_ports_restart(uint8_t port)
{
  if ((port < 1U) || (port > CFG_PD_PORT_COUNT) || !s_hardware_ok)
  {
    return false;
  }
  (void)xSemaphoreTake(s_mutex, portMAX_DELAY);
  s_work[port - 1U].restart_request = true;
  (void)xSemaphoreGive(s_mutex);
  return true;
}

/**
 * @brief  Send a USB PD hard reset to the device on a port: the device starts
 *         the negotiation again. Sent at the next poll while the controller
 *         answers; this function only requests it.
 * @param  port  Port number 1..pd_ports_count().
 * @return true when the request was accepted.
 */
bool pd_ports_hard_reset(uint8_t port)
{
  if ((port < 1U) || (port > CFG_PD_PORT_COUNT) || !s_hardware_ok)
  {
    return false;
  }
  (void)xSemaphoreTake(s_mutex, portMAX_DELAY);
  s_work[port - 1U].hard_reset_request = true;
  (void)xSemaphoreGive(s_mutex);
  return true;
}

/**
 * @brief  Clear the fault of a port (manual recovery): the output returns to
 *         the requested state at the next poll and the retry counter starts
 *         at 0. Switching the port with pd_ports_set_enable() does the same.
 * @param  port  Port number 1..pd_ports_count().
 * @return true when the request was accepted.
 */
bool pd_ports_fault_clear(uint8_t port)
{
  if ((port < 1U) || (port > CFG_PD_PORT_COUNT))
  {
    return false;
  }
  (void)xSemaphoreTake(s_mutex, portMAX_DELAY);
  s_work[port - 1U].clear_request = true;
  (void)xSemaphoreGive(s_mutex);
  syslog_write(SYSLOG_INFO, "PD port %u: fault cleared", (unsigned)port);
  return true;
}

/**
 * @brief  Copy the protection settings the controller holds into the stored
 *         settings of the port. Runs at the next poll in which the
 *         controller answers.
 * @param  port  Port number 1..pd_ports_count().
 * @return true when the request was accepted.
 */
bool pd_ports_protection_copy(uint8_t port)
{
  if ((port < 1U) || (port > CFG_PD_PORT_COUNT))
  {
    return false;
  }
  (void)xSemaphoreTake(s_mutex, portMAX_DELAY);
  s_work[port - 1U].protection_copy = true;
  (void)xSemaphoreGive(s_mutex);
  return true;
}

/**
 * @brief  Put the stored profile mode and profile of a port into effect.
 *
 * Custom mode: the profile is written to the controller at the next poll,
 * also when the registers already match, and the controller sends its
 * capabilities again. Change from custom to factory mode: the controller is
 * restarted through its enable input, so that it loads its own configuration
 * again.
 *
 * @param  port  Port number 1..pd_ports_count().
 * @return true when the request was accepted.
 */
bool pd_ports_profile_apply(uint8_t port)
{
  const settings_t *settings;
  uint8_t index;
  uint8_t previous_mode;

  if ((port < 1U) || (port > CFG_PD_PORT_COUNT))
  {
    return false;
  }
  index = (uint8_t)(port - 1U);

  settings = settings_lock();
  (void)xSemaphoreTake(s_mutex, portMAX_DELAY);
  previous_mode = s_active_mode[index];
  s_active_mode[index] = settings->pd_profile_mode[index];
  (void)memcpy(s_active_profile[index], settings->pd_profile[index], MPQ4242_PDO_IMAGE_BYTES);
  if (s_active_mode[index] == (uint8_t)PD_PROFILE_MODE_CUSTOM)
  {
    s_work[index].apply_request = true;
    /* Read the registers back in the next cycle instead of waiting for the
       check period. */
    s_work[index].image_ms = bsp_millis() - CFG_PD_PROFILE_CHECK_MS;
    s_ports[index].profile_state = (uint8_t)PD_PROFILE_STATE_PENDING;
  }
  else
  {
    s_work[index].apply_request = false;
    s_ports[index].profile_state = (uint8_t)PD_PROFILE_STATE_FACTORY;
    if (previous_mode == (uint8_t)PD_PROFILE_MODE_CUSTOM)
    {
      s_work[index].restart_request = true;
    }
  }
  (void)xSemaphoreGive(s_mutex);
  settings_unlock(false);
  return true;
}

/**
 * @brief  Copy the power data objects last read from the controller of a
 *         port into its stored profile, as a starting point for a custom
 *         profile.
 * @param  port  Port number 1..pd_ports_count().
 * @return true when registers of the controller were available.
 */
bool pd_ports_profile_copy(uint8_t port)
{
  uint8_t image[MPQ4242_PDO_IMAGE_BYTES];
  settings_t *settings;
  bool valid;
  bool changed;

  if ((port < 1U) || (port > CFG_PD_PORT_COUNT))
  {
    return false;
  }
  (void)xSemaphoreTake(s_mutex, portMAX_DELAY);
  valid = s_ports[port - 1U].advertised_valid;
  (void)memcpy(image, s_ports[port - 1U].advertised, sizeof(image));
  (void)xSemaphoreGive(s_mutex);
  if (!valid)
  {
    return false;
  }

  settings = settings_edit();
  changed = (memcmp(settings->pd_profile[port - 1U], image, sizeof(image)) != 0) ||
            (settings->pd_profile_source[port - 1U] != 0U);
  (void)memcpy(settings->pd_profile[port - 1U], image, sizeof(image));
  /* The table no longer follows a library profile. */
  settings->pd_profile_source[port - 1U] = 0U;
  settings_unlock(changed);
  return true;
}

/**
 * @brief  Read a register of the controller of one port (diagnostics).
 * @param  port   Port number 1..pd_ports_count().
 * @param  reg    Register address.
 * @param  value  Receives the register content.
 * @return true on success.
 */
bool pd_ports_read_reg(uint8_t port, uint8_t reg, uint8_t *value)
{
  bool ok;

  if ((value == NULL) || (port < 1U) || (port > CFG_PD_PORT_COUNT) || (reg > MPQ4242_REG_LAST) || !s_hardware_ok)
  {
    return false;
  }
  /* A disabled controller has no I2C interface. A register dump must not
     issue a failed bus transaction for every unavailable register. */
  (void)xSemaphoreTake(s_mutex, portMAX_DELAY);
  if (!s_work[port - 1U].output_on)
  {
    (void)xSemaphoreGive(s_mutex);
    return false;
  }
  if ((reg == MPQ4242_REG_STATUS1) || (reg == MPQ4242_REG_STATUS2))
  {
    /* These two registers are cleared by reading. A read from here would take
       events away from the poll, so the value of the last poll is returned. */
    ok = s_ports[port - 1U].comm_ok;
    *value = s_ports[port - 1U].status.raw[reg - MPQ4242_REG_STATUS1];
    (void)xSemaphoreGive(s_mutex);
    return ok;
  }
  (void)xSemaphoreGive(s_mutex);
  if (!port_open((uint8_t)(port - 1U)))
  {
    return false;
  }
  ok = mpq4242_read_reg(reg, value);
  port_close();
  return ok;
}

/**
 * @brief  State of the port expander and the I2C switch.
 * @param  None
 * @return true while both answer.
 */
bool pd_ports_hardware_ok(void)
{
  return s_hardware_ok;
}
