"""Logic analyzer capture (sigrok-cli), pulse decoding, and compact CSV export."""

from __future__ import annotations

import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time

OP_LABELS = {
    1: "K (KeyGen)",
    2: "E (Encaps)",
    3: "D (Decaps)",
    4: "M (MsgCrypt)",
}


class SigrokLogicAnalyzer:
    """Continuous binary capture via sigrok-cli (1 byte per sample, bit n = channel Dn)."""

    def __init__(self, samplerate: int = 100000, driver: str = "fx2lafw"):
        self.samplerate = samplerate
        self.driver = driver
        self._proc: subprocess.Popen | None = None
        self._path: str | None = None

    def start(self) -> bool:
        exe = shutil.which("sigrok-cli")
        if not exe:
            print("[LA] sigrok-cli not found in PATH (enter `nix develop ./src`).", file=sys.stderr)
            return False
        fd, self._path = tempfile.mkstemp(prefix="la_", suffix=".bin")
        os.close(fd)
        cmd = [
            exe,
            "-d",
            self.driver,
            "--config",
            f"samplerate={self.samplerate}",
            "--continuous",
            "-O",
            "binary",
            "-o",
            self._path,
        ]
        self._proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        # Ready once the output file starts growing (first firmware upload takes ~2 s).
        deadline = time.perf_counter() + 6.0
        while time.perf_counter() < deadline:
            if self._proc.poll() is not None:
                err = self._proc.stderr.read().decode(errors="replace").strip() if self._proc.stderr else ""
                print(f"[LA] sigrok-cli exited early: {err}", file=sys.stderr)
                self._cleanup()
                return False
            if os.path.getsize(self._path) > 0:
                return True
            time.sleep(0.05)
        print("[LA] sigrok-cli did not start sampling within 6 s.", file=sys.stderr)
        self.stop()
        return False

    def stop(self) -> bytes:
        if self._proc and self._proc.poll() is None:
            self._proc.send_signal(signal.SIGINT)
            try:
                self._proc.wait(timeout=5.0)
            except subprocess.TimeoutExpired:
                self._proc.kill()
                self._proc.wait()
        data = b""
        if self._path and os.path.exists(self._path):
            with open(self._path, "rb") as f:
                data = f.read()
        self._cleanup()
        return data

    def _cleanup(self) -> None:
        if self._path and os.path.exists(self._path):
            os.remove(self._path)
        self._path = None
        self._proc = None


def decode_la_pulses(raw_bytes: bytes, samplerate: int) -> tuple[int, list[dict]]:
    """Detect the active channel (D0..D7) and decode ID pulses + measurement windows."""
    if not raw_bytes:
        return 0, []

    active_ch = 0
    best_edges = 0
    mv = memoryview(raw_bytes)
    step = max(1, len(mv) // 50000)
    for ch in range(8):
        mask = 1 << ch
        edges = 0
        prev = mv[0] & mask
        for i in range(1, len(mv), step):
            cur = mv[i] & mask
            if cur != prev:
                edges += 1
                prev = cur
        if edges > best_edges:
            best_edges = edges
            active_ch = ch

    mask = 1 << active_ch
    pulses: list[tuple[float, float]] = []
    in_high = False
    start_idx = 0
    for idx, b in enumerate(mv):
        high = bool(b & mask)
        if high and not in_high:
            in_high = True
            start_idx = idx
        elif not high and in_high:
            in_high = False
            t_start = start_idx / samplerate
            dur_ms = (idx - start_idx) * 1000.0 / samplerate
            pulses.append((t_start, dur_ms))

    # Short pulses (~3 ms) identify the operation; the next pulse (>= 0.01 ms) is the window.
    events: list[dict] = []
    id_count = 0
    for t_start, dur_ms in pulses:
        if 2.0 <= dur_ms <= 5.5:
            id_count += 1
        elif id_count > 0 and dur_ms >= 0.01:
            events.append(
                {
                    "id_pulses": id_count,
                    "op": OP_LABELS.get(id_count, f"Window ({id_count}p)"),
                    "t_start_s": t_start,
                    "width_ms": dur_ms,
                }
            )
            id_count = 0
    return active_ch, events


def save_la_csv(path: str, raw_bytes: bytes, samplerate: int, active_ch: int) -> None:
    """Save logic analyzer trace as compact CSV (all edges + periodic 1 ms samples)."""
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    mask = 1 << active_ch
    stride = max(1, samplerate // 1000)
    with open(path, "w") as f:
        f.write(f"# samplerate_hz={samplerate}, active_channel=D{active_ch}, total_samples={len(raw_bytes)}\n")
        f.write(f"sample_idx,t_s,D{active_ch},raw_byte_hex\n")
        prev = None
        for idx, b in enumerate(raw_bytes):
            val = 1 if (b & mask) else 0
            if val != prev or (idx % stride == 0):
                t_s = idx / samplerate
                f.write(f"{idx},{t_s:.6f},{val},{b:02x}\n")
                prev = val
