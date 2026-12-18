# ==============================================================================
# PDNode-Mini - fixes applied to the STM32CubeMX2 CMake export
# ==============================================================================
#
# STM32CubeMX2 overwrites the files below on every code generation. Each fix is
# idempotent: it only rewrites a file when the defective text is present, and it
# prints what it changed. Once the defect is corrected at its origin (pack or
# .ioc2), the fix becomes a no-op and can be removed.
#
# Every fix states the evidence it is based on. Nothing here changes a setting
# that works as generated.
# ==============================================================================

# XSPI1 runs at 72 MHz. The MX2 export selects LOW GPIO speed, which prevents
# the CLK feedback from reaching DLYB: calibration times out and main exits.
# On the board, changing PA3 OSPEEDR from 0 to 3 alone restores DLYB LNGF and
# nonzero LNG measurements. Keep all XSPI pins at VERY_HIGH speed, including
# after regeneration. The same choice is recorded in the .ioc2 pin settings.
set(_pdnm_xspi "${CMAKE_SOURCE_DIR}/generated/hal/mx_xspi1.c")
if(EXISTS "${_pdnm_xspi}")
  file(READ "${_pdnm_xspi}" _pdnm_text)
  string(REPLACE "HAL_GPIO_SPEED_FREQ_LOW" "HAL_GPIO_SPEED_FREQ_VERY_HIGH"
         _pdnm_fixed "${_pdnm_text}")
  # W25Q128JV uses SDR. RM0522 20.3.5 specifies a half-period sampling shift.
  # The generated maximum phase gives a full period: JEDEC reads DE8030
  # instead of EF4018. Half the calibrated phase reads EF4018 on this board.
  string(REPLACE "HAL_XSPI_DLYB_SetConfigDelay(&hXSPI1, p_max_clock_phase)"
         "HAL_XSPI_DLYB_SetConfigDelay(&hXSPI1, p_max_clock_phase / 2U)"
         _pdnm_fixed "${_pdnm_fixed}")
  if(NOT _pdnm_fixed STREQUAL _pdnm_text)
    file(WRITE "${_pdnm_xspi}" "${_pdnm_fixed}")
    message(STATUS "PDNode-Mini: corrected XSPI1 GPIO speed and SDR sampling phase")
  endif()
endif()
unset(_pdnm_xspi)
unset(_pdnm_fixed)

# ------------------------------------------------------------------------------
# Fix 1 - FileX pack CMakeLists.txt: unquoted path containing a space
# ------------------------------------------------------------------------------
# File    : middleware/filex/CMakeLists.txt (pack file, copied by the export)
# Defect  : if(EXISTS ${CMSIS_RTE_FOLDER}/File System/stm32_fx_driver.c)
#           The space splits the argument, CMake aborts with
#           "if given arguments ... Unknown arguments specified".
#           The export also writes the driver to user_modifiable/File_System/
#           (underscore), so the path would not match even when quoted.
# Fix     : use the folder name that exists on disk and quote the argument.
set(_pdnm_filex_cmake "${CMAKE_SOURCE_DIR}/middleware/filex/CMakeLists.txt")
if(EXISTS "${_pdnm_filex_cmake}")
  file(READ "${_pdnm_filex_cmake}" _pdnm_text)
  string(FIND "${_pdnm_text}" "/File System/stm32_fx_driver.c" _pdnm_pos)
  if(NOT _pdnm_pos EQUAL -1)
    string(REPLACE
      "if(EXISTS \${CMSIS_RTE_FOLDER}/File System/stm32_fx_driver.c)"
      "if(EXISTS \"\${CMSIS_RTE_FOLDER}/File_System/stm32_fx_driver.c\")"
      _pdnm_text "${_pdnm_text}")
    string(REPLACE
      "/File System/stm32_fx_driver.c"
      "/File_System/stm32_fx_driver.c"
      _pdnm_text "${_pdnm_text}")
    file(WRITE "${_pdnm_filex_cmake}" "${_pdnm_text}")
    message(STATUS "PDNode-Mini: fixed FileX custom-driver path in middleware/filex/CMakeLists.txt")
  endif()
endif()

# ------------------------------------------------------------------------------
# Fix 2 - USBX: host-only and device-only switches generated together
# ------------------------------------------------------------------------------
# File    : generated/middleware/ux_user.h
# Defect  : the .ioc2 holds "ux_device_side_only": true and
#           "ux_host_side_only": true, so both UX_DEVICE_SIDE_ONLY and
#           UX_HOST_SIDE_ONLY are defined. In
#           middleware/usbx/common/core/src/ux_system_initialize.c the host
#           structure is set up under "#ifndef UX_DEVICE_SIDE_ONLY" and the
#           device structure under "#ifndef UX_HOST_SIDE_ONLY". With both
#           defined neither _ux_system_host nor _ux_system_slave is assigned and
#           both stack initialisations dereference a NULL pointer.
#           This board uses both roles on one port (CDC ACM device on USB-C,
#           MSC host on front USB-A).
# Fix     : remove both switches when, and only when, both are present.
# Control : -DPDNM_FIX_USBX_DUAL_ROLE=OFF leaves the generated file untouched.
option(PDNM_FIX_USBX_DUAL_ROLE
       "Remove UX_DEVICE_SIDE_ONLY/UX_HOST_SIDE_ONLY when both are generated" ON)
set(_pdnm_ux_user "${CMAKE_SOURCE_DIR}/generated/middleware/ux_user.h")
if(PDNM_FIX_USBX_DUAL_ROLE AND EXISTS "${_pdnm_ux_user}")
  file(READ "${_pdnm_ux_user}" _pdnm_text)
  string(REGEX MATCH "\n[ \t]*#define[ \t]+UX_DEVICE_SIDE_ONLY" _pdnm_dev "${_pdnm_text}")
  string(REGEX MATCH "\n[ \t]*#define[ \t]+UX_HOST_SIDE_ONLY" _pdnm_host "${_pdnm_text}")
  if(_pdnm_dev AND _pdnm_host)
    string(REGEX REPLACE "\n[ \t]*#define[ \t]+UX_DEVICE_SIDE_ONLY"
           "\n/* #define UX_DEVICE_SIDE_ONLY */ /* PDNode-Mini: dual role, see firmware/cmake/mx2_export_fixes.cmake */"
           _pdnm_text "${_pdnm_text}")
    string(REGEX REPLACE "\n[ \t]*#define[ \t]+UX_HOST_SIDE_ONLY"
           "\n/* #define UX_HOST_SIDE_ONLY */ /* PDNode-Mini: dual role, see firmware/cmake/mx2_export_fixes.cmake */"
           _pdnm_text "${_pdnm_text}")
    file(WRITE "${_pdnm_ux_user}" "${_pdnm_text}")
    message(STATUS "PDNode-Mini: removed UX_DEVICE_SIDE_ONLY and UX_HOST_SIDE_ONLY from generated/middleware/ux_user.h (both were defined)")
  endif()
endif()

unset(_pdnm_text)
unset(_pdnm_pos)
unset(_pdnm_dev)
unset(_pdnm_host)
unset(_pdnm_filex_cmake)
unset(_pdnm_ux_user)

# ST LwIP 2.5.1 takes a reference per TX segment but releases only the
# chain head, and replays a freed RX buffer when the TCP/IP queue fills.
# Replace the callbacks in the build copy only. They use the pack's private
# queue and cache helpers, so must be compiled in the same translation unit.
function(pdnm_fix_lwip_ethernet source)
  set(code "${${source}}")
  foreach(signature "hal_status_t tx_complete_cb" "hal_status_t rx_complete_cb"
                    "err_t lwip_eth_interface_low_level_output")
    # Prototypes are static or in the header. Each definition starts at
    # column zero and ends at the next closing brace at column zero.
    string(FIND "${code}" "\n${signature}(" start)
    string(FIND "${code}" "\n${signature}(" last REVERSE)
    if(start LESS 0 OR NOT start EQUAL last)
      message(FATAL_ERROR "Review LwIP Ethernet pack change near '${signature}'")
    endif()
    string(SUBSTRING "${code}" 0 ${start} prefix)
    string(SUBSTRING "${code}" ${start} -1 tail)
    string(FIND "${tail}" "\n}" stop)
    if(stop LESS 0)
      message(FATAL_ERROR "Missing end of LwIP function '${signature}'")
    endif()
    math(EXPR after "${stop} + 2")
    string(SUBSTRING "${tail}" ${after} -1 suffix)
    set(code "${prefix}${suffix}")
  endforeach()

  # HAL will not call tx_complete_cb for a rejected TX request.
  set(retry "} while (hal_status == HAL_BUSY);")
  string(FIND "${code}" "${retry}" pos)
  if(pos LESS 0)
    message(FATAL_ERROR "Review LwIP Ethernet TX worker error handling")
  endif()
  string(REPLACE "${retry}" "${retry}\n        if (hal_status != HAL_OK) { pbuf_free(message.pbuf); }"
         code "${code}")
  string(REPLACE "MX_LWIP_MAX_ETH_TX_BUFFERS * sizeof(hal_eth_buffer_t *)"
                 "MX_LWIP_MAX_ETH_TX_BUFFERS * sizeof(*eth_tx_buffer)" code "${code}")
  string(APPEND code "\n#include \"eth_buffers.h\"\n")
  set(${source} "${code}" PARENT_SCOPE)
endfunction()

# ------------------------------------------------------------------------------
# Linker script: memory regions from the build
# ------------------------------------------------------------------------------
# The generated linker script places an image at the start of the flash and
# gives it the whole flash and the whole RAM. The images of this project are
# linked for their partitions (firmware/CONFIG.h, CFG_PART_*): firmware.cmake
# passes origin and length as the symbols __pdnm_rom_org, __pdnm_rom_len and
# __pdnm_ram_len. The two memory regions of the script are changed to take
# these symbols; without them the script works as it was generated.
# The section .pdnm_descriptor is added at the end of the ROM region. It
# holds the image header the bootloader checks an image against.
file(GLOB _pdnm_ld_files "${CMAKE_SOURCE_DIR}/user_modifiable/Device/*/*_flash.ld")
foreach(_pdnm_ld ${_pdnm_ld_files})
  file(READ "${_pdnm_ld}" _pdnm_text)
  if(NOT _pdnm_text MATCHES "__pdnm_rom_org")
    string(REGEX REPLACE "ROM \\(rx\\) : org = (0x[0-9A-Fa-f]+), len = (0x[0-9A-Fa-f]+)"
           "ROM (rx) : org = DEFINED(__pdnm_rom_org) ? __pdnm_rom_org : \\1, len = DEFINED(__pdnm_rom_len) ? __pdnm_rom_len : \\2"
           _pdnm_text "${_pdnm_text}")
    string(REGEX REPLACE "RAM \\(xrw\\) : org = (0x[0-9A-Fa-f]+), len = (0x[0-9A-Fa-f]+)"
           "RAM (xrw) : org = \\1, len = DEFINED(__pdnm_ram_len) ? __pdnm_ram_len : \\2"
           _pdnm_text "${_pdnm_text}")
    if(NOT _pdnm_text MATCHES "__pdnm_rom_org" OR NOT _pdnm_text MATCHES "__pdnm_ram_len")
      message(FATAL_ERROR "PDNode-Mini: memory regions ROM and RAM not found in ${_pdnm_ld}")
    endif()
    file(WRITE "${_pdnm_ld}" "${_pdnm_text}")
    message(STATUS "PDNode-Mini: memory regions of ${_pdnm_ld} take their size from the build")
  endif()
  if(NOT _pdnm_text MATCHES "pdnm_descriptor")
    file(APPEND "${_pdnm_ld}" "
SECTIONS
{
  .pdnm_descriptor (ORIGIN(ROM) + LENGTH(ROM) - 64) :
  {
    KEEP(*(.pdnm_descriptor))
  } >ROM
}
")
    message(STATUS "PDNode-Mini: section .pdnm_descriptor added to ${_pdnm_ld}")
  endif()
endforeach()
unset(_pdnm_ld_files)
unset(_pdnm_text)
