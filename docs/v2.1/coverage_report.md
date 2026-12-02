# v2.1 coverage report (output of scripts/coverage_report.py)

| RTL file | line+branch | points | toggle (raw) | toggle (excl.) | uncovered lines |
|---|---|---|---|---|---|
| `rtl/accel/mac_accel.sv` | 97.0 % | 64/66 | 95.8 % | 97.6 % | 173, 174 |
| `rtl/bus/axil_reg_bridge.sv` | 96.2 % | 25/26 | 79.7 % | 91.8 % | 135 |
| `rtl/bus/axil_xbar.sv` | 100.0 % | 42/42 | 85.8 % | 94.6 % |  |
| `rtl/cache/dcache.sv` | 98.7 % | 74/75 | 98.1 % | 99.0 % | 325 |
| `rtl/cache/icache.sv` | 100.0 % | 22/22 | 96.6 % | 98.5 % |  |
| `rtl/core/alu.sv` | 92.3 % | 12/13 | 100.0 % | 100.0 % | 54 |
| `rtl/core/bmu.sv` | 100.0 % | 29/29 | 99.5 % | 99.5 % |  |
| `rtl/core/bpred.sv` | 93.8 % | 30/32 | 83.8 % | 98.8 % | 125, 192 |
| `rtl/core/clk_gate.sv` | 100.0 % | 10/10 | 100.0 % | 100.0 % |  |
| `rtl/core/core.sv` | 99.4 % | 165/166 | 93.9 % | 98.7 % | 391 |
| `rtl/core/csr.sv` | 98.2 % | 54/55 | 86.3 % | 100.0 % | 135 |
| `rtl/core/decoder.sv` | 100.0 % | 74/74 | 95.4 % | 100.0 % |  |
| `rtl/core/mdu.sv` | 91.3 % | 21/23 | 99.7 % | 99.7 % | 73, 79 |
| `rtl/core/mul.sv` | 100.0 % | 8/8 | 87.0 % | 98.0 % |  |
| `rtl/core/onion_pkg.sv` | 100.0 % | 1/1 | – | – |  |
| `rtl/core/regfile.sv` | 90.9 % | 10/11 | 100.0 % | 100.0 % | 57 |
| `rtl/debug/dm.sv` | 96.6 % | 84/87 | 96.8 % | 97.5 % | 237, 241, 247 |
| `rtl/debug/jtag_dtm.sv` | 96.2 % | 51/53 | 97.5 % | 97.5 % | 151, 152 |
| `rtl/mem/bootrom.sv` | 66.7 % | 4/6 | 69.2 % | 87.8 % | 30, 33 |
| `rtl/mem/sdp_ram.sv` | 88.9 % | 8/9 | 100.0 % | 100.0 % | 38 |
| `rtl/mem/sram.sv` | 100.0 % | 8/8 | 85.6 % | 100.0 % |  |
| `rtl/periph/dma.sv` | 98.9 % | 91/92 | 94.2 % | 99.1 % | 268 |
| `rtl/periph/fifo.sv` | 100.0 % | 7/7 | 100.0 % | 100.0 % |  |
| `rtl/periph/gpio.sv` | 100.0 % | 23/23 | 92.0 % | 98.9 % |  |
| `rtl/periph/i2c.sv` | 98.6 % | 71/72 | 72.9 % | 91.9 % | 134 |
| `rtl/periph/intc.sv` | 100.0 % | 16/16 | 54.5 % | 100.0 % |  |
| `rtl/periph/pwm.sv` | 98.3 % | 58/59 | 89.2 % | 99.4 % | 125 |
| `rtl/periph/simctrl.sv` | 100.0 % | 7/7 | 35.0 % | 100.0 % |  |
| `rtl/periph/spi.sv` | 100.0 % | 33/33 | 77.9 % | 100.0 % |  |
| `rtl/periph/sync2.sv` | 100.0 % | 3/3 | 100.0 % | 100.0 % |  |
| `rtl/periph/timer.sv` | 100.0 % | 24/24 | 88.9 % | 95.9 % |  |
| `rtl/periph/uart.sv` | 97.8 % | 45/46 | 69.4 % | 93.1 % | 115 |
| `rtl/periph/wdt.sv` | 100.0 % | 38/38 | 88.6 % | 98.7 % |  |
| `rtl/top/soc_top.sv` | 100.0 % | 1/1 | 85.2 % | 95.9 % |  |
| **total** | **98.1 %** | 1213/1237 | **90.1 %** (15300/16985) | **97.8 %** (15300/15642) | |

Merged from 101 coverage files (22 unit, 7 system, 72 riscv-tests).

Toggle exclusions (scripts/toggle_exclusions.py): untoggled bits that are constant by construction. Only untoggled points are ever excluded.

| points | where | why |
|---|---|---|
| 350 | `(reg_addr|addr_q)` in periph/*.sv mem/bootrom.sv mem/sram.sv accel/mac_accel.sv bus/axil_reg_bridge.sv | slave address bits outside the slave's window: the interconnect only routes the slave's own base address to it, so these bits are that base (constant); bits 1:0 are 0 (word bus) |
| 48 | `(s_araddr|s_awaddr|cur_addr|m_araddr|m_awaddr|ic_addr_next|ic_addr_cur|addr_next|addr_cur)` in */*.sv | byte-offset bits of word-aligned bus/fetch addresses: always 0 |
| 43 | `(pc|pc_f|pc_next|pc_plus4|ic_next|bp_target|bpu_pc|upd_pc|pred_target|trap_vector|trap_pc|mepc|mepc_o|mepc_q|ex_redirect_pc|mem_redirect_pc)` in core/*.sv | PC bits 1:0: always 0 without the C extension (mepc/mtvec are WARL-aligned) |
| 45 | `(m_q\.pc|w_q\.pc|mem_redirect_pc)` in core/core.sv | PC of an instruction in MEM/WB: only instructions fetched from ROM (0x0000_0xxx) or SRAM (0x1000_xxxx) get past EX; a fetch anywhere else traps in EX. Upper bits are constant |
| 64 | `(m_awlen|m_arlen|s_awlen|s_arlen|len_q|def_len_q)` in */*.sv | v2.1: AXI4 burst length bits 7:4: no master issues a burst longer than 16 beats (I-cache/D-cache lines are 4 beats, DMA blocks at most 16) |
| 32 | `reg_rdata` in periph/i2c.sv periph/pwm.sv | v2.1: I2C and PWM registers are at most 16 bits wide; read data bits 31:16 are 0 |
| 66 | `(ras|ras\[\d\]|ras_top|q)` in core/bpred.sv | RAS entries hold (pc + 4)[31:2] of committed calls; like m_q.pc, a committed instruction is in ROM (0x0000_0xxx) or SRAM (0x1000_xxxx), so stored bits 12-29 (address bits 14-31) except the ROM/SRAM select are constant |
| 16 | `ras_top` in core/core.sv | RAS top as a byte address: same reasoning as the RAS entries (bpred.sv rule) |
| 16 | `(l_tag|tag_q|btb_tag\[\d+\])` in core/bpred.sv | BTB tag = pc[31:7] of a committed control transfer (ROM or SRAM): tag bits 7-24 = address bits 14-31, constant except the ROM/SRAM select |
| 24 | `dcsr_val` in core/core.sv | dcsr fields that are constants by the debug spec / this hart: xdebugver = 4, prv = 3 (M only), reserved zeros; only ebreakm (15), cause (8:6) and step (2) can change |
| 48 | `ones` in core/mul.sv | Booth '+1' vector: bit 2i is 'digit i is negative'; odd bits are 0, and digit 16 = (y33, y32, y31) with y33 = y32 = sign is never negative (sign = 1 implies b[31] = 1) |
| 9 | `l4\[2\]` in core/mul.sv | carry-save vector built from partial products that start at even bits: these odd low bits are 0 by construction (same model check as the rule below) |
| 48 | `(l4\[3\]|l5\[2\])` in core/mul.sv | carry-save vectors whose low bits are 0 by construction: a carry vector is shifted left by one and the late partial products start at bit 2i (checked over all ops, 100 corner pairs and 30 000 random pairs with a bit-exact model of the tree) |
| 3 | `m_araddr` in cache/icache.sv | I-cache refills are cacheable addresses only (a[31:29] = 000) |
| 86 | `(m_awaddr|m_wdata)` in top/soc_top.sv bus/axil_xbar.sv | master 1 (I-cache) write channel: the I-cache never writes, these inputs are tied to 0 |
| 4 | `(m_wstrb)` in top/soc_top.sv bus/axil_xbar.sv | as above (I-cache WSTRB) |
| 5 | `(m_awvalid|m_awready|m_wvalid|m_wready|m_bvalid)` in top/soc_top.sv bus/axil_xbar.sv | as above (I-cache AW/W/B handshakes) |
| 5 | `m_araddr` in top/soc_top.sv bus/axil_xbar.sv | I-cache read addresses are cacheable only (a[31:29] = 000) |
| 116 | `(s_bresp|s_rresp)` in top/soc_top.sv bus/axil_xbar.sv bus/axil_reg_bridge.sv | every slave answers OKAY; DECERR comes only from the xbar's internal default slave |
| 26 | `status` in periph/uart.sv | reserved STATUS bits, read as 0 |
| 15 | `reg_rdata` in periph/uart.sv | UART read data bits 30:16: no UART register is wider than 16 bits (bit 31 = RX-empty flag) |
| 16 | `reg_rdata` in periph/spi.sv | SPI registers are at most 16 bits wide |
| 23 | `reg_rdata` in periph/intc.sv | INTC registers are 8 bits wide (8 sources) |
| 32 | `reg_rdata` in periph/simctrl.sv | sim-control reads as 0 by definition |
| 62 | `(exit_code|sim_exit_code)` in periph/simctrl.sv top/soc_top.sv | written once, by the final EXIT store; the simulation then ends |
| 87 | `(mie_q|mip_w|pend)` in core/csr.sv | WARL: only MSI/MTI/MEI (bits 3, 7, 11) exist in mie/mip; the others are hard-wired 0 |
| 1 | `mtvec_q` in core/csr.sv | WARL: mtvec.MODE[1] is hard-wired 0 (direct/vectored only) |
| 4 | `(exc_cause|irq_cause|trap_cause)` in core/*.sv | cause codes are < 16 |
| 28 | `claim` in periph/intc.sv | claim is a source number 0..7 |
| 2 | `(pend_q|active)` in periph/intc.sv | source 0 is 'no interrupt' and never pends |
| 12 | `imm_u` in core/decoder.sv | U-immediate bits 11:0 are 0 by the ISA |
| 2 | `(imm_b|imm_j)` in core/decoder.sv | B/J-immediate bit 0 is 0 by the ISA |
| 2 | `(ctrl\.src_a|d_ctrl\.src_a)` in core/decoder.sv core/core.sv | SRCA_ZERO encoding is never selected by the decoder (see REPORT §6, core:243) |
| 2 | `k_q` in accel/mac_accel.sv | k steps by 4 elements |
| 1 | `ip_q` in periph/gpio.sv | gpio_i[0] is the boot-mode strap, constant on a board |
