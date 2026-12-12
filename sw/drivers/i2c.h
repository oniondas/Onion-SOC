// i2c.h — I2C master driver: blocking transactions and an interrupt-driven FSM
//
// Hardware (rtl/periph/i2c.sv): byte commands. Software writes TXDATA, then CMD
// with any of STA (START first), WR (send TXDATA, read ACK), RD (receive into
// RXDATA, then ACK or, with NACK, not), STO (STOP after). DONE (sticky) sets at
// the end of each command; STATUS.RXACK = 1 means the target did NOT ack; AL =
// arbitration lost. Interrupt (CLIC ID 20) = IRQ_EN and (DONE or AL).
//
// Clock maths (docs/v2/i2c.md): every SCL period is 4 phases of PRESCALE+1
// clocks plus 3 clocks of loop latency (output flop + 2-flop synchroniser,
// which the clock-stretching check has to wait for):
//   T_SCL    = 4 (PRESCALE + 1) + 3 clocks
//   PRESCALE = ceil((f_clk / f_scl - 3) / 4) - 1        (rounded so f <= f_scl)
//   100 MHz: 100 kHz -> 249 (99.7 kHz), 400 kHz -> 61 (398.4 kHz)
//   71.43 MHz: 100 kHz -> 178 (99.4 kHz), 400 kHz -> 44 (391.7 kHz)
// One byte = 9 SCL periods (8 data + ACK). At 100 kHz that is 90 us, or 9 000
// cycles at 100 MHz, of which a blocking driver spends all 9 000 spinning and
// the interrupt-driven one about 100.
//
// Transactions, as a 24C02 EEPROM or most sensors want them:
//   i2c_write      : S addr+W d0 d1 ... P
//   i2c_read       : S addr+R d0 d1 ... (NACK on the last) P
//   i2c_write_read : S addr+W reg... Sr addr+R d0 ... P   (register read)
// On a NACK the driver sends STOP and returns DRV_ENACK. On arbitration loss the
// hardware has already released the bus; the driver returns DRV_EARB.
#ifndef DRV_I2C_H
#define DRV_I2C_H
#include <stdint.h>
#include <stddef.h>
#include "drv_common.h"

drv_err_t i2c_config(uint32_t max_hz, uint32_t *actual_hz);
drv_err_t i2c_write(uint8_t addr7, const uint8_t *w, size_t nw);
drv_err_t i2c_read(uint8_t addr7, uint8_t *r, size_t nr);
drv_err_t i2c_write_read(uint8_t addr7, const uint8_t *w, size_t nw, uint8_t *r, size_t nr);
drv_err_t i2c_probe(uint8_t addr7);           // DRV_OK if a target acks the address

// Interrupt-driven write-then-read (either part may be empty). Returns at once;
// cb(arg, status) runs in the ISR when the STOP is done.
drv_err_t i2c_transfer_async(uint8_t addr7, const uint8_t *w, size_t nw, uint8_t *r, size_t nr,
                             drv_cb_t cb, void *arg, unsigned level);
int i2c_async_busy(void);

#endif
