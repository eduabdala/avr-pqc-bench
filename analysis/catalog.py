#!/usr/bin/env python3
"""catalog.py — Audit every campaign folder under data/experiments/.

Classifies each exp_* directory by raw bench telemetry evidence:
  - bench : raw/telemetry_*.json exists (written by src/bench/trigger.py on real hardware)
  - empty : no raw telemetry recorded

Writes data/experiments/catalog.csv. Nothing is deleted.

Usage:
  python3 analysis/catalog.py [--root data/experiments]
"""

from __future__ import annotations

import argparse
import csv
import glob
import json
import os


def _detect_phase(exp_dir: str) -> str:
    meta_path = os.path.join(exp_dir, "metadata.json")
    if os.path.isfile(meta_path):
        try:
            with open(meta_path, encoding="utf-8") as fh:
                phase = json.load(fh).get("phase")
            if phase:
                return str(phase)
        except (OSError, json.JSONDecodeError):
            pass
    name = os.path.basename(exp_dir)
    if "_final_" in name:
        return "final"
    if "_pilot_" in name:
        return "pilot"
    return "exploratory"


def classify(exp_dir: str) -> dict:
    tel = sorted(glob.glob(os.path.join(exp_dir, "raw", "telemetry_*.json")))
    la_csvs = glob.glob(os.path.join(exp_dir, "raw", "la_*.csv"))
    osc_dirs = glob.glob(os.path.join(exp_dir, "raw", "osc_*"))
    n_obs = 0
    has_osc_energy = bool(osc_dirs)
    for f in tel:
        with open(f, encoding="utf-8") as fh:
            recs = json.load(fh)
        n_obs += len(recs)
        if not has_osc_energy and any(r.get("energy_uj") is not None for r in recs):
            has_osc_energy = True
    return {
        "experiment": os.path.basename(exp_dir),
        "phase": _detect_phase(exp_dir),
        "source": "bench" if tel else "empty",
        "n_observations": n_obs,
        "telemetry_files": len(tel),
        "has_osc_data": has_osc_energy,
        "has_la_csv": bool(la_csvs),
        "has_experiment_csv": os.path.isfile(os.path.join(exp_dir, "experiment.csv")),
        "has_metadata": os.path.isfile(os.path.join(exp_dir, "metadata.json")),
        "has_code_snapshot": os.path.isfile(os.path.join(exp_dir, "code", "src_snapshot.tar.gz")),
    }


def main() -> None:
    ap = argparse.ArgumentParser(description="Audit raw bench campaigns under data/experiments/")
    ap.add_argument("--root", default="data/experiments")
    args = ap.parse_args()

    dirs = [d for d in sorted(glob.glob(os.path.join(args.root, "exp_*"))) if os.path.isdir(d)]
    rows = [classify(d) for d in dirs]
    out = os.path.join(args.root, "catalog.csv")
    fieldnames = [
        "experiment",
        "phase",
        "source",
        "n_observations",
        "telemetry_files",
        "has_osc_data",
        "has_la_csv",
        "has_experiment_csv",
        "has_metadata",
        "has_code_snapshot",
    ]
    with open(out, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)

    for src in ("bench", "empty"):
        print(f"{src:6s}: {sum(r['source'] == src for r in rows)} experiments")
    print(f"-> {out}")


if __name__ == "__main__":
    main()
