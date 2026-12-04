# Documentation (`docs/`)

Self-contained documentation for **avr-pqc-bench**: presentation slides, the ACM paper, and technical notes.

## Structure

```text
docs/
├── Makefile              # Standalone build targets for slides and paper
├── marp.config.mjs       # Shared Marp CLI configuration
├── package.json          # Marp CLI dependency and npm scripts
├── notes/
│   ├── 4plot-diagnostics.md
│   ├── bench-runbook.md          # Step-by-step Nix/Snakemake bench execution & wiring guide (EN)
│   └── roteiro-experimental.md   # Roteiro experimental passo a passo na bancada via Snakefile (PT-BR)
├── paper/
│   ├── acmart.cls
│   ├── ACM-Reference-Format.bst
│   ├── main.tex
│   ├── references.bib
│   └── sections/         # Modular LaTeX sections (00-abstract .. 08-appendix)
└── slides/
    ├── 01-proposal.md
    ├── 02-partial.md
    ├── themes/           # Custom Marp CSS themes (INF/UFRGS)
    ├── assets/           # Static logos, bench photo, and SUT diagrams
    └── scripts/          # Generator for SUT vector diagrams and animated flow
```

All generated outputs live under `docs/build/` (gitignored), keeping `docs/` self-contained.

## Usage

### Slides (standalone)

```bash
make -C docs slides          # Build PDF and HTML into docs/build/slides/
make -C docs slides-pptx     # Build PPTX into docs/build/slides/
make -C docs sut-figures     # Regenerate SUT diagrams in docs/slides/assets/
```

Or directly via `npm`:

```bash
npm --prefix docs ci
npm --prefix docs run pdf
npm --prefix docs run html
```

### Paper (depends only on experiment results)

The paper reads generated `.tex` tables and TikZ figures directly via `TEXINPUTS` without copying files into `docs/paper/`:

```bash
# Default: reads from ../data/results/{figures,tables}
make -C docs paper

# Point to a specific curated experiment results directory
make -C docs paper RESULTS_DIR=/path/to/experiment/results
```

Output PDF: `docs/build/paper/main.pdf`.

### Cleanup

```bash
make -C docs clean
```
