"""Host-side bench harness, DoE planner, and instrumentation for avr-pqc-bench."""

from pathlib import Path

BENCH_DIR = Path(__file__).resolve().parent
SRC_DIR = BENCH_DIR.parent
REPO_ROOT = SRC_DIR.parent
FIRMWARE_DIR = SRC_DIR / "firmware" / "atmega4809"
DEFAULT_CONFIG = SRC_DIR / "config.yaml"
DEFAULT_EXPERIMENTS_DIR = REPO_ROOT / "data" / "experiments"
DEFAULT_RESULTS_DIR = REPO_ROOT / "data" / "results"
