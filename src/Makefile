# Experiment orchestration for avr-pqc-bench (ATmega4809 firmware + bench runner).
# Enter the Nix environment from the repo root with: nix develop ./src

ALGS           := kyber512 ctru-light ecdh
VARS           := asm ref
OPTS           := O3 Os

PORT           ?= /dev/ttyACM0
OSC_DEV        ?= /dev/usbtmc0
OSC_MODE       ?= shunt_trigger
SHUNT_OHM      ?= 10.0
SHUNT_GAIN     ?= 1.0
ITERATIONS     ?= 30
BLOCKS         ?= 5
WARMUP         ?= 3
SEED           ?=
TAG            ?= campanha_dsox1102g
EXPERIMENT_OUT ?= ../data/results/processed/experiment.csv

SEED_FLAG      := $(if $(SEED),--seed $(SEED),)

FW_DIR         := firmware/atmega4809
FW_BUILD       := $(FW_DIR)/build

.PHONY: help firmware design osc-check osc-test bench bench-O0 clean

help:
	@echo "avr-pqc-bench experiment targets (src/):"
	@echo "  make -C src firmware                   Build all 12 ATmega4809 firmwares (.hex @ 20 MHz)"
	@echo "  make -C src design [SEED=...]          Generate randomized tidy experiment.csv from config.yaml"
	@echo "  make -C src osc-check [OSC_DEV=...]    Check USBTMC connection to Keysight DSOX1102G (*IDN?)"
	@echo "  make -C src osc-test [PORT=... OSC_DEV=...]  Run 1-round BM smoke test with DSOX1102G"
	@echo "  make -C src bench [PORT=... TAG=...]   Run randomized block bench campaign (DSOX1102G)"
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
	python3 bench/design.py --config config.yaml --out $(EXPERIMENT_OUT) --warmup $(WARMUP) $(SEED_FLAG)

osc-check:
	python3 bench/oscilloscope.py --check --device $(OSC_DEV)

osc-test:
	python3 bench/trigger.py BM $(PORT) -n 1 --warmup $(WARMUP) \
		--osc-dev $(OSC_DEV) --osc-mode $(OSC_MODE) --shunt-ohm $(SHUNT_OHM) --shunt-gain $(SHUNT_GAIN)

bench:
	python3 bench/run_experiment.py \
		--config config.yaml --port $(PORT) \
		--osc-dev $(OSC_DEV) --osc-mode $(OSC_MODE) --shunt-ohm $(SHUNT_OHM) --shunt-gain $(SHUNT_GAIN) \
		-n $(ITERATIONS) --blocks $(BLOCKS) --warmup $(WARMUP) $(SEED_FLAG) \
		--tag $(TAG)

bench-O0:
	python3 bench/run_experiment.py \
		--config config.yaml --port $(PORT) \
		--osc-dev $(OSC_DEV) --osc-mode $(OSC_MODE) --shunt-ohm $(SHUNT_OHM) --shunt-gain $(SHUNT_GAIN) \
		--opts O0 O3 -n $(ITERATIONS) --blocks $(BLOCKS) --warmup $(WARMUP) $(SEED_FLAG) \
		--skip-unbuildable --drop-unpaired --keep-going \
		--tag O0_vs_O3 || echo "!! -O0 campaign incomplete (see schedule.json)"

clean:
	$(MAKE) -C $(FW_DIR) clean
