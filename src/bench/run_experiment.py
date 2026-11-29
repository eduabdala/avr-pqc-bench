#!/usr/bin/env python3
"""run_experiment.py — Hardware bench campaign runner for avr-pqc-bench.

Reads factors and bench defaults from src/config.yaml, generates a fresh
randomized tidy `experiment.csv` (via src/bench/design.py) — or executes an
existing `--plan experiment.csv` — compiles all required ATmega4809 firmwares,
flashes each block in randomized `block_order`, triggers hardware collection
(`src/bench/trigger.py`), and writes pure raw + tidy outputs under
`data/experiments/exp_<timestamp>_bench_<tag>_<id>/`.

Outputs per campaign:
  experiment.csv           Tidy randomized block plan (1 row = 1 Flash block)
  schedule.json            Live block execution status and timestamps (for --resume)
  bin/*.hex                Flashed firmware binaries
  raw/observations.csv     Tidy per-operation measurements (tidyverse-ready)
  raw/builds.csv           Tidy Flash footprint per built configuration
  raw/build_failures.csv   Failed builds when --skip-unbuildable is enabled
  raw/telemetry_*.json     Raw per-block telemetry JSON from trigger.py
  raw/la_*.csv             Logic analyzer traces (when enabled)
  raw/console_*.log        Verbatim console logs from trigger.py
"""

from __future__ import annotations

import argparse
import csv
import datetime
import json
import os
import random
import subprocess
import sys
import time
from pathlib import Path

_SRC_DIR = str(Path(__file__).resolve().parent.parent)
if _SRC_DIR not in sys.path:
    sys.path.insert(0, _SRC_DIR)

from bench import BENCH_DIR, DEFAULT_CONFIG, DEFAULT_EXPERIMENTS_DIR  # noqa: E402
from bench.design import (  # noqa: E402
    build_experiment_plan,
    load_config,
    read_experiment_csv,
    write_experiment_csv,
)
from bench.firmware import (  # noqa: E402
    FLASH_TOTAL_B,
    build_firmware,
    flash_firmware,
    hex_flash_bytes,
)

TRIGGER_SCRIPT = str(BENCH_DIR / "trigger.py")
OP_MAP = {"K": "keygen", "E": "encaps", "D": "decaps", "M": "msgcrypt"}
OBS_FIELDS = [
    "experiment",
    "timestamp",
    "run_order",
    "block_order",
    "block",
    "repetition",
    "algorithm",
    "variant",
    "optimization",
    "clock_mhz",
    "operation",
    "t_pa0_ms",
    "t_uart_ms",
    "cycles_pa0",
    "stack_peak_b",
    "sram_headroom_pct",
    "payload_bytes",
    "kem_validated",
    "msg_validated",
    "kem_rc",
    "ecdh_host_check",
    "rng_seed",
    "status",
]


def combo_key(row: dict) -> tuple[str, str, str, int | float]:
    return (row["algorithm"], row["variant"], row["optimization"], row["clock_mhz"])


def create_experiment_dir(tag: str = "", base_dir: Path = DEFAULT_EXPERIMENTS_DIR) -> str:
    now_str = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    suffix = f"{random.SystemRandom().randint(1000, 9999)}"
    label = f"bench_{tag}" if tag else "bench"
    exp_dir = base_dir / f"exp_{now_str}_{label}_{suffix}"
    (exp_dir / "raw").mkdir(parents=True, exist_ok=True)
    (exp_dir / "bin").mkdir(parents=True, exist_ok=True)
    return str(exp_dir)


def write_schedule(path: str, schedule: list[dict]) -> None:
    keys = [
        "block_order",
        "algorithm",
        "variant",
        "optimization",
        "clock_mhz",
        "block",
        "repetitions",
        "seed",
        "status",
        "started_at",
        "finished_at",
    ]
    with open(path, "w", encoding="utf-8") as fh:
        json.dump([{k: blk.get(k) for k in keys} for blk in schedule], fh, indent=2)


def run_hardware_collection(
    port: str,
    repeats: int,
    exp_dir: str,
    blk: dict,
    *,
    use_la: bool = True,
    la_rate: int = 100000,
    la_driver: str = "fx2lafw",
    suffix: str = "",
) -> tuple[bool, list[dict]]:
    """Invoke trigger.py for one block and preserve raw telemetry, LA CSV, and console log."""
    opt_clean = blk["optimization"].lstrip("-")
    clk_label = int(blk["clock_mhz"]) if float(blk["clock_mhz"]).is_integer() else blk["clock_mhz"]
    prefix = f"{blk['algorithm']}_{blk['variant']}_{opt_clean}_{clk_label}MHz{suffix}"
    json_path = os.path.join(exp_dir, "raw", f"telemetry_{prefix}.json")
    log_path = os.path.join(exp_dir, "raw", f"console_{prefix}.log")
    la_csv = os.path.join(exp_dir, "raw", f"la_{prefix}.csv")

    timeout_sec = 35.0 if blk["algorithm"] == "ecdh" else 15.0
    if blk["optimization"] == "-O0":
        timeout_sec *= 4

    cmd = [
        sys.executable,
        TRIGGER_SCRIPT,
        "BM",
        port,
        "-n",
        str(repeats),
        "--msg",
        "Sensor Temp: 24.8C",
        "--alg",
        blk["algorithm"],
        "--timeout",
        str(timeout_sec),
        "--json-out",
        json_path,
    ]
    if use_la:
        cmd.extend(["--la-out", la_csv, "--la-rate", str(la_rate), "--la-driver", la_driver])

    print(f">> [COLLECT] {' '.join(cmd)}")
    res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    print(res.stdout)

    with open(log_path, "w", encoding="utf-8") as f_log:
        f_log.write(res.stdout)
        if res.stderr:
            f_log.write("\n--- STDERR ---\n" + res.stderr)

    if res.returncode != 0:
        print(f"!! Trigger error:\n{res.stderr}", file=sys.stderr)
        return False, []
    if not os.path.exists(json_path):
        print(f"!! Expected telemetry file not found: {json_path}", file=sys.stderr)
        return False, []

    with open(json_path, encoding="utf-8") as fh:
        return True, json.load(fh)


def write_tidy_checkpoint(exp_dir: str, observations: list[dict], unique_combos: list[dict]) -> None:
    """Persist tidy raw/observations.csv and raw/builds.csv after each block."""
    if observations:
        observations.sort(key=lambda r: r["run_order"])
        obs_path = os.path.join(exp_dir, "raw", "observations.csv")
        with open(obs_path, "w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=OBS_FIELDS)
            writer.writeheader()
            writer.writerows(observations)

    build_rows = []
    for c in unique_combos:
        opt_clean = c["optimization"].lstrip("-")
        clk_label = int(c["clock_mhz"]) if float(c["clock_mhz"]).is_integer() else c["clock_mhz"]
        hx = os.path.join(
            exp_dir,
            "bin",
            f"firmware-{c['algorithm']}-{c['variant']}-{clk_label}MHz-{opt_clean}.hex",
        )
        if os.path.exists(hx):
            flash_b = hex_flash_bytes(hx)
            build_rows.append(
                {
                    "algorithm": c["algorithm"],
                    "variant": c["variant"],
                    "optimization": f"-{opt_clean}",
                    "clock_mhz": c["clock_mhz"],
                    "flash_b": flash_b,
                    "flash_kb": round(flash_b / 1024.0, 2),
                    "flash_free_pct": round(100.0 * (FLASH_TOTAL_B - flash_b) / FLASH_TOTAL_B, 2),
                }
            )
    if build_rows:
        builds_path = os.path.join(exp_dir, "raw", "builds.csv")
        with open(builds_path, "w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=list(build_rows[0].keys()))
            writer.writeheader()
            writer.writerows(build_rows)


def main() -> int:
    ap = argparse.ArgumentParser(description="Randomized block hardware bench runner (ATmega4809 + LA)")
    ap.add_argument("--config", default=str(DEFAULT_CONFIG), help="Path to src/config.yaml")
    ap.add_argument("--plan", default=None, help="Existing tidy experiment.csv to execute (default: generate fresh)")
    ap.add_argument("--port", default=None, help="Serial port (default: config.yaml serial_port)")
    ap.add_argument("--alg", choices=["all", "kyber512", "ctru-light", "ecdh"], default=None)
    ap.add_argument("--variants", nargs="+", default=None)
    ap.add_argument("--opts", nargs="+", default=None)
    ap.add_argument("--clocks", nargs="+", type=float, default=None)
    ap.add_argument("-n", "--iterations", dest="n", type=int, default=None, help="Total reps per config")
    ap.add_argument("--blocks", type=int, default=None, help="Flash blocks per config")
    ap.add_argument("--seed", type=int, default=None, help="Optional fixed seed (default: random every run)")
    ap.add_argument("--tag", default="", help="Optional label appended to campaign directory name")
    ap.add_argument("--no-la", dest="use_la", action="store_false", default=True, help="Disable logic analyzer")
    ap.add_argument("--la-rate", type=int, default=None, help="Logic analyzer sample rate in Hz")
    ap.add_argument("--skip-unbuildable", action="store_true", help="Log failed builds and continue")
    ap.add_argument("--drop-unpaired", action="store_true", help="Skip unpaired optimization levels on build failure")
    ap.add_argument("--keep-going", action="store_true", help="Continue remaining configs if a block fails")
    ap.add_argument("--resume", default=None, help="Resume an interrupted campaign directory")
    ap.add_argument("--retries", type=int, default=3, help="Max flash+collect retries per block (default: 3)")
    args = ap.parse_args()

    cfg = load_config(args.config)
    port = args.port or cfg.get("serial_port", "/dev/ttyACM0")
    la_rate = args.la_rate or int(cfg.get("la_rate_hz", 100000))
    la_driver = cfg.get("la_driver", "fx2lafw")

    if not os.path.exists(port):
        print(f"!! [ERROR] Serial port {port} not found (Arduino Nano Every disconnected?).", file=sys.stderr)
        print("!! Connect the board (or pass --port /dev/ttyACM1), or run `snakemake -j1 analysis`.", file=sys.stderr)
        return 1

    # 1. Initialize or resume campaign directory + tidy randomized experiment.csv
    if args.resume:
        exp_dir = os.path.abspath(args.resume)
        os.makedirs(os.path.join(exp_dir, "raw"), exist_ok=True)
        os.makedirs(os.path.join(exp_dir, "bin"), exist_ok=True)
        exp_csv = os.path.join(exp_dir, "experiment.csv")
        if not os.path.exists(exp_csv):
            sys.exit(f"!! Cannot resume: {exp_csv} not found.")
        plan = read_experiment_csv(exp_csv)
    else:
        if args.plan:
            plan = read_experiment_csv(args.plan)
        else:
            algs = None if args.alg in (None, "all") else [args.alg]
            plan = build_experiment_plan(
                cfg,
                algorithms=algs,
                variants=args.variants,
                optimizations=args.opts,
                clocks=args.clocks,
                iterations=args.n,
                blocks=args.blocks,
                seed=args.seed,
            )
        exp_dir = create_experiment_dir(tag=args.tag or (args.alg or "all"))
        write_experiment_csv(os.path.join(exp_dir, "experiment.csv"), plan)

    schedule = [{**row, "status": "pending", "started_at": None, "finished_at": None} for row in plan]
    schedule_path = os.path.join(exp_dir, "schedule.json")
    write_schedule(schedule_path, schedule)

    n_blocks = max(row["block"] for row in plan)
    seen: dict[tuple, dict] = {}
    for row in plan:
        seen.setdefault(combo_key(row), row)
    unique_combos = list(seen.values())
    exp_name = os.path.basename(exp_dir)

    print(f"\n{'=' * 75}")
    print(f">> [BENCH] Campaign : {exp_dir}")
    print(f">> Blocks           : {len(plan)} ({len(unique_combos)} configs x {n_blocks} blocks, seed={plan[0]['seed']})")
    print(f">> Port / LA        : {port} | LA={'ON @ ' + str(la_rate) + ' Hz' if args.use_la else 'OFF'}")
    print(f"{'=' * 75}\n")

    # 2. Pre-build all unique firmware configurations
    hex_files: dict[tuple, str] = {}
    build_failures: list[dict] = []
    for c in unique_combos:
        ok, hex_or_reason = build_firmware(
            c["algorithm"], c["variant"], c["optimization"], c["clock_mhz"], exp_dir
        )
        if ok:
            hex_files[combo_key(c)] = hex_or_reason
            continue
        if not args.skip_unbuildable:
            return 1
        print(f"!! [SKIP] {c['algorithm']} {c['variant']} {c['optimization']}: {hex_or_reason}", file=sys.stderr)
        build_failures.append(
            {
                "algorithm": c["algorithm"],
                "variant": c["variant"],
                "optimization": c["optimization"],
                "clock_mhz": c["clock_mhz"],
                "reason": hex_or_reason,
            }
        )

    if build_failures:
        bf_path = os.path.join(exp_dir, "raw", "build_failures.csv")
        with open(bf_path, "w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=list(build_failures[0].keys()))
            writer.writeheader()
            writer.writerows(build_failures)

    failed_av = {(f["algorithm"], f["variant"]) for f in build_failures}
    for blk in schedule:
        if combo_key(blk) not in hex_files:
            blk["status"] = "skipped_build"
        elif args.drop_unpaired and (blk["algorithm"], blk["variant"]) in failed_av:
            blk["status"] = "skipped_unpaired"
    write_schedule(schedule_path, schedule)

    # 3. Execute blocks in randomized block_order
    observations: list[dict] = []
    rep_counter: dict[tuple, int] = {}
    failed_configs: set[tuple] = set()
    failed = False

    def _append_observations(parsed_runs: list[dict], blk: dict) -> None:
        key = combo_key(blk)
        for item in parsed_runs:
            op_name = OP_MAP.get(item.get("cmd", ""), item.get("op_name", "").lower())
            k = (key, op_name)
            rep_counter[k] = rep_counter.get(k, 0) + 1
            has_la = item.get("t_la_ms") is not None
            lat_ms = item["t_la_ms"] if has_la else item["t_exec_ms"]
            cycles = item["cycles_la"] if has_la else int(round(lat_ms * float(blk["clock_mhz"]) * 1000))
            observations.append(
                {
                    "experiment": exp_name,
                    "timestamp": item.get("timestamp", datetime.datetime.now().isoformat()),
                    "run_order": len(observations) + 1,
                    "block_order": blk["block_order"],
                    "block": blk["block"],
                    "repetition": rep_counter[k],
                    "algorithm": blk["algorithm"],
                    "variant": blk["variant"],
                    "optimization": blk["optimization"],
                    "clock_mhz": blk["clock_mhz"],
                    "operation": op_name,
                    "t_pa0_ms": item.get("t_la_ms"),
                    "t_uart_ms": item["t_exec_ms"],
                    "cycles_pa0": cycles,
                    "stack_peak_b": item["stack_peak"],
                    "sram_headroom_pct": item.get(
                        "sram_headroom", round((6144 - item["stack_peak"]) / 6144 * 100.0, 2)
                    ),
                    "payload_bytes": item.get("payload_bytes", 0),
                    "kem_validated": item.get("kem_validated"),
                    "msg_validated": item.get("msg_validated"),
                    "kem_rc": item.get("kem_rc"),
                    "ecdh_host_check": item.get("ecdh_host_check"),
                    "rng_seed": item.get("rng_seed"),
                    "status": item.get("status", "OK"),
                }
            )

    for blk in schedule:
        key = combo_key(blk)
        if blk["status"] in ("skipped_build", "skipped_unpaired"):
            continue
        if key in failed_configs:
            blk["status"] = "skipped_after_failure"
            write_schedule(schedule_path, schedule)
            continue

        suffix = f"_b{blk['block']:02d}" if n_blocks > 1 else ""
        opt_clean = blk["optimization"].lstrip("-")
        clk_label = int(blk["clock_mhz"]) if float(blk["clock_mhz"]).is_integer() else blk["clock_mhz"]
        prefix = f"{blk['algorithm']}_{blk['variant']}_{opt_clean}_{clk_label}MHz{suffix}"
        tel_path = os.path.join(exp_dir, "raw", f"telemetry_{prefix}.json")
        expected_runs = 4 * blk["repetitions"]

        if args.resume and os.path.exists(tel_path):
            with open(tel_path, encoding="utf-8") as fh:
                existing = json.load(fh)
            if len(existing) >= expected_runs:
                print(f">> [RESUME] Skipping completed block {prefix} ({len(existing)} obs)")
                _append_observations(existing, blk)
                blk["status"] = "ok"
                write_schedule(schedule_path, schedule)
                continue

        print(
            f"\n>> [BLOCK {blk['block_order']}/{len(schedule)}] "
            f"{blk['algorithm']} {blk['variant']} {blk['optimization']} "
            f"(block {blk['block']}/{n_blocks}, {blk['repetitions']} reps)"
        )
        blk["started_at"] = datetime.datetime.now().isoformat()
        ok_coll, parsed_runs = False, []
        for attempt in range(1, args.retries + 1):
            if not flash_firmware(hex_files[key], port=port):
                continue
            ok_coll, parsed_runs = run_hardware_collection(
                port,
                blk["repetitions"],
                exp_dir,
                blk,
                use_la=args.use_la,
                la_rate=la_rate,
                la_driver=la_driver,
                suffix=suffix,
            )
            if ok_coll and len(parsed_runs) >= expected_runs:
                break
            print(f"!! [RETRY {attempt}/{args.retries}] {prefix} failed; retrying in 2s...", file=sys.stderr)
            time.sleep(2.0)

        blk["finished_at"] = datetime.datetime.now().isoformat()
        blk["status"] = "ok" if ok_coll else "failed"
        write_schedule(schedule_path, schedule)

        if not ok_coll:
            failed = True
            write_tidy_checkpoint(exp_dir, observations, unique_combos)
            if args.keep_going:
                failed_configs.add(key)
                print(f"!! Block {blk['block_order']} failed; skipping remaining blocks for {key}.", file=sys.stderr)
                continue
            print(f"!! Block {blk['block_order']} failed; campaign stopped. Resume with --resume {exp_dir}", file=sys.stderr)
            break

        _append_observations(parsed_runs, blk)
        write_tidy_checkpoint(exp_dir, observations, unique_combos)
        print(f">> [CHECKPOINT] {len(observations)} tidy observations saved.")

    if not observations:
        sys.exit("!! No observations collected.")

    write_tidy_checkpoint(exp_dir, observations, unique_combos)
    if failed:
        done = sum(b["status"] == "ok" for b in schedule)
        print(f"\n!! [INCOMPLETE] {done}/{len(schedule)} blocks completed. See {schedule_path}.", file=sys.stderr)
        return 1

    print(f"\n{'=' * 75}")
    print(f">> [DONE] {len(observations)} tidy observations stored under {exp_dir}")
    print(f"{'=' * 75}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
