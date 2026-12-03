# =============================================================================
# Snakefile — Thin top-level orchestrator for avr-pqc-bench
# =============================================================================
# Delegates to independent domain pipelines:
#   src/Makefile        -> experiment (ATmega4809 firmwares, DoE, bench runs)
#   analysis/Snakefile  -> reproducible data pipeline (data/experiments -> data/results)
#   docs/Makefile       -> independent slides and ACM paper (docs/build/)
#
# Usage (inside `nix develop ./src`):
#   snakemake -j1               # Build all 12 firmwares + DoE + full analysis
#   snakemake -n                # Dry-run: inspect the full DAG
#   snakemake -j1 firmware      # Build only the 12 ATmega4809 firmwares
#   snakemake -j1 analysis      # Run only catalog -> prepare -> Quarto/R
#   snakemake -j1 slides        # Build Marp slides (docs/build/slides/)
#   snakemake -j1 paper         # Build ACM paper (docs/build/paper/main.pdf)
#   snakemake -j1 osc_check        # Check USBTMC connection (*IDN?) to Keysight DSOX1102G
#   snakemake -j1 osc_test         # Run 1-round BM smoke test with Keysight DSOX1102G
#   snakemake -j1 bench            # Run pilot hardware bench campaign (DSOX1102G)
#   snakemake -j1 experiment       # Pilot bench campaign + update analysis
#   snakemake -j1 experiment_final # Archival final campaign (clean git + code/ + SHA256SUMS) + analysis
#   snakemake -j1 experiment_O0    # Complementary -O0 vs. -O3 bench campaign
#   snakemake -j1 clean         # Clean generated artifacts across all domains
# =============================================================================

import glob
import os

configfile: "src/config.yaml"

ALGS = ["kyber512", "ctru-light", "ecdh"]
VARS = ["asm", "ref"]
OPTS = ["O3", "Os"]

FIRMWARE_HEX = [
    f"src/firmware/atmega4809/build/firmware-{alg}-{var}-20MHz-{opt}.hex"
    for alg in ALGS
    for var in VARS
    for opt in OPTS
]

FW_SRCS = sorted(
    ["src/firmware/atmega4809/Makefile", "src/firmware/atmega4809/main.c"]
    + glob.glob("src/firmware/common/*.[ch]")
    + [f for f in glob.glob("src/firmware/pqc/**/*", recursive=True) if os.path.isfile(f)]
)


# ---- Default target (no hardware): firmwares + randomized experiment.csv + full analysis ----
rule all:
    input:
        FIRMWARE_HEX,
        "data/results/processed/experiment.csv",
        "analysis/analise.html",


# ---- Experiment (delegated to src/Makefile) ----
rule firmware:
    input:
        FW_SRCS,
    output:
        FIRMWARE_HEX,
    shell:
        "make -C src firmware"


rule design:
    input:
        "src/config.yaml",
        "src/bench/design.py",
    output:
        "data/results/processed/experiment.csv",
    shell:
        "make -C src design"


OSC_CFG = config.get("oscilloscope", {})
LA_CFG = config.get("logic_analyzer", {})


def _flag01(val, default):
    if val is None:
        return int(bool(default))
    if isinstance(val, str):
        return 0 if val.strip().lower() in ("0", "false", "no", "off") else 1
    return int(bool(val))


rule osc_check:
    params:
        osc_dev=config.get("osc_dev", OSC_CFG.get("device", "/dev/usbtmc0")),
    shell:
        "make -C src osc-check OSC_DEV={params.osc_dev}"


rule osc_test:
    params:
        port=config.get("port", config.get("serial_port", "/dev/ttyACM0")),
        osc_dev=config.get("osc_dev", OSC_CFG.get("device", "/dev/usbtmc0")),
        osc_mode=config.get("osc_mode", OSC_CFG.get("mode", "highside_vdrop")),
        shunt_ohm=config.get("shunt_ohm", OSC_CFG.get("shunt_ohm", 10.0)),
        shunt_gain=config.get("shunt_gain", OSC_CFG.get("shunt_gain", 1.0)),
        vdd_v=config.get("vdd_v", OSC_CFG.get("vdd_v", 5.0)),
        warmup=config.get("warmup", 3),
        alg=config.get("alg", "kyber512"),
        variant=config.get("variant", "asm"),
        opt=config.get("opt", "-O3"),
    shell:
        "make -C src osc-test PORT={params.port} OSC_DEV={params.osc_dev} OSC_MODE={params.osc_mode} SHUNT_OHM={params.shunt_ohm} SHUNT_GAIN={params.shunt_gain} VDD_V={params.vdd_v} WARMUP={params.warmup} ALG={params.alg} VARIANT={params.variant} OPT={params.opt}"


rule bench:
    params:
        port=config.get("port", config.get("serial_port", "/dev/ttyACM0")),
        use_osc=_flag01(config.get("use_osc"), OSC_CFG.get("enabled", True)),
        osc_dev=config.get("osc_dev", OSC_CFG.get("device", "/dev/usbtmc0")),
        osc_mode=config.get("osc_mode", OSC_CFG.get("mode", "highside_vdrop")),
        shunt_ohm=config.get("shunt_ohm", OSC_CFG.get("shunt_ohm", 10.0)),
        shunt_gain=config.get("shunt_gain", OSC_CFG.get("shunt_gain", 1.0)),
        vdd_v=config.get("vdd_v", OSC_CFG.get("vdd_v", 5.30)),
        use_la=_flag01(config.get("use_la"), LA_CFG.get("enabled", False)),
        la_rate=config.get("la_rate", LA_CFG.get("rate_hz", 1000000)),
        n=config.get("iterations", 30),
        warmup=config.get("warmup", 3),
        seed=config.get("seed") or "",
        blocks=config.get("blocks", 5),
        phase=config.get("phase", "pilot"),
        tag=config.get("tag", "dsox1102g"),
        snapshot_code=_flag01(config.get("snapshot_code"), False),
    shell:
        "make -C src bench PORT={params.port} PHASE={params.phase} USE_OSC={params.use_osc} OSC_DEV={params.osc_dev} OSC_MODE={params.osc_mode} SHUNT_OHM={params.shunt_ohm} SHUNT_GAIN={params.shunt_gain} VDD_V={params.vdd_v} USE_LA={params.use_la} LA_RATE={params.la_rate} ITERATIONS={params.n} WARMUP={params.warmup} SEED={params.seed} BLOCKS={params.blocks} SNAPSHOT_CODE={params.snapshot_code} TAG={params.tag}"


rule experiment:
    params:
        port=config.get("port", config.get("serial_port", "/dev/ttyACM0")),
        use_osc=_flag01(config.get("use_osc"), OSC_CFG.get("enabled", True)),
        osc_dev=config.get("osc_dev", OSC_CFG.get("device", "/dev/usbtmc0")),
        osc_mode=config.get("osc_mode", OSC_CFG.get("mode", "highside_vdrop")),
        shunt_ohm=config.get("shunt_ohm", OSC_CFG.get("shunt_ohm", 10.0)),
        shunt_gain=config.get("shunt_gain", OSC_CFG.get("shunt_gain", 1.0)),
        vdd_v=config.get("vdd_v", OSC_CFG.get("vdd_v", 5.30)),
        use_la=_flag01(config.get("use_la"), LA_CFG.get("enabled", False)),
        la_rate=config.get("la_rate", LA_CFG.get("rate_hz", 1000000)),
        n=config.get("iterations", 30),
        warmup=config.get("warmup", 3),
        seed=config.get("seed") or "",
        blocks=config.get("blocks", 5),
        phase=config.get("phase", "pilot"),
        tag=config.get("tag", "dsox1102g"),
        snapshot_code=_flag01(config.get("snapshot_code"), False),
    shell:
        r"""
        make -C src bench PORT={params.port} PHASE={params.phase} USE_OSC={params.use_osc} OSC_DEV={params.osc_dev} OSC_MODE={params.osc_mode} SHUNT_OHM={params.shunt_ohm} SHUNT_GAIN={params.shunt_gain} VDD_V={params.vdd_v} USE_LA={params.use_la} LA_RATE={params.la_rate} ITERATIONS={params.n} WARMUP={params.warmup} SEED={params.seed} BLOCKS={params.blocks} SNAPSHOT_CODE={params.snapshot_code} TAG={params.tag}
        make -C src design
        snakemake -s analysis/Snakefile --nolock -j1
        """


rule experiment_final:
    params:
        port=config.get("port", config.get("serial_port", "/dev/ttyACM0")),
        use_osc=_flag01(config.get("use_osc"), OSC_CFG.get("enabled", True)),
        osc_dev=config.get("osc_dev", OSC_CFG.get("device", "/dev/usbtmc0")),
        osc_mode=config.get("osc_mode", OSC_CFG.get("mode", "highside_vdrop")),
        shunt_ohm=config.get("shunt_ohm", OSC_CFG.get("shunt_ohm", 10.0)),
        shunt_gain=config.get("shunt_gain", OSC_CFG.get("shunt_gain", 1.0)),
        vdd_v=config.get("vdd_v", OSC_CFG.get("vdd_v", 5.30)),
        use_la=_flag01(config.get("use_la"), LA_CFG.get("enabled", False)),
        la_rate=config.get("la_rate", LA_CFG.get("rate_hz", 1000000)),
        n=config.get("iterations", 30),
        warmup=config.get("warmup", 3),
        seed=config.get("seed") or "",
        blocks=config.get("blocks", 5),
        tag=config.get("tag", "dsox1102g"),
    shell:
        r"""
        make -C src bench-final PORT={params.port} USE_OSC={params.use_osc} OSC_DEV={params.osc_dev} OSC_MODE={params.osc_mode} SHUNT_OHM={params.shunt_ohm} SHUNT_GAIN={params.shunt_gain} VDD_V={params.vdd_v} USE_LA={params.use_la} LA_RATE={params.la_rate} ITERATIONS={params.n} WARMUP={params.warmup} SEED={params.seed} BLOCKS={params.blocks} TAG={params.tag}
        make -C src design
        snakemake -s analysis/Snakefile --nolock -j1
        """


rule experiment_O0:
    params:
        port=config.get("port", config.get("serial_port", "/dev/ttyACM0")),
        use_osc=_flag01(config.get("use_osc"), OSC_CFG.get("enabled", True)),
        osc_dev=config.get("osc_dev", OSC_CFG.get("device", "/dev/usbtmc0")),
        osc_mode=config.get("osc_mode", OSC_CFG.get("mode", "highside_vdrop")),
        shunt_ohm=config.get("shunt_ohm", OSC_CFG.get("shunt_ohm", 10.0)),
        shunt_gain=config.get("shunt_gain", OSC_CFG.get("shunt_gain", 1.0)),
        vdd_v=config.get("vdd_v", OSC_CFG.get("vdd_v", 5.30)),
        use_la=_flag01(config.get("use_la"), LA_CFG.get("enabled", False)),
        la_rate=config.get("la_rate", LA_CFG.get("rate_hz", 1000000)),
        n=config.get("iterations", 30),
        warmup=config.get("warmup", 3),
        seed=config.get("seed") or "",
        blocks=config.get("blocks", 5),
        phase=config.get("phase", "pilot"),
    shell:
        r"""
        make -C src bench-O0 PORT={params.port} PHASE={params.phase} USE_OSC={params.use_osc} OSC_DEV={params.osc_dev} OSC_MODE={params.osc_mode} SHUNT_OHM={params.shunt_ohm} SHUNT_GAIN={params.shunt_gain} VDD_V={params.vdd_v} USE_LA={params.use_la} LA_RATE={params.la_rate} ITERATIONS={params.n} WARMUP={params.warmup} SEED={params.seed} BLOCKS={params.blocks}
        snakemake -s analysis/Snakefile --nolock -j1
        """


# ---- Analysis (imported from analysis/Snakefile) ----
module analysis_mod:
    snakefile: "analysis/Snakefile"


use rule catalog, prepare, analysis from analysis_mod


# ---- Documentation (delegated to docs/Makefile) ----
rule slides:
    input:
        "docs/Makefile",
        "docs/marp.config.mjs",
        "docs/package.json",
        "docs/slides/01-proposal.md",
        "docs/slides/02-partial.md",
    output:
        "docs/build/slides/01-proposal.pdf",
        "docs/build/slides/02-partial.pdf",
        "docs/build/slides/01-proposal.html",
        "docs/build/slides/02-partial.html",
    shell:
        "make -C docs slides"


rule sut_figures:
    input:
        "docs/slides/scripts/generate_sut_figures.py",
    output:
        "docs/slides/assets/sut_bench_v3.svg",
        "docs/slides/assets/sut_bench_v3.pdf",
        "docs/slides/assets/sut_schematic_v3.svg",
        "docs/slides/assets/sut_schematic_v3.pdf",
        "docs/slides/assets/sut_flow_v3.gif",
    shell:
        "make -C docs sut-figures"


rule paper:
    input:
        "analysis/analise.html",
        "docs/Makefile",
        tex="docs/paper/main.tex",
        sections=sorted(glob.glob("docs/paper/sections/*.tex")),
        bib="docs/paper/references.bib",
    output:
        "docs/build/paper/main.pdf",
    shell:
        "make -C docs paper RESULTS_DIR=../data/results"


# ---- Clean all domains ----
rule clean:
    shell:
        r"""
        make -C src clean
        snakemake -s analysis/Snakefile --nolock -j1 clean
        make -C docs clean
        """
