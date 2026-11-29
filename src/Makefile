# Experiment orchestration for avr-pqc-bench (ATmega4809 firmware + bench runner).
# Enter the Nix environment from the repo root with: nix develop ./src

ALGS       := kyber512 ctru-light ecdh
VARS       := asm ref
OPTS       := O3 Os

PORT       ?= /dev/ttyACM0
ITERATIONS ?= 30
SEED       ?= 42
BLOCKS     ?= 5
TAG        ?= bench_campanha_completa_la_nix
DESIGN_OUT ?= ../data/results/processed/design.csv

FW_DIR     := firmware/atmega4809
FW_BUILD   := $(FW_DIR)/build

.PHONY: help firmware design bench bench-O0 clean

help:
	@echo "avr-pqc-bench experiment targets (src/):"
	@echo "  make -C src firmware                   Build all 12 ATmega4809 firmwares (.hex @ 20 MHz)"
	@echo "  make -C src design                     Generate DoE factor matrix CSV (pyDOE3)"
	@echo "  make -C src bench [PORT=... TAG=...]   Run randomized block bench campaign on hardware"
	@echo "  make -C src bench-O0 [PORT=...]        Run complementary -O0 vs. -O3 bench campaign"
	@echo "  make -C src clean                      Remove compiled firmware build artifacts"

firmware:
	@set -eu; \
	for alg in $(ALGS); do \
		for var in $(VARS); do \
			for opt in $(OPTS); do \
				rm -f $(FW_BUILD)/*.o $(FW_BUILD)/*.elf; \
				$(MAKE) -C $(FW_DIR) ALG=$$alg VARIANT=$$var OPT=-$$opt F_CPU=20000000UL; \
				cp $(FW_BUILD)/firmware-$$alg-$$var.hex $(FW_BUILD)/firmware-$$alg-$$var-20MHz-$$opt.hex; \
			done; \
		done; \
	done

design:
	python3 bench/design.py --config config.yaml --out $(DESIGN_OUT)

bench:
	python3 bench/run_experiment.py \
		--mode bench --port $(PORT) \
		--alg all --variants asm ref --opts O3 Os --clocks 20 \
		-n $(ITERATIONS) --seed $(SEED) --blocks $(BLOCKS) \
		--tag $(TAG)

bench-O0:
	python3 bench/run_experiment.py \
		--mode bench --port $(PORT) \
		--alg all --variants asm ref --opts O0 O3 --clocks 20 \
		-n $(ITERATIONS) --seed $(SEED) --blocks $(BLOCKS) \
		--skip-unbuildable --drop-unpaired --keep-going \
		--tag bench_O0_vs_O3 || echo "!! -O0 campaign incomplete (see schedule.json)"

clean:
	$(MAKE) -C $(FW_DIR) clean
