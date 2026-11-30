# Regenerate every figure: make -C docs/figures
WAVEDROM ?= npx -y wavedrom-cli@3.1.1
WAVES    := $(patsubst wave/%.json,wave_%.svg,$(wildcard wave/*.json))

all: blocks fsms $(WAVES)
blocks:
	python3 blocks.py
fsms:
	python3 fsms.py
wave_%.svg: wave/%.json
	$(WAVEDROM) -i $< -s $@
.PHONY: all blocks fsms

# One PDF of every figure (title + caption per page): build/onion-soc-figures.pdf
pdf: all
	node make_pdf.js
.PHONY: pdf
