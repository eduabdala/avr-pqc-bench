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
SRAM_TOTAL_B = 6144    # ATmega4809: 6 KiB


def query_tool_version(cmd: list[str]) -> str | None:
    """Return the version line of a CLI tool (preferring lines mentioning 'version')."""
    try:
        res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=5)
        lines = [line.strip() for line in res.stdout.splitlines() if line.strip()]
        for line in lines:
            if "version" in line.lower() and not line.lower().startswith("usage:"):
                return line
        if lines:
            return lines[0]
    except (OSError, subprocess.SubprocessError):
        pass
    return None


def parse_avr_size(output: str) -> dict[str, int | None]:
    """Extract (.text, .data, .bss, flash_b, static_sram_b) from `avr-size` output."""
    text_b = data_b = bss_b = None
    # Match either Berkeley format (`text data bss dec hex`) or AVR -C summary (`Program: N bytes`, `Data: M bytes`).
    for line in output.splitlines():
        m_berk = re.match(r"^\s*(\d+)\s+(\d+)\s+(\d+)\s+\d+\s+[0-9a-fA-F]+\s+\S+", line)
        if m_berk:
            text_b, data_b, bss_b = int(m_berk.group(1)), int(m_berk.group(2)), int(m_berk.group(3))
            break
    m_prog = re.search(r"Program:\s+(\d+)\s+bytes", output)
    m_data = re.search(r"Data:\s+(\d+)\s+bytes", output)
    flash_b = int(m_prog.group(1)) if m_prog else ((text_b + data_b) if (text_b is not None and data_b is not None) else None)
    sram_b = int(m_data.group(1)) if m_data else ((data_b + bss_b) if (data_b is not None and bss_b is not None) else None)
    return {
        "text_b": text_b,
        "data_b": data_b,
        "bss_b": bss_b,
        "flash_b": flash_b,
        "static_sram_b": sram_b,
    }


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
) -> tuple[bool, str, dict]:
    """Compile firmware for a factor combination and copy .hex, .elf, and .map into exp_dir/bin/."""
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
        return False, build_error_reason(res.stdout + "\n" + res.stderr), {}

    clk_label = int(clock_mhz) if float(clock_mhz).is_integer() else clock_mhz
    stem = f"firmware-{alg}-{variant}-{clk_label}MHz-{opt_flag.lstrip('-')}"
    bin_dir = os.path.join(exp_dir, "bin")
    os.makedirs(bin_dir, exist_ok=True)
    hex_dst = os.path.join(bin_dir, f"{stem}.hex")
    for ext in ("hex", "elf", "map"):
        src_file = FIRMWARE_DIR / "build" / f"firmware-{alg}-{variant}.{ext}"
        if src_file.is_file():
            shutil.copyfile(src_file, os.path.join(bin_dir, f"{stem}.{ext}"))

    sizes = parse_avr_size(res.stdout)
    if sizes["flash_b"] is None and os.path.isfile(hex_dst):
        sizes["flash_b"] = hex_flash_bytes(hex_dst)
    return True, hex_dst, sizes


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
