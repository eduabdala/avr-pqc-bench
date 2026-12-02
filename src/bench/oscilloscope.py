#!/usr/bin/env python3
"""oscilloscope.py — Keysight InfiniiVision DSOX1102G driver (USBTMC/SCPI) & energy integrator.

Talks SCPI directly over the Linux kernel `usbtmc` character device
(`/dev/usbtmc0`), requiring zero external VISA libraries. Uses High-Resolution
acquisition (`:ACQuire:TYPE HRESolution`) with 16-bit (`WORD`) waveform transfer
to maximize vertical precision on millisecond-scale PQC executions.

Supported wiring modes:
  - diff (default, matches the testbed schematic):
      CHAN1 -> TP2 (S+, high side of R_shunt)
      CHAN2 -> TP3 (S-, SUT side of R_shunt = V_SUT)
      EXT   -> TP4 (D2 / PA0 rising-edge trigger)
      Computes v_shunt(t) = V_CH1(t) - V_CH2(t), I(t) = v_shunt(t) / R_shunt,
      P(t) = V_CH2(t) * I(t), and E_op = integral(P(t) dt) via trapezoidal rule.

  - shunt_trigger (single-ended shunt + direct PA0 capture on CHAN2):
      CHAN1 -> v_shunt(t) (low-side shunt or current-sense amplifier output)
      CHAN2 -> TP4 (D2 / PA0 trigger & measurement window)
      Automatically skips firmware ID pulses on CHAN2 to extract exact hardware
      latency (t_osc_ms) and integrates E_op strictly over the [t0, t1] window.

Quick connectivity check:
  python3 src/bench/oscilloscope.py --check --device /dev/usbtmc0
"""

from __future__ import annotations

import argparse
import array
import math
import os
import sys
import time
from dataclasses import dataclass

# Keysight InfiniiVision 1000 X-Series (DSOX1102G) SCPI constants
OPER_RUN_BIT = 1 << 3  # :OPERegister:CONDition? bit 3 (1 = running/armed, 0 = stopped)

# Expected execution durations (ms) used to auto-size the horizontal timebase.
EXPECTED_OP_MS = {
    ("kyber512", "K"): 600.0,
    ("kyber512", "E"): 750.0,
    ("kyber512", "D"): 750.0,
    ("kyber512", "M"): 5.0,
    ("ctru-light", "K"): 300.0,
    ("ctru-light", "E"): 250.0,
    ("ctru-light", "D"): 350.0,
    ("ctru-light", "M"): 5.0,
    ("ecdh", "K"): 8000.0,
    ("ecdh", "E"): 16000.0,
    ("ecdh", "D"): 8000.0,
    ("ecdh", "M"): 5.0,
}


@dataclass(frozen=True)
class WaveformPreamble:
    fmt: int
    acq_type: int
    points: int
    count: int
    x_increment: float
    x_origin: float
    x_reference: float
    y_increment: float
    y_origin: float
    y_reference: float

    @classmethod
    def parse(cls, line: str) -> "WaveformPreamble":
        parts = [p.strip() for p in line.strip().split(",")]
        if len(parts) < 10:
            raise ValueError(f"Invalid SCPI waveform preamble ({len(parts)} fields): {line!r}")
        return cls(
            fmt=int(float(parts[0])),
            acq_type=int(float(parts[1])),
            points=int(float(parts[2])),
            count=int(float(parts[3])),
            x_increment=float(parts[4]),
            x_origin=float(parts[5]),
            x_reference=float(parts[6]),
            y_increment=float(parts[7]),
            y_origin=float(parts[8]),
            y_reference=float(parts[9]),
        )


def parse_ieee_block(raw: bytes) -> bytes:
    """Extract payload bytes from an IEEE 488.2 definite-length block (#<d><len><payload>)."""
    hash_idx = raw.find(b"#")
    if hash_idx < 0 or hash_idx + 2 > len(raw):
        raise ValueError(f"Missing IEEE 488.2 block header in response: {raw[:32]!r}")
    n_digits = int(chr(raw[hash_idx + 1]))
    if n_digits <= 0:
        raise ValueError("Indefinite-length IEEE 488.2 blocks are not supported.")
    header_end = hash_idx + 2 + n_digits
    if header_end > len(raw):
        raise ValueError("Truncated IEEE 488.2 length field.")
    n_bytes = int(raw[hash_idx + 2 : header_end].decode("ascii"))
    payload = raw[header_end : header_end + n_bytes]
    if len(payload) < n_bytes:
        raise ValueError(f"Truncated IEEE 488.2 block: expected {n_bytes} B, got {len(payload)} B")
    return payload


def scale_waveform(payload: bytes, pre: WaveformPreamble, word_format: bool = True) -> tuple[list[float], list[float]]:
    """Convert raw 16-bit WORD (or 8-bit BYTE) samples into (time_s, voltage_v) lists."""
    if word_format:
        raw_vals = array.array("H")
        raw_vals.frombytes(payload)
        if sys.byteorder != "little":
            raw_vals.byteswap()
    else:
        raw_vals = array.array("B", payload)

    x_inc, x_org, x_ref = pre.x_increment, pre.x_origin, pre.x_reference
    y_inc, y_org, y_ref = pre.y_increment, pre.y_origin, pre.y_reference
    times = [(i - x_ref) * x_inc + x_org for i in range(len(raw_vals))]
    volts = [(v - y_ref) * y_inc + y_org for v in raw_vals]
    return times, volts


def _trapezoid(y: list[float], x: list[float]) -> float:
    """Pure-Python trapezoidal numerical integration (integral of y dx)."""
    if len(y) < 2:
        return 0.0
    total = 0.0
    for i in range(len(y) - 1):
        total += 0.5 * (y[i] + y[i + 1]) * (x[i + 1] - x[i])
    return total


def detect_window_from_trigger_channel(
    t: list[float],
    v_trig: list[float],
    threshold: float = 2.5,
) -> tuple[float, float] | None:
    """Find the measurement window [t0, t1] (seconds) on a captured PA0 trigger waveform.

    Uses linear sub-sample interpolation at both rising and falling threshold crossings
    to eliminate discrete sample-grid quantization steps in latency distributions/QQ-plots.
    Skips the short (~2–5 ms) firmware ID pulses before the window and returns the first
    pulse following the ID sequence (or the longest HIGH pulse if no ID pulses precede it).
    """
    pulses: list[tuple[float, float]] = []
    in_high = False
    t_rise = 0.0
    t_prev = 0.0
    v_prev = 0.0
    for idx, (ti, vi) in enumerate(zip(t, v_trig)):
        high = vi >= threshold
        if high and not in_high:
            in_high = True
            if idx > 0 and vi != v_prev:
                frac = (threshold - v_prev) / (vi - v_prev)
                t_rise = t_prev + frac * (ti - t_prev)
            else:
                t_rise = ti
        elif not high and in_high:
            in_high = False
            if idx > 0 and v_prev != vi:
                frac = (v_prev - threshold) / (v_prev - vi)
                t_fall = t_prev + frac * (ti - t_prev)
            else:
                t_fall = ti
            pulses.append((t_rise, t_fall))
        t_prev = ti
        v_prev = vi
    if in_high and t:
        pulses.append((t_rise, t[-1]))
    if not pulses:
        return None

    # Firmware emits 1..4 ID pulses of ~2..5.5 ms followed by the measurement window.
    saw_id = False
    for t0, t1 in pulses:
        dur_ms = (t1 - t0) * 1000.0
        if 1.5 <= dur_ms <= 6.0:
            saw_id = True
        elif saw_id and dur_ms >= 0.01:
            return (t0, t1)

    # Fallback when ID pulses are disabled or outside the capture: pick the longest pulse.
    return max(pulses, key=lambda p: p[1] - p[0])


def integrate_energy_diff(
    t: list[float],
    v_ch1: list[float],
    v_ch2: list[float],
    shunt_ohm: float,
    *,
    t_start: float | None = None,
    t_end: float | None = None,
    shunt_offset_v: float = 0.0,
) -> dict:
    """Compute energy (uJ), power (mW), and current (mA) for high-side differential shunt.

    CH1 = S+ (before shunt), CH2 = S- (SUT rail).
    v_shunt(t) = (V_CH1(t) - V_CH2(t)) - shunt_offset_v
    I_SUT(t)   = v_shunt(t) / R_shunt
    P_SUT(t)   = V_CH2(t) * I_SUT(t)
    E_op       = integral(P_SUT(t) dt) in microjoules.
    """
    if shunt_ohm <= 0:
        raise ValueError(f"shunt_ohm must be positive, got {shunt_ohm}")
    n = min(len(t), len(v_ch1), len(v_ch2))
    lo = t[0] if t_start is None else t_start
    hi = t[n - 1] if t_end is None else t_end

    ts, ps, cur_a, vsut = [], [], [], []
    for i in range(n):
        ti = t[i]
        if ti < lo or ti > hi:
            continue
        v_shunt = (v_ch1[i] - v_ch2[i]) - shunt_offset_v
        i_sut = v_shunt / shunt_ohm
        p_sut = v_ch2[i] * i_sut
        ts.append(ti)
        ps.append(p_sut)
        cur_a.append(i_sut)
        vsut.append(v_ch2[i])

    if len(ts) < 2:
        return {
            "window_ms": 0.0,
            "energy_uj": math.nan,
            "power_mw_mean": math.nan,
            "current_ma_mean": math.nan,
            "current_ma_peak": math.nan,
            "v_sut_v_mean": math.nan,
            "n_samples": len(ts),
        }

    energy_j = _trapezoid(ps, ts)
    dur_s = ts[-1] - ts[0]
    win_s = (t_end - t_start) if (t_start is not None and t_end is not None and t_end > t_start) else dur_s
    mean_i_a = sum(cur_a) / len(cur_a)
    peak_i_a = max(cur_a)
    mean_v = sum(vsut) / len(vsut)
    mean_p_w = energy_j / dur_s if dur_s > 0 else (sum(ps) / len(ps))

    return {
        "window_ms": round(win_s * 1000.0, 4),
        "energy_uj": round(energy_j * 1e6, 3),
        "power_mw_mean": round(mean_p_w * 1e3, 3),
        "current_ma_mean": round(mean_i_a * 1e3, 3),
        "current_ma_peak": round(peak_i_a * 1e3, 3),
        "v_sut_v_mean": round(mean_v, 4),
        "n_samples": len(ts),
    }


def integrate_energy_shunt_trigger(
    t: list[float],
    v_shunt: list[float],
    v_trig: list[float],
    shunt_ohm: float,
    vdd_v: float = 5.0,
    *,
    shunt_gain: float = 1.0,
    trig_threshold_v: float = 2.5,
    shunt_offset_v: float = 0.0,
) -> dict:
    """Compute latency and energy in parallel when CH1 = shunt/sense voltage and CH2 = PA0."""
    if shunt_gain <= 0:
        raise ValueError(f"shunt_gain must be positive, got {shunt_gain}")
    win = detect_window_from_trigger_channel(t, v_trig, threshold=trig_threshold_v)
    if win is None:
        return {
            "window_ms": math.nan,
            "energy_uj": math.nan,
            "power_mw_mean": math.nan,
            "current_ma_mean": math.nan,
            "current_ma_peak": math.nan,
            "v_sut_v_mean": math.nan,
            "n_samples": 0,
        }
    t0, t1 = win
    v_drop = [(vs - shunt_offset_v) / shunt_gain for vs in v_shunt]
    v_sut_est = [vdd_v - vd for vd in v_drop]
    v_ch1_equiv = [vdd_v for _ in v_shunt]
    return integrate_energy_diff(
        t,
        v_ch1_equiv,
        v_sut_est,
        shunt_ohm,
        t_start=t0,
        t_end=t1,
        shunt_offset_v=0.0,
    )


def save_osc_csv(
    path: str,
    t: list[float],
    ch1: list[float],
    ch2: list[float],
    meta: dict,
) -> None:
    """Save captured two-channel oscilloscope waveform with metadata header."""
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    header_kv = ", ".join(f"{k}={v}" for k, v in meta.items())
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(f"# {header_kv}\n")
        fh.write("t_s,ch1_v,ch2_v\n")
        for ti, v1, v2 in zip(t, ch1, ch2):
            fh.write(f"{ti:.9f},{v1:.6f},{v2:.6f}\n")


class UsbtmcTransport:
    """Minimal Linux /dev/usbtmc* SCPI transport (zero external dependencies)."""

    def __init__(self, device: str = "/dev/usbtmc0"):
        self.device = device
        self._fd: int | None = None

    def open(self) -> None:
        try:
            self._fd = os.open(self.device, os.O_RDWR)
        except PermissionError as exc:
            raise PermissionError(
                f"Permission denied opening {self.device}. Add udev rule:\n"
                '  echo \'SUBSYSTEM=="usbmisc", KERNEL=="usbtmc*", MODE="0666"\' '
                "| sudo tee /etc/udev/rules.d/99-usbtmc.rules && sudo udevadm control --reload-rules"
            ) from exc

    def close(self) -> None:
        if self._fd is not None:
            os.close(self._fd)
            self._fd = None

    def write(self, cmd: str) -> None:
        assert self._fd is not None, "USBTMC transport not open"
        os.write(self._fd, (cmd.strip() + "\n").encode("ascii"))

    def query(self, cmd: str, chunk_size: int = 65536) -> str:
        self.write(cmd)
        assert self._fd is not None
        data = os.read(self._fd, chunk_size)
        return data.decode("ascii", errors="replace").strip()

    def query_binary_block(self, cmd: str, chunk_size: int = 65536) -> bytes:
        """Query an IEEE 488.2 definite-length binary block, looping until complete."""
        self.write(cmd)
        assert self._fd is not None
        buf = bytearray(os.read(self._fd, chunk_size))
        hash_idx = buf.find(b"#")
        while hash_idx < 0 or len(buf) < hash_idx + 2:
            buf.extend(os.read(self._fd, chunk_size))
            hash_idx = buf.find(b"#")
        n_digits = int(chr(buf[hash_idx + 1]))
        header_end = hash_idx + 2 + n_digits
        while len(buf) < header_end:
            buf.extend(os.read(self._fd, chunk_size))
        n_bytes = int(bytes(buf[hash_idx + 2 : header_end]).decode("ascii"))
        target_len = header_end + n_bytes
        while len(buf) < target_len:
            chunk = os.read(self._fd, chunk_size)
            if not chunk:
                break
            buf.extend(chunk)
        return parse_ieee_block(bytes(buf))


class KeysightDSOX1102G:
    """High-level controller for the Keysight InfiniiVision DSOX1102G oscilloscope."""

    def __init__(
        self,
        device: str = "/dev/usbtmc0",
        *,
        mode: str = "shunt_trigger",
        shunt_ohm: float = 10.0,
        shunt_gain: float = 1.0,
        vdd_v: float = 5.0,
        probe_attenuation: float = 1.0,
        v_scale_v: float = 0.05,
        trig_level_v: float = 2.5,
        points: int = 20000,
        shunt_offset_v: float = 0.0,
    ):
        if mode not in ("diff", "shunt_trigger"):
            raise ValueError(f"Unsupported oscilloscope mode '{mode}'; use 'diff' or 'shunt_trigger'.")
        self.device = device
        self.mode = mode
        self.shunt_ohm = shunt_ohm
        self.shunt_gain = shunt_gain
        self.vdd_v = vdd_v
        self.probe_attenuation = probe_attenuation
        self.v_scale_v = v_scale_v
        self.trig_level_v = trig_level_v
        self.points = points
        self.shunt_offset_v = shunt_offset_v
        self._io = UsbtmcTransport(device)
        self.idn: str = ""

    def connect(self) -> str:
        self._io.open()
        self._io.write("*CLS")
        self.idn = self._io.query("*IDN?")
        return self.idn

    def close(self) -> None:
        self._io.close()

    def configure(self) -> None:
        """Configure channels, High-Resolution acquisition, and rising-edge trigger."""
        io = self._io
        io.write(":STOP")
        io.write(":ACQuire:TYPE HRESolution")
        io.write(":TIMebase:MODE MAIN")
        io.write(":TIMebase:REFerence LEFT")

        # Channel 1: high-side S+ (diff) or shunt voltage (shunt_trigger)
        io.write(":CHANnel1:DISPlay ON")
        io.write(f":CHANnel1:PROBe {self.probe_attenuation}")
        io.write(":CHANnel1:COUPling DC")
        io.write(f":CHANnel1:SCALe {self.v_scale_v}")
        ch1_offset = self.vdd_v if self.mode == "diff" else (2.0 * self.v_scale_v)
        io.write(f":CHANnel1:OFFSet {ch1_offset}")

        # Channel 2: SUT rail S- (diff) or PA0 trigger window (shunt_trigger)
        io.write(":CHANnel2:DISPlay ON")
        io.write(f":CHANnel2:PROBe {self.probe_attenuation}")
        io.write(":CHANnel2:COUPling DC")
        if self.mode == "diff":
            io.write(f":CHANnel2:SCALe {self.v_scale_v}")
            io.write(f":CHANnel2:OFFSet {self.vdd_v}")
            trig_src = "EXTernal"
        else:
            io.write(":CHANnel2:SCALe 2.0")
            io.write(":CHANnel2:OFFSet 2.5")
            trig_src = "CHANnel2"

        # Rising-edge trigger on PA0 (D2)
        io.write(":TRIGger:MODE EDGE")
        io.write(":TRIGger:SWEep NORMal")
        io.write(f":TRIGger:EDGE:SOURce {trig_src}")
        io.write(":TRIGger:EDGE:SLOPe POSitive")
        io.write(f":TRIGger:EDGE:LEVel {self.trig_level_v}")

        # 16-bit unsigned little-endian waveform transfer
        io.write(":WAVeform:FORMat WORD")
        io.write(":WAVeform:BYTeorder LSBFirst")
        io.write(":WAVeform:UNSigned ON")
        io.write(":WAVeform:POINts:MODE MAXimum")

    def arm_single(self, expected_ms: float) -> None:
        """Size horizontal timebase for the upcoming operation and arm single-shot capture."""
        # Add margin for ID pulses (~35 ms) + operation duration (~1.3x).
        span_s = max(0.01, (expected_ms * 1.35 + 45.0) / 1000.0)
        self._io.write(f":TIMebase:RANGe {span_s:.6g}")
        self._io.write(":TIMebase:POSition 0")
        self._io.query(":TER?")  # clear any stale trigger event flag
        self._io.write(":SINGle")
        time.sleep(0.03)  # give DSOX1102G time to arm before MCU trigger fires

    def wait_complete(self, timeout_s: float = 20.0) -> bool:
        """Wait until the single-shot acquisition completes (OPERegister RUN bit clears)."""
        deadline = time.perf_counter() + timeout_s
        while time.perf_counter() < deadline:
            try:
                cond = int(self._io.query(":OPERegister:CONDition?"))
                if (cond & OPER_RUN_BIT) == 0:
                    return True
            except (OSError, ValueError):
                pass
            time.sleep(0.02)
        return False

    def read_channel(self, channel: int) -> tuple[list[float], list[float], WaveformPreamble]:
        """Download full scaled (time_s, volts) trace for CHANnel1 or CHANnel2."""
        self._io.write(f":WAVeform:SOURce CHANnel{channel}")
        self._io.write(f":WAVeform:POINts {self.points}")
        pre = WaveformPreamble.parse(self._io.query(":WAVeform:PREamble?"))
        payload = self._io.query_binary_block(":WAVeform:DATA?")
        t, v = scale_waveform(payload, pre, word_format=True)
        return t, v, pre

    def fetch_and_integrate(
        self,
        *,
        window_ms: float | None = None,
        t_start_s: float | None = None,
        csv_out: str | None = None,
        meta: dict | None = None,
    ) -> dict:
        """Download CH1/CH2 after acquisition, integrate energy, and optionally save CSV."""
        t1, v1, pre1 = self.read_channel(1)
        _, v2, _ = self.read_channel(2)

        if self.mode == "shunt_trigger":
            metrics = integrate_energy_shunt_trigger(
                t1,
                v1,
                v2,
                self.shunt_ohm,
                self.vdd_v,
                shunt_gain=self.shunt_gain,
                trig_threshold_v=self.trig_level_v,
                shunt_offset_v=self.shunt_offset_v,
            )
            metrics["t_osc_ms"] = metrics["window_ms"]
        else:
            t0 = 0.0 if t_start_s is None else t_start_s
            t_end = (t0 + window_ms / 1000.0) if window_ms is not None else None
            metrics = integrate_energy_diff(
                t1,
                v1,
                v2,
                self.shunt_ohm,
                t_start=t0,
                t_end=t_end,
                shunt_offset_v=self.shunt_offset_v,
            )
            metrics["t_osc_ms"] = None

        metrics["shunt_ohm"] = self.shunt_ohm
        metrics["osc_mode"] = self.mode
        metrics["osc_sample_rate_hz"] = round(1.0 / pre1.x_increment, 1) if pre1.x_increment > 0 else None

        if csv_out:
            full_meta = {
                "instrument": self.idn or "Keysight DSOX1102G",
                "mode": self.mode,
                "shunt_ohm": self.shunt_ohm,
                "x_increment_s": pre1.x_increment,
                **(meta or {}),
            }
            save_osc_csv(csv_out, t1, v1, v2, full_meta)
        return metrics


def expected_duration_ms(alg: str, cmd: str, opt: str = "-O3") -> float:
    base = EXPECTED_OP_MS.get((alg, cmd), 1000.0)
    return base * 3.0 if opt == "-O0" else base


def main() -> int:
    ap = argparse.ArgumentParser(description="Keysight InfiniiVision DSOX1102G connectivity check")
    ap.add_argument("--device", default="/dev/usbtmc0", help="Linux USBTMC device path (default: /dev/usbtmc0)")
    ap.add_argument("--check", action="store_true", help="Query *IDN? and exit")
    args = ap.parse_args()

    scope = KeysightDSOX1102G(device=args.device)
    try:
        idn = scope.connect()
        print(f"[OSC] Connected: {idn}")
        return 0
    except OSError as exc:
        print(f"[OSC] ERROR connecting to {args.device}: {exc}", file=sys.stderr)
        return 1
    finally:
        scope.close()


if __name__ == "__main__":
    raise SystemExit(main())
