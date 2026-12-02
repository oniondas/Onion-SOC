"""Toggle-coverage exclusions: bits that are constant BY CONSTRUCTION, so no test can toggle them.

Each rule is (file glob, signal regex, allowed bits or None for all, reason). A point is excluded
only if it was NOT toggled; a rule never hides a bit that a test did toggle. coverage_report.py
prints the raw figure and the figure with these exclusions, and the number of points each rule
removed, so every exclusion is visible. Bits that are merely hard to reach in simulation
(counter upper bits, accelerator jobs > 255 outputs, UART RX at a 16-bit divider) are NOT
excluded: they stay in the denominator as genuine misses.
"""
ALL = None
R = lambda lo, hi: set(range(lo, hi + 1))

RULES = [
    # --- the address map
    ("rtl/periph/*.sv rtl/mem/bootrom.sv rtl/mem/sram.sv rtl/accel/mac_accel.sv rtl/bus/axil_reg_bridge.sv",
     r"^(reg_addr|addr_q)$", ALL,
     "slave address bits outside the slave's window: the interconnect only routes the slave's own "
     "base address to it, so these bits are that base (constant); bits 1:0 are 0 (word bus)"),
    ("rtl/*/*.sv", r"^(s_araddr|s_awaddr|cur_addr|m_araddr|m_awaddr|ic_addr_next|ic_addr_cur|addr_next|addr_cur)$",
     {0, 1}, "byte-offset bits of word-aligned bus/fetch addresses: always 0"),
    # --- PCs (IALIGN = 32, no compressed instructions)
    ("rtl/core/*.sv", r"(pc|pc_f|pc_next|pc_plus4|ic_next|bp_target|bpu_pc|upd_pc|pred_target|"
     r"trap_vector|trap_pc|mepc|mepc_o|mepc_q|ex_redirect_pc|mem_redirect_pc)$", {0, 1},
     "PC bits 1:0: always 0 without the C extension (mepc/mtvec are WARL-aligned)"),
    ("rtl/core/core.sv", r"^(m_q\.pc|w_q\.pc|mem_redirect_pc)$", R(14, 31),
     "PC of an instruction in MEM/WB: only instructions fetched from ROM (0x0000_0xxx) or SRAM "
     "(0x1000_xxxx) get past EX; a fetch anywhere else traps in EX. Upper bits are constant"),
    # --- v2.1
    ("rtl/*/*.sv", r"^(m_awlen|m_arlen|s_awlen|s_arlen|len_q|def_len_q)$", R(4, 7),
     "v2.1: AXI4 burst length bits 7:4: no master issues a burst longer than 16 beats "
     "(I-cache/D-cache lines are 4 beats, DMA blocks at most 16)"),
    ("rtl/periph/i2c.sv rtl/periph/pwm.sv", r"^reg_rdata$", R(16, 31),
     "v2.1: I2C and PWM registers are at most 16 bits wide; read data bits 31:16 are 0"),
    ("rtl/core/bpred.sv", r"^(ras|ras\[\d\]|ras_top|q)$", R(12, 29),
     "RAS entries hold (pc + 4)[31:2] of committed calls; like m_q.pc, a committed instruction is in "
     "ROM (0x0000_0xxx) or SRAM (0x1000_xxxx), so stored bits 12-29 (address bits 14-31) except "
     "the ROM/SRAM select are constant"),
    ("rtl/core/core.sv", r"^ras_top$", R(14, 31),
     "RAS top as a byte address: same reasoning as the RAS entries (bpred.sv rule)"),
    ("rtl/core/bpred.sv", r"^(l_tag|tag_q|btb_tag\[\d+\])$", R(7, 24),
     "BTB tag = pc[31:7] of a committed control transfer (ROM or SRAM): tag bits 7-24 = address "
     "bits 14-31, constant except the ROM/SRAM select"),
    ("rtl/core/core.sv", r"^dcsr_val$", R(0, 1) | R(3, 5) | R(9, 14) | R(16, 31),
     "dcsr fields that are constants by the debug spec / this hart: xdebugver = 4, prv = 3 (M only), "
     "reserved zeros; only ebreakm (15), cause (8:6) and step (2) can change"),
    ("rtl/core/mul.sv", r"^ones$", {i for i in range(64) if i % 2 or i >= 32},
     "Booth '+1' vector: bit 2i is 'digit i is negative'; odd bits are 0, and digit 16 = "
     "(y33, y32, y31) with y33 = y32 = sign is never negative (sign = 1 implies b[31] = 1)"),
    ("rtl/core/mul.sv", r"^l4\[2\]$", {1, 3, 5, 7, 9, 11, 13, 15, 17},
     "carry-save vector built from partial products that start at even bits: these odd low bits "
     "are 0 by construction (same model check as the rule below)"),
    ("rtl/core/mul.sv", r"^(l4\[3\]|l5\[2\])$", R(0, 20) | {22, 24, 26},
     "carry-save vectors whose low bits are 0 by construction: a carry vector is shifted left by one "
     "and the late partial products start at bit 2i (checked over all ops, 100 corner pairs and "
     "30 000 random pairs with a bit-exact model of the tree)"),
    ("rtl/cache/icache.sv", r"^m_araddr$", R(29, 31),
     "I-cache refills are cacheable addresses only (a[31:29] = 000)"),
    # --- unused master channels
    ("rtl/top/soc_top.sv rtl/bus/axil_xbar.sv", r"^(m_awaddr|m_wdata)$", R(32, 63),
     "master 1 (I-cache) write channel: the I-cache never writes, these inputs are tied to 0"),
    ("rtl/top/soc_top.sv rtl/bus/axil_xbar.sv", r"^(m_wstrb)$", R(4, 7), "as above (I-cache WSTRB)"),
    ("rtl/top/soc_top.sv rtl/bus/axil_xbar.sv", r"^(m_awvalid|m_awready|m_wvalid|m_wready|m_bvalid)$", {1},
     "as above (I-cache AW/W/B handshakes)"),
    ("rtl/top/soc_top.sv rtl/bus/axil_xbar.sv", r"^m_araddr$", R(61, 63),
     "I-cache read addresses are cacheable only (a[31:29] = 000)"),
    # --- responses and read-only fields
    ("rtl/top/soc_top.sv rtl/bus/axil_xbar.sv rtl/bus/axil_reg_bridge.sv", r"^(s_bresp|s_rresp)$", ALL,
     "every slave answers OKAY; DECERR comes only from the xbar's internal default slave"),
    ("rtl/periph/uart.sv", r"^status$", R(6, 31), "reserved STATUS bits, read as 0"),
    ("rtl/periph/uart.sv", r"^reg_rdata$", R(16, 30),
     "UART read data bits 30:16: no UART register is wider than 16 bits (bit 31 = RX-empty flag)"),
    ("rtl/periph/spi.sv", r"^reg_rdata$", R(16, 31), "SPI registers are at most 16 bits wide"),
    ("rtl/periph/intc.sv", r"^reg_rdata$", R(8, 31), "INTC registers are 8 bits wide (8 sources)"),
    ("rtl/periph/simctrl.sv", r"^reg_rdata$", ALL, "sim-control reads as 0 by definition"),
    ("rtl/periph/simctrl.sv rtl/top/soc_top.sv", r"^(exit_code|sim_exit_code)$", ALL,
     "written once, by the final EXIT store; the simulation then ends"),
    ("rtl/core/csr.sv", r"^(mie_q|mip_w|pend)$", R(0, 31) - {3, 7, 11},
     "WARL: only MSI/MTI/MEI (bits 3, 7, 11) exist in mie/mip; the others are hard-wired 0"),
    ("rtl/core/csr.sv", r"^mtvec_q$", {1}, "WARL: mtvec.MODE[1] is hard-wired 0 (direct/vectored only)"),
    ("rtl/core/*.sv", r"^(exc_cause|irq_cause|trap_cause)$", {4}, "cause codes are < 16"),
    ("rtl/periph/intc.sv", r"^claim$", R(3, 31), "claim is a source number 0..7"),
    ("rtl/periph/intc.sv", r"^(pend_q|active)$", {0}, "source 0 is 'no interrupt' and never pends"),
    ("rtl/core/decoder.sv", r"^imm_u$", R(0, 11), "U-immediate bits 11:0 are 0 by the ISA"),
    ("rtl/core/decoder.sv", r"^(imm_b|imm_j)$", {0}, "B/J-immediate bit 0 is 0 by the ISA"),
    ("rtl/core/decoder.sv rtl/core/core.sv", r"^(ctrl\.src_a|d_ctrl\.src_a)$", {1},
     "SRCA_ZERO encoding is never selected by the decoder (see REPORT §6, core:243)"),
    ("rtl/accel/mac_accel.sv", r"^k_q$", {0, 1}, "k steps by 4 elements"),
    ("rtl/periph/gpio.sv", r"^ip_q$", {0}, "gpio_i[0] is the boot-mode strap, constant on a board"),
]
