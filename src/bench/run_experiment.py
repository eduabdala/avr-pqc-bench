#!/usr/bin/env python3
"""run_experiment.py — Hardware bench campaign runner for avr-pqc-bench.

Primary bench instrument: Keysight InfiniiVision DSOX1102G oscilloscope
(energy, current, power, and optionally hardware window latency).
Optional validation instrument: USB logic analyzer via sigrok-cli (`--use-la`).

Reads factors and instrumentation defaults from src/config.yaml, generates a
fresh randomized tidy `experiment.csv` (or runs an existing `--plan`),
compiles all required ATmega4809 firmwares, flashes each block in randomized
`block_order`, triggers hardware collection (`src/bench/trigger.py`), and
writes pure raw + tidy outputs under:
  data/experiments/exp_<timestamp>_bench_<tag>_<id>/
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
    "is_warmup",
    "repetition",
    "algorithm",
    "variant",
    "optimization",
    "clock_mhz",
    "operation",
    "t_osc_ms",
    "t_pa0_ms",
    "t_uart_ms",
    "cycles_pa0",
    "stack_peak_b",
    "sram_headroom_pct",
    "current_ma_mean",
    "current_ma_peak",
    "v_sut_v_mean",
    "power_mw_mean",
    "energy_uj",
    "shunt_ohm",
    "mcu_temp_c",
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
        "warmup",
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
    osc_cfg: dict | None = None,
    la_cfg: dict | None = None,
    suffix: str = "",
) -> tuple[bool, list[dict]]:
    """Invoke trigger.py for one block and preserve raw telemetry, scope/LA traces, and logs."""
    opt_clean = blk["optimization"].lstrip("-")
    clk_label = int(blk["clock_mhz"]) if float(blk["clock_mhz"]).is_integer() else blk["clock_mhz"]
    prefix = f"{blk['algorithm']}_{blk['variant']}_{opt_clean}_{clk_label}MHz{suffix}"
    json_path = os.path.join(exp_dir, "raw", f"telemetry_{prefix}.json")
    log_path = os.path.join(exp_dir, "raw", f"console_{prefix}.log")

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
        "--warmup",
        str(blk.get("warmup", 0)),
        "--msg",
        "Sensor Temp: 24.8C",
        "--alg",
        blk["algorithm"],
        "--opt",
        blk["optimization"],
        "--timeout",
        str(timeout_sec),
        "--json-out",
        json_path,
    ]
    if osc_cfg:
        cmd.extend(
            [
                "--osc-dev",
                str(osc_cfg["device"]),
                "--osc-mode",
                str(osc_cfg["mode"]),
                "--shunt-ohm",
                str(osc_cfg["shunt_ohm"]),
                "--shunt-gain",
                str(osc_cfg["shunt_gain"]),
                "--vdd",
                str(osc_cfg["vdd_v"]),
                "--osc-probe",
                str(osc_cfg["probe_attenuation"]),
                "--osc-vscale",
                str(osc_cfg["v_scale_v"]),
                "--osc-trig-level",
                str(osc_cfg["trig_level_v"]),
                "--osc-points",
                str(osc_cfg["points"]),
                "--osc-shunt-offset",
                str(osc_cfg["shunt_offset_v"]),
            ]
        )
        if osc_cfg.get("save_waveforms"):
            cmd.extend(["--osc-dir", os.path.join(exp_dir, "raw", f"osc_{prefix}")])

    if la_cfg:
        la_csv = os.path.join(exp_dir, "raw", f"la_{prefix}.csv")
        cmd.extend(
            [
                "--la-out",
                la_csv,
                "--la-rate",
                str(la_cfg["rate_hz"]),
                "--la-driver",
                str(la_cfg["driver"]),
            ]
        )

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
    ap = argparse.ArgumentParser(description="Randomized block bench runner (ATmega4809 + Keysight DSOX1102G)")
    ap.add_argument("--config", default=str(DEFAULT_CONFIG), help="Path to src/config.yaml")
    ap.add_argument("--plan", default=None, help="Existing tidy experiment.csv to execute (default: generate fresh)")
    ap.add_argument("--port", default=None, help="Serial port (default: config.yaml serial_port)")
    ap.add_argument("--alg", choices=["all", "kyber512", "ctru-light", "ecdh"], default=None)
    ap.add_argument("--variants", nargs="+", default=None)
    ap.add_argument("--opts", nargs="+", default=None)
    ap.add_argument("--clocks", nargs="+", type=float, default=None)
    ap.add_argument("-n", "--iterations", dest="n", type=int, default=None, help="Measured reps per config")
    ap.add_argument("--blocks", type=int, default=None, help="Flash blocks per config")
    ap.add_argument("--warmup", type=int, default=None, help="Extra warm-up rounds per block (tagged is_warmup=true, separate from -n)")
    ap.add_argument("--seed", type=int, default=None, help="Optional fixed seed (default: random every run)")
    ap.add_argument("--tag", default="", help="Optional label appended to campaign directory name")

    # Keysight DSOX1102G oscilloscope overrides
    ap.add_argument("--osc-dev", default=None, help="USBTMC device path (default: config.yaml oscilloscope.device)")
    ap.add_argument("--osc-mode", choices=["shunt_trigger", "diff"], default=None)
    ap.add_argument("--shunt-ohm", type=float, default=None)
    ap.add_argument("--shunt-gain", type=float, default=None)
    ap.add_argument("--no-osc", action="store_true", help="Disable Keysight DSOX1102G capture")

    # Optional logic analyzer validation overrides
    ap.add_argument("--use-la", dest="use_la", action="store_true", default=None, help="Enable LA cross-validation")
    ap.add_argument("--no-la", dest="use_la", action="store_false", help="Disable logic analyzer")
    ap.add_argument("--la-rate", type=int, default=None, help="Logic analyzer sample rate in Hz")

    ap.add_argument("--skip-unbuildable", action="store_true", help="Log failed builds and continue")
    ap.add_argument("--drop-unpaired", action="store_true", help="Skip unpaired optimization levels on build failure")
    ap.add_argument("--keep-going", action="store_true", help="Continue remaining configs if a block fails")
    ap.add_argument("--resume", default=None, help="Resume an interrupted campaign directory")
    ap.add_argument("--retries", type=int, default=3, help="Max flash+collect retries per block (default: 3)")
    args = ap.parse_args()

    cfg = load_config(args.config)
    port = args.port or cfg.get("serial_port", "/dev/ttyACM0")

    # Resolve oscilloscope config (primary instrument)
    osc_raw = dict(cfg.get("oscilloscope") or {})
    osc_enabled = (not args.no_osc) and bool(osc_raw.get("enabled", True))
    osc_cfg: dict | None = None
    if osc_enabled:
        osc_cfg = {
            "device": args.osc_dev or osc_raw.get("device", "/dev/usbtmc0"),
            "mode": args.osc_mode or osc_raw.get("mode", "shunt_trigger"),
            "shunt_ohm": args.shunt_ohm if args.shunt_ohm is not None else float(osc_raw.get("shunt_ohm", 10.0)),
            "shunt_gain": args.shunt_gain if args.shunt_gain is not None else float(osc_raw.get("shunt_gain", 1.0)),
            "vdd_v": float(osc_raw.get("vdd_v", 5.0)),
            "probe_attenuation": float(osc_raw.get("probe_attenuation", 1.0)),
            "v_scale_v": float(osc_raw.get("v_scale_v", 0.05)),
            "trig_level_v": float(osc_raw.get("trig_level_v", 2.5)),
            "points": int(osc_raw.get("points", 20000)),
            "shunt_offset_v": float(osc_raw.get("shunt_offset_v", 0.0)),
            "save_waveforms": bool(osc_raw.get("save_waveforms", True)),
        }

    # Resolve optional logic analyzer config (validation instrument)
    la_raw = dict(cfg.get("logic_analyzer") or {})
    la_enabled = args.use_la if args.use_la is not None else bool(la_raw.get("enabled", False))
    la_cfg: dict | None = None
    if la_enabled:
        la_cfg = {
            "rate_hz": args.la_rate or int(la_raw.get("rate_hz", 1000000)),
            "driver": la_raw.get("driver", "fx2lafw"),
        }

    if not os.path.exists(port):
        print(f"!! [ERROR] Serial port {port} not found (Arduino Nano Every disconnected?).", file=sys.stderr)
        print("!! Connect the board (or pass --port /dev/ttyACM1), or run `snakemake -j1 analysis`.", file=sys.stderr)
        return 1

    if osc_cfg and not os.path.exists(osc_cfg["device"]):
        print(
            f"!! [ERROR] Keysight DSOX1102G not found at {osc_cfg['device']}.\n"
            f"!! Connect the oscilloscope via USB (check `ls /dev/usbtmc*` or `make -C src osc-check`),\n"
            f"!! or pass `--no-osc` to run without oscilloscope capture.",
            file=sys.stderr,
        )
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
                warmup=args.warmup,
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
    print(f">> Blocks           : {len(plan)} ({len(unique_combos)} configs x {n_blocks} blocks, warmup={plan[0].get('warmup', 0)}/block, seed={plan[0]['seed']})")
    print(f">> Serial           : {port}")
    print(
        f">> Oscilloscope     : "
        + (f"Keysight DSOX1102G @ {osc_cfg['device']} (mode={osc_cfg['mode']}, R_shunt={osc_cfg['shunt_ohm']} Ohm)" if osc_cfg else "OFF")
    )
    print(f">> Logic Analyzer   : " + (f"ON @ {la_cfg['rate_hz'] // 1000} kHz (validation)" if la_cfg else "OFF"))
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
            is_warmup = bool(item.get("is_warmup", False))
            if is_warmup:
                rep_num = None
            else:
                k = (key, op_name)
                rep_counter[k] = rep_counter.get(k, 0) + 1
                rep_num = rep_counter[k]
            t_osc = item.get("t_osc_ms")
            t_la = item.get("t_la_ms")
            lat_ms = t_osc if t_osc is not None else (t_la if t_la is not None else item["t_exec_ms"])
            cycles = item.get("cycles_la") if t_la is not None else int(round(lat_ms * float(blk["clock_mhz"]) * 1000))
            observations.append(
                {
                    "experiment": exp_name,
                    "timestamp": item.get("timestamp", datetime.datetime.now().isoformat()),
                    "run_order": len(observations) + 1,
                    "block_order": blk["block_order"],
                    "block": blk["block"],
                    "is_warmup": is_warmup,
                    "repetition": rep_num,
                    "algorithm": blk["algorithm"],
                    "variant": blk["variant"],
                    "optimization": blk["optimization"],
                    "clock_mhz": blk["clock_mhz"],
                    "operation": op_name,
                    "t_osc_ms": t_osc,
                    "t_pa0_ms": t_la,
                    "t_uart_ms": item["t_exec_ms"],
                    "cycles_pa0": cycles,
                    "stack_peak_b": item["stack_peak"],
                    "sram_headroom_pct": item.get(
                        "sram_headroom", round((6144 - item["stack_peak"]) / 6144 * 100.0, 2)
                    ),
                    "current_ma_mean": item.get("current_ma_mean"),
                    "current_ma_peak": item.get("current_ma_peak"),
                    "v_sut_v_mean": item.get("v_sut_v_mean"),
                    "power_mw_mean": item.get("power_mw_mean"),
                    "energy_uj": item.get("energy_uj"),
                    "shunt_ohm": item.get("shunt_ohm"),
                    "mcu_temp_c": item.get("mcu_temp_c"),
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
        expected_runs = 4 * (blk.get("warmup", 0) + blk["repetitions"])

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
                osc_cfg=osc_cfg,
                la_cfg=la_cfg,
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
