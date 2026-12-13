// main.c — FreeRTOS demo on OnionSoC v2.2: six tasks, four peripherals
//
//   task      prio  what it does                                  talks through
//   ------    ----  --------------------------------------------  -------------------------
//   button     6    waits for a rising edge on GPIO 4, answers on  rtos_gpio_wait (GPIO IRQ)
//                   GPIO 9 at once (interrupt-to-task latency)
//   sensor     3    every 20 ms reads a 16-bit "temperature" over  rtos_i2c_transfer (I2C IRQ)
//                   I2C (register 0x10 of the device at 0x50),     -> queue
//                   sends it to the monitor
//   monitor    2    alarm LED (GPIO 10) on above ALARM_LIMIT,      queue
//                   off below it again (with hysteresis)
//   dma        2    every 10 ms copies 1 KB to the scratchpad with  rtos_dma_memcpy (DMA IRQ)
//                   the DMA engine and verifies it
//   shell      2    line-based command shell on the UART            rtos_uart_getc / printf
//   blink      1    toggles the LED (GPIO 8) every blink_ms        vTaskDelayUntil
//
// While nothing is ready the idle task enters tickless sleep: WFI, or PMU stop
// when no stop-domain peripheral (I2C, SPI, DMA) is busy.
// The bench (tb/cocotb_sys/test_rtosdemo.py) types shell commands, changes the
// I2C device's temperature register, pulses GPIO 4, and checks the pins.
#include <stdint.h>
#include "lib.h"
#include "drivers.h"
#include "FreeRTOS.h"
#include "task.h"
#include "queue.h"
#include "rtos_drv.h"

#ifdef CONSOLE_SIM
#define DEMO_BAUD (SOC_CLK_HZ / 5u)     // simulation: 5 clocks per bit (bench uart_div = 4)
#else
#define DEMO_BAUD 115200u
#endif

#define PIN_BUTTON   4
#define PIN_LED      8
#define PIN_ANSWER   9
#define PIN_ALARM    10
#define SENSOR_ADDR  0x50
#define SENSOR_REG   0x10
#define ALARM_LIMIT  3500u
#define ALARM_HYST   100u

static QueueHandle_t temp_q;
static volatile uint32_t blink_ms = 50;
static volatile uint32_t temp_last, temp_reads, temp_errors, alarm_on;
static volatile uint32_t dma_ok, dma_bad, button_presses;

// ------------------------------------------------------------------ tasks
static void button_task(void *p) {
    (void)p;
    for (;;) {
        if (rtos_gpio_wait(PIN_BUTTON, portMAX_DELAY) != DRV_OK) continue;
        gpio_set(1u << PIN_ANSWER);                 // the measured edge
        button_presses++;
        vTaskDelay(1);
        gpio_clear(1u << PIN_ANSWER);
    }
}

static void sensor_task(void *p) {
    (void)p;
    TickType_t last = xTaskGetTickCount();
    for (;;) {
        vTaskDelayUntil(&last, pdMS_TO_TICKS(20));
        uint8_t reg = SENSOR_REG, v[2];
        if (rtos_i2c_transfer(SENSOR_ADDR, &reg, 1, v, 2) != DRV_OK) { temp_errors++; continue; }
        uint32_t t = ((uint32_t)v[0] << 8) | v[1];
        temp_last = t;
        temp_reads++;
        xQueueSend(temp_q, &t, 0);                  // drop if the monitor is behind
    }
}

static void monitor_task(void *p) {
    (void)p;
    for (;;) {
        uint32_t t;
        xQueueReceive(temp_q, &t, portMAX_DELAY);
        if (!alarm_on && t > ALARM_LIMIT)                    { alarm_on = 1; gpio_set(1u << PIN_ALARM); }
        else if (alarm_on && t + ALARM_HYST < ALARM_LIMIT)   { alarm_on = 0; gpio_clear(1u << PIN_ALARM); }
    }
}

static uint32_t dma_src[256];
static void dma_task(void *p) {
    (void)p;
    volatile uint32_t *dst = (volatile uint32_t *)SPM_BASE;   // uncached scratchpad
    uint32_t seed = 1;
    TickType_t last = xTaskGetTickCount();
    for (;;) {
        vTaskDelayUntil(&last, pdMS_TO_TICKS(10));
        for (int i = 0; i < 256; i++) dma_src[i] = seed * 2654435761u + (uint32_t)i;
        if (rtos_dma_memcpy(0, (void *)dst, dma_src, sizeof dma_src) != DRV_OK) { dma_bad++; continue; }
        int ok = 1;
        for (int i = 0; i < 256; i++) if (dst[i] != dma_src[i]) { ok = 0; break; }
        if (ok) dma_ok++; else dma_bad++;
        seed++;
    }
}

static void blink_task(void *p) {
    (void)p;
    TickType_t last = xTaskGetTickCount();
    for (;;) {
        vTaskDelayUntil(&last, pdMS_TO_TICKS(blink_ms));
        gpio_toggle(1u << PIN_LED);
    }
}

// ------------------------------------------------------------------ shell
static int streq(const char *a, const char *b) { while (*a && *a == *b) { a++; b++; } return *a == *b; }
static int starts(const char *s, const char *p) { while (*p) if (*s++ != *p++) return 0; return 1; }
static uint32_t atou(const char *s) { uint32_t v = 0; while (*s >= '0' && *s <= '9') v = v * 10u + (uint32_t)(*s++ - '0'); return v; }

static void cmd_ps(void) {
    static TaskStatus_t st[10];
    uint32_t total;
    UBaseType_t n = uxTaskGetSystemState(st, 10, &total);
    static const char *const sname[] = {"run", "ready", "block", "susp", "del", "?"};
    rtos_printf("name     prio state stackfree cpu%%\r\n");
    for (UBaseType_t i = 0; i < n; i++) {
#if configGENERATE_RUN_TIME_STATS
        uint32_t pct = total ? st[i].ulRunTimeCounter / (total / 100u + 1u) : 0;
#else
        uint32_t pct = 0;
#endif
        rtos_printf("%s%s %u    %s %u %u\r\n", st[i].pcTaskName,
                    "        " + (strlen(st[i].pcTaskName) > 8 ? 8 : strlen(st[i].pcTaskName)),
                    (uint32_t)st[i].uxCurrentPriority, sname[st[i].eCurrentState > 4 ? 5 : st[i].eCurrentState],
                    (uint32_t)st[i].usStackHighWaterMark * 4u, pct);
    }
}

static void cmd_stats(void) {
    pmu_stats_t s;
    pmu_stats(&s);
    uint32_t up = TIMER_LO;                        // mtime = clocks since start-up
    rtos_printf("uptime_ms=%u sleep_permille=%u stop_permille=%u wakes=%u\r\n",
                up / (SOC_CLK_HZ / 1000u), s.sleep_cycles / (up / 1000u + 1u),
                s.stop_cycles / (up / 1000u + 1u), s.wakes);
}

static void shell_task(void *p) {
    (void)p;
    static char line[48];
    rtos_printf("\r\nOnionSoC FreeRTOS demo. Type help.\r\n> ");
    for (;;) {
        unsigned n = 0;
        for (;;) {
            int c = rtos_uart_getc(portMAX_DELAY);
            if (c == '\r' || c == '\n') { if (n) break; else continue; }
            if (c == 8 || c == 127) { if (n) n--; continue; }
            if (n < sizeof line - 1) line[n++] = (char)c;
        }
        line[n] = 0;
        if (streq(line, "help"))
            rtos_printf("commands: ps stats sensor dma mem led <ms> help%s\r\n",
#ifdef CONSOLE_SIM
                        " exit"
#else
                        ""
#endif
            );
        else if (streq(line, "ps")) cmd_ps();
        else if (streq(line, "stats")) cmd_stats();
        else if (streq(line, "sensor"))
            rtos_printf("temp=%u reads=%u errors=%u alarm=%u\r\n", temp_last, temp_reads, temp_errors, alarm_on);
        else if (streq(line, "dma")) rtos_printf("dma ok=%u bad=%u\r\n", dma_ok, dma_bad);
        else if (streq(line, "mem"))
            rtos_printf("heap total=%u free=%u min_free=%u\r\n", (uint32_t)configTOTAL_HEAP_SIZE,
                        (uint32_t)xPortGetFreeHeapSize(), (uint32_t)xPortGetMinimumEverFreeHeapSize());
        else if (starts(line, "led ")) {
            uint32_t ms = atou(line + 4);
            if (ms >= 2 && ms <= 5000) { blink_ms = ms; rtos_printf("led period %u ms\r\n", ms); }
            else rtos_printf("led: 2..5000 ms\r\n");
        }
#ifdef CONSOLE_SIM
        else if (streq(line, "exit")) {
            rtos_printf("bye\r\n");
            while (!uart_tx_idle()) vTaskDelay(1);
            printf("@EXIT presses=%u\n", button_presses);
            sim_exit(0);
        }
#endif
        else rtos_printf("unknown: %s\r\n", line);
        rtos_printf("> ");
    }
}

// ------------------------------------------------------------------ start-up
int main(void) {
    irq_init();
    timer_init(0);
    gpio_output((1u << PIN_LED) | (1u << PIN_ANSWER) | (1u << PIN_ALARM));
    gpio_clear((1u << PIN_LED) | (1u << PIN_ANSWER) | (1u << PIN_ALARM));
    temp_q = xQueueCreate(4, sizeof(uint32_t));
    if (rtos_drv_init(DEMO_BAUD, 400000) != DRV_OK) { printf("rtos_drv_init failed\n"); return 1; }
    xTaskCreate(button_task,  "button",  192, 0, 6, 0);
    xTaskCreate(sensor_task,  "sensor",  192, 0, 3, 0);
    xTaskCreate(monitor_task, "monitor", 160, 0, 2, 0);
    xTaskCreate(dma_task,     "dma",     160, 0, 2, 0);
    xTaskCreate(shell_task,   "shell",   320, 0, 2, 0);
    xTaskCreate(blink_task,   "blink",   160, 0, 1, 0);
    printf("@READY heap_free=%u\n", (uint32_t)xPortGetFreeHeapSize());
    vTaskStartScheduler();
    return 99;
}
