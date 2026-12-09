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
#   snakemake -j1 osc_check        # Check USBTMC connection (*IDN?) to Keysight MSOX3014T
#   snakemake -j1 osc_offset       # Measure CH3-CH1 offset (both tips on S+) -> osc_shunt_offset
#   snakemake -j1 osc_test         # Run 1-round BM smoke test with Keysight MSOX3014T
#   snakemake -j1 bench            # Run pilot hardware bench campaign (MSOX3014T)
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
WL_CFG = config.get("workload", {})


def _flag01(val, default):
    if val is None:
        return int(bool(default))
    if isinstance(val, str):
        return 0 if val.strip().lower() in ("0", "false", "no", "off") else 1
    return int(bool(val))


def _csv_param(val, *, strip_dash: bool = False) -> str:
    if val is None or val == "":
        return ""
    if isinstance(val, (list, tuple)):
        items = [str(x).strip() for x in val if str(x).strip()]
    else:
        items = [tok.strip() for tok in str(val).replace(",", " ").split() if tok.strip()]
    if strip_dash:
        items = [x.lstrip("-") for x in items]
    return ",".join(items)


def _bench_make_args(include_phase_and_snap: bool = True) -> str:
    algs_f = _csv_param(config.get("algs") or config.get("algorithms"))
    vars_f = _csv_param(config.get("variants"))
    opts_f = _csv_param(config.get("opts") or config.get("optimization"), strip_dash=True)
    clks_f = _csv_param(config.get("clocks") or config.get("clock_mhz"))
    msg_sz = _csv_param(config.get("msg_sizes"))
    kv = [
        f"PORT={config.get('port', config.get('serial_port', '/dev/ttyACM0'))}",
        f"USE_OSC={_flag01(config.get('use_osc'), OSC_CFG.get('enabled', True))}",
        f"OSC_DEV={config.get('osc_dev', OSC_CFG.get('device', '/dev/usbtmc0'))}",
        f"OSC_MODE={config.get('osc_mode', OSC_CFG.get('mode', 'three_channel'))}",
        f"SHUNT_OHM={config.get('shunt_ohm', OSC_CFG.get('shunt_ohm', 10.0))}",
        f"SHUNT_GAIN={config.get('shunt_gain', OSC_CFG.get('shunt_gain', 1.0))}",
        f"VDD_V={config.get('vdd_v', OSC_CFG.get('vdd_v', 5.30))}",
        f"OSC_PROBE={config.get('osc_probe', OSC_CFG.get('probe_attenuation', 10.0))}",
        f"OSC_VSCALE={config.get('osc_vscale', OSC_CFG.get('v_scale_v', 0.10))}",
        f"OSC_TRIG_LEVEL={config.get('osc_trig_level', OSC_CFG.get('trig_level_v', 2.5))}",
        f"OSC_POINTS={config.get('osc_points', OSC_CFG.get('points', 20000))}",
        f"OSC_SHUNT_OFFSET={config.get('osc_shunt_offset', OSC_CFG.get('shunt_offset_v', 0.0))}",
        f"SAVE_WAVEFORMS={_flag01(config.get('save_waveforms'), OSC_CFG.get('save_waveforms', True))}",
        f"USE_LA={_flag01(config.get('use_la'), LA_CFG.get('enabled', False))}",
        f"LA_RATE={config.get('la_rate', LA_CFG.get('rate_hz', 1000000))}",
        f"ITERATIONS={config.get('iterations', 30)}",
        f"WARMUP={config.get('warmup', 3)}",
        f"BLOCKS={config.get('blocks', 5)}",
        f"SEED={config.get('seed') or ''}",
        f"TAG={config.get('tag', 'msox3014t')}",
        f"ALGS_FILTER={algs_f}",
        f"VARIANTS_FILTER={vars_f}",
        f"OPTS_FILTER={opts_f}",
        f"CLOCKS={clks_f}",
        f"MSG_SIZES={msg_sz}",
        f"DELAY={config.get('delay', WL_CFG.get('inter_cmd_delay_s', 0.05))}",
        f"RETRIES={config.get('retries', 3)}",
        f"RESUME={config.get('resume', '')}",
        f"ALLOW_DIRTY_GIT={_flag01(config.get('allow_dirty_git'), False)}",
    ]
    if include_phase_and_snap:
        kv.append(f"PHASE={config.get('phase', 'pilot')}")
        kv.append(f"SNAPSHOT_CODE={_flag01(config.get('snapshot_code'), True)}")
    notes = str(config.get("notes") or "").replace('"', '\\"')
    if notes:
        kv.append(f'NOTES="{notes}"')
    return " ".join(kv)


rule flash:
    params:
        port=config.get("port", config.get("serial_port", "/dev/ttyACM0")),
        alg=config.get("alg", "kyber512"),
        variant=config.get("variant", "asm"),
        opt=str(config.get("opt", "O3")).lstrip("-"),
        clock_mhz=int(float(config.get("clock", config.get("clock_mhz_test", 20)))),
    shell:
        "make -C src flash PORT={params.port} ALG={params.alg} VARIANT={params.variant} OPT={params.opt} CLOCK_MHZ={params.clock_mhz}"


rule osc_check:
    params:
        osc_dev=config.get("osc_dev", OSC_CFG.get("device", "/dev/usbtmc0")),
    shell:
        "make -C src osc-check OSC_DEV={params.osc_dev}"


rule osc_offset:
    params:
        osc_dev=config.get("osc_dev", OSC_CFG.get("device", "/dev/usbtmc0")),
        osc_probe=config.get("osc_probe", OSC_CFG.get("probe_attenuation", 10.0)),
        osc_vscale=config.get("osc_vscale", OSC_CFG.get("v_scale_v", 0.10)),
        vdd_v=config.get("vdd_v", OSC_CFG.get("vdd_v", 5.30)),
    shell:
        "make -C src osc-offset OSC_DEV={params.osc_dev} OSC_PROBE={params.osc_probe} OSC_VSCALE={params.osc_vscale} VDD_V={params.vdd_v}"


rule osc_test:
    params:
        port=config.get("port", config.get("serial_port", "/dev/ttyACM0")),
        osc_dev=config.get("osc_dev", OSC_CFG.get("device", "/dev/usbtmc0")),
        osc_mode=config.get("osc_mode", OSC_CFG.get("mode", "three_channel")),
        shunt_ohm=config.get("shunt_ohm", OSC_CFG.get("shunt_ohm", 10.0)),
        shunt_gain=config.get("shunt_gain", OSC_CFG.get("shunt_gain", 1.0)),
        vdd_v=config.get("vdd_v", OSC_CFG.get("vdd_v", 5.30)),
        osc_probe=config.get("osc_probe", OSC_CFG.get("probe_attenuation", 10.0)),
        osc_vscale=config.get("osc_vscale", OSC_CFG.get("v_scale_v", 0.10)),
        osc_trig_level=config.get("osc_trig_level", OSC_CFG.get("trig_level_v", 2.5)),
        osc_points=config.get("osc_points", OSC_CFG.get("points", 20000)),
        osc_shunt_offset=config.get("osc_shunt_offset", OSC_CFG.get("shunt_offset_v", 0.0)),
        warmup=config.get("warmup", 3),
        alg=config.get("alg", "kyber512"),
        variant=config.get("variant", "asm"),
        opt=config.get("opt", "-O3"),
        clock_mhz=int(float(config.get("clock", config.get("clock_mhz_test", 20)))),
    shell:
        "make -C src osc-test PORT={params.port} OSC_DEV={params.osc_dev} OSC_MODE={params.osc_mode} SHUNT_OHM={params.shunt_ohm} SHUNT_GAIN={params.shunt_gain} VDD_V={params.vdd_v} OSC_PROBE={params.osc_probe} OSC_VSCALE={params.osc_vscale} OSC_TRIG_LEVEL={params.osc_trig_level} OSC_POINTS={params.osc_points} OSC_SHUNT_OFFSET={params.osc_shunt_offset} WARMUP={params.warmup} ALG={params.alg} VARIANT={params.variant} OPT={params.opt} CLOCK_MHZ={params.clock_mhz}"


rule bench:
    params:
        make_args=_bench_make_args(include_phase_and_snap=True),
    shell:
        "make -C src bench {params.make_args}"


rule experiment:
    params:
        make_args=_bench_make_args(include_phase_and_snap=True),
    shell:
        r"""
        make -C src bench {params.make_args}
        make -C src design
        snakemake -s analysis/Snakefile --nolock -j1
        """


rule experiment_final:
    params:
        make_args=_bench_make_args(include_phase_and_snap=False),
    shell:
        r"""
        make -C src bench-final {params.make_args}
        make -C src design
        snakemake -s analysis/Snakefile --nolock -j1
        """


rule experiment_O0:
    params:
        port=config.get("port", config.get("serial_port", "/dev/ttyACM0")),
        use_osc=_flag01(config.get("use_osc"), OSC_CFG.get("enabled", True)),
        osc_dev=config.get("osc_dev", OSC_CFG.get("device", "/dev/usbtmc0")),
        osc_mode=config.get("osc_mode", OSC_CFG.get("mode", "three_channel")),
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
        "docs/slides/03-final.md",
    output:
        "docs/build/slides/01-proposal.pdf",
        "docs/build/slides/02-partial.pdf",
        "docs/build/slides/03-final.pdf",
        "docs/build/slides/01-proposal.html",
        "docs/build/slides/02-partial.html",
        "docs/build/slides/03-final.html",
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


rule paper_pt:
    input:
        "analysis/analise.html",
        "docs/Makefile",
        tex="docs/paper/main_pt.tex",
        sections=sorted(glob.glob("docs/paper/sections_pt/*.tex")),
        bib="docs/paper/references.bib",
    output:
        "docs/build/paper/main_pt.pdf",
    shell:
        "make -C docs paper-pt RESULTS_DIR=../data/results"


rule package:
    input:
        "analysis/analise.html",
        "docs/build/paper/main.pdf",
        "docs/build/paper/main_pt.pdf",
        "docs/build/slides/01-proposal.pdf",
        "docs/build/slides/02-partial.pdf",
        "docs/build/slides/03-final.pdf",
    output:
        "avr-pqc-bench-entrega.tgz",
    shell:
        r"""
        tar -czf {output} \
            --exclude='./avr-pqc-bench-entrega.tgz' \
            --exclude='./avr-pqc-bench-moodle.tgz' \
            --exclude='./context' \
            --exclude='./docs/node_modules' \
            --exclude='./.snakemake' \
            --exclude='./.quarto' \
            --exclude='*/__pycache__' \
            --exclude='./data/results/.cache' \
            .
        ls -lh {output}
        """


rule package_moodle:
    input:
        "analysis/analise.html",
        "docs/build/paper/main.pdf",
        "docs/build/paper/main_pt.pdf",
        "docs/build/slides/01-proposal.pdf",
        "docs/build/slides/02-partial.pdf",
        "docs/build/slides/03-final.pdf",
    output:
        "avr-pqc-bench-moodle.tgz",
    shell:
        r"""
        tar -cf avr-pqc-bench-moodle.tar \
            --exclude='./avr-pqc-bench-entrega.tgz' \
            --exclude='./avr-pqc-bench-moodle.tgz' \
            --exclude='./avr-pqc-bench-moodle.tar' \
            --exclude='./context' \
            --exclude='./.git' \
            --exclude='./docs/node_modules' \
            --exclude='./.snakemake' \
            --exclude='./.quarto' \
            --exclude='*/__pycache__' \
            --exclude='./data/results/.cache' \
            --exclude='./data/experiments/*/raw/osc_*' \
            --exclude='./data/experiments/*/raw/la_*.csv' \
            .
        for wf in ./data/experiments/exp_20261204_085810_final_safe_msox3014t_20mhz_8871/raw/osc_*_asm_O3_20MHz_b0*/osc_r001_K.csv; do
            if [ -f "$wf" ]; then
                tar -rf avr-pqc-bench-moodle.tar "$wf"
            fi
        done
        gzip -f -c avr-pqc-bench-moodle.tar > {output}
        rm -f avr-pqc-bench-moodle.tar
        ls -lh {output}
        """


# ---- Clean all domains ----
rule clean:
    shell:
        r"""
        make -C src clean
        snakemake -s analysis/Snakefile --nolock -j1 clean
        make -C docs clean
        """
