"""POSIX UART serial transport and ATmega4809 KEM command protocol."""

from __future__ import annotations

import datetime
import fcntl
import os
import select
import struct
import sys
import termios
import time

from bench.crypto_check import stream_xor, verify_ecdh_step

BAUD_MAP = {
    9600: termios.B9600,
    19200: termios.B19200,
    38400: termios.B38400,
    57600: termios.B57600,
    115200: termios.B115200,
}

OP_NAMES = {
    "K": "KeyGen",
    "E": "Encaps",
    "D": "Decaps",
    "M": "MsgCrypt",
    "P": "Ping",
}

# seed_bytes matches RNG_POOL_SIZE in firmware (main.c).
ALG_PARAMS = {
    "kyber512": {"ct_bytes": 768, "ss_bytes": 32, "pk_bytes": 800, "seed_bytes": 64},
    "ctru-light": {"ct_bytes": 512, "ss_bytes": 16, "pk_bytes": 640, "seed_bytes": 128},
    "ecdh": {"ct_bytes": 64, "ss_bytes": 32, "pk_bytes": 64, "seed_bytes": 64},
}


def open_serial(port: str, baud: int) -> int:
    """Open serial port in raw mode and initialize the Nano Every SAMD11 USB-UART bridge."""
    if baud not in BAUD_MAP:
        raise ValueError(f"Unsupported baud rate: {baud}")
    fd = os.open(port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    attrs = termios.tcgetattr(fd)
    needs_bridge_init = bool(attrs[2] & termios.HUPCL) or (attrs[4] != BAUD_MAP[baud])

    attrs[0] = 0
    attrs[1] = 0
    attrs[2] = (attrs[2] & ~termios.HUPCL) | termios.CS8 | termios.CREAD | termios.CLOCAL
    attrs[3] = 0
    if needs_bridge_init:
        attrs[4] = termios.B9600
        attrs[5] = termios.B9600
        termios.tcsetattr(fd, termios.TCSANOW, attrs)
    attrs[4] = BAUD_MAP[baud]
    attrs[5] = BAUD_MAP[baud]
    termios.tcsetattr(fd, termios.TCSANOW, attrs)

    try:
        status = struct.unpack("I", fcntl.ioctl(fd, termios.TIOCMGET, struct.pack("I", 0)))[0]
        if not (status & termios.TIOCM_DTR):
            needs_bridge_init = True
        bits = struct.pack("I", termios.TIOCM_DTR | termios.TIOCM_RTS)
        fcntl.ioctl(fd, termios.TIOCMBIS, bits)
    except OSError:
        pass

    if needs_bridge_init:
        time.sleep(0.75)
    termios.tcflush(fd, termios.TCIOFLUSH)
    return fd


def send_seed(fd: int, timeout: float, n: int) -> bytes | None:
    """Inject n random bytes into the board's RNG pool ('S' command, outside timing window)."""
    seed = os.urandom(n)
    termios.tcflush(fd, termios.TCIFLUSH)
    os.write(fd, b"S" + seed)
    expected = b"s\r\nDONE S\r\n"
    buf = b""
    deadline = time.perf_counter() + min(timeout, 2.0)
    while not buf.endswith(expected):
        rem = deadline - time.perf_counter()
        if rem <= 0:
            return None
        r, _, _ = select.select([fd], [], [], rem)
        if not r:
            return None
        buf += os.read(fd, 256)
    return seed


def read_mcu_temp_c(fd: int, timeout: float = 0.5) -> float | None:
    """Query calibrated ATmega4809 die temperature via 'T' (gracefully None on older firmware)."""
    termios.tcflush(fd, termios.TCIFLUSH)
    os.write(fd, b"T")
    trailer = b"\r\nDONE T\r\n"
    buf = b""
    deadline = time.perf_counter() + min(timeout, 0.5)
    while not buf.endswith(trailer):
        rem = deadline - time.perf_counter()
        if rem <= 0:
            return None
        r, _, _ = select.select([fd], [], [], rem)
        if not r:
            return None
        buf += os.read(fd, 64)
        if buf.startswith(b"?"):
            return None
    if len(buf) < 3 + len(trailer) or buf[0:1] != b"t":
        return None
    raw_x10 = struct.unpack(">h", buf[1:3])[0]
    return round(raw_x10 / 10.0, 1)


def run_single_cmd(
    fd: int,
    cmd: str,
    port: str,
    baud: int,
    timeout: float,
    state: dict,
    msg_text: str,
    alg: str = "kyber512",
) -> dict | None:
    """Send one command (K/E/D/M/P) to the board, validate the response, and return telemetry."""
    termios.tcflush(fd, termios.TCIFLUSH)
    t0 = time.perf_counter()
    alg_info = ALG_PARAMS.get(alg, ALG_PARAMS["kyber512"])
    seed = None
    ct_msg = b""

    if cmd == "M":
        key = state.get("ss_enc") or state.get("ss_dec")
        if not key:
            print("Warning: no session shared secret; running K -> E -> D automatically before M...")
            for pre_cmd in ("K", "E", "D"):
                res = run_single_cmd(fd, pre_cmd, port, baud, timeout, state, msg_text, alg=alg)
                if res is None:
                    return None
            key = state.get("ss_enc") or state.get("ss_dec")

        pt_bytes = msg_text.encode("utf-8")[:64]
        ct_msg = stream_xor(pt_bytes, key)
        t0 = time.perf_counter()
        os.write(fd, b"M" + bytes([len(ct_msg)]) + ct_msg)
    else:
        if cmd in ("K", "E", "D"):
            seed = send_seed(fd, timeout, alg_info["seed_bytes"])
            if seed is None:
                print(
                    "Warning: board did not confirm seed (older firmware?). Continuing with local entropy.",
                    file=sys.stderr,
                )
        t0 = time.perf_counter()
        os.write(fd, cmd.encode("ascii"))

    # 1. Wait for first non-null response byte ('k', 'e', 'd', 'm', 'P', or '?').
    buf = b""
    deadline = t0 + timeout
    while not buf:
        rem = deadline - time.perf_counter()
        if rem <= 0:
            print(f"Timeout ({timeout}s) waiting for '{cmd}' on {port}.", file=sys.stderr)
            return None
        r, _, _ = select.select([fd], [], [], rem)
        if not r:
            print(f"Timeout ({timeout}s) waiting for '{cmd}' on {port}.", file=sys.stderr)
            return None
        chunk = os.read(fd, 4096)
        buf = chunk.lstrip(b"\x00")

    t_exec = time.perf_counter() - t0

    # 2. Drain payload until the DONE trailer (SAMD11 bridge may pause >50 ms mid-payload).
    trailer = f"\r\nDONE {cmd}\r\n".encode("ascii")
    while True:
        if cmd in ("K", "E", "D", "M") and buf.endswith(trailer):
            break
        idle = 1.0 if cmd in ("K", "E", "D", "M") else 0.05
        rem = deadline - time.perf_counter()
        r, _, _ = select.select([fd], [], [], max(0.0, min(idle, rem)))
        if not r:
            break
        chunk = os.read(fd, 4096)
        if not chunk:
            break
        buf += chunk

    t_total = time.perf_counter() - t0

    if cmd == "P":
        msg = buf.decode("ascii", errors="replace").strip()
        print(f"PING response: {msg}")
        return {"cmd": "P", "t_exec_ms": t_exec * 1000.0, "t_total_ms": t_total * 1000.0}

    ack = chr(buf[0]) if buf else "?"
    if ack == "?" or len(buf) < 4:
        print(f"Unexpected response ({len(buf)} bytes): {buf!r}", file=sys.stderr)
        return None

    # Header: ack byte, peak stack (u16 big-endian), return code (i8, 0 = OK).
    stack_peak = (buf[1] << 8) | buf[2]
    kem_rc = struct.unpack("b", buf[3:4])[0]
    payload = buf[4:]
    done_msg = None
    if payload.endswith(trailer):
        done_msg = f"DONE {cmd}"
        payload = payload[: -len(trailer)]

    sram_total = 6144
    sram_headroom = (sram_total - stack_peak) / sram_total * 100.0
    op_name = OP_NAMES[cmd]

    print(f"Operation      : {cmd} ({op_name}) | {port} @ {baud} bps | ACK='{ack}'")
    print(f"UART latency   : {t_exec * 1000:.2f} ms (total {t_total * 1000:.2f} ms, {len(payload)} B)")
    print(f"Stack peak     : {stack_peak} B / {sram_total} B ({sram_headroom:.1f}% free)")
    if kem_rc != 0:
        print(f"[ERROR] Crypto function returned {kem_rc} (recorded in kem_rc)", file=sys.stderr)

    if cmd == "K":
        state.pop("ss_enc", None)
        state.pop("ss_dec", None)

    ct_len = alg_info["ct_bytes"]
    ss_len = alg_info["ss_bytes"]
    kem_val: bool | None = None
    msg_val: bool | None = None

    if cmd == "E" and len(payload) >= ct_len + ss_len:
        state["ss_enc"] = payload[ct_len : ct_len + ss_len]
    elif cmd == "E":
        state.pop("ss_enc", None)
        print(
            f"[ERROR] Incomplete Encaps payload: {len(payload)} B (expected {ct_len + ss_len} B)",
            file=sys.stderr,
        )
    elif cmd == "D" and len(payload) == ss_len:
        state["ss_dec"] = payload
        if "ss_enc" in state:
            kem_val = bool(state["ss_enc"] == payload)
            print(f"KEM validation : {'OK' if kem_val else 'MISMATCH'}")
    elif cmd == "M":
        dec_text = payload.decode("utf-8", errors="replace")
        msg_val = bool(dec_text == msg_text)
        print(f"Msg validation : {'OK' if msg_val else 'FAIL'} ({len(ct_msg)} B)")

    ecdh_ok = (
        verify_ecdh_step(cmd, payload, seed, state, ct_len, ss_len) if alg == "ecdh" else None
    )

    expected_payload = {
        "K": alg_info["pk_bytes"],
        "E": ct_len + ss_len,
        "D": ss_len,
        "M": len(ct_msg),
    }.get(cmd)
    payload_ok = expected_payload is None or len(payload) == expected_payload
    if not done_msg or not payload_ok:
        status = "TRUNCATED"
        print(
            f"[ERROR] Incomplete UART frame for {cmd}: {len(payload)} B "
            f"(expected {expected_payload} B, done={bool(done_msg)})",
            file=sys.stderr,
        )
    elif kem_rc != 0 or kem_val is False or msg_val is False or ecdh_ok is False:
        status = "CRYPTO_FAIL"
    else:
        status = "OK"

    return {
        "timestamp": datetime.datetime.now().isoformat(),
        "cmd": cmd,
        "op_name": op_name,
        "ack": ack,
        "t_exec_ms": round(t_exec * 1000.0, 3),
        "t_total_ms": round(t_total * 1000.0, 3),
        "stack_peak": stack_peak,
        "sram_total": sram_total,
        "sram_headroom": round(sram_headroom, 2),
        "payload_bytes": len(payload),
        "kem_validated": kem_val,
        "msg_validated": msg_val,
        "kem_rc": kem_rc,
        "ecdh_host_check": ecdh_ok,
        "rng_seed": seed.hex() if seed else None,
        "status": status,
    }
