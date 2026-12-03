# Regenerate every figure: make -C docs/figures
WAVEDROM ?= npx -y wavedrom-cli@3.1.1
DOT      ?= dot
export DOT
WAVES    := $(patsubst wave/%.json,wave_%.svg,$(filter-out wave/v22_%,$(wildcard wave/*.json)))
V22WAVES := $(patsubst wave/v22_%.json,v2.2/wave_%.svg,$(wildcard wave/v22_*.json))
BLOCKS   := soc_top core_pipeline mul_split bpred icache dcache interconnect accel alu_mdu peripherals \
            periph_v2 dma debug clock_gating verification_flow fsm_all

all: blocks fsms $(WAVES) v22
blocks:
	python3 blocks.py
fsms:
	python3 fsms.py
wave_%.svg: wave/%.json
	$(WAVEDROM) -i $< -s $@
.PHONY: all blocks fsms

# v2.2 figures, all in v2.2/. The wave JSONs come from simulation: python3 scripts/waves_v22.py
v22: $(V22WAVES)
	python3 blocks_v22.py
	python3 fsms_v22.py
v2.2/wave_%.svg: wave/v22_%.json
	$(WAVEDROM) -i $< -s $@
.PHONY: v22

# Lint the block diagrams in Chromium (dangling wires, overlaps, spills): exit 1 on any issue
check: blocks
	node check_figures.js $(addsuffix .svg,$(BLOCKS))
	node check_figures.js v2.2/soc_top.svg v2.2/pmp.svg v2.2/clic.svg v2.2/pmu.svg v2.2/simd.svg
.PHONY: check

# One PDF of every figure (title + caption per page): build/onion-soc-figures.pdf
pdf: all
	node make_pdf.js
.PHONY: pdf
