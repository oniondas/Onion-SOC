# rtos.mk — include from a firmware Makefile to build with FreeRTOS on OnionSoC
#   RTOS := ../rtos ; include $(RTOS)/rtos.mk
# The kernel is the unmodified FreeRTOS-Kernel (MIT), fetched into third_party/
# by scripts/fetch_third_party.sh. The port (sw/rtos/port), the hooks and the
# driver wrappers are OnionSoC code.
FREERTOS   := $(RTOS)/../../third_party/freertos-kernel
RTOS_KSRCS := $(FREERTOS)/tasks.c $(FREERTOS)/queue.c $(FREERTOS)/list.c \
              $(FREERTOS)/portable/MemMang/heap_4.c
RTOS_PSRCS := $(RTOS)/port/port.c $(RTOS)/port/portasm.S $(RTOS)/rtos_hooks.c $(RTOS)/rtos_drv.c
RTOS_SRCS  := $(RTOS_KSRCS) $(RTOS_PSRCS)
RTOS_HDRS  := $(wildcard $(RTOS)/*.h $(RTOS)/port/*.h)
RTOS_CFLAGS := -I$(RTOS) -I$(RTOS)/port -I$(RTOS)/include -I$(FREERTOS)/include
ifeq ($(wildcard $(FREERTOS)/tasks.c),)
$(error FreeRTOS kernel missing: run scripts/fetch_third_party.sh)
endif
