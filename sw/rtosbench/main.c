// main.c — measurements of the OnionSoC FreeRTOS port (tb/cocotb_sys/test_rtos.py)
//
// One "runner" task (priority 1) runs the tests one after another. Each test
// creates its helper tasks, blocks until they report back, prints results as
//   @R <name> <value>          (picked up by the bench and docs/rtos/RESULTS.md)
//   [PASS]/[FAIL] <check>
// and deletes the helpers. All times are core clock cycles (mcycle) unless the
// name ends in _mt (mtime, which keeps counting while the core sleeps).
#include <stdint.h>
#include "lib.h"
#include "drivers.h"
#include "FreeRTOS.h"
#include "task.h"
#include "semphr.h"

#ifndef BSTACK
#define BSTACK 256          /* helper task stack, words */
#endif
static int failures;
static void check(const char *what, int ok) {
    printf("  [%s] %s\n", ok ? "PASS" : "FAIL", what);
    if (!ok) failures++;
}
static void result(const char *name, uint32_t v) { printf("@R %s %u\n", name, v); }

typedef struct { uint32_t min, max, sum, n; } stat_t;
static void st_reset(stat_t *s) { s->min = 0xFFFFFFFFu; s->max = 0; s->sum = 0; s->n = 0; }
static void st_add(stat_t *s, uint32_t v) {
    if (v < s->min) s->min = v;
    if (v > s->max) s->max = v;
    s->sum += v; s->n++;
}
static void st_print(const char *name, const stat_t *s) {
    printf("@R %s_min %u\n@R %s_avg %u\n@R %s_max %u\n", name, s->min, name, s->n ? s->sum / s->n : 0, name, s->max);
}

static TaskHandle_t runner;
static void done(void) { xTaskNotifyGive(runner); vTaskSuspend(NULL); }
static void wait_done(int n) { while (n--) ulTaskNotifyTake(pdFALSE, portMAX_DELAY); }

extern uint8_t *const port_isr_stack_base;
extern const uint32_t port_isr_stack_bytes;
extern volatile uint8_t port_tickless_enabled, port_stop_enabled;
extern volatile uint32_t port_idle_sleeps, port_idle_stops;
static inline uint32_t get_sp(void) { uint32_t v; __asm__ volatile("mv %0, sp" : "=r"(v)); return v; }
static int on_isr_stack(uint32_t sp) {
    uint32_t b = (uint32_t)port_isr_stack_base;
    return sp >= b && sp <= b + port_isr_stack_bytes;
}

// ------------------------------------------------------------------ 1. yield
#define NYIELD 100
static volatile uint32_t y_t0, y_t1, y_seq_ok = 1, y_last = 2;
static void yield_task(void *p) {
    uint32_t me = (uint32_t)p;
    if (me == 0) y_t0 = cycles();
    for (int i = 0; i < NYIELD; i++) {
        if (y_last == me) y_seq_ok = 0;      // must strictly alternate A, B, A, B
        y_last = me;
        taskYIELD();
    }
    if (me == 1) y_t1 = cycles();
    done();
}

// ------------------------------------------------------------------ 2/3. handoff
#define NHAND 50
static TaskHandle_t h_hi;
static SemaphoreHandle_t h_sem;
static volatile uint32_t h_t0, h_mode;
static stat_t st_wake, st_round;
static void hand_hi(void *p) {
    (void)p;
    for (int i = 0; i < NHAND; i++) {
        if (h_mode == 0) ulTaskNotifyTake(pdTRUE, portMAX_DELAY);
        else xSemaphoreTake(h_sem, portMAX_DELAY);
        uint32_t t = cycles();
        if (i) st_add(&st_wake, t - h_t0);   // first one pays I-cache misses
    }
    done();
}
static void hand_lo(void *p) {
    (void)p;
    uint32_t prev = 0;
    for (int i = 0; i < NHAND; i++) {
        uint32_t t = cycles();
        if (i > 1) st_add(&st_round, t - prev);
        prev = t;
        h_t0 = cycles();
        if (h_mode == 0) xTaskNotifyGive(h_hi);
        else xSemaphoreGive(h_sem);
    }
    done();
}

// ------------------------------------------------------------------ 4. ISR -> task
#define NISR 40
#define ID_ISR_COMMON 24
#define ID_ISR_VEC    25
static TaskHandle_t i_task;
static volatile uint32_t i_tp, i_ti, i_sp;
static stat_t st_pend_isr, st_pend_task, st_isr_task;
static void isr_common(void) {
    i_ti = cycles();
    i_sp = get_sp();
    BaseType_t w = pdFALSE;
    vTaskNotifyGiveFromISR(i_task, &w);
    portYIELD_FROM_ISR(w);
}
static void __attribute__((interrupt("machine"))) isr_vec(void) {
    i_ti = cycles();
    i_sp = get_sp();
    BaseType_t w = pdFALSE;
    vTaskNotifyGiveFromISR(i_task, &w);
    portYIELD_FROM_ISR(w);
}
static volatile uint32_t i_id, i_sp_ok;
static void isr_hi(void *p) {
    (void)p;
    for (int i = 0; i < NISR; i++) {
        ulTaskNotifyTake(pdTRUE, portMAX_DELAY);
        uint32_t t = cycles();
        if (i) {
            st_add(&st_pend_isr, i_ti - i_tp);
            st_add(&st_pend_task, t - i_tp);
            st_add(&st_isr_task, t - i_ti);
        }
    }
    done();
}
static void isr_lo(void *p) {
    (void)p;
    for (int i = 0; i < NISR; i++) {
        i_tp = cycles();
        irq_pend(i_id);
        for (volatile int k = 0; k < 20; k++) { }
        if (i == 1) i_sp_ok = on_isr_stack(i_sp);
    }
    done();
}

// ------------------------------------------------------------------ 5. zero-latency level
#define ID_KERN  26     // level 3: kernel-aware, masked by critical sections
#define ID_FAST  27     // level 7: above configKERNEL_MAX_LEVEL, never masked
static volatile uint32_t z_tk, z_tf;
static void isr_kern(void) { z_tk = cycles(); }
static void __attribute__((interrupt("machine"))) isr_fast(void) { z_tf = cycles(); }
static volatile uint32_t z_p_crit, z_exit_crit, z_k_crit, z_f_crit, z_p_mie, z_k_mie, z_f_mie;
static void zero_task(void *p) {
    (void)p;
    for (int round = 0; round < 3; round++) {          // round 0 warms the caches
        // a) FreeRTOS critical section: threshold raised to KERNEL_MAX (level 4)
        taskENTER_CRITICAL();
        uint32_t t0 = cycles();
        irq_pend(ID_KERN);
        irq_pend(ID_FAST);
        while (cycles() - t0 < 2000) { }
        z_exit_crit = cycles() - t0;
        taskEXIT_CRITICAL();
        for (volatile int k = 0; k < 20; k++) { }
        z_p_crit = t0; z_k_crit = z_tk - t0; z_f_crit = z_tf - t0;
        // b) the classic way: mstatus.MIE off masks everything
        uint32_t s = irq_save();
        t0 = cycles();
        irq_pend(ID_KERN);
        irq_pend(ID_FAST);
        while (cycles() - t0 < 2000) { }
        irq_restore(s);
        for (volatile int k = 0; k < 20; k++) { }
        z_k_mie = z_tk - t0; z_f_mie = z_tf - t0;
    }
    done();
}

// ------------------------------------------------------------------ 6. tick cost
static volatile uint32_t t_gaps, t_ticks;
static stat_t st_tick;
static void tick_task(void *p) {
    // Spin on mcycle for 20 tick periods. Each time the tick interrupt runs, the
    // loop sees a jump in mcycle: that jump is the full cost of one tick (entry,
    // tick handler, exit, and any cache lines it evicted from under the task).
    (void)p;
    vTaskDelay(1);                                     // start just after a tick
    const uint32_t span = 20u * (configCPU_CLOCK_HZ / configTICK_RATE_HZ);
    uint32_t t0 = cycles(), prev = t0, now;
    do {
        now = cycles();
        uint32_t d = now - prev;
        if (d > 40) { t_gaps++; st_add(&st_tick, d); }
        prev = now;
    } while (now - t0 < span);
    t_ticks = 20;
    done();
}

// ------------------------------------------------------------------ 7. idle / sleep
#define NBLINK 6
#define BLINK_TICKS 10
static volatile uint32_t b_mt[NBLINK + 1];
static void blink_task(void *p) {
    (void)p;
    TickType_t last = xTaskGetTickCount();
    for (int i = 0; i <= NBLINK; i++) {
        vTaskDelayUntil(&last, BLINK_TICKS);
        b_mt[i] = TIMER_LO;
        gpio_toggle(1u << 8);
    }
    done();
}

__attribute__((unused)) static void run_sleep(const char *tag, int tickless, int stop) {
    port_tickless_enabled = (uint8_t)tickless;
    port_stop_enabled = (uint8_t)stop;
    vTaskDelay(2);
    pmu_stats_reset();
    port_idle_sleeps = port_idle_stops = 0;
    uint32_t m0 = TIMER_LO;
    TaskHandle_t t;
    xTaskCreate(blink_task, "blink", 256, 0, 2, &t);
    wait_done(1);
    uint32_t span = TIMER_LO - m0;
    pmu_stats_t s;
    pmu_stats(&s);
    vTaskDelete(t);
    // Blink periods: wake k is at a fixed offset from tick boundary k*10, so the
    // differences must all be 10 ticks; any drift would show up here.
    uint32_t per_min = 0xFFFFFFFFu, per_max = 0;
    for (int i = 1; i <= NBLINK; i++) {
        uint32_t d = b_mt[i] - b_mt[i - 1];
        if (d < per_min) per_min = d;
        if (d > per_max) per_max = d;
    }
    printf("@R sleep_%s_span_mt %u\n@R sleep_%s_sleep_mt %u\n@R sleep_%s_stop_mt %u\n@R sleep_%s_wakes %u\n",
           tag, span, tag, s.sleep_cycles, tag, s.stop_cycles, tag, s.wakes);
    printf("@R sleep_%s_permille %u\n@R sleep_%s_period_min_mt %u\n@R sleep_%s_period_max_mt %u\n",
           tag, s.sleep_cycles / (span / 1000u), tag, per_min, tag, per_max);
    printf("@R sleep_%s_idle_sleeps %u\n@R sleep_%s_idle_stops %u\n", tag, port_idle_sleeps, tag, port_idle_stops);
    uint32_t want = BLINK_TICKS * (configCPU_CLOCK_HZ / configTICK_RATE_HZ);
    check("blink period exactly 10 ticks (+-200 clocks jitter, no drift)",
          per_min + 200 >= want && per_max <= want + 200);
}

// ------------------------------------------------------------------ runner
static uint32_t isr_stack_unused(void) {
    uint32_t n = 0;
    while (n < port_isr_stack_bytes && port_isr_stack_base[n] == 0xA5) n++;
    return n;
}

static void runner_task(void *p) {
    (void)p;
    TaskHandle_t a, b;
    printf("@START\n");

    // 1. task-to-task yield, equal priority
    vTaskSuspendAll();                 // create both before either runs
    xTaskCreate(yield_task, "yA", BSTACK, (void *)0, 3, &a);
    xTaskCreate(yield_task, "yB", BSTACK, (void *)1, 3, &b);
    xTaskResumeAll();
    wait_done(2);
    result("yield_cycles", (y_t1 - y_t0) / (2 * NYIELD));
    check("two equal-priority tasks alternate on every taskYIELD()", y_seq_ok);
    result("stack_free_yield_task_words", uxTaskGetStackHighWaterMark(a));
    vTaskDelete(a); vTaskDelete(b);

    // 2. notification and 3. semaphore handoff to a higher-priority task
    for (h_mode = 0; h_mode < 2; h_mode++) {
        st_reset(&st_wake); st_reset(&st_round);
        if (h_mode) h_sem = xSemaphoreCreateBinary();
        xTaskCreate(hand_hi, "hHi", BSTACK, 0, 5, &h_hi);
        xTaskCreate(hand_lo, "hLo", BSTACK, 0, 4, &b);
        wait_done(2);
        st_print(h_mode ? "sem_give_to_wake" : "notify_give_to_wake", &st_wake);
        st_print(h_mode ? "sem_round_trip" : "notify_round_trip", &st_round);
        check(h_mode ? "semaphore: every give woke the waiter" : "notify: every give woke the waiter",
              st_wake.n == NHAND - 1);
        vTaskDelete(h_hi); vTaskDelete(b);
        if (h_mode) vSemaphoreDelete(h_sem);
    }

    // 4. interrupt -> task, through the common entry and hardware vectored
    for (int v = 0; v < 2; v++) {
        st_reset(&st_pend_isr); st_reset(&st_pend_task); st_reset(&st_isr_task);
        i_id = v ? ID_ISR_VEC : ID_ISR_COMMON;
        i_sp_ok = 0;
        xTaskCreate(isr_hi, "iHi", BSTACK, 0, 6, &i_task);
        xTaskCreate(isr_lo, "iLo", BSTACK, 0, 3, &b);
        wait_done(2);
        st_print(v ? "vec_pend_to_isr" : "isr_pend_to_isr", &st_pend_isr);
        st_print(v ? "vec_isr_to_task" : "isr_isr_to_task", &st_isr_task);
        st_print(v ? "vec_pend_to_task" : "isr_pend_to_task", &st_pend_task);
        check(v ? "vectored ISR -> task: every interrupt woke the task" : "common-entry ISR -> task: every interrupt woke the task",
              st_pend_task.n == NISR - 1);
        if (!v) check("common-entry ISR ran on the interrupt stack (mscratchcswl swap)", i_sp_ok);
        else    check("hardware-vectored ISR ran on the task stack (no swap, as documented)", !i_sp_ok);
        vTaskDelete(i_task); vTaskDelete(b);
    }

    // 5. levels above configKERNEL_MAX_LEVEL are not delayed by the kernel
    xTaskCreate(zero_task, "zero", 256, 0, 3, &a);
    wait_done(1);
    vTaskDelete(a);
    result("crit_level7_latency", z_f_crit);
    result("crit_level3_latency", z_k_crit);
    result("crit_length", z_exit_crit);
    result("mie_level7_latency", z_f_mie);
    result("mie_level3_latency", z_k_mie);
    check("in a FreeRTOS critical section a level-7 interrupt is still taken at once (< 40 cycles)", z_f_crit < 40);
    check("in a FreeRTOS critical section a level-3 interrupt waits for the exit", z_k_crit >= 2000);
    check("with MIE off both wait (the cost the threshold avoids)", z_f_mie >= 2000 && z_k_mie >= 2000);

    // 6. cost of one tick interrupt, seen from a running task
    st_reset(&st_tick);
    t_gaps = 0;
    xTaskCreate(tick_task, "tick", 256, 0, 3, &a);
    wait_done(1);
    vTaskDelete(a);
    st_print("tick_cost", &st_tick);
    check("one stolen-time gap per tick (20 +- 1 in 20 periods)", t_gaps + 1 >= t_ticks && t_gaps <= t_ticks + 1);

    // 7. idle behaviour: tickless + stop, tickless + sleep, WFI every tick
#ifndef BENCH_QUICK
    run_sleep("tickless_stop", 1, 1);
    run_sleep("tickless_sleep", 1, 0);
    run_sleep("tick_wfi", 0, 0);
#endif
    port_tickless_enabled = 1; port_stop_enabled = 1;

    // 8. memory
    result("heap_total", configTOTAL_HEAP_SIZE);
    result("heap_min_free", xPortGetMinimumEverFreeHeapSize());
    result("isr_stack_bytes", port_isr_stack_bytes);
    result("isr_stack_used", port_isr_stack_bytes - isr_stack_unused());
    result("runner_stack_free_words", uxTaskGetStackHighWaterMark(NULL));
    result("idle_stack_free_words", uxTaskGetStackHighWaterMark(xTaskGetIdleTaskHandle()));
    printf("@DONE %d\n", failures);
    sim_exit((uint32_t)failures);
}

int main(void) {
    irq_init();
    timer_init(0);
    for (uint32_t i = 0; i < port_isr_stack_bytes; i++) port_isr_stack_base[i] = 0xA5;
    irq_attach(ID_ISR_COMMON, isr_common, 3, IRQ_EDGE);
    irq_attach_vectored(ID_ISR_VEC, (irq_handler_t)isr_vec, 3, IRQ_EDGE);
    irq_attach(ID_KERN, isr_kern, 3, IRQ_EDGE);
    irq_attach_vectored(ID_FAST, (irq_handler_t)isr_fast, 7, IRQ_EDGE);
    gpio_output(1u << 8);
    xTaskCreate(runner_task, "runner", 384, 0, 1, &runner);
    vTaskStartScheduler();
    return 99;                                         // not reached
}
