#!/usr/bin/env python3
"""oscilloscope.py — Keysight InfiniiVision (MSOX3014T / DSOX1102G) driver (USBTMC/SCPI) & energy integrator.

Talks SCPI directly over the Linux kernel `usbtmc` character device
(`/dev/usbtmc0`), requiring zero external VISA libraries. Uses High-Resolution
acquisition (`:ACQuire:TYPE HRESolution`) with 16-bit (`WORD`) waveform transfer
to maximize vertical precision on millisecond-scale PQC executions.

Supported wiring modes (ALL probe GND clips connect ONLY to common GND):
  - three_channel (default; requires a 4-channel scope such as the MSOX3014T):
      CHAN1 -> Nano Every +5V pin (S-, post-shunt)
      CHAN2 -> TP4 (D2 / PA0 trigger & measurement window)
      CHAN3 -> S+ (battery regulator / MT3608 output, before R_shunt)
      Measures the supply live instead of assuming a constant `vdd_v`:
      v_shunt(t) = (V_CH3(t) - V_CH1(t)) - shunt_offset_v, I(t) = v_shunt(t) / R_shunt,
      V_SUT(t) = V_CH1(t), P(t) = V_SUT(t) * I(t), E_op = integral(P(t) dt) over the PA0 window.

  - highside_vdrop (recommended for MT3608 +5V -> R_shunt -> Nano Every +5V without amp):
      CHAN1 -> Nano Every +5V pin (S-, post-shunt, referenced to common GND)
      CHAN2 -> TP4 (D2 / PA0 trigger & measurement window, referenced to common GND)
      Computes V_SUT(t) = V_CH1(t), v_shunt(t) = (vdd_v - V_CH1(t)) - shunt_offset_v,
      I(t) = v_shunt(t) / R_shunt, P(t) = V_SUT(t) * I(t), E_op = integral(P(t) dt).

  - shunt_trigger (high-side current-sense amplifier e.g. INA180/INA240 + PA0 on CHAN2):
      CHAN1 -> amplifier output V_out = shunt_gain * v_shunt(t) (referenced to GND)
      CHAN2 -> TP4 (D2 / PA0 trigger & measurement window)
      Skips firmware ID pulses on CHAN2 to extract exact hardware latency (t_osc_ms)
      and ID-pulse clock reference (id_ref_ms), integrating E_op strictly over [t0, t1].

  - diff (direct differential high-side shunt with EXT trigger):
      CHAN1 -> S+ (MT3608 +5V output before R_shunt, referenced to common GND)
      CHAN2 -> S- (Nano Every +5V pin after R_shunt, referenced to common GND)
      EXT   -> TP4 (D2 / PA0 rising-edge trigger)
      Computes v_shunt(t) = (V_CH1(t) - V_CH2(t)) - shunt_offset_v.

Quick connectivity check:
  python3 src/bench/oscilloscope.py --check --device /dev/usbtmc0
"""

from __future__ import annotations

import argparse
import array
import fcntl
import math
import os
import sys
import time
from dataclasses import dataclass

# Keysight InfiniiVision (MSOX3014T / DSOX1102G) SCPI constants
OPER_RUN_BIT = 1 << 3  # :OPERegister:CONDition? bit 3 (1 = running/armed, 0 = stopped)
OPER_WAIT_TRIG_BIT = 1 << 5  # :OPERegister:CONDition? bit 5 (1 = armed, waiting for trigger)
# Fraction of the screen left of the trigger with :TIMebase:REFerence LEFT and POSition 0
# (measured on the MSOX3014T: every saved trace started at -10 % of the range).
PRETRIGGER_FRACTION = 0.10

# Expected execution durations (ms) per (algorithm, variant, command) used to size
# the horizontal timebase tightly (maximizing sample-rate & vertical HRES bits).
EXPECTED_OP_MS = {
    ("kyber512", "asm", "K"): 270.0,
    ("kyber512", "asm", "E"): 350.0,
    ("kyber512", "asm", "D"): 320.0,
    ("kyber512", "asm", "M"): 5.0,
    ("kyber512", "ref", "K"): 520.0,
    ("kyber512", "ref", "E"): 660.0,
    ("kyber512", "ref", "D"): 650.0,
    ("kyber512", "ref", "M"): 5.0,
    ("ctru-light", "asm", "K"): 95.0,
    ("ctru-light", "asm", "E"): 85.0,
    ("ctru-light", "asm", "D"): 150.0,
    ("ctru-light", "asm", "M"): 5.0,
    ("ctru-light", "ref", "K"): 210.0,
    ("ctru-light", "ref", "E"): 140.0,
    ("ctru-light", "ref", "D"): 290.0,
    ("ctru-light", "ref", "M"): 5.0,
    ("ecdh", "asm", "K"): 3500.0,
    ("ecdh", "asm", "E"): 7000.0,
    ("ecdh", "asm", "D"): 3500.0,
    ("ecdh", "asm", "M"): 5.0,
    ("ecdh", "ref", "K"): 7600.0,
    ("ecdh", "ref", "E"): 15200.0,
    ("ecdh", "ref", "D"): 7600.0,
    ("ecdh", "ref", "M"): 5.0,
}


MODES = ("three_channel", "highside_vdrop", "shunt_trigger", "diff")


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


def count_clipped_samples(payload: bytes, word_format: bool = True) -> int:
    """Count ADC samples pinned at the vertical screen rails (saturation / clipping check)."""
    if word_format:
        raw_vals = array.array("H")
        raw_vals.frombytes(payload)
        if sys.byteorder != "little":
            raw_vals.byteswap()
        lo, hi = 1, 65534
    else:
        raw_vals = array.array("B", payload)
        lo, hi = 1, 254
    return sum(1 for v in raw_vals if v <= lo or v >= hi)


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


def find_pulses(t: list[float], v_trig: list[float], threshold: float = 2.5) -> list[tuple[float, float]]:
    """Return (t_rise, t_fall) of every HIGH pulse on the PA0 trace, with sub-sample interpolation."""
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
    return pulses


def detect_window_and_id_ref(
    t: list[float],
    v_trig: list[float],
    threshold: float = 2.5,
) -> tuple[float, float, float | None] | None:
    """Find [t0, t1] (seconds) and optional ID-pulse clock reference `id_ref_ms` on PA0.

    Uses linear sub-sample interpolation at both rising and falling threshold crossings
    to eliminate discrete sample-grid quantization steps in latency distributions/QQ-plots.
    When firmware ID pulses (~1.5..6.0 ms) precede the window, `id_ref_ms` measures the
    fixed-cycle span from the first ID rising edge to `t0`, tracking internal RC clock drift.
    """
    pulses = find_pulses(t, v_trig, threshold)
    # A pulse already HIGH at the first sample is truncated: its rise and width are unknown,
    # so it must not be taken as the first ID pulse (it would inflate id_ref_ms).
    if pulses and v_trig and v_trig[0] >= threshold:
        pulses = pulses[1:]
    if not pulses:
        return None

    # Firmware emits 1..4 ID pulses of ~2..5.5 ms followed by the measurement window.
    # Widen the accepted range by 2 samples so long captures (e.g. ECDH ref, ~1 ms/sample)
    # still recognise the ~2 ms ID pulses.
    dt_ms = (t[-1] - t[0]) / (len(t) - 1) * 1000.0 if len(t) > 1 else 0.0
    id_lo, id_hi = 1.5 - 2.0 * dt_ms, 6.0 + 2.0 * dt_ms
    first_id_rise: float | None = None
    for t0, t1 in pulses:
        dur_ms = (t1 - t0) * 1000.0
        if id_lo <= dur_ms <= id_hi and dur_ms > 0.5:
            if first_id_rise is None:
                first_id_rise = t0
        elif first_id_rise is not None and dur_ms >= 0.01:
            id_ref_ms = round((t0 - first_id_rise) * 1000.0, 4)
            return (t0, t1, id_ref_ms)

    # Fallback when ID pulses are disabled or outside the capture: pick the longest pulse.
    best = max(pulses, key=lambda p: p[1] - p[0])
    return (best[0], best[1], None)


def detect_window_from_trigger_channel(
    t: list[float],
    v_trig: list[float],
    threshold: float = 2.5,
) -> tuple[float, float] | None:
    """Find the measurement window [t0, t1] (seconds) on a captured PA0 trigger waveform."""
    found = detect_window_and_id_ref(t, v_trig, threshold=threshold)
    return (found[0], found[1]) if found is not None else None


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

    ts, ps, cur_a, vsut, vsup = [], [], [], [], []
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
        vsup.append(v_ch1[i])

    if len(ts) < 2:
        return {
            "window_ms": 0.0,
            "energy_uj": math.nan,
            "power_mw_mean": math.nan,
            "current_ma_mean": math.nan,
            "current_ma_peak": math.nan,
            "v_sut_v_mean": math.nan,
            "v_supply_v_mean": math.nan,
            "n_samples": len(ts),
        }

    energy_j = _trapezoid(ps, ts)
    dur_s = ts[-1] - ts[0]
    win_s = (t_end - t_start) if (t_start is not None and t_end is not None and t_end > t_start) else dur_s
    # Account for sub-sample boundary slivers [lo, ts[0]] and [ts[-1], hi] when edges are interpolated.
    if t_start is not None and ts[0] > lo:
        energy_j += ps[0] * (ts[0] - lo)
    if t_end is not None and hi > ts[-1]:
        energy_j += ps[-1] * (hi - ts[-1])
    mean_i_a = sum(cur_a) / len(cur_a)
    peak_i_a = max(cur_a)
    mean_v = sum(vsut) / len(vsut)
    mean_p_w = energy_j / win_s if win_s > 0 else (sum(ps) / len(ps))

    return {
        "window_ms": round(win_s * 1000.0, 4),
        "energy_uj": round(energy_j * 1e6, 3),
        "power_mw_mean": round(mean_p_w * 1e3, 3),
        "current_ma_mean": round(mean_i_a * 1e3, 3),
        "current_ma_peak": round(peak_i_a * 1e3, 3),
        "v_sut_v_mean": round(mean_v, 4),
        "v_supply_v_mean": round(sum(vsup) / len(vsup), 4),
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
    """Compute latency, id_ref_ms, and energy when CH1 = shunt/amp voltage and CH2 = PA0."""
    if shunt_gain <= 0:
        raise ValueError(f"shunt_gain must be positive, got {shunt_gain}")
    found = detect_window_and_id_ref(t, v_trig, threshold=trig_threshold_v)
    if found is None:
        return {
            "window_ms": math.nan,
            "id_ref_ms": None,
            "energy_uj": math.nan,
            "power_mw_mean": math.nan,
            "current_ma_mean": math.nan,
            "current_ma_peak": math.nan,
            "v_sut_v_mean": math.nan,
            "n_samples": 0,
        }
    t0, t1, id_ref_ms = found
    v_drop = [(vs - shunt_offset_v) / shunt_gain for vs in v_shunt]
    v_sut_est = [vdd_v - vd for vd in v_drop]
    v_ch1_equiv = [vdd_v for _ in v_shunt]
    res = integrate_energy_diff(
        t,
        v_ch1_equiv,
        v_sut_est,
        shunt_ohm,
        t_start=t0,
        t_end=t1,
        shunt_offset_v=0.0,
    )
    res["id_ref_ms"] = id_ref_ms
    return res


def integrate_energy_highside_vdrop(
    t: list[float],
    v_sut_rail: list[float],
    v_trig: list[float],
    shunt_ohm: float,
    vdd_v: float = 5.0,
    *,
    trig_threshold_v: float = 2.5,
    shunt_offset_v: float = 0.0,
) -> dict:
    """Compute latency, id_ref_ms, and energy for high-side shunt with CH1 = S- (SUT +5V rail) and CH2 = PA0.

    Wiring (100% GND-referenced, safe from USB ground-loop shorts):
      [Regulated Vdd (e.g. MT3608 +5V)] --- [R_shunt] --- [CH1 / Arduino +5V pin]
      [PA0 / D2] ---------------------------------------- [CH2]
      [Common GND] -------------------------------------- [CH1 GND & CH2 GND]
    """
    found = detect_window_and_id_ref(t, v_trig, threshold=trig_threshold_v)
    if found is None:
        return {
            "window_ms": math.nan,
            "id_ref_ms": None,
            "energy_uj": math.nan,
            "power_mw_mean": math.nan,
            "current_ma_mean": math.nan,
            "current_ma_peak": math.nan,
            "v_sut_v_mean": math.nan,
            "n_samples": 0,
        }
    t0, t1, id_ref_ms = found
    v_supply = [vdd_v for _ in v_sut_rail]
    res = integrate_energy_diff(
        t,
        v_supply,
        v_sut_rail,
        shunt_ohm,
        t_start=t0,
        t_end=t1,
        shunt_offset_v=shunt_offset_v,
    )
    res["id_ref_ms"] = id_ref_ms
    return res


def integrate_energy_three_channel(
    t: list[float],
    v_sut_rail: list[float],
    v_trig: list[float],
    v_supply_rail: list[float],
    shunt_ohm: float,
    *,
    trig_threshold_v: float = 2.5,
    shunt_offset_v: float = 0.0,
) -> dict:
    """Latency, id_ref_ms and energy with CH1 = S- (post-shunt), CH2 = PA0, CH3 = S+ (pre-shunt).

    The voltage across the shunt is measured sample by sample (V_CH3 - V_CH1), so supply
    sag or ripple from the battery regulator no longer biases the current estimate.
    """
    found = detect_window_and_id_ref(t, v_trig, threshold=trig_threshold_v)
    if found is None:
        return {
            "window_ms": math.nan,
            "id_ref_ms": None,
            "energy_uj": math.nan,
            "power_mw_mean": math.nan,
            "current_ma_mean": math.nan,
            "current_ma_peak": math.nan,
            "v_sut_v_mean": math.nan,
            "v_supply_v_mean": math.nan,
            "n_samples": 0,
        }
    t0, t1, id_ref_ms = found
    res = integrate_energy_diff(
        t,
        v_supply_rail,
        v_sut_rail,
        shunt_ohm,
        t_start=t0,
        t_end=t1,
        shunt_offset_v=shunt_offset_v,
    )
    res["id_ref_ms"] = id_ref_ms
    return res


def save_osc_csv(
    path: str,
    t: list[float],
    ch1: list[float],
    ch2: list[float],
    meta: dict,
    ch3: list[float] | None = None,
) -> None:
    """Save captured oscilloscope waveform (2 or 3 channels) with metadata header."""
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    header_kv = ", ".join(f"{k}={v}" for k, v in meta.items())
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(f"# {header_kv}\n")
        if ch3 is None:
            fh.write("t_s,ch1_v,ch2_v\n")
            for ti, v1, v2 in zip(t, ch1, ch2):
                fh.write(f"{ti:.9f},{v1:.6f},{v2:.6f}\n")
        else:
            fh.write("t_s,ch1_v,ch2_v,ch3_v\n")
            for ti, v1, v2, v3 in zip(t, ch1, ch2, ch3):
                fh.write(f"{ti:.9f},{v1:.6f},{v2:.6f},{v3:.6f}\n")


# Linux usbtmc ioctls (include/uapi/linux/usb/tmc.h): _IO('[', nr)
USBTMC_IOCTL_CLEAR = 0x5B02
USBTMC_IOCTL_ABORT_BULK_IN = 0x5B04
USBTMC_IOCTL_CLEAR_IN_HALT = 0x5B07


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

    def clear(self) -> None:
        """USBTMC device clear: drop any half-sent reply left in the scope's output queue.

        After a USB error (EPROTO) mid-transfer the scope keeps the rest of the old reply
        queued and every new query times out (ETIMEDOUT) until the queue is cleared.
        Instrument settings are kept.
        """
        if self._fd is None:
            return
        for req in (USBTMC_IOCTL_ABORT_BULK_IN, USBTMC_IOCTL_CLEAR_IN_HALT, USBTMC_IOCTL_CLEAR):
            try:
                fcntl.ioctl(self._fd, req)
            except OSError:
                pass

    def recover(self) -> None:
        """Device clear, then reopen the character device if the clear did not help."""
        self.clear()
        time.sleep(0.2)
        try:
            self.write("*CLS")
            self.query("*OPC?")
            return
        except OSError:
            pass
        self.close()
        time.sleep(1.0)
        self.open()
        self.clear()
        time.sleep(0.2)

    def write(self, cmd: str) -> None:
        assert self._fd is not None, "USBTMC transport not open"
        os.write(self._fd, (cmd.strip() + "\n").encode("ascii"))

    def query(self, cmd: str, chunk_size: int = 65536) -> str:
        self.write(cmd)
        assert self._fd is not None
        # A reply is complete only at its terminating newline. One read() can return a
        # partial message (e.g. just "+1" of a WAVeform:PREamble? reply), so keep reading.
        buf = bytearray(os.read(self._fd, chunk_size))
        while not buf.endswith(b"\n"):
            chunk = os.read(self._fd, chunk_size)
            if not chunk:
                break
            buf.extend(chunk)
        return bytes(buf).decode("ascii", errors="replace").strip()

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


class KeysightInfiniiVision:
    """High-level controller for Keysight InfiniiVision scopes (MSOX3014T, DSOX1102G; same SCPI set)."""

    def __init__(
        self,
        device: str = "/dev/usbtmc0",
        *,
        mode: str = "three_channel",
        shunt_ohm: float = 10.0,
        shunt_gain: float = 1.0,
        vdd_v: float = 5.0,
        probe_attenuation: float = 1.0,
        v_scale_v: float = 0.05,
        trig_level_v: float = 2.5,
        points: int = 20000,
        shunt_offset_v: float = 0.0,
    ):
        if mode not in MODES:
            raise ValueError(f"Unsupported oscilloscope mode '{mode}'; use one of {', '.join(MODES)}.")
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
        self.last_span_s: float = 0.0

    def connect(self, attempts: int = 3) -> str:
        """Open the device, clear any stale USBTMC transfer from a previous run, query *IDN?."""
        self._io.open()
        last_exc: OSError | None = None
        for _ in range(attempts):
            try:
                self._io.clear()
                self._io.write("*CLS")
                self.idn = self._io.query("*IDN?")
                return self.idn
            except OSError as exc:
                last_exc = exc
                self._io.recover()
        assert last_exc is not None
        raise last_exc

    def recover(self) -> None:
        """Recover the USB link after a transfer error (keeps the acquired waveform)."""
        self._io.recover()

    def close(self) -> None:
        """Return the scope to free-running AUTO so the screen keeps updating after the script."""
        try:
            self._io.write(":TRIGger:SWEep AUTO")
            self._io.write(":RUN")
        except (OSError, AssertionError):
            pass
        self._io.close()

    def configure(self) -> None:
        """Configure channels, High-Resolution acquisition, and rising-edge trigger."""
        io = self._io
        io.write(":STOP")
        io.write(":ACQuire:TYPE HRESolution")
        io.write(":TIMebase:MODE MAIN")
        io.write(":TIMebase:REFerence LEFT")

        # Channel 1: high-side S+ (diff), post-shunt SUT rail S- (highside_vdrop), or amp/shunt (shunt_trigger)
        io.write(":CHANnel1:DISPlay ON")
        io.write(f":CHANnel1:PROBe {self.probe_attenuation}")
        io.write(":CHANnel1:COUPling DC")
        io.write(f":CHANnel1:SCALe {self.v_scale_v}")
        if self.mode == "diff":
            ch1_offset = self.vdd_v
        elif self.mode in ("highside_vdrop", "three_channel"):
            # Center CH1 just below Vdd so voltage drops across R_shunt stay inside the 8-div HRES window.
            ch1_offset = self.vdd_v - 2.0 * self.v_scale_v
        else:
            ch1_offset = 2.0 * self.v_scale_v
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

        if self.mode == "three_channel":
            # Channel 3: S+ (regulator output, pre-shunt). Same window as CH1 so both fit the HRES span.
            io.write(":CHANnel3:DISPlay ON")
            io.write(f":CHANnel3:PROBe {self.probe_attenuation}")
            io.write(":CHANnel3:COUPling DC")
            io.write(f":CHANnel3:SCALe {self.v_scale_v}")
            io.write(f":CHANnel3:OFFSet {ch1_offset}")
            io.write(":CHANnel4:DISPlay OFF")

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

    def arm_single(self, expected_ms: float, arm_timeout_s: float = 3.0, arm_margin_s: float = 0.15) -> None:
        """Size horizontal timebase for the upcoming operation and arm single-shot capture.

        Returns only after the scope has latched a fresh arm event plus `arm_margin_s`, so the
        MCU command (sent right after) cannot fire its PA0 ID pulses before the trigger is live.
        Bench data on the MSOX3014T showed arming finishing 8-25 ms after the first ID pulse,
        which lost 1-3 ID pulses on M and the whole K/E/D captures.
        """
        io = self._io
        # Add margin for ID pulses (~40 ms) + operation duration (~1.3x).
        span_s = max(0.01, (expected_ms * 1.35 + 45.0) / 1000.0)
        self.last_span_s = span_s
        io.write(":STOP")  # leave any stale armed state from a previous missed capture
        io.write(f":TIMebase:RANGe {span_s:.6g}")
        # REFerence LEFT puts the trigger 1 division (10 %) from the left edge, so the scope
        # first fills a 10 % pre-trigger buffer and ignores edges meanwhile (17 ms for ctru K,
        # ~2 s for ecdh ref E). Shift the delay by +10 % so the trigger sits on the left edge
        # and no pre-trigger fill is needed; the record then starts at t = 0 (trigger).
        io.write(f":TIMebase:POSition {span_s * PRETRIGGER_FRACTION:.6g}")
        io.query("*OPC?")  # wait until the timebase change is applied
        io.query(":TER?")  # clear stale trigger event latch
        io.query(":AER?")  # clear stale arm event latch
        io.write(":SINGle")
        eff_arm_timeout = max(arm_timeout_s, 0.35 * span_s + 3.0)
        if not self.wait_armed(timeout_s=eff_arm_timeout):
            print("[OSC] WARNING: scope did not report armed before the command", file=sys.stderr)
        time.sleep(arm_margin_s)

    def wait_armed(self, timeout_s: float = 3.0) -> bool:
        """Poll the Arm Event Register (:AER?, latched) until the trigger is armed."""
        deadline = time.perf_counter() + timeout_s
        while time.perf_counter() < deadline:
            try:
                if int(float(self._io.query(":AER?"))) == 1:
                    return True
            except (OSError, ValueError):
                pass
            time.sleep(0.005)
        return False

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

    def read_channel(
        self, channel: int, attempts: int = 3
    ) -> tuple[list[float], list[float], WaveformPreamble, int]:
        """Download full scaled (time_s, volts, preamble, clipped_samples) trace for CHANnel1/2/3.

        The scope is stopped after a single-shot capture, so the same record can be re-read
        after a USB transfer error (EPROTO / timeout) once the link has been cleared.
        """
        last_exc: Exception | None = None
        for attempt in range(1, attempts + 1):
            try:
                self._io.write(f":WAVeform:SOURce CHANnel{channel}")
                self._io.write(f":WAVeform:POINts {self.points}")
                pre = WaveformPreamble.parse(self._io.query(":WAVeform:PREamble?"))
                payload = self._io.query_binary_block(":WAVeform:DATA?")
                if len(payload) != 2 * pre.points:
                    raise ValueError(f"CH{channel}: got {len(payload)} B, expected {2 * pre.points} B")
                clipped = count_clipped_samples(payload, word_format=True)
                t, v = scale_waveform(payload, pre, word_format=True)
                return t, v, pre, clipped
            except (OSError, ValueError) as exc:
                last_exc = exc
                print(f"[OSC] WARNING: CH{channel} read failed ({exc}); recovering, attempt {attempt}/{attempts}", file=sys.stderr)
                self._io.recover()
        assert last_exc is not None
        raise last_exc

    def capture_baseline_idle(self, duration_s: float = 0.05) -> dict:
        """Capture a short untriggered baseline while the SUT is idle in uart_rx()."""
        io = self._io
        io.write(":STOP")
        io.write(f":TIMebase:RANGe {duration_s:.6g}")
        io.write(":TIMebase:POSition 0")
        io.write(":TRIGger:SWEep AUTO")
        three = self.mode == "three_channel"
        io.write(":DIGitize CHANnel1,CHANnel2,CHANnel3" if three else ":DIGitize CHANnel1,CHANnel2")
        io.write(":TRIGger:SWEep NORMal")

        t1, v1, pre1, clip1 = self.read_channel(1)
        _, v2, _, clip2 = self.read_channel(2)
        v3: list[float] = []
        clip3 = 0
        if three:
            _, v3, _, clip3 = self.read_channel(3)
        if not v1:
            return {"status": "empty"}

        v1_mean = sum(v1) / len(v1)
        v1_sd = math.sqrt(sum((x - v1_mean) ** 2 for x in v1) / max(1, len(v1) - 1))
        extra: dict = {}
        if three:
            v3_mean = sum(v3) / len(v3)
            v_sut = v1_mean
            i_ma = ((v3_mean - v1_mean) - self.shunt_offset_v) / self.shunt_ohm * 1000.0
            extra["v_ch3_idle_mean_v"] = round(v3_mean, 5)
            extra["v_supply_idle_v"] = round(v3_mean, 4)
        elif self.mode == "highside_vdrop":
            v_sut = v1_mean
            i_ma = ((self.vdd_v - v1_mean) - self.shunt_offset_v) / self.shunt_ohm * 1000.0
        elif self.mode == "diff":
            v2_mean = sum(v2) / len(v2)
            v_sut = v2_mean
            i_ma = ((v1_mean - v2_mean) - self.shunt_offset_v) / self.shunt_ohm * 1000.0
        else:
            v_drop = (v1_mean - self.shunt_offset_v) / self.shunt_gain
            v_sut = self.vdd_v - v_drop
            i_ma = (v_drop / self.shunt_ohm) * 1000.0
        return {
            "instrument": self.idn or "Keysight InfiniiVision",
            "mode": self.mode,
            "duration_s": duration_s,
            "n_samples": len(v1),
            "sample_rate_hz": round(1.0 / pre1.x_increment, 1) if pre1.x_increment > 0 else None,
            "v_ch1_idle_mean_v": round(v1_mean, 5),
            "v_ch1_idle_sd_v": round(v1_sd, 5),
            "v_sut_idle_v": round(v_sut, 4),
            "current_ma_idle_mean": round(i_ma, 3),
            "power_mw_idle_mean": round(v_sut * i_ma, 3),
            "osc_clipped_samples": clip1 + (clip2 if self.mode == "diff" else 0) + clip3,
            **extra,
        }

    def fetch_and_integrate(
        self,
        *,
        window_ms: float | None = None,
        t_start_s: float | None = None,
        csv_out: str | None = None,
        meta: dict | None = None,
    ) -> dict:
        """Download CH1/CH2(/CH3) after acquisition, integrate energy, and optionally save CSV."""
        t1, v1, pre1, clip1 = self.read_channel(1)
        _, v2, _, clip2 = self.read_channel(2)
        v3: list[float] | None = None
        clip3 = 0
        if self.mode == "three_channel":
            _, v3, _, clip3 = self.read_channel(3)

        if self.mode == "three_channel":
            assert v3 is not None
            metrics = integrate_energy_three_channel(
                t1,
                v1,
                v2,
                v3,
                self.shunt_ohm,
                trig_threshold_v=self.trig_level_v,
                shunt_offset_v=self.shunt_offset_v,
            )
            metrics["t_osc_ms"] = metrics["window_ms"]
            clipped = clip1 + clip3
        elif self.mode == "highside_vdrop":
            metrics = integrate_energy_highside_vdrop(
                t1,
                v1,
                v2,
                self.shunt_ohm,
                self.vdd_v,
                trig_threshold_v=self.trig_level_v,
                shunt_offset_v=self.shunt_offset_v,
            )
            metrics["t_osc_ms"] = metrics["window_ms"]
            clipped = clip1
        elif self.mode == "shunt_trigger":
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
            clipped = clip1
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
            metrics["id_ref_ms"] = None
            clipped = clip1 + clip2

        metrics["shunt_ohm"] = self.shunt_ohm
        metrics["osc_mode"] = self.mode
        metrics["osc_sample_rate_hz"] = round(1.0 / pre1.x_increment, 1) if pre1.x_increment > 0 else None
        metrics["osc_clipped_samples"] = clipped

        if csv_out:
            full_meta = {
                "instrument": self.idn or "Keysight InfiniiVision",
                "mode": self.mode,
                "shunt_ohm": self.shunt_ohm,
                "vdd_v": self.vdd_v,
                "x_increment_s": pre1.x_increment,
                "clipped_samples": clipped,
                **(meta or {}),
            }
            save_osc_csv(csv_out, t1, v1, v2, full_meta, ch3=v3)
        return metrics


def expected_duration_ms(
    alg: str,
    cmd: str,
    opt: str = "-O3",
    variant: str = "ref",
    clock_mhz: float = 20.0,
) -> float:
    opt_norm = opt if opt.startswith("-") else f"-{opt}"
    base = EXPECTED_OP_MS.get((alg, variant, cmd))
    if base is None:
        base = EXPECTED_OP_MS.get((alg, "ref", cmd), 1000.0)
    if opt_norm == "-O0":
        base *= 3.0
    clk_scale = 20.0 / clock_mhz if clock_mhz > 0 else 1.0
    return base * clk_scale


ID_PULSES_BY_OP = {"keygen": 1, "encaps": 2, "decaps": 3, "msgcrypt": 4}


def inspect_osc_csv(path: str, threshold: float = 2.5) -> dict:
    """Diagnose trigger placement in a saved osc_*.csv (columns t_s,ch1_v,ch2_v[,ch3_v]).

    With TIMebase reference LEFT / position 0 the first PA0 rising edge (first ID pulse)
    must sit at t = 0. Reports where it actually is, how many ID pulses were seen versus
    the number the firmware emits for that operation, and the idle margin after the window.
    """
    meta: dict[str, str] = {}
    t: list[float] = []
    ch2: list[float] = []
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            if line.startswith("#"):
                for kv in line[1:].split(","):
                    if "=" in kv:
                        k, v = kv.split("=", 1)
                        meta[k.strip()] = v.strip()
            elif line.startswith("t_s"):
                continue
            else:
                parts = line.split(",")
                t.append(float(parts[0]))
                ch2.append(float(parts[2]))
    pulses = find_pulses(t, ch2, threshold)
    dt = (t[-1] - t[0]) / (len(t) - 1) if len(t) > 1 else math.nan
    found = detect_window_and_id_ref(t, ch2, threshold)
    expected_ids = ID_PULSES_BY_OP.get(meta.get("op", ""))
    n_id = sum(1 for a, b in pulses if 1.5 <= (b - a) * 1000.0 <= 6.0)
    return {
        "file": os.path.basename(path),
        "op": meta.get("op"),
        "capture_ms": round((t[-1] - t[0]) * 1000.0, 3),
        "sample_dt_us": round(dt * 1e6, 3),
        "pretrigger_ms": round(-t[0] * 1000.0, 3) if t else None,
        "first_rise_ms": round((pulses[0][0] - t[0]) * 1000.0, 4) if pulses else None,
        "pulses_seen": len(pulses),
        "id_pulses_seen": n_id,
        "id_pulses_expected": expected_ids,
        "window_start_ms": round((found[0] - t[0]) * 1000.0, 4) if found else None,
        "window_end_ms": round((found[1] - t[0]) * 1000.0, 4) if found else None,
        "tail_margin_ms": round((t[-1] - found[1]) * 1000.0, 3) if found else None,
        "starts_high": bool(ch2 and ch2[0] >= threshold),
    }


# Backward-compatible name used by earlier scripts.
KeysightDSOX1102G = KeysightInfiniiVision


def main() -> int:
    ap = argparse.ArgumentParser(description="Keysight InfiniiVision (MSOX3014T / DSOX1102G) connectivity check")
    ap.add_argument("--device", default="/dev/usbtmc0", help="Linux USBTMC device path (default: /dev/usbtmc0)")
    ap.add_argument("--check", action="store_true", help="Query *IDN? and exit")
    ap.add_argument("--inspect", nargs="+", metavar="CSV", help="Diagnose trigger placement in saved osc_*.csv files")
    ap.add_argument(
        "--offset",
        action="store_true",
        help="Measure CH3-CH1 offset with BOTH probe tips on the same node (S+); prints osc_shunt_offset",
    )
    ap.add_argument("--probe", type=float, default=10.0, help="Probe attenuation for --offset (default: 10.0)")
    ap.add_argument("--vscale", type=float, default=0.10, help="CH1/CH3 V/div for --offset (default: 0.10)")
    ap.add_argument("--vdd", type=float, default=5.30, help="Nominal S+ for --offset window centering (default: 5.30)")
    args = ap.parse_args()

    if args.inspect:
        for path in args.inspect:
            print(inspect_osc_csv(path))
        return 0

    if args.offset:
        scope = KeysightInfiniiVision(
            device=args.device, mode="three_channel", probe_attenuation=args.probe, v_scale_v=args.vscale, vdd_v=args.vdd
        )
        try:
            print(f"[OSC] Connected: {scope.connect()}")
            scope.configure()
            samples = []
            for _ in range(5):
                b = scope.capture_baseline_idle(duration_s=0.05)
                samples.append(b["v_ch3_idle_mean_v"] - b["v_ch1_idle_mean_v"])
                clip = b.get("osc_clipped_samples", 0)
            off = sum(samples) / len(samples)
            print(f"[OSC] CH1 mean={b['v_ch1_idle_mean_v']} V | CH3 mean={b['v_ch3_idle_mean_v']} V | clipped={clip}")
            print(f"[OSC] CH3-CH1 per capture (mV): {', '.join(f'{x * 1000:.2f}' for x in samples)}")
            print(f"[OSC] osc_shunt_offset={off:.5f}  (= {off / 10.0 * 1000:.2f} mA error at 10 Ohm if left uncorrected)")
            if clip:
                print("[OSC] WARNING: clipping; check vdd_v / probes before trusting this offset", file=sys.stderr)
            return 0
        except OSError as exc:
            print(f"[OSC] ERROR: {exc}", file=sys.stderr)
            return 1
        finally:
            scope.close()

    scope = KeysightInfiniiVision(device=args.device)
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
