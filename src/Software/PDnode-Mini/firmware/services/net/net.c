/**
 * @file    net.c
 * @brief   Network service: LwIP bring-up, address configuration and mDNS.
 */

#include "net.h"

#include <string.h>

#include "CONFIG.h"
#include "bsp_eth.h"
#include "health.h"
#include "identity.h"
#include "mx_lwip.h"
#include "mx_phy1.h"
#include "settings.h"
#include "syslog.h"

#include "lwip/apps/mdns.h"
#include "lwip/dhcp.h"
#include "lwip/dns.h"
#include "lwip/memp.h"
#include "lwip/netif.h"
#include "lwip/stats.h"
#include "lwip/tcp.h"
#include "lwip/tcpip.h"
#include "lwip/priv/tcp_priv.h"

/** The Ethernet network interface. */
static struct netif s_netif;
/** Hostname handed to LwIP; LwIP keeps the pointer. */
static char s_hostname[SETTINGS_HOSTNAME_MAX];
/** true once the interface is operational. */
static volatile bool s_started;
/** true when the address comes from DHCP. */
static bool s_dhcp;
/** true when the mDNS responder was started (setting net.mdns). */
static bool s_mdns;
/** Registration of link_changed() with the network stack. */
static netif_ext_callback_t s_ext_callback;

/**
 * @brief  Supply the TXT record of the mDNS "_http" service.
 * @param  service        Service the record belongs to.
 * @param  txt_userdata   Not used.
 * @return None
 */
static void mdns_txt(struct mdns_service *service, void *txt_userdata)
{
  static const char txt[] = "path=/";

  (void)txt_userdata;
  (void)mdns_resp_add_service_txtitem(service, txt, (u8_t)(sizeof(txt) - 1U));
}

/**
 * @brief  LwIP callback: the interface address or state changed.
 * @param  netif  Network interface.
 * @return None
 */
static void status_callback(struct netif *netif)
{
  if (s_mdns && netif_is_up(netif) && !ip4_addr_isany_val(*netif_ip4_addr(netif)))
  {
    /* Announce the (new) address. */
    mdns_resp_netif_settings_changed(netif);
  }
}

/**
 * @brief  Send the waiting data of every TCP connection again at once and
 *         restart its retransmission back-off. Called when the link returns.
 *
 * While the link is down nothing can be sent, and each retransmission time-out
 * doubles the next one (tcp_slowtmr(), tcp_backoff[]). After a few seconds
 * without a link the next attempt can be many seconds away, so replies,
 * handshakes and connection ends would wait that long after the cable is
 * back. Connections without outstanding data are not touched.
 *
 * Runs with the TCP/IP core lock held.
 * @param  None
 * @return None
 */
static void tcp_resume_all(void)
{
  for (struct tcp_pcb *pcb = tcp_active_pcbs; pcb != NULL; pcb = pcb->next)
  {
    if ((pcb->unacked == NULL) && (pcb->unsent == NULL))
    {
      continue;
    }
    pcb->nrtx = 0U;
    pcb->rto = (s16_t)((pcb->sa >> 3) + pcb->sv);
    pcb->rtime = 0;
    if (pcb->unacked != NULL)
    {
      /* Unacknowledged segments are queued again and sent. */
      tcp_rexmit_rto(pcb);
    }
    else
    {
      (void)tcp_output(pcb);
    }
  }
}

/**
 * @brief  LwIP callback: a state of the interface changed. On a link change
 *         the event log gets an entry at once (the network task only polls
 *         once a second, a short loss would not show); when the link returns
 *         the TCP connections continue without waiting for their backed-off
 *         retransmission timers. The link state reaches the stack through the
 *         link monitor thread, after the debounce of mx_phy1.c.
 *
 * Runs with the TCP/IP core lock held.
 * @param  netif   Interface.
 * @param  reason  Changes, LWIP_NSC_* bits.
 * @param  args    Details of the changes.
 * @return None
 */
static void link_changed(struct netif *netif, netif_nsc_reason_t reason, const netif_ext_callback_args_t *args)
{
  uint32_t speed = 0U;
  bool full_duplex = false;

  if ((netif != &s_netif) || ((reason & LWIP_NSC_LINK_CHANGED) == 0U) || (args == NULL))
  {
    return;
  }
  if (args->link_changed.state != 0U)
  {
    tcp_resume_all();
    (void)mx_phy1_link_state(&speed, &full_duplex);
    syslog_write(SYSLOG_INFO, "NET: link up, %u Mbit/s %s duplex", (unsigned)speed, full_duplex ? "full" : "half");
  }
  else
  {
    syslog_write(SYSLOG_WARNING, "NET: link down");
  }
}

/**
 * @brief  Initialise LwIP, add the Ethernet interface and start DHCP or apply
 *         the static address. Called once from the network task; resets the
 *         PHY and therefore blocks for several hundred milliseconds.
 * @param  None
 * @return true when the interface is operational.
 */
bool net_start(void)
{
  const settings_t *settings;
  ip4_addr_t ip;
  ip4_addr_t mask;
  ip4_addr_t gateway;
  ip_addr_t dns;
  uint8_t mac[6];
  bool mdns;
  bool ok;

  /* Everything that is needed from the configuration is taken out here: the
     configuration must not be held while the stack is brought up. */
  settings = settings_lock();
  (void)strncpy(s_hostname, settings->hostname, sizeof(s_hostname) - 1U);
  s_dhcp = (settings->net_dhcp != 0U);
  mdns = (settings->net_mdns != 0U);
  IP4_ADDR(&ip, settings->net_ip[0], settings->net_ip[1], settings->net_ip[2], settings->net_ip[3]);
  IP4_ADDR(&mask, settings->net_mask[0], settings->net_mask[1], settings->net_mask[2], settings->net_mask[3]);
  IP4_ADDR(&gateway, settings->net_gateway[0], settings->net_gateway[1], settings->net_gateway[2],
           settings->net_gateway[3]);
  IP_ADDR4(&dns, settings->net_dns[0], settings->net_dns[1], settings->net_dns[2], settings->net_dns[3]);
  settings_unlock(false);

  if (mx_lwip_init() != ERR_OK)
  {
    health_set(HEALTH_ETHERNET, true);
    syslog_write(SYSLOG_ERROR, "NET: LwIP initialisation failed");
    return false;
  }

  if (s_dhcp)
  {
    ip4_addr_set_zero(&ip);
    ip4_addr_set_zero(&mask);
    ip4_addr_set_zero(&gateway);
  }

  /* The interface takes its MAC address from the controller. */
  identity_mac(mac);
  bsp_eth_set_mac(mac);

  LOCK_TCPIP_CORE();
  netif_add_ext_callback(&s_ext_callback, link_changed);
  /* mx_lwip_init_interface_1() resets and identifies the PHY and connects the
     interface to ETH1. */
  ok = (netif_add(&s_netif, &ip, &mask, &gateway, mx_lwip_get_interface_context_1(),
                  mx_lwip_init_interface_1, tcpip_input) != NULL);
  if (ok)
  {
    netif_set_default(&s_netif);
    netif_set_hostname(&s_netif, s_hostname);
    netif_set_status_callback(&s_netif, status_callback);
    netif_set_up(&s_netif);

    if (s_dhcp)
    {
      ok = (dhcp_start(&s_netif) == ERR_OK);
    }
    else
    {
      dns_setserver(0U, &dns);
    }

    /* mDNS: <hostname>.local and the web UI as "_http._tcp" service. */
    if (mdns)
    {
      mdns_resp_init();
      (void)mdns_resp_add_netif(&s_netif, s_hostname);
      (void)mdns_resp_add_service(&s_netif, CFG_DEVICE_NAME, "_http", DNSSD_PROTO_TCP, CFG_HTTP_PORT,
                                  mdns_txt, NULL);
      s_mdns = true;
    }
  }
  UNLOCK_TCPIP_CORE();

  health_set(HEALTH_ETHERNET, !ok);
  if (ok)
  {
    syslog_write(SYSLOG_INFO, "NET: interface up, %s, host %s", s_dhcp ? "DHCP" : "static", s_hostname);
  }
  else
  {
    syslog_write(SYSLOG_ERROR, "NET: interface or PHY initialisation failed");
  }
  s_started = ok;
  return ok;
}

/**
 * @brief  Tell whether net_start() completed successfully.
 * @param  None
 * @return true when sockets can be used.
 */
bool net_is_started(void)
{
  return s_started;
}

/**
 * @brief  Read the network state.
 * @param  out  Receives the state.
 * @return None
 */
void net_get_status(net_status_t *out)
{
  if (out == NULL)
  {
    return;
  }
  (void)memset(out, 0, sizeof(*out));
  out->started = s_started;
  out->dhcp = s_dhcp;
  out->link_up = mx_phy1_link_state(&out->speed_mbps, &out->full_duplex);

  if (s_started)
  {
    uint32_t ip;
    uint32_t mask;
    uint32_t gateway;

    LOCK_TCPIP_CORE();
    ip = ip4_addr_get_u32(netif_ip4_addr(&s_netif));
    mask = ip4_addr_get_u32(netif_ip4_netmask(&s_netif));
    gateway = ip4_addr_get_u32(netif_ip4_gw(&s_netif));
    (void)memcpy(out->mac, s_netif.hwaddr, sizeof(out->mac));
    UNLOCK_TCPIP_CORE();

    /* LwIP keeps addresses in network byte order: the first octet is the
       byte at the lowest address. */
    (void)memcpy(out->ip, &ip, sizeof(out->ip));
    (void)memcpy(out->mask, &mask, sizeof(out->mask));
    (void)memcpy(out->gateway, &gateway, sizeof(out->gateway));
    out->has_address = (ip != 0U);
  }
}

/**
 * @brief  Read the memory use of the network stack.
 * @param  out  Receives the values.
 * @return true when the values are available: the stack was initialised and
 *         keeps memory statistics.
 */
bool net_get_memory(net_memory_t *out)
{
#if LWIP_STATS && MEM_STATS && MEMP_STATS
  const struct stats_mem *pool = lwip_stats.memp[MEMP_PBUF_POOL];

  if ((out == NULL) || !s_started || (pool == NULL))
  {
    return false;
  }
  out->heap_size = (uint32_t)lwip_stats.mem.avail;
  out->heap_used = (uint32_t)lwip_stats.mem.used;
  out->heap_max_used = (uint32_t)lwip_stats.mem.max;
  out->heap_errors = (uint32_t)lwip_stats.mem.err;
  out->pbuf_count = (uint32_t)pool->avail;
  out->pbuf_used = (uint32_t)pool->used;
  out->pbuf_max_used = (uint32_t)pool->max;
  out->pbuf_errors = (uint32_t)pool->err;
  return true;
#else
  (void)out;
  return false;
#endif
}
