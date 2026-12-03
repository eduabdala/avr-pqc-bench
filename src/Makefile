# Experiment orchestration for avr-pqc-bench (ATmega4809 firmware + bench runner).
# Enter the Nix environment from the repo root with: nix develop ./src

ALGS           := kyber512 ctru-light ecdh
VARS           := asm ref
OPTS           := O3 Os

PORT           ?= /dev/ttyACM0
USE_OSC        ?= 1
OSC_DEV        ?= /dev/usbtmc0
OSC_MODE       ?= highside_vdrop
SHUNT_OHM      ?= 10.0
SHUNT_GAIN     ?= 1.0
VDD_V          ?= 5.30
USE_LA         ?= 0
LA_RATE        ?= 1000000
ITERATIONS     ?= 30
BLOCKS         ?= 5
WARMUP         ?= 3
PHASE          ?= pilot
SEED           ?=
TAG            ?= dsox1102g
NOTES          ?=
ALG            ?= kyber512
VARIANT        ?= asm
OPT            ?= -O3
SNAPSHOT_CODE  ?= 1
EXPERIMENT_OUT ?= ../data/results/processed/experiment.csv

OSC_FLAGS      := $(if $(filter 0 false no,$(USE_OSC)),--no-osc,--osc-dev $(OSC_DEV) --osc-mode $(OSC_MODE) --shunt-ohm $(SHUNT_OHM) --shunt-gain $(SHUNT_GAIN) --vdd $(VDD_V))
LA_FLAGS       := $(if $(filter 1 true yes,$(USE_LA)),--use-la --la-rate $(LA_RATE),--no-la)
SEED_FLAG      := $(if $(SEED),--seed $(SEED),)
NOTES_FLAG     := $(if $(NOTES),--notes "$(NOTES)",)
SNAP_FLAG      := $(if $(filter 0 false no,$(SNAPSHOT_CODE)),--no-snapshot-code,--snapshot-code)

FW_DIR         := firmware/atmega4809
FW_BUILD       := $(FW_DIR)/build

.PHONY: help firmware design osc-check osc-test bench bench-final bench-O0 clean

help:
	@echo "avr-pqc-bench experiment targets (src/):"
	@echo "  make -C src firmware                   Build all 12 ATmega4809 firmwares (.hex @ 20 MHz)"
	@echo "  make -C src design [SEED=...]          Generate randomized tidy experiment.csv from config.yaml"
	@echo "  make -C src osc-check [OSC_DEV=...]    Check USBTMC connection to Keysight DSOX1102G (*IDN?)"
	@echo "  make -C src osc-test [ALG=... VARIANT=...] Run 1-round BM smoke test with DSOX1102G"
	@echo "  make -C src bench [PHASE=pilot ...]    Run randomized block bench campaign (DSOX1102G)"
	@echo "  make -C src bench-final [...]          Run archival final campaign (clean git + code/ + SHA256SUMS)"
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
		--alg $(ALG) --variant $(VARIANT) --opt=$(OPT) \
		--osc-dev $(OSC_DEV) --osc-mode $(OSC_MODE) \
		--shunt-ohm $(SHUNT_OHM) --shunt-gain $(SHUNT_GAIN) --vdd $(VDD_V)

bench:
	python3 bench/run_experiment.py \
		--config config.yaml --port $(PORT) --phase $(PHASE) \
		$(OSC_FLAGS) $(LA_FLAGS) \
		-n $(ITERATIONS) --blocks $(BLOCKS) --warmup $(WARMUP) $(SEED_FLAG) \
		$(SNAP_FLAG) $(NOTES_FLAG) --tag $(TAG)

bench-final:
	python3 bench/run_experiment.py \
		--config config.yaml --port $(PORT) --phase final \
		$(OSC_FLAGS) $(LA_FLAGS) \
		-n $(ITERATIONS) --blocks $(BLOCKS) --warmup $(WARMUP) $(SEED_FLAG) \
		$(NOTES_FLAG) --tag $(TAG)

bench-O0:
	python3 bench/run_experiment.py \
		--config config.yaml --port $(PORT) --phase $(PHASE) \
		$(OSC_FLAGS) $(LA_FLAGS) \
		--opts O0 O3 -n $(ITERATIONS) --blocks $(BLOCKS) --warmup $(WARMUP) $(SEED_FLAG) \
		--skip-unbuildable --drop-unpaired --keep-going \
		$(SNAP_FLAG) $(NOTES_FLAG) --tag O0_vs_O3 || echo "!! -O0 campaign incomplete (see schedule.json)"

clean:
	$(MAKE) -C $(FW_DIR) clean
