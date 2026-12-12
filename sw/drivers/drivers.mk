# drivers.mk — include from a firmware Makefile to build with the driver layer
#   DRV := ../drivers ; include $(DRV)/drivers.mk
# then add $(DRV_SRCS) to the sources and $(DRV_CFLAGS) to the flags.
DRV_SRCS   := $(DRV)/irq.c $(DRV)/irq_entry.S $(DRV)/timer.c $(DRV)/gpio.c $(DRV)/uart.c \
              $(DRV)/spi.c $(DRV)/i2c.c $(DRV)/pwm.c $(DRV)/wdt.c $(DRV)/dma.c $(DRV)/pmu.c \
              $(DRV)/console.c
DRV_HDRS   := $(wildcard $(DRV)/*.h)
DRV_CFLAGS := -I$(DRV)
