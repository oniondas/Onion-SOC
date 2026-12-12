// i2c.c — I2C master driver (see i2c.h)
#include "i2c.h"
#include "irq.h"
#include "csr.h"

#define ST_ERRS (I2C_ST_AL | I2C_ST_DONE)
static uint32_t timeout_cycles = 100000;

drv_err_t i2c_config(uint32_t max_hz, uint32_t *actual_hz) {
    if (max_hz == 0 || SOC_CLK_HZ / max_hz < 15) return DRV_EINVAL;
    uint32_t pre = DIV_CEIL(SOC_CLK_HZ / max_hz - 3u, 4u) - 1u;
    if (pre < 2) pre = 2;                  // shortest phase the bit engine supports
    if (pre > 0xFFFF) return DRV_EINVAL;
    uint32_t t_scl = 4u * (pre + 1u) + 3u;
    // A byte command takes 9 SCL periods. Allow 40 periods before declaring the
    // bus stuck, which also covers a target that stretches the clock a little.
    timeout_cycles = 40u * t_scl;
    I2C_CTRL = 0;
    I2C_PRESCALE = pre;                    // ignored while busy, so set it while disabled
    I2C_STATUS = ST_ERRS;
    I2C_CTRL = 1;                          // EN
    if (actual_hz) *actual_hz = SOC_CLK_HZ / t_scl;
    return DRV_OK;
}

// Issue one byte command and wait for it. Writing CMD clears DONE in hardware,
// so a stale DONE from the previous command cannot end the wait early.
static drv_err_t cmd(uint32_t c, uint8_t data) {
    if (c & I2C_CMD_WR) I2C_TXDATA = data;
    I2C_CMD = c;
    uint32_t t0 = cycles(), st;
    while (!((st = I2C_STATUS) & ST_ERRS)) {
        if (cycles() - t0 > timeout_cycles) return DRV_ETIMEOUT;
    }
    if (st & I2C_ST_AL) { I2C_STATUS = ST_ERRS; return DRV_EARB; }
    if ((c & I2C_CMD_WR) && (st & I2C_ST_RXACK)) return DRV_ENACK;
    return DRV_OK;
}

// After an error in the middle of a transaction, free the bus with a STOP
// (not after arbitration loss: the bus belongs to the other master then).
static drv_err_t fail(drv_err_t e) {
    if (e == DRV_ENACK || e == DRV_ETIMEOUT) cmd(I2C_CMD_STO, 0);
    return e;
}

drv_err_t i2c_write_read(uint8_t addr, const uint8_t *w, size_t nw, uint8_t *r, size_t nr) {
    drv_err_t e;
    if (nw || !nr) {
        // address + W. With nothing at all to transfer this is a probe: S addr P.
        e = cmd(I2C_CMD_STA | I2C_CMD_WR | (!nw && !nr ? I2C_CMD_STO : 0), (uint8_t)(addr << 1));
        if (e) return (!nw && !nr) ? e : fail(e);
        for (size_t i = 0; i < nw; i++) {
            int last = (i == nw - 1) && !nr;
            e = cmd(I2C_CMD_WR | (last ? I2C_CMD_STO : 0), w[i]);
            if (e) return last ? e : fail(e);
        }
    }
    if (nr) {
        // (repeated) START + address + R
        e = cmd(I2C_CMD_STA | I2C_CMD_WR, (uint8_t)(addr << 1 | 1));
        if (e) return fail(e);
        for (size_t i = 0; i < nr; i++) {
            // NACK the last byte: that is how a master tells the target to stop
            // driving SDA so that the STOP can follow.
            int last = i == nr - 1;
            e = cmd(I2C_CMD_RD | (last ? I2C_CMD_NACK | I2C_CMD_STO : 0), 0);
            if (e) return fail(e);
            r[i] = (uint8_t)I2C_RXDATA;
        }
    }
    return DRV_OK;
}

drv_err_t i2c_write(uint8_t addr, const uint8_t *w, size_t nw) {
    return nw ? i2c_write_read(addr, w, nw, 0, 0) : DRV_EINVAL;
}
drv_err_t i2c_read(uint8_t addr, uint8_t *r, size_t nr) {
    return nr ? i2c_write_read(addr, 0, 0, r, nr) : DRV_EINVAL;
}
drv_err_t i2c_probe(uint8_t addr) { return i2c_write_read(addr, 0, 0, 0, 0); }

// ---------------------------------------------------------------- async FSM
// One command per interrupt. `state` says what the command in flight is; the
// ISR checks its result and issues the next one.
enum { A_IDLE, A_ADDR_W, A_WRITE, A_ADDR_R, A_READ, A_STOP };
static volatile int a_state = A_IDLE;
static uint8_t a_addr;
static const uint8_t *a_w;
static uint8_t *a_r;
static size_t a_nw, a_nr, a_i;
static uint32_t a_sto;                 // the command in flight carries STO
static drv_err_t a_err;
static drv_cb_t a_cb;
static void *a_arg;

static void issue(void) {
    uint32_t c = 0;
    switch (a_state) {
    case A_ADDR_W:
        I2C_TXDATA = (uint8_t)(a_addr << 1);
        c = I2C_CMD_STA | I2C_CMD_WR | (!a_nw && !a_nr ? I2C_CMD_STO : 0);
        break;
    case A_WRITE:
        I2C_TXDATA = a_w[a_i];
        c = I2C_CMD_WR | (a_i == a_nw - 1 && !a_nr ? I2C_CMD_STO : 0);
        break;
    case A_ADDR_R:
        I2C_TXDATA = (uint8_t)(a_addr << 1 | 1);
        c = I2C_CMD_STA | I2C_CMD_WR;
        break;
    case A_READ:
        c = I2C_CMD_RD | (a_i == a_nr - 1 ? I2C_CMD_NACK | I2C_CMD_STO : 0);
        break;
    default:
        c = I2C_CMD_STO;
        break;
    }
    a_sto = c & I2C_CMD_STO;
    I2C_CMD = c;
}

static void finish(drv_err_t e) {
    a_state = A_IDLE;
    I2C_CTRL = 1;                      // IRQ off
    if (a_cb) a_cb(a_arg, e);
}

static void i2c_isr(void) {
    uint32_t st = I2C_STATUS;
    I2C_STATUS = ST_ERRS;              // drop the level before anything else
    if (st & I2C_ST_AL) { finish(DRV_EARB); return; }
    int nack = (st & I2C_ST_RXACK) != 0;
    switch (a_state) {
    case A_ADDR_W:
    case A_WRITE:
    case A_ADDR_R:
        if (nack) {
            a_err = DRV_ENACK;
            if (a_sto) { finish(a_err); return; }
            a_state = A_STOP;
            break;
        }
        if (a_state == A_ADDR_W) {
            if (a_nw) { a_state = A_WRITE; a_i = 0; }
            else if (a_nr) a_state = A_ADDR_R;
            else { finish(DRV_OK); return; }
        } else if (a_state == A_WRITE) {
            if (++a_i < a_nw) break;
            if (a_nr) a_state = A_ADDR_R;
            else { finish(DRV_OK); return; }
        } else {
            a_state = A_READ; a_i = 0;
        }
        break;
    case A_READ:
        a_r[a_i] = (uint8_t)I2C_RXDATA;
        if (++a_i < a_nr) break;
        finish(DRV_OK);
        return;
    case A_STOP:
        finish(a_err);
        return;
    default:
        return;
    }
    issue();
}

drv_err_t i2c_transfer_async(uint8_t addr, const uint8_t *w, size_t nw, uint8_t *r, size_t nr,
                             drv_cb_t cb, void *arg, unsigned level) {
    if (a_state != A_IDLE) return DRV_EBUSY;
    if (!CLIC_IE(CLIC_ID_I2C)) {
        drv_err_t e = irq_attach(CLIC_ID_I2C, i2c_isr, level, IRQ_LEVEL);
        if (e) return e;
    }
    a_addr = addr; a_w = w; a_nw = nw; a_r = r; a_nr = nr; a_i = 0;
    a_cb = cb; a_arg = arg; a_err = DRV_OK;
    a_state = (nw || !nr) ? A_ADDR_W : A_ADDR_R;
    I2C_STATUS = ST_ERRS;
    issue();                           // clears DONE, then the IRQ can be enabled
    I2C_CTRL = 1u | 2u;                // EN | IRQ_EN
    return DRV_OK;
}

int i2c_async_busy(void) { return a_state != A_IDLE; }
