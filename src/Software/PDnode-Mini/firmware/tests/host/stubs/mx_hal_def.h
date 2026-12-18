/**
 * @file    mx_hal_def.h
 * @brief   Stand-in for the generated HAL header in the PC-side tests. Only
 *          the declarations used by the firmware sources under test are
 *          present (the MDIO access of port/mx_phy1.c); the test programs
 *          implement the functions.
 */

#ifndef MX_HAL_DEF_H
#define MX_HAL_DEF_H

#include <stdint.h>

/** Result of a HAL function. */
typedef enum
{
  HAL_OK = 0,   /**< Success. */
  HAL_ERROR = 1 /**< Failure. */
} hal_status_t;

/** Handle of the Ethernet controller; the tests do not look at the content. */
typedef struct
{
  int x; /**< Placeholder member. */
} hal_eth_handle_t;

/**
 * @brief  Handle of ETH1.
 * @param  None
 * @return Handle.
 */
hal_eth_handle_t *mx_eth1_gethandle(void);

/**
 * @brief  Read a PHY register through MDIO (clause 22).
 * @param  heth      Handle.
 * @param  phy_addr  PHY address.
 * @param  reg       Register address.
 * @param  value     Receives the register content.
 * @return ::HAL_OK on success.
 */
hal_status_t HAL_ETH_MDIO_C22ReadData(hal_eth_handle_t *heth, uint32_t phy_addr, uint32_t reg, uint16_t *value);

/**
 * @brief  Write a PHY register through MDIO (clause 22).
 * @param  heth      Handle.
 * @param  phy_addr  PHY address.
 * @param  reg       Register address.
 * @param  value     Value to write.
 * @return ::HAL_OK on success.
 */
hal_status_t HAL_ETH_MDIO_C22WriteData(hal_eth_handle_t *heth, uint32_t phy_addr, uint32_t reg, uint16_t value);

#endif /* MX_HAL_DEF_H */
