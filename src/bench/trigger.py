#!/usr/bin/env python3
"""trigger.py — CLI to trigger ATmega4809 KEM operations with Keysight DSOX1102G (and optional LA).

Examples:
    # Single operation with Keysight MSOX3014T energy/power capture:
    python3 src/bench/trigger.py K /dev/ttyACM0 --osc-dev /dev/usbtmc0 --shunt-ohm 10

    # Full KEM + encrypted message exchange (K -> E -> D -> M) with DSOX1102G:
    python3 src/bench/trigger.py BM /dev/ttyACM0 -n 5 --osc-dev /dev/usbtmc0 --osc-dir raw/osc_kyber

    # Cross-validation with both DSOX1102G and USB logic analyzer (sigrok-cli):
    python3 src/bench/trigger.py BM /dev/ttyACM0 -n 5 --osc-dev /dev/usbtmc0 --la-out raw/la_kyber.csv
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import os
import random
import statistics
import string
import sys
import time
from pathlib import Path

MSG_ALPHABET = string.ascii_letters + string.digits + "_.:-"


def make_msg_payload(size: int, *, random_content: bool = True, fallback: str = "Sensor Temp: 24.8C") -> str:
    """Build an exact-length printable ASCII payload (1..64 B) for MsgCrypt."""
    n = max(1, min(64, int(size)))
    if random_content:
        raw = os.urandom(n)
        alpha_len = len(MSG_ALPHABET)
        return "".join(MSG_ALPHABET[b % alpha_len] for b in raw)
    base = fallback or "Sensor Temp: 24.8C"
    reps = (n + len(base) - 1) // len(base)
    return (base * reps)[:n]

_SRC_DIR = str(Path(__file__).resolve().parent.parent)
if _SRC_DIR not in sys.path:
    sys.path.insert(0, _SRC_DIR)

from bench.logic_analyzer import SigrokLogicAnalyzer, decode_la_pulses, save_la_csv  # noqa: E402
from bench.oscilloscope import KeysightInfiniiVision, expected_duration_ms  # noqa: E402
from bench.serial_io import OP_NAMES, open_serial, read_mcu_temp_c, run_single_cmd  # noqa: E402


def resolve_sequence(raw_cmd: str) -> list[str] | None:
    token = raw_cmd.strip().upper()
    if token in ("B", "BATERIA", "ALL", "BATTERY"):
        return ["K", "E", "D"]
    if token in ("BM", "FULL", "TROCA"):
        return ["K", "E", "D", "M"]
    if token and all(ch in ("K", "E", "D", "M", "P") for ch in token):
        return list(token)
    return None


def _print_battery_summary(results: list[dict], repeat: int, seq: list[str], warmup: int = 0) -> None:
    measured = [r for r in results if not r.get("is_warmup")]
    has_energy = any(r.get("energy_uj") is not None and not math.isnan(r["energy_uj"]) for r in measured)
    print("\n" + "=" * 86)
    warmup_note = f" + {warmup} warm-up tagged" if warmup > 0 else ""
    print(f"BATTERY SUMMARY ({repeat}x {' -> '.join(seq)}{warmup_note})")
    print("=" * 86)
    hdr = f"{'Op':<14} {'N':>4} {'Mean (ms)':>11} {'Min (ms)':>10} {'Max (ms)':>10} {'Stack':>10}"
    if has_energy:
        hdr += f" {'Energy (uJ)':>13} {'I_mean (mA)':>12}"
    print(hdr)
    print("-" * 86)
    for op_code in ("K", "E", "D", "M"):
        op_rows = [r for r in measured if r.get("cmd") == op_code]
        if not op_rows:
            continue
        times = [
            r["t_osc_ms"] if r.get("t_osc_ms") is not None else r["t_exec_ms"]
            for r in op_rows
        ]
        peaks = [r["stack_peak"] for r in op_rows]
        label = f"{op_code} ({OP_NAMES[op_code]})"
        line = (
            f"{label:<14} {len(op_rows):>4} {statistics.mean(times):>11.2f} "
            f"{min(times):>10.2f} {max(times):>10.2f} {max(peaks):>8} B"
        )
        if has_energy:
            ens = [r["energy_uj"] for r in op_rows if r.get("energy_uj") is not None and not math.isnan(r["energy_uj"])]
            ims = [r["current_ma_mean"] for r in op_rows if r.get("current_ma_mean") is not None and not math.isnan(r["current_ma_mean"])]
            e_str = f"{statistics.mean(ens):>13.1f}" if ens else f"{'NA':>13}"
            i_str = f"{statistics.mean(ims):>12.2f}" if ims else f"{'NA':>12}"
            line += f" {e_str} {i_str}"
        print(line)
    print("=" * 86)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Trigger ATmega4809 KEM commands with Keysight MSOX3014T oscilloscope (and optional LA)."
    )
    parser.add_argument("cmd", help="Command: K, E, D, M, P, B (K->E->D), BM (K->E->D->M), or sequence")
    parser.add_argument("port", nargs="?", default="/dev/ttyACM0", help="Serial port (default: /dev/ttyACM0)")
    parser.add_argument("-n", "--repeat", type=int, default=1, help="Measured experimental repetitions (default: 1)")
    parser.add_argument(
        "--warmup",
        type=int,
        default=0,
        help="Extra warm-up rounds recorded with is_warmup=true BEFORE measured -n rounds (filtered in analysis)",
    )
    parser.add_argument("--msg", default="Hello Kyber512 on ATmega4809!", help="Plaintext payload for M command")
    parser.add_argument(
        "--msg-sizes",
        nargs="+",
        type=int,
        default=None,
        help="Balanced payload size levels (1..64 B) executed in randomized order on every M step (e.g. 16 32 64)",
    )
    parser.add_argument(
        "--msg-random",
        action="store_true",
        help="Generate fresh random printable ASCII message content on every M execution",
    )
    parser.add_argument("--delay", type=float, default=0.05, help="Delay between commands in seconds (default: 0.05)")
    parser.add_argument("--baud", type=int, default=115200, help="UART baud rate (default: 115200)")
    parser.add_argument("--timeout", type=float, default=10.0, help="Per-operation timeout in seconds (default: 10.0)")
    parser.add_argument("--csv-out", default=None, help="Output CSV path for per-operation telemetry")
    parser.add_argument("--json-out", default=None, help="Optional legacy JSON path for per-operation telemetry")
    parser.add_argument(
        "--alg",
        choices=("kyber512", "ctru-light", "ecdh"),
        default="kyber512",
        help="Target algorithm (default: kyber512)",
    )
    parser.add_argument(
        "--variant",
        choices=("asm", "ref"),
        default="ref",
        help="Implementation variant for tight oscilloscope timebase sizing (default: ref)",
    )
    parser.add_argument("--opt", default="-O3", help="Optimization hint for oscilloscope timebase sizing")
    parser.add_argument(
        "--clock-mhz",
        type=float,
        default=20.0,
        help="Target MCU clock frequency in MHz (20, 10, or 5) for oscilloscope timebase and timeout scaling",
    )

    # Keysight InfiniiVision DSOX1102G options (primary instrument)
    parser.add_argument("--osc-dev", default=None, help="USBTMC device for Keysight DSOX1102G (e.g. /dev/usbtmc0)")
    parser.add_argument(
        "--osc-mode",
        choices=("three_channel", "highside_vdrop", "shunt_trigger", "diff"),
        default="three_channel",
        help="Scope wiring mode: three_channel (CH1=S- post-shunt, CH2=PA0, CH3=S+ pre-shunt), highside_vdrop (CH1=S-, CH2=PA0, constant Vdd), shunt_trigger (amp + PA0), or diff",
    )
    parser.add_argument("--shunt-ohm", type=float, default=10.0, help="Shunt resistor value in Ohms (default: 10.0)")
    parser.add_argument("--shunt-gain", type=float, default=1.0, help="Current-sense voltage gain (default: 1.0)")
    parser.add_argument("--vdd", type=float, default=5.30, help="Regulated SUT supply voltage in V (default: 5.30)")
    parser.add_argument("--osc-probe", type=float, default=10.0, help="Probe attenuation factor (default: 10.0)")
    parser.add_argument("--osc-vscale", type=float, default=0.10, help="CH1 vertical scale in V/div (default: 0.10)")
    parser.add_argument("--osc-trig-level", type=float, default=2.5, help="Trigger threshold on PA0 in V (default: 2.5)")
    parser.add_argument("--osc-points", type=int, default=20000, help="Waveform points per channel (default: 20000)")
    parser.add_argument("--osc-shunt-offset", type=float, default=0.0, help="Zero-current shunt offset in V")
    parser.add_argument("--osc-dir", default=None, help="Optional directory to save per-op osc_*.csv waveforms")
    parser.add_argument("--baseline-out", default=None, help="Optional CSV path to record idle baseline capture")

    # Optional logic analyzer validation options (sigrok-cli)
    parser.add_argument("--la-out", default=None, help="Optional CSV path for sigrok logic analyzer validation trace")
    parser.add_argument("--la-rate", type=int, default=1000000, help="Logic analyzer sample rate in Hz (default: 1000000)")
    parser.add_argument("--la-driver", default="fx2lafw", help="sigrok-cli driver (default: fx2lafw)")
    args = parser.parse_args()
    args.opt = args.opt if args.opt.startswith("-") else f"-{args.opt}"

    seq = resolve_sequence(args.cmd)
    if not seq:
        print(f"Error: invalid command '{args.cmd}'. Use K, E, D, M, P, B, BM, or a sequence.", file=sys.stderr)
        return 1

    if args.msg_sizes:
        for sz in args.msg_sizes:
            if not (1 <= sz <= 64):
                print(f"Error: --msg-sizes values must be in 1..64 B (msg_buf SRAM limit), got {sz}.", file=sys.stderr)
                return 1

    clk_scale = 20.0 / args.clock_mhz if args.clock_mhz > 0 else 1.0
    if args.timeout <= 10.0 and args.alg == "ecdh":
        args.timeout = 35.0 * clk_scale
    elif args.timeout <= 10.0 and clk_scale > 1.0:
        args.timeout = 10.0 * clk_scale

    total_rounds = args.warmup + args.repeat
    steps_per_round = sum(len(args.msg_sizes) if (c == "M" and args.msg_sizes) else 1 for c in seq)
    total_steps = steps_per_round * total_rounds
    is_battery = total_steps > 1

    try:
        fd = open_serial(args.port, args.baud)
    except OSError as exc:
        print(f"Error opening {args.port}: {exc}", file=sys.stderr)
        return 1

    scope: KeysightInfiniiVision | None = None
    if args.osc_dev:
        scope = KeysightInfiniiVision(
            device=args.osc_dev,
            mode=args.osc_mode,
            shunt_ohm=args.shunt_ohm,
            shunt_gain=args.shunt_gain,
            vdd_v=args.vdd,
            probe_attenuation=args.osc_probe,
            v_scale_v=args.osc_vscale,
            trig_level_v=args.osc_trig_level,
            points=args.osc_points,
            shunt_offset_v=args.osc_shunt_offset,
        )
        try:
            idn = scope.connect()
            scope.configure()
            print(
                f"[OSC] Connected: {idn} "
                f"(mode={args.osc_mode}, R_shunt={args.shunt_ohm} Ohm, gain={args.shunt_gain}x, Vdd={args.vdd} V)"
            )
            if args.baseline_out:
                baseline = scope.capture_baseline_idle(duration_s=0.05)
                os.makedirs(os.path.dirname(os.path.abspath(args.baseline_out)), exist_ok=True)
                if args.baseline_out.endswith(".json"):
                    with open(args.baseline_out, "w", encoding="utf-8") as fh:
                        json.dump(baseline, fh, indent=2)
                else:
                    with open(args.baseline_out, "w", newline="", encoding="utf-8") as fh:
                        writer = csv.DictWriter(fh, fieldnames=list(baseline.keys()))
                        writer.writeheader()
                        writer.writerow(baseline)
                print(
                    f"[OSC] Idle baseline saved -> {args.baseline_out} "
                    f"(I_idle={baseline.get('current_ma_idle_mean')} mA, "
                    f"V_sut={baseline.get('v_sut_idle_v')} V, clipped={baseline.get('osc_clipped_samples')})"
                )
        except OSError as exc:
            print(f"[OSC] ERROR initializing {args.osc_dev}: {exc}", file=sys.stderr)
            os.close(fd)
            return 5

    la: SigrokLogicAnalyzer | None = None
    if args.la_out:
        la = SigrokLogicAnalyzer(samplerate=args.la_rate, driver=args.la_driver)
        if la.start():
            print(f"[LA] Validation capture started via sigrok-cli ({args.la_driver}) @ {args.la_rate // 1000} kHz...")
            time.sleep(0.05)
        else:
            print(
                "[LA] ERROR: failed to start logic analyzer; battery aborted.\n"
                "     - Enter `nix develop ./src` and verify `sigrok-cli --scan`.",
                file=sys.stderr,
            )
            if scope is not None:
                scope.close()
            os.close(fd)
            return 4

    results: list[dict] = []
    state: dict = {}
    osc_failures = 0  # consecutive oscilloscope transfer failures
    sys_rng = random.SystemRandom()
    try:
        step_idx = 0
        for r_idx in range(1, total_rounds + 1):
            is_warmup = r_idx <= args.warmup
            phase_tag = f"WARMUP {r_idx}/{args.warmup}" if is_warmup else f"Round {r_idx - args.warmup}/{args.repeat}"
            csv_prefix = f"osc_w{r_idx:03d}" if is_warmup else f"osc_r{r_idx - args.warmup:03d}"
            mcu_temp_c = read_mcu_temp_c(fd, timeout=0.5) if any(c in ("K", "E", "D") for c in seq) else None

            round_steps: list[tuple[str, int | None]] = []
            for c in seq:
                if c == "M" and args.msg_sizes:
                    shuffled_sizes = list(args.msg_sizes)
                    sys_rng.shuffle(shuffled_sizes)
                    for sz in shuffled_sizes:
                        round_steps.append(("M", sz))
                else:
                    round_steps.append((c, None))

            for c, msg_sz in round_steps:
                step_idx += 1
                if c == "M":
                    if msg_sz is not None:
                        step_msg = make_msg_payload(msg_sz, random_content=args.msg_random, fallback=args.msg)
                    elif args.msg_random:
                        step_msg = make_msg_payload(len(args.msg.encode("utf-8")), random_content=True, fallback=args.msg)
                    else:
                        step_msg = args.msg
                else:
                    step_msg = args.msg

                if is_battery:
                    sz_tag = f" {len(step_msg)}B" if (c == "M" and args.msg_sizes) else ""
                    print(f"\n--- [{phase_tag} | Step {step_idx}/{total_steps}: {c} ({OP_NAMES[c]}{sz_tag})] ---")

                armed = False
                if scope is not None and c in ("K", "E", "D", "M"):
                    try:
                        scope.arm_single(
                            expected_duration_ms(args.alg, c, args.opt, variant=args.variant, clock_mhz=args.clock_mhz)
                        )
                        armed = True
                    except (OSError, ValueError) as exc:
                        osc_failures += 1
                        print(f"[OSC] WARNING: could not arm scope for {c} ({exc}); recovering", file=sys.stderr)
                        if osc_failures >= 3:
                            raise
                        scope.recover()

                res = run_single_cmd(fd, c, args.port, args.baud, args.timeout, state, step_msg, alg=args.alg)
                if res is None:
                    return 2
                res["is_warmup"] = is_warmup
                if mcu_temp_c is not None:
                    res["mcu_temp_c"] = mcu_temp_c

                if scope is not None and c in ("K", "E", "D", "M") and armed:
                    try:
                        # The MCU has already replied, so the PA0 window is over: the capture only needs
                        # the rest of its time span. Waiting the full serial timeout on a miss wastes ~15 s.
                        if scope.wait_complete(timeout_s=max(20.0, scope.last_span_s * 1.45 + 5.0)):
                            op_tag = f"M_{len(step_msg)}B" if (c == "M" and args.msg_sizes) else c
                            csv_path = os.path.join(args.osc_dir, f"{csv_prefix}_{op_tag}.csv") if args.osc_dir else None
                            osc_metrics = scope.fetch_and_integrate(
                                window_ms=res["t_exec_ms"] if args.osc_mode == "diff" else None,
                                csv_out=csv_path,
                                meta={
                                    "alg": args.alg,
                                    "variant": args.variant,
                                    "opt": args.opt,
                                    "op": OP_NAMES[c],
                                    "payload_bytes": len(step_msg) if c == "M" else res.get("payload_bytes", 0),
                                    "round": r_idx,
                                    "is_warmup": is_warmup,
                                },
                            )
                            res.update(osc_metrics)
                            if osc_metrics.get("osc_clipped_samples", 0) > 0:
                                print(
                                    f"[OSC] WARNING: CH1/CH3 ADC clipping detected ({osc_metrics['osc_clipped_samples']} samples)! "
                                    "Increase v_scale_v in src/config.yaml.",
                                    file=sys.stderr,
                                )
                            print(
                                f"[OSC] E_op={osc_metrics['energy_uj']} uJ | "
                                f"I_mean={osc_metrics['current_ma_mean']} mA | "
                                f"P_mean={osc_metrics['power_mw_mean']} mW"
                                + (f" | t_osc={osc_metrics['t_osc_ms']} ms" if osc_metrics["t_osc_ms"] is not None else "")
                                + (f" | id_ref={osc_metrics['id_ref_ms']} ms" if osc_metrics.get("id_ref_ms") is not None else "")
                            )
                        else:
                            print(f"[OSC] WARNING: oscilloscope timed out waiting for trigger on {c}", file=sys.stderr)
                        osc_failures = 0
                    except (OSError, ValueError) as exc:
                        # One bad USB transfer must not abort the whole block: keep the UART/stack
                        # data for this op, recover the link and continue. Give up (block retry)
                        # only if the scope stays unreachable.
                        osc_failures += 1
                        print(f"[OSC] WARNING: capture lost on {c} ({exc}); continuing without energy for this op", file=sys.stderr)
                        if osc_failures >= 3:
                            raise
                        scope.recover()
                results.append(res)
                if step_idx < total_steps and args.delay > 0:
                    time.sleep(args.delay)

        if la is not None:
            time.sleep(0.05)
            raw_la = la.stop()
            la = None
            active_ch, la_events = decode_la_pulses(raw_la, args.la_rate)
            save_la_csv(args.la_out, raw_la, args.la_rate, active_ch)
            print(f"\n[LA] Saved validation trace -> {args.la_out} ({len(raw_la)} samples, active channel D{active_ch})")
            for r, ev in zip(results, la_events):
                r["t_la_ms"] = round(ev["width_ms"], 3)
                r["cycles_la"] = int(round(ev["width_ms"] * 20_000))
                r["la_channel"] = f"D{active_ch}"

        if is_battery:
            _print_battery_summary(results, args.repeat, seq, warmup=args.warmup)

        if args.csv_out and results:
            os.makedirs(os.path.dirname(os.path.abspath(args.csv_out)), exist_ok=True)
            fieldnames: list[str] = []
            for row in results:
                for k in row.keys():
                    if k not in fieldnames:
                        fieldnames.append(k)
            with open(args.csv_out, "w", newline="", encoding="utf-8") as fh:
                writer = csv.DictWriter(fh, fieldnames=fieldnames)
                writer.writeheader()
                writer.writerows(results)
            print(f"[DATA] Telemetry saved -> {args.csv_out}")

        if args.json_out:
            os.makedirs(os.path.dirname(os.path.abspath(args.json_out)), exist_ok=True)
            with open(args.json_out, "w", encoding="utf-8") as fh:
                json.dump(results, fh, indent=2)
            print(f"[DATA] Telemetry saved -> {args.json_out}")

        return 0
    finally:
        if la is not None:
            la.stop()
        if scope is not None:
            scope.close()
        os.close(fd)


if __name__ == "__main__":
    raise SystemExit(main())
