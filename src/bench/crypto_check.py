"""Host-side cryptographic verification helpers (secp256r1 ECDH & stream XOR)."""

from __future__ import annotations

import sys

# NIST P-256 (secp256r1) curve parameters for independent host verification of micro-ecc.
P256_P = 2**256 - 2**224 + 2**192 + 2**96 - 1
P256_N = 0xFFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551
P256_B = 0x5AC635D8AA3A93E7B3EBBD55769886BC651D06B0CC53B0F63BCE3C3E27D2604B
P256_G = (
    0x6B17D1F2E12C4247F8BCE6E563A440F277037D812DEB33A0F4A13945D898C296,
    0x4FE342E2FE1A7F9B8EE7EB4A7C0F9E162BCE33576B315ECECBB6406837BF51F5,
)


def _p256_add(a: tuple[int, int] | None, b: tuple[int, int] | None) -> tuple[int, int] | None:
    if a is None:
        return b
    if b is None:
        return a
    if a[0] == b[0] and (a[1] + b[1]) % P256_P == 0:
        return None
    if a == b:
        lam = (3 * a[0] * a[0] - 3) * pow(2 * a[1], -1, P256_P)
    else:
        lam = (b[1] - a[1]) * pow(b[0] - a[0], -1, P256_P)
    x = (lam * lam - a[0] - b[0]) % P256_P
    return x, (lam * (a[0] - x) - a[1]) % P256_P


def p256_mul(k: int, pt: tuple[int, int]) -> tuple[int, int] | None:
    acc: tuple[int, int] | None = None
    for bit in bin(k)[2:]:
        acc = _p256_add(acc, acc)
        if bit == "1":
            acc = _p256_add(acc, pt)
    return acc


def p256_point(raw: bytes) -> tuple[int, int] | None:
    """Decode big-endian X||Y (micro-ecc format), returning None if off-curve."""
    if len(raw) != 64:
        return None
    x, y = int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big")
    if x >= P256_P or y >= P256_P or (y * y - (x * x * x - 3 * x + P256_B)) % P256_P:
        return None
    return x, y


def p256_bytes(pt: tuple[int, int]) -> bytes:
    return pt[0].to_bytes(32, "big") + pt[1].to_bytes(32, "big")


def ecdh_priv_from_seed(seed: bytes | None) -> int | None:
    """Recover micro-ecc private scalar from the first 32 bytes of the injected seed."""
    if not seed:
        return None
    d = int.from_bytes(seed[:32], "little")
    return d if 0 < d < P256_N else None


def verify_ecdh_step(
    cmd: str,
    payload: bytes,
    seed: bytes | None,
    state: dict,
    ct_len: int,
    ss_len: int,
) -> bool | None:
    """Cross-check board ECDH output against host-computed P-256 arithmetic.

    K: pk == d*G | E: ct == e*G and ss == x(e*pk) | D: ss == x(d*ct).
    Returns None when unverifiable (missing seed or out-of-range private scalar).
    """
    ecdh_ok: bool | None = None
    if cmd == "K":
        d = ecdh_priv_from_seed(seed)
        state["ecdh_d"] = d
        state["ecdh_pk"] = p256_point(payload[:64])
        if d is not None:
            expected = p256_mul(d, P256_G)
            ecdh_ok = expected is not None and payload[:64] == p256_bytes(expected)
    elif cmd == "E" and len(payload) >= ct_len + ss_len:
        e = ecdh_priv_from_seed(seed)
        pk_pt = state.get("ecdh_pk")
        if e is not None and pk_pt is not None:
            ct_pt = p256_mul(e, P256_G)
            ss_pt = p256_mul(e, pk_pt)
            ct_ok = ct_pt is not None and payload[:64] == p256_bytes(ct_pt)
            ss_ok = ss_pt is not None and payload[64:96] == ss_pt[0].to_bytes(32, "big")
            ecdh_ok = ct_ok and ss_ok
            if not ecdh_ok:
                print(
                    f"[ERROR] ECDH Encaps mismatch: ct={'OK' if ct_ok else 'DIFF'}, "
                    f"ss={'OK' if ss_ok else 'DIFF'} vs host reference",
                    file=sys.stderr,
                )
        state["ecdh_ct"] = p256_point(payload[:64])
    elif cmd == "D" and len(payload) == ss_len:
        d, ct_pt = state.get("ecdh_d"), state.get("ecdh_ct")
        if d is not None and ct_pt is not None:
            ss_pt = p256_mul(d, ct_pt)
            ecdh_ok = ss_pt is not None and payload == ss_pt[0].to_bytes(32, "big")

    if ecdh_ok is False and cmd != "E":
        print(f"[ERROR] ECDH {cmd}: board output diverges from host reference", file=sys.stderr)
    return ecdh_ok


def stream_xor(data: bytes, key: bytes) -> bytes:
    """Apply the same shared-secret keystream used by the firmware's M command."""
    out = bytearray(len(data))
    for i, b in enumerate(data):
        k = key[i % len(key)] ^ ((i * 0x9E + 0x37) & 0xFF)
        out[i] = b ^ k
    return bytes(out)
