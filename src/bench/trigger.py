#!/usr/bin/env python3
"""trigger.py — CLI to trigger ATmega4809 KEM operations and capture logic analyzer traces.

Examples:
    # Single operation:
    python3 src/bench/trigger.py K /dev/ttyACM0

    # Full KEM + encrypted message exchange (K -> E -> D -> M):
    python3 src/bench/trigger.py BM /dev/ttyACM0 --msg "Temp: 24.8C | Battery: OK"

    # 5-round battery with logic analyzer CSV capture (sigrok-cli):
    python3 src/bench/trigger.py B /dev/ttyACM0 -n 5 --la-out data/la_kyber.csv
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import time
from pathlib import Path

_SRC_DIR = str(Path(__file__).resolve().parent.parent)
if _SRC_DIR not in sys.path:
    sys.path.insert(0, _SRC_DIR)

from bench.logic_analyzer import SigrokLogicAnalyzer, decode_la_pulses, save_la_csv  # noqa: E402
from bench.serial_io import OP_NAMES, open_serial, run_single_cmd  # noqa: E402


def resolve_sequence(raw_cmd: str) -> list[str] | None:
    token = raw_cmd.strip().upper()
    if token in ("B", "BATERIA", "ALL", "BATTERY"):
        return ["K", "E", "D"]
    if token in ("BM", "FULL", "TROCA"):
        return ["K", "E", "D", "M"]
    if token and all(ch in ("K", "E", "D", "M", "P") for ch in token):
        return list(token)
    return None


def _print_battery_summary(results: list[dict], repeat: int, seq: list[str]) -> None:
    print("\n" + "=" * 72)
    print(f"BATTERY SUMMARY ({repeat}x {' -> '.join(seq)})")
    print("=" * 72)
    print(f"{'Op':<14} {'N':>4} {'Mean (ms)':>12} {'Min (ms)':>10} {'Max (ms)':>10} {'Stack Peak':>14}")
    print("-" * 72)
    for op_code in ("K", "E", "D", "M"):
        op_rows = [r for r in results if r.get("cmd") == op_code]
        if not op_rows:
            continue
        times = [r["t_exec_ms"] for r in op_rows]
        peaks = [r["stack_peak"] for r in op_rows]
        label = f"{op_code} ({OP_NAMES[op_code]})"
        print(
            f"{label:<14} {len(op_rows):>4} {statistics.mean(times):>12.2f} "
            f"{min(times):>10.2f} {max(times):>10.2f} {max(peaks):>9} B"
        )
    print("=" * 72)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Trigger ATmega4809 KEM commands (K/E/D/M/P or B/BM) and record sigrok logic analyzer traces."
    )
    parser.add_argument("cmd", help="Command: K, E, D, M, P, B (K->E->D), BM (K->E->D->M), or sequence")
    parser.add_argument("port", nargs="?", default="/dev/ttyACM0", help="Serial port (default: /dev/ttyACM0)")
    parser.add_argument("-n", "--repeat", type=int, default=1, help="Number of battery repetitions (default: 1)")
    parser.add_argument("--msg", default="Hello Kyber512 on ATmega4809!", help="Plaintext payload for M command")
    parser.add_argument("--la-out", default=None, help="Output CSV path for logic analyzer trace")
    parser.add_argument("--la-rate", type=int, default=100000, help="Logic analyzer sample rate in Hz (default: 100000)")
    parser.add_argument("--la-driver", default="fx2lafw", help="sigrok-cli driver (default: fx2lafw)")
    parser.add_argument("--delay", type=float, default=0.05, help="Delay between commands in seconds (default: 0.05)")
    parser.add_argument("--baud", type=int, default=115200, help="UART baud rate (default: 115200)")
    parser.add_argument("--timeout", type=float, default=10.0, help="Per-operation timeout in seconds (default: 10.0)")
    parser.add_argument("--json-out", default=None, help="Output JSON path for per-operation telemetry")
    parser.add_argument(
        "--alg",
        choices=("kyber512", "ctru-light", "ecdh"),
        default="kyber512",
        help="Target algorithm (default: kyber512)",
    )
    args = parser.parse_args()

    seq = resolve_sequence(args.cmd)
    if not seq:
        print(f"Error: invalid command '{args.cmd}'. Use K, E, D, M, P, B, BM, or a sequence.", file=sys.stderr)
        return 1

    if args.timeout <= 10.0 and args.alg == "ecdh":
        args.timeout = 35.0

    total_steps = len(seq) * args.repeat
    is_battery = total_steps > 1

    try:
        fd = open_serial(args.port, args.baud)
    except OSError as exc:
        print(f"Error opening {args.port}: {exc}", file=sys.stderr)
        return 1

    la: SigrokLogicAnalyzer | None = None
    if args.la_out:
        la = SigrokLogicAnalyzer(samplerate=args.la_rate, driver=args.la_driver)
        if la.start():
            print(f"[LA] Capture started via sigrok-cli ({args.la_driver}) @ {args.la_rate // 1000} kHz...")
            time.sleep(0.05)
        else:
            print(
                "[LA] ERROR: failed to start logic analyzer; battery aborted.\n"
                "     - Enter `nix develop ./src` and verify `sigrok-cli --scan`.",
                file=sys.stderr,
            )
            os.close(fd)
            return 4

    results: list[dict] = []
    state: dict = {}
    try:
        step_idx = 0
        for r_idx in range(1, args.repeat + 1):
            for c in seq:
                step_idx += 1
                if is_battery:
                    print(f"\n--- [Round {r_idx}/{args.repeat} | Step {step_idx}/{total_steps}: {c} ({OP_NAMES[c]})] ---")
                res = run_single_cmd(fd, c, args.port, args.baud, args.timeout, state, args.msg, alg=args.alg)
                if res is None:
                    return 2
                results.append(res)
                if step_idx < total_steps and args.delay > 0:
                    time.sleep(args.delay)

        if la is not None:
            time.sleep(0.05)
            raw_la = la.stop()
            la = None
            active_ch, la_events = decode_la_pulses(raw_la, args.la_rate)
            save_la_csv(args.la_out, raw_la, args.la_rate, active_ch)
            print(f"\n[LA] Saved trace -> {args.la_out} ({len(raw_la)} samples, active channel D{active_ch})")
            for r, ev in zip(results, la_events):
                r["t_la_ms"] = round(ev["width_ms"], 3)
                r["cycles_la"] = int(round(ev["width_ms"] * 20_000))
                r["la_channel"] = f"D{active_ch}"

        if is_battery:
            _print_battery_summary(results, args.repeat, seq)

        if args.json_out:
            os.makedirs(os.path.dirname(os.path.abspath(args.json_out)), exist_ok=True)
            with open(args.json_out, "w", encoding="utf-8") as fh:
                json.dump(results, fh, indent=2)
            print(f"[DATA] Telemetry saved -> {args.json_out}")

        return 0
    finally:
        if la is not None:
            la.stop()
        os.close(fd)


if __name__ == "__main__":
    raise SystemExit(main())
