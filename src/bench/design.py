#!/usr/bin/env python3
"""design.py — Generate a tidy, randomized block experiment plan (experiment.csv).

Reads experimental factors and block parameters from src/config.yaml, builds
the factorial matrix via pyDOE3 (with an itertools.product fallback), splits
repetitions evenly across Flash blocks, and shuffles all blocks.

By default, a fresh random seed is drawn on every invocation (and recorded in
the `seed` column) so each generated experiment.csv has a new randomized order.
Pass `--seed N` only when you need to reproduce a specific schedule.

Output schema (tidyverse-compatible CSV, 1 row = 1 Flash block):
  block_order,block,algorithm,variant,optimization,clock_mhz,repetitions,seed

Usage:
  python3 src/bench/design.py --config src/config.yaml --out data/results/processed/experiment.csv
  python3 src/bench/design.py --config src/config.yaml --print
"""

from __future__ import annotations

import argparse
import csv
import itertools
import random
import sys
from pathlib import Path

# Allow running both as `python3 src/bench/design.py` and `python3 -m bench.design`.
_SRC_DIR = str(Path(__file__).resolve().parent.parent)
if _SRC_DIR not in sys.path:
    sys.path.insert(0, _SRC_DIR)

from bench import DEFAULT_CONFIG  # noqa: E402

FACTORS = ["algorithm", "variant", "clock_mhz", "optimization"]
CONFIG_KEYS = {
    "algorithm": "algorithms",
    "variant": "variants",
    "clock_mhz": "clock_mhz",
    "optimization": "optimization",
}
EXPERIMENT_FIELDS = [
    "block_order",
    "block",
    "algorithm",
    "variant",
    "optimization",
    "clock_mhz",
    "repetitions",
    "warmup",
    "seed",
]


def load_config(path: str | Path = DEFAULT_CONFIG) -> dict:
    import yaml

    with open(path, encoding="utf-8") as fh:
        return yaml.safe_load(fh) or {}


def _format_opt(opt: str) -> str:
    opt = str(opt).strip()
    return opt if opt.startswith("-") else f"-{opt}"


def _format_clock(clk) -> int | float:
    val = float(clk)
    return int(val) if val.is_integer() else val


def block_sizes(n: int, n_blocks: int) -> list[int]:
    """Split n repetitions across n_blocks as evenly as possible (e.g., 32/5 -> 7,7,6,6,6)."""
    if not 1 <= n_blocks <= n:
        raise ValueError(f"blocks ({n_blocks}) must be between 1 and iterations ({n})")
    base, extra = divmod(n, n_blocks)
    return [base + (1 if b < extra else 0) for b in range(n_blocks)]


def build_factorial(levels: list[tuple[str, list]], kind: str = "full", generator: str | None = None) -> list[dict]:
    """Build factorial combinations via pyDOE3 (or itertools.product fallback for full)."""
    counts = [len(vals) for _, vals in levels]

    if kind == "full":
        try:
            from pyDOE3 import fullfact

            coded = fullfact(counts)
        except ImportError:
            coded = list(itertools.product(*(range(c) for c in counts)))
    elif kind == "fracfact":
        if not generator:
            sys.exit("fracfact requires 'fraction_generator' in config.yaml.")
        if any(c != 2 for c in counts):
            sys.exit("fracfact only supports 2-level factors; use 'full'.")
        try:
            from pyDOE3 import fracfact
        except ImportError:
            sys.exit("pyDOE3 is required for fractional factorial designs.")
        coded = (fracfact(generator) + 1) / 2
    else:
        sys.exit(f"Unknown design kind: {kind}")

    combos: list[dict] = []
    for coded_row in coded:
        row = {name: vals[int(round(idx))] for (name, vals), idx in zip(levels, coded_row)}
        row["optimization"] = _format_opt(row["optimization"])
        row["clock_mhz"] = _format_clock(row["clock_mhz"])
        combos.append(row)
    return combos


def build_experiment_plan(
    config: dict,
    *,
    algorithms: list[str] | None = None,
    variants: list[str] | None = None,
    optimizations: list[str] | None = None,
    clocks: list[float] | None = None,
    iterations: int | None = None,
    blocks: int | None = None,
    warmup: int | None = None,
    seed: int | None = None,
) -> list[dict]:
    """Create a shuffled tidy block plan (1 row = 1 Flash block) from config + overrides.

    `warmup` is kept separate from `repetitions` (recorded with `is_warmup=true` and filtered in analysis).
    """
    levels = [
        ("algorithm", [str(v) for v in (algorithms if algorithms is not None else config["algorithms"])]),
        ("variant", [str(v) for v in (variants if variants is not None else config["variants"])]),
        ("clock_mhz", [_format_clock(v) for v in (clocks if clocks is not None else config["clock_mhz"])]),
        ("optimization", [_format_opt(v) for v in (optimizations if optimizations is not None else config["optimization"])]),
    ]

    kind = config.get("design", "full")
    combos = build_factorial(levels, kind=kind, generator=config.get("fraction_generator"))

    n_reps = int(iterations if iterations is not None else config.get("iterations", 30))
    n_blocks = int(blocks if blocks is not None else config.get("blocks", 5))
    n_warmup = int(warmup if warmup is not None else config.get("warmup", 3))
    if n_warmup < 0:
        raise ValueError(f"warmup ({n_warmup}) must be >= 0")
    sizes = block_sizes(n_reps, n_blocks)

    resolved_seed = seed if seed is not None else config.get("seed")
    if resolved_seed is None:
        resolved_seed = random.SystemRandom().randrange(1, 2**31)
    else:
        resolved_seed = int(resolved_seed)

    plan = [
        {
            "block": b + 1,
            "algorithm": c["algorithm"],
            "variant": c["variant"],
            "optimization": c["optimization"],
            "clock_mhz": c["clock_mhz"],
            "repetitions": sizes[b],
            "warmup": n_warmup,
            "seed": resolved_seed,
        }
        for c in combos
        for b in range(n_blocks)
    ]

    rng = random.Random(resolved_seed)
    rng.shuffle(plan)
    for order, row in enumerate(plan, start=1):
        row["block_order"] = order
    return plan


def write_experiment_csv(path: str | Path, plan: list[dict]) -> None:
    """Write tidy experiment.csv (compatible with R tidyverse::read_csv)."""
    out_path = Path(path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=EXPERIMENT_FIELDS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(plan)


def read_experiment_csv(path: str | Path) -> list[dict]:
    """Load an existing tidy experiment.csv plan."""
    rows: list[dict] = []
    with open(path, newline="", encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            rows.append(
                {
                    "block_order": int(r["block_order"]),
                    "block": int(r["block"]),
                    "algorithm": r["algorithm"],
                    "variant": r["variant"],
                    "optimization": _format_opt(r["optimization"]),
                    "clock_mhz": _format_clock(r["clock_mhz"]),
                    "repetitions": int(r["repetitions"]),
                    "warmup": int(r.get("warmup", 0)),
                    "seed": int(r["seed"]),
                }
            )
    rows.sort(key=lambda x: x["block_order"])
    return rows


def main() -> int:
    ap = argparse.ArgumentParser(description="Generate a tidy randomized experiment.csv from config.yaml")
    ap.add_argument("--config", default=str(DEFAULT_CONFIG), help="Path to config.yaml")
    ap.add_argument("--out", default=None, help="Output CSV path (omit with --print)")
    ap.add_argument("--print", dest="do_print", action="store_true", help="Print plan to stdout")
    ap.add_argument("-n", "--iterations", type=int, default=None, help="Override repetitions per config")
    ap.add_argument("--blocks", type=int, default=None, help="Override blocks per config")
    ap.add_argument("--warmup", type=int, default=None, help="Override extra warm-up rounds per block (tagged is_warmup=true)")
    ap.add_argument("--seed", type=int, default=None, help="Optional fixed seed (default: random every run)")
    args = ap.parse_args()

    cfg = load_config(args.config)
    plan = build_experiment_plan(
        cfg, iterations=args.iterations, blocks=args.blocks, warmup=args.warmup, seed=args.seed
    )

    if args.do_print or not args.out:
        writer = csv.DictWriter(sys.stdout, fieldnames=EXPERIMENT_FIELDS)
        writer.writeheader()
        writer.writerows(plan)
        return 0

    write_experiment_csv(args.out, plan)
    print(f"[design] {len(plan)} randomized blocks (seed={plan[0]['seed']}) -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
