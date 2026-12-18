/**
 * @file    eth_buffers.h
 * @brief   PDNode-Mini Ethernet buffer ownership for the ST LwIP 2.5.1 port.
 *
 * Included once in the build copy of eth_interface_freertos.c, after the
 * pack's private declarations (see cmake/mx2_export_fixes.cmake).
 */

/**
 * @brief  Queue one owned frame for the asynchronous Ethernet worker.
 * @param  netif  Outgoing interface.
 * @param  p      Frame owned by the caller.
 * @return ERR_OK if queued, ERR_MEM if allocation or enqueue failed.
 */
err_t lwip_eth_interface_low_level_output(struct netif *netif, struct pbuf *p)
{
  data_worker_message_t message = {0};

  /* lwip_sendto can chain a header to a PBUF_REF into the SNMP reply
     buffer. The caller can reuse that memory as soon as we return.
     A reference on every segment would also leak the tail: pbuf_free
     stops at the first segment with a remaining reference. */
  if ((p->next != NULL) || PBUF_NEEDS_COPY(p))
  {
    p = pbuf_clone(PBUF_RAW, PBUF_RAM, p);
    if (p == NULL)
    {
      return ERR_MEM;
    }
  }
  else
  {
    pbuf_ref(p);
  }

  cache_clean_invalidate_by_addr(p->payload, p->len);
  message.type = MW_OUTPUT_BUFFER;
  message.netif = netif;
  message.pbuf = p;
  if (xQueueSend(data_worker_queue, &message, pdMS_TO_TICKS(MX_LWIP_DATA_WORKER_QUEUE_TX_TIMEOUT_MS)) != pdPASS)
  {
    pbuf_free(p);
    return ERR_MEM;
  }
  xTaskNotifyGive(data_worker_task);
  return ERR_OK;
}

/**
 * @brief  Release the frame even on a transfer error or channel shutdown.
 * @param  eth      Ethernet controller.
 * @param  channel  TX channel.
 * @param  address  DMA payload address.
 * @param  packet   Completion status and worker reference.
 * @return HAL_OK to recycle the descriptor.
 */
static hal_status_t tx_complete_cb(hal_eth_handle_t *eth, uint32_t channel, void *address,
                                   hal_eth_tx_cb_pkt_data_t packet)
{
  if ((packet.p_data != NULL) && ((packet.status & (HAL_ETH_TX_STATUS_LD | HAL_ETH_TX_STATUS_INVALID)) != 0U))
  {
    pbuf_free((struct pbuf *)packet.p_data);
  }
  return HAL_OK;
}

/**
 * @brief  Consume each descriptor once, including when tcpip_input rejects it.
 * @param  eth      Ethernet controller.
 * @param  channel  RX channel.
 * @param  address  DMA payload address.
 * @param  size     Received length in bytes.
 * @param  packet   Frame status and pbuf from rx_allocate_cb.
 * @return HAL_OK to refill the descriptor.
 */
static hal_status_t rx_complete_cb(hal_eth_handle_t *eth, uint32_t channel, void *address,
                                   uint32_t size, hal_eth_rx_cb_pkt_data_t packet)
{
  struct pbuf *p = (struct pbuf *)packet.p_data;
  struct netif *netif;
  const uint32_t frame = HAL_ETH_RX_STATUS_FD | HAL_ETH_RX_STATUS_LD;

  /* mx_eth1.c configures 1528 bytes per descriptor, enough for a whole
     standard frame. Discard incomplete, invalid or oversized frames. */
  if ((packet.errors != 0U) || ((packet.status & (frame | HAL_ETH_RX_STATUS_INVALID)) != frame) ||
      (size == 0U) || (size > p->len))
  {
    pbuf_free(p);
    return HAL_OK;
  }

  cache_invalidate_by_addr(p->payload, size);
  p->len = (uint16_t)size;
  p->tot_len = (uint16_t)size;
  netif = get_netif_from_table(eth, channel, packet.vlan_tag);
  if ((netif == NULL) || (netif->input(p, netif) != ERR_OK))
  {
    /* HAL_BUSY would replay this descriptor with the now freed pbuf. */
    pbuf_free(p);
  }
  return HAL_OK;
}
