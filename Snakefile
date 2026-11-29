# =============================================================================
# Snakefile — avr-pqc-bench: Pipeline Reprodutível (CMP223)
# =============================================================================
# Uso (dentro do ambiente declarativo `nix develop`):
#   snakemake -j1                # Compila firmwares + design + catálogo + análise (Quarto/R) + slides
#   snakemake -n                 # Dry-run: inspeciona o DAG sem executar
#   snakemake -j1 firmware       # Compila apenas os 12 firmwares bare-metal do ATmega4809
#   snakemake -j1 sut_figures    # Regenera as figuras do SUT (esquemático, bancada e fluxo v3)
#   snakemake -j1 artigo         # Compila artigo/main.pdf (template ACM)
#   snakemake -j1 bench          # Apenas coleta física na bancada (ATmega4809 + LA)
#   snakemake -j1 experiment     # Coleta física na bancada + atualiza todo o pipeline
#   snakemake -j1 experiment_O0  # Campanha complementar -O0 vs. controles -O3
#   snakemake -j1 clean          # Remove todos os artefatos gerados (preserva código e dados brutos)
# =============================================================================

import glob
import os
import shutil

configfile: "src/analysis/config.yaml"

RAW_TELEMETRY = sorted(glob.glob("data/experiments/exp_*/raw/telemetry_*.json"))

ALGS = ["kyber512", "ctru-light", "ecdh"]
VARS = ["asm", "ref"]
OPTS = ["O3", "Os"]

FIRMWARE_HEX = [
    f"src/firmware/atmega4809/build/firmware-{alg}-{var}-20MHz-{opt}.hex"
    for alg in ALGS
    for var in VARS
    for opt in OPTS
]

PREPARE_CSVS = [
    "results/processed/bench_history_tidy.csv",
    "results/processed/campaigns_history.csv",
    "results/processed/bench_tidy.csv",
    "results/processed/bench_O0_tidy.csv",
    "results/processed/build_failures.csv",
    "results/processed/la_vs_uart_overhead.csv",
    "results/processed/flash_sizes.csv",
    "results/processed/la_clock.csv",
]

ANALYSIS_CSVS = [
    "results/processed/summary_bench.csv",
    "results/processed/anova_latency.csv",
    "results/processed/emmeans_ref_vs_asm.csv",
    "results/processed/cmp_ref_vs_asm.csv",
    "results/processed/cmp_Os_vs_O3.csv",
    "results/processed/cmp_kyber_vs_ctru.csv",
    "results/processed/cmp_ecdh_vs_kyber.csv",
    "results/processed/cmp_ecdh_vs_ctru.csv",
    "results/processed/diag_4plot.csv",
    "results/processed/efeito_bateria.csv",
    "results/processed/carga_blocos.csv",
    "results/processed/la_clock_corrigido.csv",
    "results/processed/clock_vs_latencia.csv",
    "results/processed/O0_viabilidade.csv",
]

PROCESSED_CSVS = PREPARE_CSVS + ANALYSIS_CSVS

LATEX_TABLES = [
    "results/tables/results.tex",
    "results/tables/anova.tex",
]

TIKZ_FIGURE_NAMES = [
    "historico_todos_experimentos",
    "oscillogram",
    "drift_kyber_asm",
    "flash",
    "latency",
    "histogram_latency",
    "bimodality",
    "tradeoff",
]

RASTER_FIGURE_NAMES = [
    "residuals",
]

FIGURES = [
    f"results/figures/{name}.{ext}"
    for name in TIKZ_FIGURE_NAMES
    for ext in ["tex", "pdf", "png"]
] + [
    f"results/figures/{name}.{ext}"
    for name in RASTER_FIGURE_NAMES
    for ext in ["pdf", "png"]
]

SLIDE_FIGURES = [
    "slides/figures/historico_todos_experimentos.png",
    "slides/figures/slide_oscillogram.png",
    "slides/figures/slide_bancada_setup.png",
    "slides/figures/slide_flash.png",
    "slides/figures/slide_histogram_latency.png",
    "slides/figures/slide_bimodality.png",
    "slides/figures/slide_tradeoff.png",
]

SLIDE_DECKS = [
    "results/slides/01-proposta.pdf",
    "results/slides/02-parcial.pdf",
    "results/slides/01-proposta.html",
    "results/slides/02-parcial.html",
]


# ---- Meta padrão (sem hardware): firmwares + design + catálogo + análise + slides ----
rule all:
    input:
        FIRMWARE_HEX,
        "results/processed/design.csv",
        "data/experiments/catalog.csv",
        PROCESSED_CSVS,
        LATEX_TABLES,
        FIGURES,
        SLIDE_FIGURES,
        SLIDE_DECKS,


# ---- 0. Compilação bare-metal dos 12 firmwares AVR (ATmega4809 @ 20 MHz) ----
FW_COMMON_SRCS = sorted(
    glob.glob("src/firmware/common/*.c") + glob.glob("src/firmware/common/*.h")
)


def _firmware_inputs(wildcards):
    pqc_dir = f"src/firmware/pqc/{wildcards.alg}/{wildcards.var}"
    pqc_srcs = sorted(
        f for f in glob.glob(f"{pqc_dir}/**/*", recursive=True) if os.path.isfile(f)
    )
    return [
        "src/firmware/atmega4809/Makefile",
        "src/firmware/atmega4809/main.c",
        *FW_COMMON_SRCS,
        *pqc_srcs,
    ]


rule build_firmware:
    input:
        _firmware_inputs,
    output:
        hex="src/firmware/atmega4809/build/firmware-{alg}-{var}-20MHz-{opt}.hex",
    shell:
        r"""
        rm -f src/firmware/atmega4809/build/*.o src/firmware/atmega4809/build/*.elf
        make -C src/firmware/atmega4809 ALG={wildcards.alg} VARIANT={wildcards.var} OPT=-{wildcards.opt} F_CPU=20000000UL
        cp src/firmware/atmega4809/build/firmware-{wildcards.alg}-{wildcards.var}.hex {output.hex}
        """


rule firmware:
    input:
        FIRMWARE_HEX,


# ---- 1. Matriz de planejamento experimental fatorial (pyDOE3) ----
rule design:
    input:
        "src/analysis/config.yaml",
    output:
        "results/processed/design.csv",
    shell:
        "python3 src/analysis/design.py --config {input} --out {output}"


# ---- 2. Auditoria dos dados brutos e catálogo de campanhas ----
rule catalog:
    input:
        RAW_TELEMETRY,
    output:
        "data/experiments/catalog.csv",
    shell:
        "python3 src/analysis/catalog.py"


# ---- 3a. Ingestão dos dados brutos (prepare.py -> results/processed/) ----
rule prepare:
    input:
        catalog="data/experiments/catalog.csv",
        script="src/analysis/prepare.py",
    output:
        PREPARE_CSVS,
    shell:
        "python3 {input.script}"


# ---- 3b. Caderno Quarto em R (estatística, tabelas LaTeX e figuras TikZ/PDF/PNG) ----
rule analysis:
    input:
        csvs=PREPARE_CSVS,
        qmd="src/analysis/analise.qmd",
        tema="src/analysis/R/tema.R",
        photo="slides/figures/bancada.jpg",
    output:
        ANALYSIS_CSVS,
        LATEX_TABLES,
        FIGURES,
        SLIDE_FIGURES,
        "src/analysis/analise.html",
    shell:
        "quarto render {input.qmd}"


# ---- 4. Apresentações Marp (PDF e HTML) ----
rule slides:
    input:
        md1="slides/01-proposta.md",
        md2="slides/02-parcial.md",
        figs=SLIDE_FIGURES,
    output:
        SLIDE_DECKS,
    shell:
        r"""
        if [ ! -d "node_modules" ]; then npm ci --no-audit --no-fund; fi
        npm run pdf
        npm run html
        """


# ---- 4b. Figuras vetoriais e fluxo animado do SUT (esquemático e bancada v3) ----
rule sut_figures:
    input:
        "slides/figures/src/gerar_figuras_sut.py",
    output:
        "slides/figures/sut_bancada_v3.svg",
        "slides/figures/sut_bancada_v3.pdf",
        "slides/figures/sut_esquematico_v3.svg",
        "slides/figures/sut_esquematico_v3.pdf",
        "slides/figures/sut_fluxo_v3.gif",
    shell:
        "python3 {input}"


# ---- 5. Artigo final em LaTeX (template ACM, compilado sob demanda) ----
rule artigo:
    input:
        tex="artigo/main.tex",
        bib="artigo/referencias.bib",
        tables=LATEX_TABLES,
        figures=FIGURES,
    output:
        "artigo/main.pdf",
    shell:
        r"""
        mkdir -p artigo/tables artigo/figures
        cp -f results/tables/*.tex artigo/tables/
        cp -f results/figures/*.tex results/figures/*.pdf results/figures/*.png artigo/figures/
        cd artigo
        pdflatex -interaction=nonstopmode -halt-on-error main.tex
        bibtex main
        pdflatex -interaction=nonstopmode -halt-on-error main.tex
        pdflatex -interaction=nonstopmode -halt-on-error main.tex
        """


# ---- 6. Coleta física na bancada (ATmega4809 + LA) ----
rule bench:
    params:
        port=config.get("port", config.get("serial_port", "/dev/ttyACM0")),
        n=config.get("iterations", 30),
        seed=config.get("seed", 42),
        tag=config.get("tag", "bench_campanha_completa_la_nix"),
        blocks=config.get("blocks", 5),
    shell:
        r"""
        python3 src/analysis/run_experiment.py \
            --mode bench --port {params.port} \
            --alg all --variants asm ref --opts O3 Os --clocks 20 \
            -n {params.n} --seed {params.seed} --blocks {params.blocks} \
            --tag {params.tag}
        python3 src/analysis/catalog.py
        """


# ---- 6b. Experimento completo na bancada + atualização de todo o pipeline ----
rule experiment:
    params:
        mode=config.get("mode", "bench"),
        port=config.get("port", config.get("serial_port", "/dev/ttyACM0")),
        n=config.get("iterations", 30),
        seed=config.get("seed", 42),
        tag=config.get("tag", "bench_campanha_completa_la_nix"),
        blocks=config.get("blocks", 5),
    shell:
        r"""
        python3 src/analysis/run_experiment.py \
            --mode {params.mode} --port {params.port} \
            --alg all --variants asm ref --opts O3 Os --clocks 20 \
            -n {params.n} --seed {params.seed} --blocks {params.blocks} \
            --tag {params.tag}
        python3 src/analysis/design.py --config src/analysis/config.yaml --out results/processed/design.csv
        python3 src/analysis/catalog.py
        python3 src/analysis/prepare.py
        quarto render src/analysis/analise.qmd
        if [ ! -d "node_modules" ]; then npm ci --no-audit --no-fund; fi
        npm run pdf
        npm run html
        """


# ---- 6c. Campanha complementar sem otimização (-O0 vs. controles -O3) ----
rule experiment_O0:
    params:
        port=config.get("port", config.get("serial_port", "/dev/ttyACM0")),
        n=config.get("iterations", 30),
        seed=config.get("seed", 42),
        blocks=config.get("blocks", 5),
    shell:
        r"""
        python3 src/analysis/run_experiment.py \
            --mode bench --port {params.port} \
            --alg all --variants asm ref --opts O0 O3 --clocks 20 \
            -n {params.n} --seed {params.seed} --blocks {params.blocks} \
            --skip-unbuildable --drop-unpaired --keep-going \
            --tag bench_O0_vs_O3 || echo "!! campanha -O0 incompleta (veja schedule.json)"
        python3 src/analysis/catalog.py
        python3 src/analysis/prepare.py
        quarto render src/analysis/analise.qmd
        """


# ---- 7. Limpeza de todos os artefatos gerados ----
rule clean:
    run:
        for d in [
            "src/firmware/atmega4809/build",
            "results/.cache",
            "results/figures/diagnostico",
            "src/analysis/analise_files",
            ".quarto",
        ]:
            shutil.rmtree(d, ignore_errors=True)

        patterns = [
            "results/processed/*.csv",
            "results/tables/*.tex",
            "results/figures/*.tex",
            "results/figures/*.png",
            "results/figures/*.pdf",
            "results/slides/*",
            "slides/figures/*.png",
            "src/analysis/analise.html",
            "src/analysis/*.knit.md",
            "src/analysis/*.rmarkdown",
            "artigo/figures/*.tex",
            "artigo/figures/*.pdf",
            "artigo/figures/*.png",
            "artigo/tables/*.tex",
            "artigo/main.pdf",
            "artigo/*.aux",
            "artigo/*.log",
            "artigo/*.out",
            "artigo/*.toc",
            "artigo/*.fls",
            "artigo/*.fdb_latexmk",
            "artigo/*.synctex.gz",
            "artigo/*.bbl",
            "artigo/*.blg",
            "artigo/*.cut",
        ]
        for pattern in patterns:
            for f in glob.glob(pattern):
                if os.path.isfile(f) and os.path.basename(f) != ".gitkeep":
                    os.remove(f)
        print("[OK] Ambiente limpo! Todos os resultados gerados foram removidos.")
