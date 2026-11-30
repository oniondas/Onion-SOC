| RTL file | line+branch | points | toggle (raw) | toggle (excl.) | uncovered lines |
|---|---|---|---|---|---|
| `rtl/accel/mac_accel.sv` | 96.8 % | 61/63 | 95.6 % | 97.5 % | 147, 148 |
| `rtl/bus/axil_reg_bridge.sv` | 92.9 % | 13/14 | 86.0 % | 100.0 % | 82 |
| `rtl/bus/axil_xbar.sv` | 100.0 % | 40/40 | 89.2 % | 99.4 % |  |
| `rtl/cache/dcache.sv` | 98.5 % | 67/68 | 98.8 % | 99.2 % | 294 |
| `rtl/cache/icache.sv` | 100.0 % | 22/22 | 97.0 % | 98.7 % |  |
| `rtl/core/alu.sv` | 92.3 % | 12/13 | 100.0 % | 100.0 % | 54 |
| `rtl/core/bpred.sv` | 100.0 % | 19/19 | 97.4 % | 100.0 % |  |
| `rtl/core/core.sv` | 99.1 % | 107/108 | 95.1 % | 99.9 % | 243 |
| `rtl/core/csr.sv` | 100.0 % | 49/49 | 86.3 % | 100.0 % |  |
| `rtl/core/decoder.sv` | 100.0 % | 43/43 | 95.1 % | 100.0 % |  |
| `rtl/core/mdu.sv` | 95.0 % | 19/20 | 99.8 % | 99.8 % | 113 |
| `rtl/core/onion_pkg.sv` | 100.0 % | 1/1 | – | – |  |
| `rtl/core/regfile.sv` | 100.0 % | 12/12 | 100.0 % | 100.0 % |  |
| `rtl/mem/bootrom.sv` | 66.7 % | 4/6 | 78.8 % | 100.0 % | 30, 33 |
| `rtl/mem/sdp_ram.sv` | 88.9 % | 8/9 | 100.0 % | 100.0 % | 38 |
| `rtl/mem/sram.sv` | 100.0 % | 8/8 | 83.7 % | 100.0 % |  |
| `rtl/periph/fifo.sv` | 100.0 % | 7/7 | 100.0 % | 100.0 % |  |
| `rtl/periph/gpio.sv` | 95.7 % | 22/23 | 92.7 % | 99.7 % | 52 |
| `rtl/periph/intc.sv` | 100.0 % | 16/16 | 52.3 % | 100.0 % |  |
| `rtl/periph/simctrl.sv` | 100.0 % | 7/7 | 35.0 % | 100.0 % |  |
| `rtl/periph/spi.sv` | 100.0 % | 33/33 | 77.9 % | 100.0 % |  |
| `rtl/periph/sync2.sv` | 100.0 % | 3/3 | 100.0 % | 100.0 % |  |
| `rtl/periph/timer.sv` | 95.8 % | 23/24 | 88.9 % | 95.9 % | 55 |
| `rtl/periph/uart.sv` | 95.7 % | 44/46 | 72.0 % | 96.5 % | 115, 146 |
| `rtl/top/soc_top.sv` | 100.0 % | 1/1 | 84.5 % | 99.8 % |  |
| **total** | **97.9 %** | 641/655 | **91.2 %** (9820/10772) | **99.3 %** (9820/9892) | |

Merged from 70 coverage files (15 unit, 5 system, 50 riscv-tests).

Toggle exclusions (scripts/toggle_exclusions.py): untoggled bits that are constant by construction. Only untoggled points are ever excluded.

| points | where | why |
|---|---|---|
| 252 | `(reg_addr|addr_q)` in periph/*.sv mem/bootrom.sv mem/sram.sv accel/mac_accel.sv bus/axil_reg_bridge.sv | slave address bits outside the slave's window: the interconnect only routes the slave's own base address to it, so these bits are that base (constant); bits 1:0 are 0 (word bus) |
| 40 | `(s_araddr|s_awaddr|cur_addr|m_araddr|m_awaddr|ic_addr_next|ic_addr_cur|addr_next|addr_cur)` in */*.sv | byte-offset bits of word-aligned bus/fetch addresses: always 0 |
| 41 | `(pc|pc_f|pc_next|pc_plus4|ic_next|bp_target|bpu_pc|upd_pc|pred_target|trap_vector|trap_pc|mepc|mepc_o|mepc_q|ex_redirect_pc|mem_redirect_pc)` in core/*.sv | PC bits 1:0: always 0 without the C extension (mepc/mtvec are WARL-aligned) |
| 51 | `(m_q\.pc|w_q\.pc|mem_redirect_pc)` in core/core.sv | PC of an instruction in MEM/WB: only instructions fetched from ROM (0x0000_0xxx) or SRAM (0x1000_xxxx) get past EX; a fetch anywhere else traps in EX. Upper bits are constant |
| 3 | `m_araddr` in cache/icache.sv | I-cache refills are cacheable addresses only (a[31:29] = 000) |
| 86 | `(m_awaddr|m_wdata)` in top/soc_top.sv bus/axil_xbar.sv | master 1 (I-cache) write channel: the I-cache never writes, these inputs are tied to 0 |
| 4 | `(m_wstrb)` in top/soc_top.sv bus/axil_xbar.sv | as above (I-cache WSTRB) |
| 5 | `(m_awvalid|m_awready|m_wvalid|m_wready|m_bvalid)` in top/soc_top.sv bus/axil_xbar.sv | as above (I-cache AW/W/B handshakes) |
| 5 | `m_araddr` in top/soc_top.sv bus/axil_xbar.sv | I-cache read addresses are cacheable only (a[31:29] = 000) |
| 76 | `(s_bresp|s_rresp)` in top/soc_top.sv bus/axil_xbar.sv bus/axil_reg_bridge.sv | every slave answers OKAY; DECERR comes only from the xbar's internal default slave |
| 26 | `status` in periph/uart.sv | reserved STATUS bits, read as 0 |
| 15 | `reg_rdata` in periph/uart.sv | UART read data bits 30:16: no UART register is wider than 16 bits (bit 31 = RX-empty flag) |
| 16 | `reg_rdata` in periph/spi.sv | SPI registers are at most 16 bits wide |
| 24 | `reg_rdata` in periph/intc.sv | INTC registers are 8 bits wide (8 sources) |
| 32 | `reg_rdata` in periph/simctrl.sv | sim-control reads as 0 by definition |
| 62 | `(exit_code|sim_exit_code)` in periph/simctrl.sv top/soc_top.sv | written once, by the final EXIT store; the simulation then ends |
| 87 | `(mie_q|mip_w|pend)` in core/csr.sv | WARL: only MSI/MTI/MEI (bits 3, 7, 11) exist in mie/mip; the others are hard-wired 0 |
| 1 | `mtvec_q` in core/csr.sv | WARL: mtvec.MODE[1] is hard-wired 0 (direct/vectored only) |
| 4 | `(exc_cause|irq_cause|trap_cause)` in core/*.sv | cause codes are < 16 |
| 29 | `claim` in periph/intc.sv | claim is a source number 0..7 |
| 2 | `(pend_q|active)` in periph/intc.sv | source 0 is 'no interrupt' and never pends |
| 12 | `imm_u` in core/decoder.sv | U-immediate bits 11:0 are 0 by the ISA |
| 2 | `(imm_b|imm_j)` in core/decoder.sv | B/J-immediate bit 0 is 0 by the ISA |
| 2 | `(ctrl\.src_a|d_ctrl\.src_a)` in core/decoder.sv core/core.sv | SRCA_ZERO encoding is never selected by the decoder (see REPORT §6, core:243) |
| 2 | `k_q` in accel/mac_accel.sv | k steps by 4 elements |
| 1 | `ip_q` in periph/gpio.sv | gpio_i[0] is the boot-mode strap, constant on a board |
