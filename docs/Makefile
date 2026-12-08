# Standalone build orchestration for avr-pqc-bench documentation.
# Slides build independently via Marp; the paper reads generated figures and
# tables directly from RESULTS_DIR without copying them into docs/paper/.

RESULTS_DIR ?= ../data/results
RESULTS_ABS := $(abspath $(RESULTS_DIR))

.PHONY: help slides slides-pdf slides-html slides-pptx paper paper-pt paper-all sut-figures clean

help:
	@echo "avr-pqc-bench documentation targets:"
	@echo "  make -C docs slides                              Build PDF and HTML slides (docs/build/slides/)"
	@echo "  make -C docs slides-pdf|slides-html|slides-pptx  Build slides in a single format"
	@echo "  make -C docs paper [RESULTS_DIR=../data/results] Build English paper PDF (docs/build/paper/main.pdf)"
	@echo "  make -C docs paper-pt [RESULTS_DIR=...]          Build Portuguese paper PDF (docs/build/paper/main_pt.pdf)"
	@echo "  make -C docs paper-all [RESULTS_DIR=...]         Build both English and Portuguese paper PDFs"
	@echo "  make -C docs sut-figures                         Regenerate SUT diagrams in docs/slides/assets/"
	@echo "  make -C docs clean                               Remove generated build artifacts"

node_modules: package.json package-lock.json
	npm ci --no-audit --no-fund
	@touch node_modules

slides: slides-pdf slides-html

slides-pdf: node_modules
	mkdir -p build/slides
	npm run pdf

slides-html: node_modules
	mkdir -p build/slides
	npm run html

slides-pptx: node_modules
	mkdir -p build/slides
	npm run pptx

paper:
	@if [ ! -d "$(RESULTS_ABS)/tables" ] || [ ! -d "$(RESULTS_ABS)/figures" ]; then \
		echo "Error: $(RESULTS_ABS)/tables and $(RESULTS_ABS)/figures are required." >&2; \
		echo "Run the analysis pipeline first or pass RESULTS_DIR=<path>." >&2; \
		exit 1; \
	fi
	mkdir -p build/paper
	cd paper && \
		TEXINPUTS=".:$(RESULTS_ABS):$(RESULTS_ABS)/figures:" pdflatex -interaction=nonstopmode -halt-on-error main.tex && \
		bibtex main && \
		TEXINPUTS=".:$(RESULTS_ABS):$(RESULTS_ABS)/figures:" pdflatex -interaction=nonstopmode -halt-on-error main.tex && \
		TEXINPUTS=".:$(RESULTS_ABS):$(RESULTS_ABS)/figures:" pdflatex -interaction=nonstopmode -halt-on-error main.tex
	cp paper/main.pdf build/paper/main.pdf

paper-pt:
	@if [ ! -d "$(RESULTS_ABS)/tables" ] || [ ! -d "$(RESULTS_ABS)/figures" ]; then \
		echo "Error: $(RESULTS_ABS)/tables and $(RESULTS_ABS)/figures are required." >&2; \
		echo "Run the analysis pipeline first or pass RESULTS_DIR=<path>." >&2; \
		exit 1; \
	fi
	mkdir -p build/paper
	cd paper && \
		TEXINPUTS=".:$(RESULTS_ABS):$(RESULTS_ABS)/figures:" pdflatex -interaction=nonstopmode -halt-on-error main_pt.tex && \
		bibtex main_pt && \
		TEXINPUTS=".:$(RESULTS_ABS):$(RESULTS_ABS)/figures:" pdflatex -interaction=nonstopmode -halt-on-error main_pt.tex && \
		TEXINPUTS=".:$(RESULTS_ABS):$(RESULTS_ABS)/figures:" pdflatex -interaction=nonstopmode -halt-on-error main_pt.tex
	cp paper/main_pt.pdf build/paper/main_pt.pdf

paper-all: paper paper-pt

sut-figures:
	python3 slides/scripts/generate_sut_figures.py

clean:
	rm -rf build
	rm -f paper/*.aux paper/*.log paper/*.out paper/*.toc paper/*.fls \
		paper/*.fdb_latexmk paper/*.synctex.gz paper/*.bbl paper/*.blg \
		paper/*.cut paper/*.pdf
