# Regenerate every figure: make -C docs/figures
WAVEDROM ?= npx -y wavedrom-cli@3.1.1
DOT      ?= dot
export DOT
WAVES    := $(patsubst wave/%.json,wave_%.svg,$(wildcard wave/*.json))
BLOCKS   := soc_top core_pipeline bpred icache dcache interconnect accel alu_mdu peripherals \
            periph_v2 dma debug clock_gating verification_flow fsm_all \
            soc_live soc_live_v1

all: blocks fsms $(WAVES)
blocks:
	python3 blocks.py
fsms:
	python3 fsms.py
wave_%.svg: wave/%.json
	$(WAVEDROM) -i $< -s $@
.PHONY: all blocks fsms

# Lint the block diagrams in Chromium (dangling wires, overlaps, spills): exit 1 on any issue
check: blocks
	node check_figures.js $(addsuffix .svg,$(BLOCKS))
.PHONY: check

# One PDF of every figure (title + caption per page): build/onion-soc-figures.pdf
pdf: all
	node make_pdf.js
.PHONY: pdf
