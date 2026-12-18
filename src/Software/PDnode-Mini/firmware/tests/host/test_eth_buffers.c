/**
 * @file    test_eth_buffers.c
 * @brief   Exercise the Ethernet callbacks with a delayed worker and a
 *          receive mailbox that can reject a frame.
 */
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

typedef int err_t;
typedef int hal_status_t;
typedef int hal_eth_handle_t;
typedef struct { void *p_data; uint32_t status, errors; } hal_eth_tx_cb_pkt_data_t;
typedef struct { void *p_data; uint32_t status, errors, vlan_tag; } hal_eth_rx_cb_pkt_data_t;
enum { ERR_MEM = -1, ERR_OK = 0, HAL_OK = 0, pdPASS = 1, MW_OUTPUT_BUFFER, PBUF_RAW, PBUF_RAM };
enum { HAL_ETH_RX_STATUS_FD = 1, HAL_ETH_RX_STATUS_LD = 2, HAL_ETH_RX_STATUS_INVALID = 4 };
enum { HAL_ETH_TX_STATUS_LD = 2, HAL_ETH_TX_STATUS_INVALID = 4 };

struct pbuf
{
  struct pbuf *next;
  int ref, transient;
  uint16_t len, tot_len;
  char payload[16];
};
struct netif { err_t (*input)(struct pbuf *, struct netif *); };
typedef struct { int type; struct pbuf *pbuf; struct netif *netif; } data_worker_message_t;

static struct pbuf copy;
static struct pbuf *queued;
static int no_memory, queue_full, reject_rx;
static int failures;

#define CHECK(name, ok) do { int pass = (ok); failures += !pass; printf("%s %s\n", pass ? "PASS" : "FAIL", name); } while (0)
#define cache_clean_invalidate_by_addr(p, len) ((void)0)
#define cache_invalidate_by_addr(p, len) ((void)0)
#define xTaskNotifyGive(task) ((void)0)
#define xQueueSend(queue, msg, ticks) (queue_full ? 0 : (queued = (msg)->pbuf, pdPASS))
#define PBUF_NEEDS_COPY(p) ((p)->transient)

/**
 * @brief  Take a worker reference.
 * @param  p  Frame to retain.
 * @return None
 */
static void pbuf_ref(struct pbuf *p)
{
  p->ref++;
}

/**
 * @brief  Stop at the first segment that still has a reference, as in LwIP.
 * @param  p  Chain to release.
 * @return None
 */
static void pbuf_free(struct pbuf *p)
{
  while (p != NULL)
  {
    assert(p->ref > 0);
    if (--p->ref != 0)
    {
      break;
    }
    p = p->next;
  }
}

/**
 * @brief  Simulate a single allocation for a cloned frame.
 * @param  layer  Requested header space.
 * @param  type   Requested memory type.
 * @param  p      Source chain.
 * @return Copy or NULL on allocation failure.
 */
static struct pbuf *pbuf_clone(int layer, int type, struct pbuf *p)
{
  if (no_memory)
  {
    return NULL;
  }
  assert(layer == PBUF_RAW && type == PBUF_RAM);
  assert(copy.ref == 0 && p->tot_len <= sizeof(copy.payload));
  copy.ref = 1;
  copy.len = copy.tot_len = p->tot_len;
  unsigned offset = 0;
  for (; p != NULL; p = p->next)
  {
    memcpy(copy.payload + offset, p->payload, p->len);
    offset += p->len;
  }
  return &copy;
}

/**
 * @brief  Check the frame presented to the stack.
 * @param  p      Received frame.
 * @param  netif  Receiving interface.
 * @return ERR_MEM for a full mailbox, otherwise ERR_OK.
 */
static err_t input(struct pbuf *p, struct netif *netif)
{
  assert(p->ref == 1 && p->len == 8 && p->tot_len == 8);
  return reject_rx ? ERR_MEM : ERR_OK;
}

static struct netif interface = {input};
#define get_netif_from_table(eth, channel, vlan) (&interface)

#include "eth_buffers.h"

/**
 * @brief  Check TX and RX ownership across success and failure.
 * @param  None
 * @return Number of failed checks.
 */
int main(void)
{
  int ok = 1;
  /* 16 rounds of six GETs, as 16 identity reads: more sends than the 16
     MEMP_PBUF entries, each overwriting the caller's payload before DMA
     completion. A send that keeps a reference would exhaust the pool. */
  for (int i = 0; i < 96; i++)
  {
    struct pbuf payload = {NULL, 2, 1, 4, 4, "data"};
    struct pbuf header = {&payload, 1, 0, 3, 7, "UDP"};
    ok &= lwip_eth_interface_low_level_output(&interface, &header) == ERR_OK;
    pbuf_free(&header);
    pbuf_free(&payload);
    payload.payload[0] = 'X';
    ok &= (header.ref == 0 && payload.ref == 0 && queued == &copy && copy.ref == 1);
    ok &= memcmp(copy.payload, "UDPdata", 7) == 0;
    hal_eth_tx_cb_pkt_data_t tx = {queued, HAL_ETH_TX_STATUS_LD, 0};
    tx_complete_cb(NULL, 0, NULL, tx);
    ok &= copy.ref == 0;
  }
  CHECK("96 chained UDP sends preserve queued data and release every reference", ok);

  struct pbuf p = {NULL, 1, 0, 16, 16, "frame"};
  CHECK("stable frame takes one reference", lwip_eth_interface_low_level_output(&interface, &p) == ERR_OK &&
        queued == &p && p.ref == 2);
  hal_eth_tx_cb_pkt_data_t tx = {queued, HAL_ETH_TX_STATUS_LD, 1};
  tx_complete_cb(NULL, 0, NULL, tx);
  CHECK("TX error releases worker reference", p.ref == 1);

  queue_full = 1;
  CHECK("queue full releases extra reference", lwip_eth_interface_low_level_output(&interface, &p) == ERR_MEM && p.ref == 1);
  p.transient = 1;
  CHECK("queue full releases clone", lwip_eth_interface_low_level_output(&interface, &p) == ERR_MEM &&
        copy.ref == 0 && p.ref == 1);
  queue_full = 0;
  no_memory = 1;
  CHECK("clone failure leaves caller ownership intact", lwip_eth_interface_low_level_output(&interface, &p) == ERR_MEM &&
        p.ref == 1);

  hal_eth_rx_cb_pkt_data_t rx = {&p, HAL_ETH_RX_STATUS_FD | HAL_ETH_RX_STATUS_LD, 0, 0};
  reject_rx = 1;
  CHECK("full TCP/IP mailbox drops once without DMA replay", rx_complete_cb(NULL, 0, NULL, 8, rx) == HAL_OK && p.ref == 0);
  reject_rx = 0;
  p.ref = 1;
  CHECK("following frame belongs to the stack", rx_complete_cb(NULL, 0, NULL, 8, rx) == HAL_OK && p.ref == 1);
  pbuf_free(&p);
  p.ref = 1;
  CHECK("oversized RX frame discarded", rx_complete_cb(NULL, 0, NULL, 9, rx) == HAL_OK && p.ref == 0);
  p.ref = 1;
  rx.status = HAL_ETH_RX_STATUS_FD;
  CHECK("incomplete RX frame discarded", rx_complete_cb(NULL, 0, NULL, 8, rx) == HAL_OK && p.ref == 0);
  return failures;
}
