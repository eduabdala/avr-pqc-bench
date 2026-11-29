"""AVR firmware build, Flash footprint inspection, and UPDI flashing helpers."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import time

from bench import FIRMWARE_DIR

FLASH_TOTAL_B = 49152  # ATmega4809: 48 KiB


def build_error_reason(log: str) -> str:
    """Summarize compiler/linker failure into a single diagnostic line."""
    for line in (l.strip() for l in log.splitlines()):
        m = re.search(r"region [`']?text'? overflowed by (\d+) bytes", line)
        if m:
            return f"flash_overflow: exceeds Flash by {m.group(1)} B"
    for line in (l.strip() for l in log.splitlines()):
        if "error:" in line:
            return "compile_error: " + line.split("error:", 1)[1].strip()[:200]
    return "build_error"


def build_firmware(
    alg: str,
    variant: str,
    opt: str,
    clock_mhz: float,
    exp_dir: str,
) -> tuple[bool, str]:
    """Compile firmware for a factor combination and copy its .hex into exp_dir/bin/."""
    fcpu = f"{int(clock_mhz * 1e6)}UL"
    opt_flag = opt if opt.startswith("-") else f"-{opt}"
    cmd = [
        "make",
        "-C",
        str(FIRMWARE_DIR),
        "clean",
        "all",
        "size",
        f"ALG={alg}",
        f"VARIANT={variant}",
        f"OPT={opt_flag}",
        f"F_CPU={fcpu}",
    ]
    print(f">> [BUILD] ALG={alg} VARIANT={variant} OPT={opt_flag} F_CPU={fcpu}")
    res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if res.returncode != 0:
        print(f"!! Build failed:\n{res.stderr}", file=sys.stderr)
        return False, build_error_reason(res.stdout + "\n" + res.stderr)

    hex_src = FIRMWARE_DIR / "build" / f"firmware-{alg}-{variant}.hex"
    clk_label = int(clock_mhz) if float(clock_mhz).is_integer() else clock_mhz
    hex_dst = os.path.join(
        exp_dir,
        "bin",
        f"firmware-{alg}-{variant}-{clk_label}MHz-{opt_flag.lstrip('-')}.hex",
    )
    if hex_src.is_file():
        shutil.copyfile(hex_src, hex_dst)
    return True, hex_dst


def hex_flash_bytes(hex_path: str) -> int:
    """Return total program bytes (.text + .data) from Intel HEX data records."""
    flash_b = 0
    with open(hex_path, encoding="ascii") as fh:
        for line in fh:
            if line.startswith(":") and line[7:9] == "00":
                flash_b += int(line[1:3], 16)
    return flash_b


def flash_firmware(hex_path: str, port: str = "/dev/ttyACM0", max_retries: int = 3) -> bool:
    """Flash ATmega4809 via jtag2updi using the Nano Every 1200-baud touch."""
    print(f">> [FLASH] Programming {hex_path} -> {port} (avrdude jtag2updi)")
    for attempt in range(1, max_retries + 1):
        time.sleep(0.5)
        subprocess.run(f"stty -F {port} 1200 hupcl && sleep 0.5", shell=True)
        cmd = [
            "avrdude",
            "-c",
            "jtag2updi",
            "-p",
            "atmega4809",
            "-P",
            port,
            "-b",
            "115200",
            "-e",
            "-D",
            "-U",
            "fuse2:w:0x02:m",
            "-U",
            f"flash:w:{hex_path}:i",
        ]
        try:
            res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=60)
            if res.returncode == 0:
                print(f">> [FLASH] Success on attempt {attempt}.")
                time.sleep(1.0)
                return True
            print(f"!! Flash attempt {attempt} failed: {res.stderr.strip()}", file=sys.stderr)
        except subprocess.TimeoutExpired:
            print(f"!! Flash attempt {attempt} timed out after 60s", file=sys.stderr)
        time.sleep(1.0)
    return False
