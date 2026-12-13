// FreeRTOSConfig.h — kernel configuration for OnionSoC v2.2 firmware
//
// Shared by sw/rtosdemo and sw/rtosbench. Every value is chosen for a 64 KB
// SRAM, single-hart, 100 MHz (sim) / 71.4 MHz (Arty) part; the reasons are in
// docs/rtos/README.md, section "Configuration".
#ifndef FREERTOS_CONFIG_H
#define FREERTOS_CONFIG_H
#include <stdint.h>

#ifndef SOC_CLK_HZ
#define SOC_CLK_HZ 100000000u
#endif

#define configCPU_CLOCK_HZ                      SOC_CLK_HZ
#define configTICK_RATE_HZ                      1000u
#define configTICK_TYPE_WIDTH_IN_BITS           TICK_TYPE_WIDTH_32_BITS
#define configUSE_PREEMPTION                    1
#define configUSE_TIME_SLICING                  1
#define configUSE_PORT_OPTIMISED_TASK_SELECTION 1      /* clz (Zbb) picks the next task */
#define configMAX_PRIORITIES                    8
#define configMINIMAL_STACK_SIZE                160    /* words: idle task, 640 bytes */
#define configMAX_TASK_NAME_LEN                 8
#define configIDLE_SHOULD_YIELD                 1
#define configNUMBER_OF_CORES                   1

/* Memory: heap_4 (first fit with coalescing) for task stacks, TCBs, queues. */
#define configSUPPORT_DYNAMIC_ALLOCATION        1
#define configSUPPORT_STATIC_ALLOCATION         0
#ifndef configTOTAL_HEAP_SIZE
#define configTOTAL_HEAP_SIZE                   (16u * 1024u)
#endif
#define configISR_STACK_BYTES                   1024   /* port.c: shared interrupt stack */

/* Kernel features used by the demo and the benchmarks. */
#define configUSE_MUTEXES                       1
#define configUSE_RECURSIVE_MUTEXES             0
#define configUSE_COUNTING_SEMAPHORES           1
#define configUSE_TASK_NOTIFICATIONS            1
#define configTASK_NOTIFICATION_ARRAY_ENTRIES   2      /* index 1 is reserved for rtos_drv.c */
#define configUSE_QUEUE_SETS                    0
#define configQUEUE_REGISTRY_SIZE               0
#define configUSE_TIMERS                        0
#define configUSE_CO_ROUTINES                   0
#define configUSE_TRACE_FACILITY                1      /* uxTaskGetSystemState() for "ps" */
#define configUSE_STATS_FORMATTING_FUNCTIONS    0      /* would pull in sprintf */
#ifdef RTOS_RELEASE
/* Release build: no run-time statistics, no stack-overflow check, no asserts.
 * docs/rtos/RESULTS.md reports both builds; the debug checks cost real cycles
 * on every context switch (an mtime bus read, a 16-word stack-pattern compare). */
#define configGENERATE_RUN_TIME_STATS           0
#define configCHECK_FOR_STACK_OVERFLOW          0
#else
#define configGENERATE_RUN_TIME_STATS           1      /* per-task CPU time from mtime */
#define configCHECK_FOR_STACK_OVERFLOW          2      /* pattern check at every switch */
#endif
#define configRUN_TIME_COUNTER_TYPE             uint32_t
#define configRECORD_STACK_HIGH_ADDRESS         1

/* Hooks */
#define configUSE_IDLE_HOOK                     1      /* port.c: WFI when tickless is off */
#define configUSE_TICK_HOOK                     0
#define configUSE_MALLOC_FAILED_HOOK            1
#define configUSE_DAEMON_TASK_STARTUP_HOOK      0

/* Power: tickless idle, implemented by the port (port.c) with WFI or PMU stop. */
#define configUSE_TICKLESS_IDLE                 2
#define configEXPECTED_IDLE_TIME_BEFORE_SLEEP   2

/* Interrupt levels (CLIC, 0..7). Levels 1..configKERNEL_MAX_LEVEL may call
 * ...FromISR() functions and are masked by critical sections. Levels above it
 * are never masked by the kernel and must not call the FreeRTOS API. */
#define configKERNEL_MAX_LEVEL                  4u

/* API functions included */
#define INCLUDE_vTaskPrioritySet                1
#define INCLUDE_uxTaskPriorityGet               1
#define INCLUDE_vTaskDelete                     1
#define INCLUDE_vTaskSuspend                    1
#define INCLUDE_xTaskDelayUntil                 1
#define INCLUDE_vTaskDelay                      1
#define INCLUDE_xTaskGetIdleTaskHandle          1
#define INCLUDE_uxTaskGetStackHighWaterMark     1
#define INCLUDE_xTaskGetCurrentTaskHandle       1
#define INCLUDE_eTaskGetState                   0

/* Assertions stop the simulation with a message (sw/rtos/rtos_hooks.c). */
void vAssertCalled(const char *file, int line);
#ifndef RTOS_RELEASE
#define configASSERT(x) do { if (!(x)) vAssertCalled(__FILE__, __LINE__); } while (0)
#endif

#endif
