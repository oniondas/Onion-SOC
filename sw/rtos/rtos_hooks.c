// rtos_hooks.c — application hooks every OnionSoC FreeRTOS image needs
#include "FreeRTOS.h"
#include "task.h"
#include "drivers.h"

_Static_assert(configKERNEL_MAX_LEVEL == 4, "portasm.S hard-codes KERNEL_THRESH for level 4");

static void sim_puts(const char *s) { while (*s) SIM_PUTC = (uint8_t)*s++; }
static void sim_putdec(uint32_t v) {
    char b[11]; int i = 10; b[i] = 0;
    do { b[--i] = (char)('0' + v % 10u); v /= 10u; } while (v);
    sim_puts(&b[i]);
}

void vAssertCalled(const char *file, int line) {
    irq_global_disable();
    sim_puts("\n*** configASSERT failed: ");
    sim_puts(file);
    sim_puts(":");
    sim_putdec((uint32_t)line);
    sim_puts("\n");
    sim_exit(0x7D);
}

#if configCHECK_FOR_STACK_OVERFLOW
void vApplicationStackOverflowHook(TaskHandle_t t, char *name) {
    (void)t;
    irq_global_disable();
    sim_puts("\n*** stack overflow in task ");
    sim_puts(name);
    sim_puts("\n");
    sim_exit(0x7C);
}
#endif

void vApplicationMallocFailedHook(void) {
    irq_global_disable();
    sim_puts("\n*** pvPortMalloc failed (heap exhausted)\n");
    sim_exit(0x7B);
}
