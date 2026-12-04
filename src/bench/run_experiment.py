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

from bench import BENCH_DIR, DEFAULT_CONFIG, DEFAULT_EXPERIMENTS_DIR, REPO_ROOT  # noqa: E402
from bench.design import (  # noqa: E402
    build_experiment_plan,
    load_config,
    read_experiment_csv,
    write_experiment_csv,
)
from bench.firmware import (  # noqa: E402
    FLASH_TOTAL_B,
    SRAM_TOTAL_B,
    build_firmware,
    flash_firmware,
    hex_flash_bytes,
    query_tool_version,
)
from bench.oscilloscope import KeysightInfiniiVision  # noqa: E402
from bench.provenance import (  # noqa: E402
    collect_git_info,
    collect_host_info,
    copy_config_snapshot,
    write_code_snapshot,
    write_metadata,
    write_sha256sums,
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
    "id_ref_ms",
    "t_pa0_ms",
    "t_uart_ms",
    "t_total_ms",
    "cycles_pa0",
    "stack_peak_b",
    "sram_headroom_pct",
    "current_ma_mean",
    "current_ma_peak",
    "v_sut_v_mean",
    "v_supply_v_mean",
    "power_mw_mean",
    "energy_uj",
    "shunt_ohm",
    "osc_clipped_samples",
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


def create_experiment_dir(
    tag: str = "",
    phase: str = "pilot",
    base_dir: Path = DEFAULT_EXPERIMENTS_DIR,
) -> str:
    now_str = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    suffix = f"{random.SystemRandom().randint(1000, 9999)}"
    label = f"{phase}_{tag}" if tag else phase
    exp_dir = base_dir / f"exp_{now_str}_{label}_{suffix}"
    (exp_dir / "raw").mkdir(parents=True, exist_ok=True)
    (exp_dir / "bin").mkdir(parents=True, exist_ok=True)
    return str(exp_dir)


def _coerce_telemetry_row(row: dict) -> dict:
    """Convert CSV string values from raw/telemetry_*.csv back into Python native types."""
    out = dict(row)
    for k in (
        "t_exec_ms",
        "t_total_ms",
        "t_la_ms",
        "t_osc_ms",
        "id_ref_ms",
        "sram_headroom",
        "current_ma_mean",
        "current_ma_peak",
        "v_sut_v_mean",
        "v_supply_v_mean",
        "power_mw_mean",
        "energy_uj",
        "shunt_ohm",
        "mcu_temp_c",
        "osc_sample_rate_hz",
        "window_ms",
    ):
        if k in out:
            v = out[k]
            out[k] = None if v in ("", None) else float(v)
    for k in ("stack_peak", "sram_total", "payload_bytes", "cycles_la", "kem_rc", "osc_clipped_samples", "n_samples"):
        if k in out:
            v = out[k]
            out[k] = None if v in ("", None) else int(float(v))
    for k in ("is_warmup", "kem_validated", "msg_validated", "ecdh_host_check"):
        if k in out:
            v = out[k]
            if isinstance(v, bool):
                out[k] = v
            elif v in ("", None):
                out[k] = None
            else:
                out[k] = str(v).strip().lower() == "true"
    return out


def read_telemetry_file(path: str) -> list[dict]:
    """Load per-block telemetry from CSV (primary) or legacy JSON."""
    if path.endswith(".json"):
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    with open(path, newline="", encoding="utf-8") as fh:
        return [_coerce_telemetry_row(r) for r in csv.DictReader(fh)]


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
        "attempts",
        "started_at",
        "finished_at",
    ]
    with open(path, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=keys, extrasaction="ignore")
        writer.writeheader()
        for blk in schedule:
            writer.writerow({k: blk.get(k) for k in keys})


def run_hardware_collection(
    port: str,
    repeats: int,
    exp_dir: str,
    blk: dict,
    *,
    workload_cfg: dict | None = None,
    osc_cfg: dict | None = None,
    la_cfg: dict | None = None,
    suffix: str = "",
    baseline_out: str | None = None,
) -> tuple[bool, list[dict]]:
    """Invoke trigger.py for one block and preserve raw telemetry CSV, scope/LA traces, and logs."""
    opt_clean = blk["optimization"].lstrip("-")
    clk_label = int(blk["clock_mhz"]) if float(blk["clock_mhz"]).is_integer() else blk["clock_mhz"]
    prefix = f"{blk['algorithm']}_{blk['variant']}_{opt_clean}_{clk_label}MHz{suffix}"
    tel_csv_path = os.path.join(exp_dir, "raw", f"telemetry_{prefix}.csv")
    log_path = os.path.join(exp_dir, "raw", f"console_{prefix}.log")

    wl = workload_cfg or {}
    seq_cmd = str(wl.get("sequence", "BM"))
    msg_payload = str(wl.get("msg_payload", "Sensor Temp: 24.8C"))
    msg_sizes = [int(s) for s in (wl.get("msg_sizes") or [])]
    msg_random = bool(wl.get("msg_random_content", True))
    inter_delay = float(wl.get("inter_cmd_delay_s", 0.05))

    clk_mhz = float(blk["clock_mhz"])
    clk_scale = 20.0 / clk_mhz if clk_mhz > 0 else 1.0
    timeout_sec = (35.0 if blk["algorithm"] == "ecdh" else 15.0) * clk_scale
    if blk["optimization"] == "-O0":
        timeout_sec *= 4

    cmd = [
        sys.executable,
        TRIGGER_SCRIPT,
        seq_cmd,
        port,
        "-n",
        str(repeats),
        "--warmup",
        str(blk.get("warmup", 0)),
        "--msg",
        msg_payload,
        "--delay",
        str(inter_delay),
        "--alg",
        blk["algorithm"],
        "--variant",
        blk["variant"],
        f"--opt={blk['optimization']}",
        "--clock-mhz",
        str(clk_mhz),
        "--timeout",
        str(timeout_sec),
        "--csv-out",
        tel_csv_path,
    ]
    if msg_sizes:
        cmd.extend(["--msg-sizes", *[str(s) for s in msg_sizes]])
    if msg_random:
        cmd.append("--msg-random")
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
        if baseline_out:
            cmd.extend(["--baseline-out", baseline_out])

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
    if not os.path.exists(tel_csv_path):
        print(f"!! Expected telemetry file not found: {tel_csv_path}", file=sys.stderr)
        return False, []

    return True, read_telemetry_file(tel_csv_path)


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
    ap.add_argument("--algs", nargs="+", default=None, help="One or more algorithms (space or comma separated, e.g. kyber512 ctru-light)")
    ap.add_argument("--variants", nargs="+", default=None, help="Variants to run (e.g. asm ref)")
    ap.add_argument("--opts", nargs="+", default=None, help="Optimization flags (e.g. O3 Os or -O3 -Os)")
    ap.add_argument("--clocks", nargs="+", default=None, help="MCU clock frequencies in MHz (20, 10, 5; space or comma separated)")
    ap.add_argument("-n", "--iterations", dest="n", type=int, default=None, help="Measured reps per config")
    ap.add_argument("--blocks", type=int, default=None, help="Flash blocks per config")
    ap.add_argument("--warmup", type=int, default=None, help="Extra warm-up rounds per block (tagged is_warmup=true, separate from -n)")
    ap.add_argument("--seed", type=int, default=None, help="Optional fixed seed (default: random every run)")
    ap.add_argument("--msg-sizes", nargs="+", default=None, help="MsgCrypt payload sizes in bytes (e.g. 16 32 64; pass 0 for fixed --msg)")
    ap.add_argument("--no-msg-random", action="store_true", help="Disable random MsgCrypt content (use fixed payload)")
    ap.add_argument("--delay", type=float, default=None, help="Inter-command delay in seconds (default: config.yaml)")
    ap.add_argument("--phase", choices=["pilot", "final", "exploratory"], default=None, help="Experiment phase (default: config.yaml phase)")
    ap.add_argument("--tag", default="", help="Optional label appended to campaign directory name")
    ap.add_argument("--notes", default="", help="Optional operator notes recorded in metadata.csv")
    ap.add_argument("--snapshot-code", dest="snapshot_code", action="store_true", default=None, help="Freeze src/, Snakefile, analysis/ + git diff in exp_dir/code/ (default: config.yaml snapshot_code=true)")
    ap.add_argument("--no-snapshot-code", dest="snapshot_code", action="store_false", help="Disable code/ snapshot (ignored for --phase final)")
    ap.add_argument("--require-clean-git", action="store_true", help="Abort if git working tree has uncommitted changes (always on for --phase final unless --allow-dirty-git)")
    ap.add_argument("--allow-dirty-git", action="store_true", help="Permit --phase final even with uncommitted changes")

    # Keysight InfiniiVision (MSOX3014T) oscilloscope overrides
    ap.add_argument("--osc-dev", default=None, help="USBTMC device path (default: config.yaml oscilloscope.device)")
    ap.add_argument("--osc-mode", choices=["three_channel", "highside_vdrop", "shunt_trigger", "diff"], default=None)
    ap.add_argument("--shunt-ohm", type=float, default=None)
    ap.add_argument("--shunt-gain", type=float, default=None)
    ap.add_argument("--vdd", type=float, default=None, help="Nominal S+ voltage (V); only centers CH1/CH3 in three_channel mode, else used as the constant supply")
    ap.add_argument("--osc-probe", type=float, default=None, help="Probe attenuation (default: config.yaml 10.0)")
    ap.add_argument("--osc-vscale", type=float, default=None, help="CH1 vertical scale in V/div (default: config.yaml 0.10)")
    ap.add_argument("--osc-trig-level", type=float, default=None, help="CH2 PA0 trigger threshold in V (default: 2.5)")
    ap.add_argument("--osc-points", type=int, default=None, help="Oscilloscope waveform points per channel (default: 20000)")
    ap.add_argument("--osc-shunt-offset", type=float, default=None, help="Zero-current shunt offset in V (default: 0.0)")
    ap.add_argument("--no-save-waveforms", action="store_true", help="Skip saving per-op raw/osc_*/osc_*.csv traces")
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
    phase = args.phase or str(cfg.get("phase", "pilot"))
    cfg_snap = bool(cfg.get("snapshot_code", True))
    do_snapshot = True if phase == "final" else (cfg_snap if args.snapshot_code is None else bool(args.snapshot_code))
    require_clean = bool((args.require_clean_git or phase == "final") and not args.allow_dirty_git)
    port = args.port or cfg.get("serial_port", "/dev/ttyACM0")

    git_info = collect_git_info(REPO_ROOT)
    if require_clean and git_info.get("dirty"):
        print(
            "!! [ERROR] Refusing to start archival run with dirty git working tree.\n"
            "!! Commit your changes first (or pass --allow-dirty-git to override).",
            file=sys.stderr,
        )
        return 1

    # Resolve oscilloscope config (primary instrument)
    osc_raw = dict(cfg.get("oscilloscope") or {})
    osc_enabled = (not args.no_osc) and bool(osc_raw.get("enabled", True))
    osc_cfg: dict | None = None
    if osc_enabled:
        osc_cfg = {
            "device": args.osc_dev or osc_raw.get("device", "/dev/usbtmc0"),
            "mode": args.osc_mode or osc_raw.get("mode", "three_channel"),
            "shunt_ohm": args.shunt_ohm if args.shunt_ohm is not None else float(osc_raw.get("shunt_ohm", 10.0)),
            "shunt_gain": args.shunt_gain if args.shunt_gain is not None else float(osc_raw.get("shunt_gain", 1.0)),
            "vdd_v": args.vdd if args.vdd is not None else float(osc_raw.get("vdd_v", 5.30)),
            "probe_attenuation": args.osc_probe if args.osc_probe is not None else float(osc_raw.get("probe_attenuation", 10.0)),
            "v_scale_v": args.osc_vscale if args.osc_vscale is not None else float(osc_raw.get("v_scale_v", 0.10)),
            "trig_level_v": args.osc_trig_level if args.osc_trig_level is not None else float(osc_raw.get("trig_level_v", 2.5)),
            "points": args.osc_points if args.osc_points is not None else int(osc_raw.get("points", 20000)),
            "shunt_offset_v": args.osc_shunt_offset if args.osc_shunt_offset is not None else float(osc_raw.get("shunt_offset_v", 0.0)),
            "save_waveforms": (not args.no_save_waveforms) and bool(osc_raw.get("save_waveforms", True)),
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

    osc_idn: str | None = None
    if osc_cfg:
        if not os.path.exists(osc_cfg["device"]):
            print(
                f"!! [ERROR] Keysight oscilloscope (MSOX3014T) not found at {osc_cfg['device']}.\n"
                f"!! Connect the oscilloscope via USB (check `ls /dev/usbtmc*` or `snakemake -j1 osc_check`),\n"
                f"!! or pass `--no-osc` to run without oscilloscope capture.",
                file=sys.stderr,
            )
            return 1
        try:
            probe_scope = KeysightInfiniiVision(device=osc_cfg["device"])
            osc_idn = probe_scope.connect()
            probe_scope.close()
        except OSError as exc:
            print(f"!! [ERROR] Could not query Keysight DSOX1102G (*IDN?): {exc}", file=sys.stderr)
            return 1

    campaign_started = datetime.datetime.now()
    t_campaign_start = time.perf_counter()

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
            def _split_tokens(raw_list: list[str] | None) -> list[str] | None:
                if not raw_list:
                    return None
                out: list[str] = []
                for item in raw_list:
                    for tok in str(item).replace(",", " ").split():
                        tok = tok.strip()
                        if tok:
                            out.append(tok)
                return out or None

            algs = _split_tokens(args.algs)
            if algs is None:
                algs = None if args.alg in (None, "all") else [args.alg]
            variants = _split_tokens(args.variants)
            opts = _split_tokens(args.opts)
            clocks_raw = _split_tokens(args.clocks)
            clocks = [float(c) for c in clocks_raw] if clocks_raw else None
            if clocks:
                supported_clocks = {20.0, 10.0, 5.0}
                bad = [c for c in clocks if c not in supported_clocks]
                if bad:
                    sys.exit(f"!! Unsupported clock_mhz {bad}: ATmega4809 firmware supports 20, 10, or 5 MHz.")
            plan = build_experiment_plan(
                cfg,
                algorithms=algs,
                variants=variants,
                optimizations=opts,
                clocks=clocks,
                iterations=args.n,
                blocks=args.blocks,
                warmup=args.warmup,
                seed=args.seed,
            )
        exp_dir = create_experiment_dir(tag=args.tag or (args.alg or "all"), phase=phase)
        write_experiment_csv(os.path.join(exp_dir, "experiment.csv"), plan)

    copy_config_snapshot(exp_dir, args.config)
    code_snapshot = write_code_snapshot(exp_dir, REPO_ROOT, git_info) if do_snapshot else None

    schedule = [
        {**row, "status": "pending", "attempts": 0, "started_at": None, "finished_at": None}
        for row in plan
    ]
    schedule_path = os.path.join(exp_dir, "schedule.csv")
    write_schedule(schedule_path, schedule)

    n_blocks = max(row["block"] for row in plan)
    seen: dict[tuple, dict] = {}
    for row in plan:
        seen.setdefault(combo_key(row), row)
    unique_combos = list(seen.values())
    exp_name = os.path.basename(exp_dir)

    wl_raw = dict(cfg.get("workload") or {})
    if args.msg_sizes is not None:
        raw_sz = [int(tok) for item in args.msg_sizes for tok in str(item).replace(",", " ").split() if tok.strip()]
        wl_msg_sizes = [] if raw_sz == [0] else raw_sz
    else:
        wl_msg_sizes = [int(s) for s in (wl_raw.get("msg_sizes") or [])]
    workload_cfg = {
        "type": wl_raw.get("type", "synthetic_protocol_benchmark"),
        "sequence": wl_raw.get("sequence", "BM"),
        "msg_sizes": wl_msg_sizes,
        "msg_random_content": (not args.no_msg_random) and bool(wl_raw.get("msg_random_content", True)),
        "msg_payload": wl_raw.get("msg_payload", "Sensor Temp: 24.8C"),
        "inter_cmd_delay_s": args.delay if args.delay is not None else float(wl_raw.get("inter_cmd_delay_s", 0.05)),
        "entropy_source": wl_raw.get("entropy_source", "host_os_urandom_outside_window"),
    }
    workload_meta = {
        **workload_cfg,
        "msg_sizes": ",".join(str(s) for s in wl_msg_sizes) if wl_msg_sizes else str(len(workload_cfg["msg_payload"])),
    }
    ops_per_round = 3 + (len(wl_msg_sizes) if wl_msg_sizes else 1)

    metadata = {
        "schema_version": 2,
        "experiment_id": exp_name,
        "phase": phase,
        "operator_notes": args.notes,
        "started_at": campaign_started.isoformat(),
        "finished_at": None,
        "duration_s": None,
        "status": "running",
        "git": {
            "commit": git_info.get("commit"),
            "branch": git_info.get("branch"),
            "dirty": git_info.get("dirty"),
            "code_snapshot": code_snapshot,
        },
        "host": collect_host_info(REPO_ROOT),
        "toolchain": {
            "avr_gcc": query_tool_version(["avr-gcc", "--version"]),
            "avrdude": query_tool_version(["avrdude", "-?"]),
            "make": query_tool_version(["make", "--version"]),
        },
        "sut": {
            "mcu": "atmega4809",
            "board": "Arduino Nano Every",
            "serial_port": port,
            "baud": cfg.get("baud", 115200),
            "fuses_written": "fuse2=0x02 (20 MHz internal RC)",
            "power_boundary": cfg.get("sut_power_boundary", "full_board_5v_battery_mt3608_shunt_usb_data_only"),
        },
        "instrument": {
            "oscilloscope_enabled": bool(osc_cfg),
            "osc_idn": osc_idn,
            "oscilloscope": osc_cfg,
            "logic_analyzer_enabled": bool(la_cfg),
            "logic_analyzer": la_cfg,
        },
        "workload": workload_meta,
        "design": {
            "seed": plan[0]["seed"],
            "n_configs": len(unique_combos),
            "n_blocks_per_config": n_blocks,
            "total_blocks": len(plan),
            "warmup_per_block": plan[0].get("warmup", 0),
        },
        "integrity": {},
    }
    write_metadata(exp_dir, metadata)

    print(f"\n{'=' * 75}")
    print(f">> [BENCH] Campaign : {exp_dir} (phase={phase})")
    print(f">> Git HEAD         : {git_info.get('commit') or 'unknown'} (dirty={git_info.get('dirty')})")
    print(f">> Blocks           : {len(plan)} ({len(unique_combos)} configs x {n_blocks} blocks, warmup={plan[0].get('warmup', 0)}/block, seed={plan[0]['seed']})")
    print(f">> Serial           : {port}")
    print(
        f">> Oscilloscope     : "
        + (f"{osc_idn or 'MSOX3014T'} @ {osc_cfg['device']} (mode={osc_cfg['mode']}, R_shunt={osc_cfg['shunt_ohm']} Ohm, Vdd={osc_cfg['vdd_v']} V)" if osc_cfg else "OFF")
    )
    print(f">> Logic Analyzer   : " + (f"ON @ {la_cfg['rate_hz'] // 1000} kHz (validation)" if la_cfg else "OFF"))
    print(f"{'=' * 75}\n")

    # 2. Pre-build all unique firmware configurations (.hex, .elf, .map + build_sizes.csv)
    hex_files: dict[tuple, str] = {}
    build_sizes: list[dict] = []
    build_failures: list[dict] = []
    for c in unique_combos:
        ok, hex_or_reason, sizes = build_firmware(
            c["algorithm"], c["variant"], c["optimization"], c["clock_mhz"], exp_dir
        )
        if ok:
            hex_files[combo_key(c)] = hex_or_reason
            flash_b = sizes.get("flash_b")
            static_sram_b = sizes.get("static_sram_b")
            build_sizes.append(
                {
                    "algorithm": c["algorithm"],
                    "variant": c["variant"],
                    "optimization": c["optimization"],
                    "clock_mhz": c["clock_mhz"],
                    "text_b": sizes.get("text_b"),
                    "data_b": sizes.get("data_b"),
                    "bss_b": sizes.get("bss_b"),
                    "flash_b": flash_b,
                    "flash_kb": round(flash_b / 1024.0, 2) if flash_b is not None else None,
                    "flash_free_pct": round(100.0 * (FLASH_TOTAL_B - flash_b) / FLASH_TOTAL_B, 2) if flash_b is not None else None,
                    "static_sram_b": static_sram_b,
                    "static_sram_free_pct": round(100.0 * (SRAM_TOTAL_B - static_sram_b) / SRAM_TOTAL_B, 2) if static_sram_b is not None else None,
                }
            )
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

    if build_sizes:
        bs_path = os.path.join(exp_dir, "bin", "build_sizes.csv")
        with open(bs_path, "w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=list(build_sizes[0].keys()))
            writer.writeheader()
            writer.writerows(build_sizes)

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
                k = (key, op_name, item.get("payload_bytes")) if op_name == "msgcrypt" else (key, op_name)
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
                    "id_ref_ms": item.get("id_ref_ms"),
                    "t_pa0_ms": t_la,
                    "t_uart_ms": item["t_exec_ms"],
                    "t_total_ms": item.get("t_total_ms"),
                    "cycles_pa0": cycles,
                    "stack_peak_b": item["stack_peak"],
                    "sram_headroom_pct": item.get(
                        "sram_headroom", round((6144 - item["stack_peak"]) / 6144 * 100.0, 2)
                    ),
                    "current_ma_mean": item.get("current_ma_mean"),
                    "current_ma_peak": item.get("current_ma_peak"),
                    "v_sut_v_mean": item.get("v_sut_v_mean"),
                    "v_supply_v_mean": item.get("v_supply_v_mean"),
                    "power_mw_mean": item.get("power_mw_mean"),
                    "energy_uj": item.get("energy_uj"),
                    "shunt_ohm": item.get("shunt_ohm"),
                    "osc_clipped_samples": item.get("osc_clipped_samples"),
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
        tel_csv = os.path.join(exp_dir, "raw", f"telemetry_{prefix}.csv")
        tel_json = os.path.join(exp_dir, "raw", f"telemetry_{prefix}.json")
        tel_existing = tel_csv if os.path.exists(tel_csv) else (tel_json if os.path.exists(tel_json) else None)
        expected_runs = ops_per_round * (blk.get("warmup", 0) + blk["repetitions"])

        if args.resume and tel_existing:
            existing = read_telemetry_file(tel_existing)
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
        baseline_path = os.path.join(exp_dir, "raw", "baseline_idle.csv")
        want_baseline = bool(osc_cfg) and not os.path.exists(baseline_path)
        for attempt in range(1, args.retries + 1):
            blk["attempts"] = attempt
            if not flash_firmware(hex_files[key], port=port):
                continue
            ok_coll, parsed_runs = run_hardware_collection(
                port,
                blk["repetitions"],
                exp_dir,
                blk,
                workload_cfg=workload_cfg,
                osc_cfg=osc_cfg,
                la_cfg=la_cfg,
                suffix=suffix,
                baseline_out=baseline_path if want_baseline else None,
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

    # Finalize metadata.json + SHA256SUMS for archival integrity
    metadata["finished_at"] = datetime.datetime.now().isoformat()
    metadata["duration_s"] = round(time.perf_counter() - t_campaign_start, 2)
    metadata["status"] = "incomplete" if failed else "completed"
    metadata["integrity"] = {
        "blocks_planned": len(schedule),
        "blocks_completed": sum(1 for b in schedule if b["status"] == "ok"),
        "total_retries": sum(max(0, int(b.get("attempts") or 1) - 1) for b in schedule if b.get("attempts")),
        "total_observations": len(observations),
        "warmup_observations": sum(1 for o in observations if o.get("is_warmup")),
        "measured_observations": sum(1 for o in observations if not o.get("is_warmup")),
        "errors_truncated": sum(1 for o in observations if o.get("status") == "TRUNCATED"),
        "errors_crypto_fail": sum(1 for o in observations if o.get("status") == "CRYPTO_FAIL"),
        "osc_clipped_runs": sum(1 for o in observations if (o.get("osc_clipped_samples") or 0) > 0),
    }
    write_metadata(exp_dir, metadata)
    sums_path = write_sha256sums(exp_dir)
    print(f">> [INTEGRITY] metadata.csv + {sums_path.name} written.")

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
