# PDNode-Mini - RAM budget

State: 2026-12-16, release build of the application of firmware 1.0.1 (`PDnode-Mini_cmake/build/PDNMINI_v101_release`, `python firmware/tools/build.py build`), figures from the section table and the map file of `PDNMINI_Firmware_v101.elf`. Only the release configuration is built.

All figures are what the linker reserved. **None of them is a measurement of what is used at run time.** How much of the FreeRTOS heap, the pools and the stacks is used is only known after a run on the hardware. The parameters for that are listed in section 4.

While `/api/history` or `/api/history/batch` is answered, one history page of 1576 bytes plus allocation overhead is taken from the FreeRTOS heap; a batch request reads all its channels into the same page. The browser holds the graph arrays and complete CSV downloads. Every open web connection uses one LwIP netconn and one TCP control block: the listener, the SNMP socket and four web connections take 6 of the 8 netconns (`MEMP_NUM_NETCONN`). The measurement logger is listed as `measure-log` in the stack diagnostics; its allocation is described in [Measurement logging](19-measurement-logging.md).

The linker output does not show the headroom at run time. A run on the board with USB, network, CAN, a firmware upload and a history export at the same time has to read the stack high-water marks and `sys.heap_min_free` (section 4).

## 1. Overview

SRAM: 262144 bytes at 0x20000000 (linker script of the device pack).

| Area | Address range | Bytes | Share |
|---|---|---:|---:|
| Initialised and zero-initialised data (`.data` 520, `.bss` 259688) | 0x20000000 - 0x2003F86F | 260208 | 99.3 % |
| C library heap (`.heap`, linker script `HEAP_SIZE`) | 0x2003F870 - 0x2003FA6F | 512 | 0.2 % |
| Main stack (`.stack`, linker script `STACK_SIZE`): start-up code and all interrupt handlers | 0x2003FA70 - 0x2003FE6F | 1024 | 0.4 % |
| Not assigned | 0x2003FE70 - 0x2003FFEF | 384 | 0.1 % |
| Boot request word (not used by any image, Internal flash layout section 5) | 0x2003FFF0 - 0x2003FFFF | 16 | 0.0 % |

The size printed at the end of a build (`arm-none-eabi-size`: data 520, bss 261224) counts the C library heap and the main stack as part of `bss`. It is the first three rows together, 261744 bytes.

The static data is almost completely made of memory blocks that are handed out at run time: the FreeRTOS heap, the USBX pool, the LwIP pools and heap and the task stacks are 227343 bytes, 87 percent of the static data. That the linker reports the RAM as nearly full therefore says how much was reserved for these blocks, not how much the firmware uses.

## 2. Static allocations

Input sections of `.data` and `.bss` in the map file, grouped by owner.

| Block | Bytes | Size set by | Owner |
|---|---:|---|---|
| FreeRTOS heap (`ucHeap`) | 98304 | `configTOTAL_HEAP_SIZE` in the generated `FreeRTOSConfig.h` | STM32CubeMX2 |
| USBX memory pool (`s_pool`) | 49153 | `CFG_USBX_POOL_BYTES` | `CONFIG.h` B3 |
| LwIP packet buffer pool | 31057 | `PBUF_POOL_SIZE` 20 x `PBUF_POOL_BUFSIZE` 1536 in the generated `lwipopts.h` | STM32CubeMX2 |
| Application task stacks | 28160 | `CFG_TASK_*_STACK` | `CONFIG.h` B1 |
| LwIP heap (`ram_heap`) | 16419 | `MEM_SIZE` 16384 | STM32CubeMX2 |
| Interface buffers (web server 3092, command line 1253, SNMP 972, CAN protocol 326) | 5643 | `CFG_HTTP_*`, `CFG_CLI_*`, `CFG_SNMP_PACKET_MAX` | `CONFIG.h` B3 |
| LwIP other pools (TCP 1315, netconn 387, fragments 363, UDP, timers, ...) | 4250 | `MEMP_NUM_*` | STM32CubeMX2 |
| LwIP and Ethernet, other static data (DNS table 1164, mDNS 878, Ethernet interface 712, statistics 288, ARP 241, sockets 228, PHY binding and network service, ...) | 4273 | LwIP options | STM32CubeMX2, Firmware |
| Configuration, calibration, authentication (two copies of the configuration 944 each, record buffer 1024, calibration 314, sessions 302, ...) | 3799 | Size of the records | Firmware |
| USB controller handles, descriptors, file system state | 2791 | Middleware | STM32CubeMX2 |
| Event log | 2788 | `CFG_SYSLOG_ENTRIES` x (`CFG_SYSLOG_TEXT_MAX` + 12) | `CONFIG.h` B3 |
| Health flags, their causes and history, task list and stack scan (causes 960, task scan 864, stacks 576, ...) | 2781 | `HEALTH_DETAIL_MAX`, task list of 24 | Firmware |
| Firmware update and USB stick buffers (USB stick 1505, firmware store 1024, update state 106) | 2635 | `CFG_FWUP_BUFFER_BYTES`, `CFG_USB_FILE_BUFFER_BYTES`, `CFG_FWUP_USB_NAME_MAX`, `CFG_FWUP_USB_FILES_MAX` | `CONFIG.h` |
| FreeRTOS kernel data (idle and timer task stacks 1024, ready lists 640, timers 304, ...) | 2453 | `configMINIMAL_STACK_SIZE`, `configTIMER_TASK_STACK_DEPTH` | STM32CubeMX2 |
| Other static data of services, drivers, HAL handles and C library (C library 328, USB-A ports 208, SMBus 181, power monitor 120, measurement logging 92, ...) | 1920 | - | Firmware |
| CAN receive queue and state | 1365 | `CFG_CAN_RX_QUEUE_LEN` | `CONFIG.h` B3 |
| USB-PD ports (port state 672, work state of the ports, profiles) | 1356 | `CFG_PD_PORT_COUNT` | Firmware |
| Application task control blocks (8 x 112) and state of the application | 902 | 8 tasks | Firmware |
| Alignment gaps | 159 | - | Linker |
| **Sum** | **260208** | | |

### Application task stacks

All application tasks are created with static stacks, so their memory is part of the table above and not of the FreeRTOS heap.

| Task | Stack words | Bytes |
|---|---:|---:|
| Web server | 1536 | 6144 |
| USB | 1024 | 4096 |
| SNMP | 1024 | 4096 |
| Command line | 1024 | 4096 |
| Network | 768 | 3072 |
| Power | 640 | 2560 |
| CAN | 640 | 2560 |
| Supervisor | 384 | 1536 |
| **Sum** | | **28160** |

The stack sizes are estimates and have not been measured.

## 3. Memory taken from the FreeRTOS heap at run time

The middleware creates these objects at run time and takes their memory from the 98304-byte FreeRTOS heap. The units were checked in the source of the packs.

| Consumer | Configured size | Bytes | Source |
|---|---|---:|---|
| LwIP TCP/IP thread | `TCPIP_THREAD_STACKSIZE` 2048, in words because `LWIP_FREERTOS_THREAD_STACKSIZE_IS_STACKWORDS` is 1 | 8192 | `lwipopts.h`, `sys_arch.c` of the LwIP pack |
| LwIP data worker thread | `MX_LWIP_DATA_WORKER_STACK_SIZE` 8192 bytes | 8192 | `mx_lwip.h`, `eth_interface_freertos.c` |
| LwIP link monitor thread | `MX_LWIP_LINK_MONITOR_STACK_SIZE` 1024 bytes | 1024 | `mx_lwip.h`, `eth_interface_freertos.c` |
| USBX application thread, device | `UX_DEVICE_APP_THREAD_STACK_SIZE` 1024, passed to `xTaskCreate()` unchanged, i.e. in words | 4096 | `mx_usbx_app.h`, `mx_usbx_device.c` |
| USBX application thread, host | `UX_HOST_APP_THREAD_STACK_SIZE` 1024, passed to `xTaskCreate()` unchanged, i.e. in words | 4096 | `mx_usbx_app.h`, `mx_usbx_host.c` |
| USBX host threads: enumeration, controller, storage class | 2048 bytes each (`UX_HOST_ENUM_THREAD_STACK_SIZE`, `UX_HOST_HCD_THREAD_STACK_SIZE`, `UX_HOST_CLASS_STORAGE_THREAD_STACK_SIZE`) | 6144 | `ux_user.h`; the FreeRTOS port of USBX creates threads with `xTaskCreate()` |
| USBX device class threads | `UX_THREAD_STACK_SIZE` 2048 bytes each; number not determined | - | `ux_user.h` |
| Task control blocks of these threads | not determined | - | - |
| LwIP mailboxes | TCP/IP 20, UDP receive 10, TCP receive 10, accept 10 entries each | - | `lwipopts.h` |
| Measurement logger task (`measure-log`) | `CFG_TASK_MEAS_STACK` 640 words | 2560 | `CONFIG.h` B1, `measurement_log.c` |
| Measurement logger: queue, mutex, task control block, allocation overhead | `CFG_MEAS_QUEUE_DEPTH` 64 samples. The logger takes about 10.1 KB in all (2026-12-08); this row is that figure less the stack | about 7800 | `CONFIG.h`, Measurement logging |
| History page while `/api/history` or `/api/history/batch` is answered | one `meas_page_t`, released after the reply | 1576 | `measurement_log.h` |
| Mutexes, semaphores and queues of LwIP, USBX and the thread-safe C library | not determined | - | - |
| **Sum of the stacks with a known size** | | **34304** | |

The stacks with a known size take about 35 percent of the heap; with the queue of the logger and a history page about 44 percent. The remaining consumers are small objects (queues, semaphores, task control blocks) whose number is not known from the build. How much of the heap is in use cannot be read from the build. The firmware reports it at run time (section 4).

## 4. Measuring the real use

No stack, heap or pool is reduced on an estimate. The firmware measures the use at run time and reports it on every interface. The Diagnostics page of the web interface shows all of it.

| Quantity | Parameter | Meaning |
|---|---|---|
| FreeRTOS heap | `sys.heap_size`, `sys.heap_free`, `sys.heap_min_free` | Size, free bytes now, smallest free value since the start |
| Task stacks | `sys.task_count`, `sys.task_name.<n>`, `sys.task_stack_free.<n>`, `sys.task_supervised.<n>` | Stack that was never used since the start (FreeRTOS high-water mark), in bytes, for every task of the scheduler: application tasks and the tasks the middleware creates (LwIP, USBX, timer, idle). Read every 5 s (`CFG_STACK_SCAN_PERIOD_MS`) by the supervisor task. Up to 24 tasks |
| USBX pool | `usb.pool_size`, `usb.pool_free`, `usb.pool_min_free` | Size, free bytes now, smallest free value since the start |
| LwIP heap | `net.heap_size`, `net.heap_used`, `net.heap_max_used`, `net.heap_errors` | Size, bytes in use, largest use and failed allocations since the start |
| LwIP receive buffers | `net.pbuf_count`, `net.pbuf_used`, `net.pbuf_max_used`, `net.pbuf_errors` | Number of buffers of the pool, in use, largest use and failed allocations since the start |

What the measurement depends on:

| Setting | Where | Without it |
|---|---|---|
| `configUSE_TRACE_FACILITY` = 1 | `PDnode-Mini.ioc2` (`use_trace_facility`), generated `FreeRTOSConfig.h` | The task list holds only the tasks of the application |
| `UX_ENABLE_MEMORY_STATISTICS` | Compile definition in `firmware/cmake/firmware.cmake`; the USBX configuration of STM32CubeMX2 has no parameter for it | `usb.pool_min_free` is reported as not available |
| `LWIP_STATS`, `MEM_STATS`, `MEMP_STATS` | Defaults of the generated LwIP configuration | The `net.heap_*` and `net.pbuf_*` parameters are reported as not available |

The main stack (start-up code and interrupt handlers) has no such parameter.

Procedure: run the device for 24 hours with all interfaces in use (web page open, SNMP polled, metrics scraped, CAN traffic, USB console, one firmware upload, one USB stick update), then read the groups. A budget is sound when its minimum stays above 25 percent of the block. Not yet done: nothing has been run on the hardware.

### USB host configuration

The front connector serves one memory stick. The USBX host stack is configured for that in `PDnode-Mini.ioc2`: `UX_MAX_DEVICES` 2 (the stick and the root hub entry), `UX_MAX_ED` 8, device-only and host-only switches both off. The other host settings are the generated ones (`UX_MAX_TD` 128, `UX_MAX_ISO_TD` 1, `UX_MAX_HCD` 2, `UX_MAX_CLASSES` 2, `UX_HOST_CLASS_STORAGE_MAX_MEDIA` 2, `UX_HOST_CLASS_STORAGE_MEMORY_BUFFER_SIZE` 8192).

Memory the host stack takes from the 49152-byte USBX pool with one memory stick, calculated from the structure sizes of this build:

| Object | Calculation | Bytes |
|---|---|---:|
| Host class table | 2 x 88 | 176 |
| Device table | `UX_MAX_DEVICES` 2 x 276 | 552 |
| Host controller table | `UX_MAX_HCD` 2 x 148 | 296 |
| STM32 host controller driver and its endpoint list | 36 + `UX_MAX_ED` 8 x 72 | 612 |
| Media table of the storage class | `UX_HOST_CLASS_STORAGE_MAX_MEDIA` 2 x 9376 | 18752 |
| Storage class instance and its media buffer | 196 + 8192 | 8388 |
| Configuration, interface, three endpoints and descriptor buffers of the stick | 48 + 56 + 3 x 116 + about 600 | about 1050 |
| **Sum** | | **about 29800** |

This is 61 percent of the pool, without the block headers of the pool. With the values STM32CubeMX2 generates by default (`UX_MAX_DEVICES` 127, `UX_MAX_ED` 80) the device table and the endpoint list alone would take 40812 bytes. The figure is a calculation. The real value is `usb.pool_min_free` after a USB stick was used, and it has not been measured. The threads of the host stack take their stacks from the FreeRTOS heap (section 3).

## 5. Findings

| No. | Finding | Consequence | Where to change |
|---:|---|---|---|
| 1 | 384 bytes are not assigned (2026-12-16; 3448 on 2026-12-06). Every budget in section 2 has its own unused part, which is not known yet | The device is not out of RAM, but nothing can be added without taking it from another block | - |
| 2 | The main stack is 1024 bytes and serves all interrupt handlers (Ethernet, USB, FDCAN, I2C, XSPI, timers). Its use has not been measured | An overflow would overwrite the C library heap area below it | `STACK_SIZE` of the linker script; only 384 bytes are unassigned, more has to be taken from another block (step 4 of section 6) |
| 3 | Closed. `UX_MAX_DEVICES` and `UX_MAX_ED` are set for one memory stick in `PDnode-Mini.ioc2`; the host stack needs about 30 KB of the 48 KB pool (section 4) | - | - |
| 4 | USB device and USB host never run at the same time, and both take their memory from the same pool | The pool only has to cover the larger of the two | `CFG_USBX_POOL_BYTES` after the measurement |
| 5 | The LwIP packet buffer pool holds 20 buffers of 1536 bytes | 31 KB; the number of buffers follows from the TCP window (3 segments) and the number of connections | `PBUF_POOL_SIZE` in STM32CubeMX2 after the measurement (LwIP statistics are enabled in the build) |
| 6 | The FreeRTOS heap is the largest block. The stacks that are known to be created on it add up to 34304 bytes (section 3); the other consumers are small objects | The heap is expected to be used to less than half, which would make it the largest possible saving. This is an estimate, not a measurement | `configTOTAL_HEAP_SIZE` in STM32CubeMX2 after `sys.heap_min_free` has been read on the hardware |

No stack, heap or pool size has been changed on the basis of these findings: without a measurement on the hardware a reduction would be a guess.

## 6. Steps after the measurement

Steps 3 and 4 are a proposal. They need the measurement and a decision.

1. Done: USB host configuration for one memory stick, memory statistics of USBX, LwIP and FreeRTOS, stack measurement of all tasks.
2. Run the procedure of section 4 and read `sys.heap_min_free`, `sys.task_stack_free`, `usb.pool_min_free`, `net.heap_max_used` and `net.pbuf_max_used`.
3. Set `configTOTAL_HEAP_SIZE`, `CFG_USBX_POOL_BYTES` and the task stacks so that each measured minimum stays above 25 percent of its block. If the estimate of finding 6 holds, a FreeRTOS heap of 49152 bytes would release 48 KB.
4. Give part of the released memory to the main stack (finding 2) and keep the rest unassigned as reserve.
