#!/usr/bin/env python3
"""plot_energy.py — Generate energy consumption SVG charts and a self-contained HTML report
from the latest complete bench experiments with oscilloscope energy data.

Outputs:
  - data/results/figures/energia/*.svg
  - analysis/energia.html
"""

from __future__ import annotations

import csv
import html
import math
import statistics
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXP_DIR = ROOT / "data" / "experiments"
FIG_DIR = ROOT / "data" / "results" / "figures" / "energia"
HTML_OUT = ROOT / "analysis" / "energia.html"

EXPERIMENTS = [
    {
        "id": "exp_20261204_085810_final_safe_msox3014t_20mhz_8871",
        "short": "8871 (Final)",
        "label": "exp_20261204_085810 (Final, 33/36 blocos)",
        "phase": "final",
        "blocks": "33 / 36",
    },
    {
        "id": "exp_20261204_142208_pilot_safe_msox3014t_20mhz_1170",
        "short": "1170 (Pilot)",
        "label": "exp_20261204_142208 (Pilot, 25/36 blocos)",
        "phase": "pilot",
        "blocks": "25 / 36",
    },
]

ALG_LABELS = {
    "ctru-light": "CTRU-Light",
    "kyber512": "Kyber512",
    "ecdh": "ECDH (X25519)",
}

ALG_COLORS = {
    "ctru-light": "#0f766e",
    "kyber512": "#2563eb",
    "ecdh": "#d97706",
}

CFG_COLORS = {
    ("asm", "-O3"): "#0f766e",
    ("asm", "-Os"): "#14b8a6",
    ("ref", "-O3"): "#1d4ed8",
    ("ref", "-Os"): "#60a5fa",
}

OPS_KEM = ["keygen", "encaps", "decaps"]
ALGS = ["ctru-light", "kyber512", "ecdh"]
VARIANTS = ["asm", "ref"]
OPTS = ["-O3", "-Os"]


def t_crit_95(n: int) -> float:
    """Approximate two-tailed 95% t-critical value for df = n - 1."""
    if n <= 1:
        return 0.0
    table = {
        1: 12.706, 2: 4.303, 3: 3.182, 4: 2.776, 5: 2.571,
        6: 2.447, 7: 2.365, 8: 2.306, 9: 2.262, 10: 2.228,
        15: 2.131, 19: 2.093, 20: 2.086, 25: 2.060, 29: 2.045, 30: 2.042,
    }
    df = n - 1
    if df in table:
        return table[df]
    if df < 30:
        keys = sorted(table)
        for k in keys:
            if k >= df:
                return table[k]
    return 1.96


def summarize(vals: list[float]) -> dict:
    n = len(vals)
    if n == 0:
        return {"n": 0, "mean": math.nan, "sd": math.nan, "ci95": math.nan, "median": math.nan, "min": math.nan, "max": math.nan}
    mean = statistics.mean(vals)
    sd = statistics.stdev(vals) if n > 1 else 0.0
    ci95 = t_crit_95(n) * sd / math.sqrt(n) if n > 1 else 0.0
    return {
        "n": n,
        "mean": mean,
        "sd": sd,
        "ci95": ci95,
        "median": statistics.median(vals),
        "min": min(vals),
        "max": max(vals),
    }


def load_experiment(exp_id: str) -> dict:
    exp_path = EXP_DIR / exp_id
    obs_path = exp_path / "raw" / "observations.csv"
    idle_path = exp_path / "raw" / "baseline_idle.csv"

    with open(obs_path, newline="", encoding="utf-8") as fh:
        all_rows = list(csv.DictReader(fh))

    rows = [r for r in all_rows if str(r.get("is_warmup", "")).lower() != "true"]
    energy_rows = [r for r in rows if r.get("energy_uj") not in (None, "")]

    idle = {}
    if idle_path.is_file():
        with open(idle_path, newline="", encoding="utf-8") as fh:
            idle_rows = list(csv.DictReader(fh))
        if idle_rows:
            idle = {
                "power_mw": statistics.mean(float(r["power_mw_idle_mean"]) for r in idle_rows if r.get("power_mw_idle_mean")),
                "current_ma": statistics.mean(float(r["current_ma_idle_mean"]) for r in idle_rows if r.get("current_ma_idle_mean")),
                "v_sut": statistics.mean(float(r["v_sut_idle_v"]) for r in idle_rows if r.get("v_sut_idle_v")),
                "instrument": idle_rows[0].get("instrument", "MSO-X 3014T"),
            }

    kem_groups: dict[tuple, list[dict]] = defaultdict(list)
    msg_groups: dict[tuple, list[dict]] = defaultdict(list)
    for r in energy_rows:
        op = r["operation"]
        if op in OPS_KEM:
            kem_groups[(r["algorithm"], r["variant"], r["optimization"], op)].append(r)
        elif op == "msgcrypt":
            msg_groups[(r["algorithm"], r["variant"], r["optimization"], int(r["payload_bytes"]))].append(r)

    kem_stats = {}
    for k, grp in kem_groups.items():
        kem_stats[k] = {
            "energy_uj": summarize([float(x["energy_uj"]) for x in grp]),
            "power_mw": summarize([float(x["power_mw_mean"]) for x in grp if x.get("power_mw_mean")]),
            "current_ma": summarize([float(x["current_ma_mean"]) for x in grp if x.get("current_ma_mean")]),
            "t_osc_ms": summarize([float(x["t_osc_ms"]) for x in grp if x.get("t_osc_ms")]),
            "v_sut": summarize([float(x["v_sut_v_mean"]) for x in grp if x.get("v_sut_v_mean")]),
        }

    msg_stats = {}
    for k, grp in msg_groups.items():
        msg_stats[k] = {
            "energy_uj": summarize([float(x["energy_uj"]) for x in grp]),
            "power_mw": summarize([float(x["power_mw_mean"]) for x in grp if x.get("power_mw_mean")]),
            "t_osc_ms": summarize([float(x["t_osc_ms"]) for x in grp if x.get("t_osc_ms")]),
        }

    return {
        "id": exp_id,
        "n_total": len(all_rows),
        "n_non_warmup": len(rows),
        "n_energy": len(energy_rows),
        "idle": idle,
        "kem": kem_stats,
        "msg": msg_stats,
        "all_energy_rows": energy_rows,
    }


def svg_header(w: int, h: int, title: str) -> str:
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" '
        f'width="100%" style="max-width:{w}px;height:auto;font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;background:#ffffff;border-radius:10px;">'
        f"<title>{html.escape(title)}</title>"
    )


def build_pqc_kem_svg(data: dict, exp_label: str) -> str:
    """Linear-scale grouped bar chart for CTRU-Light and Kyber512 (mJ) across keygen/encaps/decaps."""
    w, h = 920, 420
    pad_l, pad_r, pad_t, pad_b = 76, 28, 56, 78
    pw = w - pad_l - pad_r
    ph = h - pad_t - pad_b

    pqc_algs = ["ctru-light", "kyber512"]
    cfgs = [("asm", "-O3"), ("asm", "-Os"), ("ref", "-O3"), ("ref", "-Os")]

    max_mj = 0.0
    for alg in pqc_algs:
        for op in OPS_KEM:
            for v, o in cfgs:
                st = data["kem"].get((alg, v, o, op))
                if st and st["energy_uj"]["n"] > 0:
                    hi = (st["energy_uj"]["mean"] + st["energy_uj"]["ci95"]) / 1000.0
                    max_mj = max(max_mj, hi)
    y_max = math.ceil(max_mj / 20.0) * 20.0 or 120.0

    def y_px(mj: float) -> float:
        return pad_t + ph - (mj / y_max) * ph

    parts = [svg_header(w, h, f"Energia PQC (mJ) - {exp_label}")]
    parts.append(f'<text x="{pad_l}" y="26" font-size="15" font-weight="700" fill="#0f172a">Consumo Energético PQC: CTRU-Light vs Kyber512 ({html.escape(exp_label)})</text>')
    parts.append(f'<text x="{pad_l}" y="44" font-size="11.5" fill="#475569">Média por operação (mJ) com IC 95% (t-Student), warm-up excluído</text>')

    # Gridlines
    step = 20 if y_max <= 140 else 40
    for yv in range(0, int(y_max) + 1, step):
        yp = y_px(yv)
        parts.append(f'<line x1="{pad_l}" y1="{yp:.1f}" x2="{w-pad_r}" y2="{yp:.1f}" stroke="#e2e8f0" stroke-width="1"/>')
        parts.append(f'<text x="{pad_l-10}" y="{yp+4:.1f}" text-anchor="end" font-size="11" fill="#475569">{yv}</text>')

    parts.append(f'<text x="20" y="{pad_t + ph/2:.1f}" transform="rotate(-90 20 {pad_t + ph/2:.1f})" text-anchor="middle" font-size="12" font-weight="600" fill="#334155">Energia (mJ)</text>')

    # 6 groups: 2 algs x 3 ops
    groups = [(alg, op) for alg in pqc_algs for op in OPS_KEM]
    gw = pw / len(groups)
    bw = (gw * 0.72) / len(cfgs)

    for gi, (alg, op) in enumerate(groups):
        gx = pad_l + gi * gw + gw * 0.14
        if gi == 3:
            sep_x = pad_l + gi * gw
            parts.append(f'<line x1="{sep_x:.1f}" y1="{pad_t}" x2="{sep_x:.1f}" y2="{pad_t+ph}" stroke="#cbd5e1" stroke-dasharray="4,4"/>')

        for ci, (v, o) in enumerate(cfgs):
            st = data["kem"].get((alg, v, o, op))
            if not st or st["energy_uj"]["n"] == 0:
                continue
            mean_mj = st["energy_uj"]["mean"] / 1000.0
            ci_mj = st["energy_uj"]["ci95"] / 1000.0
            bx = gx + ci * bw
            by = y_px(mean_mj)
            bh = (pad_t + ph) - by
            color = CFG_COLORS[(v, o)]
            tip = f"{ALG_LABELS[alg]} {v} {o} {op}: {mean_mj:.2f} ± {ci_mj:.2f} mJ (n={st['energy_uj']['n']})"
            parts.append(
                f'<rect x="{bx:.1f}" y="{by:.1f}" width="{bw-2:.1f}" height="{bh:.1f}" fill="{color}" rx="2">'
                f"<title>{html.escape(tip)}</title></rect>"
            )
            y_hi = y_px(mean_mj + ci_mj)
            y_lo = y_px(max(0.0, mean_mj - ci_mj))
            cx = bx + (bw - 2) / 2
            parts.append(f'<line x1="{cx:.1f}" y1="{y_hi:.1f}" x2="{cx:.1f}" y2="{y_lo:.1f}" stroke="#0f172a" stroke-width="1.2"/>')
            parts.append(f'<text x="{cx:.1f}" y="{y_hi-4:.1f}" text-anchor="middle" font-size="9" fill="#1e293b">{mean_mj:.1f}</text>')

        cx_grp = pad_l + gi * gw + gw / 2
        parts.append(f'<text x="{cx_grp:.1f}" y="{pad_t+ph+18}" text-anchor="middle" font-size="11.5" font-weight="600" fill="#1e293b">{op}</text>')

    for idx, alg in enumerate(pqc_algs):
        ax = pad_l + (idx * 3 + 1.5) * gw
        parts.append(f'<text x="{ax:.1f}" y="{pad_t+ph+38}" text-anchor="middle" font-size="12.5" font-weight="700" fill="#0f172a">{ALG_LABELS[alg]}</text>')

    # Legend
    lx = pad_l
    ly = h - 18
    for ci, (v, o) in enumerate(cfgs):
        x0 = lx + ci * 130
        parts.append(f'<rect x="{x0}" y="{ly-10}" width="12" height="12" fill="{CFG_COLORS[(v, o)]}" rx="2"/>')
        parts.append(f'<text x="{x0+17}" y="{ly}" font-size="11" fill="#334155">{v} {o}</text>')

    parts.append("</svg>")
    return "\n".join(parts)


def build_all_algos_log_svg(data: dict, exp_label: str) -> str:
    """Log-scale grouped bar chart comparing CTRU-Light, Kyber512, and ECDH (mJ)."""
    w, h = 920, 430
    pad_l, pad_r, pad_t, pad_b = 76, 28, 56, 78
    pw = w - pad_l - pad_r
    ph = h - pad_t - pad_b

    cfgs = [("asm", "-O3"), ("asm", "-Os"), ("ref", "-O3"), ("ref", "-Os")]
    y_min_log, y_max_log = 0.0, 3.3  # 1 mJ to ~2000 mJ

    def y_px(mj: float) -> float:
        lv = math.log10(max(mj, 1.0))
        return pad_t + ph - ((lv - y_min_log) / (y_max_log - y_min_log)) * ph

    parts = [svg_header(w, h, f"Energia Todos Algoritmos (log mJ) - {exp_label}")]
    parts.append(f'<text x="{pad_l}" y="26" font-size="15" font-weight="700" fill="#0f172a">Comparação Geral (Escala Log): PQC vs ECDH ({html.escape(exp_label)})</text>')
    parts.append(f'<text x="{pad_l}" y="44" font-size="11.5" fill="#475569">Energia média (mJ, escala log₁₀). Nota: ECDH ref encaps (~14,3 s) excedeu a janela do osciloscópio.</text>')

    for tick in [1, 10, 100, 1000]:
        yp = y_px(tick)
        parts.append(f'<line x1="{pad_l}" y1="{yp:.1f}" x2="{w-pad_r}" y2="{yp:.1f}" stroke="#e2e8f0" stroke-width="1"/>')
        parts.append(f'<text x="{pad_l-10}" y="{yp+4:.1f}" text-anchor="end" font-size="11" fill="#475569">{tick} mJ</text>')

    parts.append(f'<text x="20" y="{pad_t + ph/2:.1f}" transform="rotate(-90 20 {pad_t + ph/2:.1f})" text-anchor="middle" font-size="12" font-weight="600" fill="#334155">Energia (mJ, log₁₀)</text>')

    groups = [(alg, op) for alg in ALGS for op in OPS_KEM]
    gw = pw / len(groups)
    bw = (gw * 0.76) / len(cfgs)

    for gi, (alg, op) in enumerate(groups):
        gx = pad_l + gi * gw + gw * 0.12
        if gi in (3, 6):
            sep_x = pad_l + gi * gw
            parts.append(f'<line x1="{sep_x:.1f}" y1="{pad_t}" x2="{sep_x:.1f}" y2="{pad_t+ph}" stroke="#cbd5e1" stroke-dasharray="4,4"/>')

        for ci, (v, o) in enumerate(cfgs):
            st = data["kem"].get((alg, v, o, op))
            bx = gx + ci * bw
            if not st or st["energy_uj"]["n"] == 0:
                if alg == "ecdh" and v == "ref" and op == "encaps":
                    parts.append(f'<text x="{bx + bw/2:.1f}" y="{pad_t+ph-8}" text-anchor="middle" font-size="8" fill="#94a3b8">N/A</text>')
                continue
            mean_mj = st["energy_uj"]["mean"] / 1000.0
            by = y_px(mean_mj)
            bh = (pad_t + ph) - by
            color = CFG_COLORS[(v, o)]
            tip = f"{ALG_LABELS[alg]} {v} {o} {op}: {mean_mj:.2f} mJ (n={st['energy_uj']['n']})"
            parts.append(
                f'<rect x="{bx:.1f}" y="{by:.1f}" width="{max(bw-1.5, 4):.1f}" height="{bh:.1f}" fill="{color}" rx="1.5">'
                f"<title>{html.escape(tip)}</title></rect>"
            )

        cx_grp = pad_l + gi * gw + gw / 2
        parts.append(f'<text x="{cx_grp:.1f}" y="{pad_t+ph+17}" text-anchor="middle" font-size="10.5" font-weight="600" fill="#1e293b">{op}</text>')

    for idx, alg in enumerate(ALGS):
        ax = pad_l + (idx * 3 + 1.5) * gw
        parts.append(f'<text x="{ax:.1f}" y="{pad_t+ph+37}" text-anchor="middle" font-size="12" font-weight="700" fill="#0f172a">{ALG_LABELS[alg]}</text>')

    lx = pad_l
    ly = h - 18
    for ci, (v, o) in enumerate(cfgs):
        x0 = lx + ci * 130
        parts.append(f'<rect x="{x0}" y="{ly-10}" width="12" height="12" fill="{CFG_COLORS[(v, o)]}" rx="2"/>')
        parts.append(f'<text x="{x0+17}" y="{ly}" font-size="11" fill="#334155">{v} {o}</text>')

    parts.append("</svg>")
    return "\n".join(parts)


def build_msgcrypt_svg(data: dict, exp_label: str) -> str:
    """Line chart of msgcrypt energy (uJ) vs payload_bytes (16, 32, 64) for -O3 and -Os."""
    w, h = 920, 360
    pad_l, pad_r, pad_t, pad_b = 76, 30, 56, 62
    pw = w - pad_l - pad_r
    ph = h - pad_t - pad_b

    payloads = [16, 32, 64]
    y_max = 16.0

    def x_px(pb: int) -> float:
        return pad_l + ((pb - 12) / (68 - 12)) * pw

    def y_px(uj: float) -> float:
        return pad_t + ph - (uj / y_max) * ph

    parts = [svg_header(w, h, f"Energia msgcrypt (uJ) - {exp_label}")]
    parts.append(f'<text x="{pad_l}" y="26" font-size="15" font-weight="700" fill="#0f172a">Consumo Energético de Cifra Simétrica (msgcrypt) por Payload ({html.escape(exp_label)})</text>')
    parts.append(f'<text x="{pad_l}" y="44" font-size="11.5" fill="#475569">Energia média em µJ para payloads de 16, 32 e 64 bytes (-O3 vs -Os)</text>')

    for yv in [0, 4, 8, 12, 16]:
        yp = y_px(yv)
        parts.append(f'<line x1="{pad_l}" y1="{yp:.1f}" x2="{w-pad_r}" y2="{yp:.1f}" stroke="#e2e8f0"/>')
        parts.append(f'<text x="{pad_l-10}" y="{yp+4:.1f}" text-anchor="end" font-size="11" fill="#475569">{yv} µJ</text>')

    for pb in payloads:
        xp = x_px(pb)
        parts.append(f'<line x1="{xp:.1f}" y1="{pad_t}" x2="{xp:.1f}" y2="{pad_t+ph}" stroke="#f1f5f9"/>')
        parts.append(f'<text x="{xp:.1f}" y="{pad_t+ph+20}" text-anchor="middle" font-size="11.5" font-weight="600" fill="#1e293b">{pb} B</text>')

    parts.append(f'<text x="20" y="{pad_t + ph/2:.1f}" transform="rotate(-90 20 {pad_t + ph/2:.1f})" text-anchor="middle" font-size="12" font-weight="600" fill="#334155">Energia (µJ)</text>')

    # Aggregate across algorithms/variants by optimization (-O3 vs -Os) and also plot individual lines lightly
    for opt, col, dash in [("-O3", "#0f766e", ""), ("-Os", "#d97706", "5,3")]:
        pts = []
        for pb in payloads:
            vals = []
            for alg in ALGS:
                for var in VARIANTS:
                    st = data["msg"].get((alg, var, opt, pb))
                    if st and st["energy_uj"]["n"] > 0:
                        vals.append(st["energy_uj"]["mean"])
            if vals:
                m = statistics.mean(vals)
                pts.append((pb, m))
        if len(pts) >= 2:
            d_str = " ".join(f"{'M' if i==0 else 'L'}{x_px(p):.1f},{y_px(m):.1f}" for i, (p, m) in enumerate(pts))
            dash_attr = f' stroke-dasharray="{dash}"' if dash else ""
            parts.append(f'<path d="{d_str}" fill="none" stroke="{col}" stroke-width="2.5"{dash_attr}/>')
            for p, m in pts:
                xp, yp = x_px(p), y_px(m)
                parts.append(f'<circle cx="{xp:.1f}" cy="{yp:.1f}" r="4.5" fill="{col}" stroke="#fff" stroke-width="1.5"><title>msgcrypt {opt} {p}B: {m:.2f} µJ</title></circle>')
                dy = -10 if opt == "-Os" else 16
                parts.append(f'<text x="{xp:.1f}" y="{yp+dy:.1f}" text-anchor="middle" font-size="10.5" font-weight="600" fill="{col}">{m:.2f} µJ</text>')

    parts.append(f'<rect x="{pad_l}" y="{h-22}" width="12" height="12" fill="#0f766e" rx="2"/>')
    parts.append(f'<text x="{pad_l+17}" y="{h-12}" font-size="11" fill="#334155">-O3 (média global)</text>')
    parts.append(f'<rect x="{pad_l+160}" y="{h-22}" width="12" height="12" fill="#d97706" rx="2"/>')
    parts.append(f'<text x="{pad_l+177}" y="{h-12}" font-size="11" fill="#334155">-Os (média global)</text>')

    parts.append("</svg>")
    return "\n".join(parts)


def build_tradeoff_svg(data: dict, exp_label: str) -> str:
    """Scatter plot: Latency t_osc_ms vs Energy mJ (log-log) across all KEM cells."""
    w, h = 920, 390
    pad_l, pad_r, pad_t, pad_b = 76, 30, 56, 62
    pw = w - pad_l - pad_r
    ph = h - pad_t - pad_b

    xmin, xmax = 1.5, 4.0   # ~30 ms to 10000 ms
    ymin, ymax = 0.8, 3.3   # ~6 mJ to 2000 mJ

    def x_px(ms: float) -> float:
        return pad_l + ((math.log10(ms) - xmin) / (xmax - xmin)) * pw

    def y_px(mj: float) -> float:
        return pad_t + ph - ((math.log10(mj) - ymin) / (ymax - ymin)) * ph

    parts = [svg_header(w, h, f"Trade-off Energia x Latencia - {exp_label}")]
    parts.append(f'<text x="{pad_l}" y="26" font-size="15" font-weight="700" fill="#0f172a">Relação Energia × Latência (Escala Log-Log) — {html.escape(exp_label)}</text>')
    parts.append(f'<text x="{pad_l}" y="44" font-size="11.5" fill="#475569">Cada ponto representa uma célula (algoritmo × variante × otimização × operação KEM). Linha tracejada: P = 187 mW.</text>')

    for xt in [50, 100, 200, 500, 1000, 2000, 5000]:
        xp = x_px(xt)
        parts.append(f'<line x1="{xp:.1f}" y1="{pad_t}" x2="{xp:.1f}" y2="{pad_t+ph}" stroke="#f1f5f9"/>')
        parts.append(f'<text x="{xp:.1f}" y="{pad_t+ph+18}" text-anchor="middle" font-size="11" fill="#475569">{xt} ms</text>')

    for yt in [10, 30, 100, 300, 1000]:
        yp = y_px(yt)
        parts.append(f'<line x1="{pad_l}" y1="{yp:.1f}" x2="{w-pad_r}" y2="{yp:.1f}" stroke="#e2e8f0"/>')
        parts.append(f'<text x="{pad_l-10}" y="{yp+4:.1f}" text-anchor="end" font-size="11" fill="#475569">{yt} mJ</text>')

    # Iso-power line P = 187 mW => E(mJ) = 0.187 * t(ms)
    t1, t2 = 45.0, 8000.0
    parts.append(
        f'<line x1="{x_px(t1):.1f}" y1="{y_px(0.187*t1):.1f}" '
        f'x2="{x_px(t2):.1f}" y2="{y_px(0.187*t2):.1f}" '
        f'stroke="#94a3b8" stroke-width="1.5" stroke-dasharray="6,4"/>'
    )

    for (alg, var, opt, op), st in sorted(data["kem"].items()):
        if st["energy_uj"]["n"] == 0 or st["t_osc_ms"]["n"] == 0:
            continue
        ms = st["t_osc_ms"]["mean"]
        mj = st["energy_uj"]["mean"] / 1000.0
        xp, yp = x_px(ms), y_px(mj)
        col = ALG_COLORS[alg]
        tip = f"{ALG_LABELS[alg]} {var} {opt} {op}: {ms:.1f} ms | {mj:.2f} mJ | {st['power_mw']['mean']:.1f} mW"
        if var == "asm":
            parts.append(f'<circle cx="{xp:.1f}" cy="{yp:.1f}" r="5" fill="{col}" fill-opacity="0.85" stroke="#fff" stroke-width="1"><title>{html.escape(tip)}</title></circle>')
        else:
            parts.append(f'<rect x="{xp-4:.1f}" y="{yp-4:.1f}" width="8" height="8" fill="{col}" fill-opacity="0.7" stroke="#0f172a" stroke-width="0.8"><title>{html.escape(tip)}</title></rect>')

    parts.append(f'<text x="{pad_l + pw/2:.1f}" y="{h-12}" text-anchor="middle" font-size="12" font-weight="600" fill="#334155">Latência t_osc (ms, log₁₀)</text>')
    parts.append(f'<text x="20" y="{pad_t + ph/2:.1f}" transform="rotate(-90 20 {pad_t + ph/2:.1f})" text-anchor="middle" font-size="12" font-weight="600" fill="#334155">Energia (mJ, log₁₀)</text>')

    for idx, alg in enumerate(ALGS):
        lx = pad_l + idx * 165
        parts.append(f'<circle cx="{lx}" cy="{pad_t+10}" r="5" fill="{ALG_COLORS[alg]}"/>')
        parts.append(f'<text x="{lx+10}" y="{pad_t+14}" font-size="11" fill="#334155">{ALG_LABELS[alg]}</text>')
    parts.append(f'<text x="{pad_l + 510}" y="{pad_t+14}" font-size="11" fill="#64748b">● asm   ■ ref</text>')

    parts.append("</svg>")
    return "\n".join(parts)


def build_comparison_svg(d1: dict, d2: dict) -> str:
    """Compare mean energy (mJ) between exp 8871 (Final) and exp 1170 (Pilot) for PQC."""
    w, h = 920, 360
    pad_l, pad_r, pad_t, pad_b = 76, 30, 56, 74
    pw = w - pad_l - pad_r
    ph = h - pad_t - pad_b

    cells = []
    for alg in ["ctru-light", "kyber512"]:
        for op in OPS_KEM:
            for var in ["asm", "ref"]:
                opt = "-Os"
                s1 = d1["kem"].get((alg, var, opt, op))
                s2 = d2["kem"].get((alg, var, opt, op))
                if s1 and s2 and s1["energy_uj"]["n"] and s2["energy_uj"]["n"]:
                    cells.append((f"{'CTRU' if alg=='ctru-light' else 'Kyber'}\n{var} {op}", s1["energy_uj"]["mean"]/1000.0, s2["energy_uj"]["mean"]/1000.0))

    y_max = 130.0

    def y_px(mj: float) -> float:
        return pad_t + ph - (mj / y_max) * ph

    parts = [svg_header(w, h, "Comparação 8871 vs 1170")]
    parts.append(f'<text x="{pad_l}" y="26" font-size="15" font-weight="700" fill="#0f172a">Reprodutibilidade entre Campanhas: Final (8871) vs Pilot (1170) [-Os]</text>')
    parts.append(f'<text x="{pad_l}" y="44" font-size="11.5" fill="#475569">Comparação lado a lado da energia média (mJ) nas células PQC (-Os)</text>')

    for yv in [0, 30, 60, 90, 120]:
        yp = y_px(yv)
        parts.append(f'<line x1="{pad_l}" y1="{yp:.1f}" x2="{w-pad_r}" y2="{yp:.1f}" stroke="#e2e8f0"/>')
        parts.append(f'<text x="{pad_l-10}" y="{yp+4:.1f}" text-anchor="end" font-size="11" fill="#475569">{yv} mJ</text>')

    gw = pw / len(cells)
    bw = (gw * 0.7) / 2
    for i, (lbl, v1, v2) in enumerate(cells):
        gx = pad_l + i * gw + gw * 0.15
        for j, (val, col, tag) in enumerate([(v1, "#0f766e", "8871"), (v2, "#f59e0b", "1170")]):
            bx = gx + j * bw
            by = y_px(val)
            bh = pad_t + ph - by
            parts.append(f'<rect x="{bx:.1f}" y="{by:.1f}" width="{bw-2:.1f}" height="{bh:.1f}" fill="{col}" rx="2"><title>{lbl.replace(chr(10)," ")} ({tag}): {val:.2f} mJ</title></rect>')
        l1, l2 = lbl.split("\n")
        cx = pad_l + i * gw + gw / 2
        parts.append(f'<text x="{cx:.1f}" y="{pad_t+ph+16}" text-anchor="middle" font-size="9.5" font-weight="600" fill="#1e293b">{l1}</text>')
        parts.append(f'<text x="{cx:.1f}" y="{pad_t+ph+29}" text-anchor="middle" font-size="9" fill="#475569">{l2}</text>')

    parts.append(f'<rect x="{pad_l}" y="{h-22}" width="12" height="12" fill="#0f766e" rx="2"/>')
    parts.append(f'<text x="{pad_l+17}" y="{h-12}" font-size="11" fill="#334155">exp_20261204_085810 (Final, 33/36 blocos)</text>')
    parts.append(f'<rect x="{pad_l+290}" y="{h-22}" width="12" height="12" fill="#f59e0b" rx="2"/>')
    parts.append(f'<text x="{pad_l+307}" y="{h-12}" font-size="11" fill="#334155">exp_20261204_142208 (Pilot, 25/36 blocos)</text>')

    parts.append("</svg>")
    return "\n".join(parts)


def render_table_rows(data: dict) -> str:
    trs = []
    for (alg, var, opt, op) in sorted(data["kem"]):
        st = data["kem"][(alg, var, opt, op)]
        e = st["energy_uj"]
        p = st["power_mw"]
        c = st["current_ma"]
        t = st["t_osc_ms"]
        trs.append(
            f"<tr>"
            f"<td>{html.escape(ALG_LABELS[alg])}</td>"
            f"<td><code>{html.escape(var)}</code></td>"
            f"<td><code>{html.escape(opt)}</code></td>"
            f"<td><code>{html.escape(op)}</code></td>"
            f"<td class='num'>{e['n']}</td>"
            f"<td class='num'>{e['mean']/1000:.2f}</td>"
            f"<td class='num'>{e['ci95']/1000:.2f}</td>"
            f"<td class='num'>{p['mean']:.2f}</td>"
            f"<td class='num'>{c['mean']:.2f}</td>"
            f"<td class='num'>{t['mean']:.2f}</td>"
            f"</tr>"
        )
    return "\n".join(trs)


def main() -> None:
    FIG_DIR.mkdir(parents=True, exist_ok=True)
    loaded = {e["id"]: load_experiment(e["id"]) for e in EXPERIMENTS}

    exp1 = EXPERIMENTS[0]
    exp2 = EXPERIMENTS[1]
    d1 = loaded[exp1["id"]]
    d2 = loaded[exp2["id"]]

    svgs = {
        "pqc_energy_8871.svg": build_pqc_kem_svg(d1, exp1["short"]),
        "all_energy_log_8871.svg": build_all_algos_log_svg(d1, exp1["short"]),
        "msgcrypt_energy_8871.svg": build_msgcrypt_svg(d1, exp1["short"]),
        "tradeoff_energy_latency_8871.svg": build_tradeoff_svg(d1, exp1["short"]),
        "pqc_energy_1170.svg": build_pqc_kem_svg(d2, exp2["short"]),
        "all_energy_log_1170.svg": build_all_algos_log_svg(d2, exp2["short"]),
        "msgcrypt_energy_1170.svg": build_msgcrypt_svg(d2, exp2["short"]),
        "tradeoff_energy_latency_1170.svg": build_tradeoff_svg(d2, exp2["short"]),
        "compare_8871_vs_1170.svg": build_comparison_svg(d1, d2),
    }

    for fname, content in svgs.items():
        (FIG_DIR / fname).write_text(content, encoding="utf-8")

    # Summary KPIs for exp1 (8871)
    ctru_enc = d1["kem"][("ctru-light", "asm", "-O3", "encaps")]["energy_uj"]["mean"] / 1000.0
    kyb_enc = d1["kem"][("kyber512", "asm", "-O3", "encaps")]["energy_uj"]["mean"] / 1000.0
    ecdh_enc = d1["kem"][("ecdh", "asm", "-O3", "encaps")]["energy_uj"]["mean"] / 1000.0
    pw1 = statistics.mean(float(r["power_mw_mean"]) for r in d1["all_energy_rows"] if r.get("power_mw_mean"))
    idle_pw1 = d1["idle"].get("power_mw", math.nan)

    html_doc = f"""<!DOCTYPE html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Consumo Energético — Últimos Experimentos Completos (ATmega4809)</title>
<style>
  :root {{
    --bg: #f8fafc;
    --card: #ffffff;
    --text: #0f172a;
    --muted: #475569;
    --border: #e2e8f0;
    --accent: #0f766e;
  }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0;
    font-family: system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
    background: var(--bg);
    color: var(--text);
    line-height: 1.55;
  }}
  header {{
    background: linear-gradient(135deg, #0f172a 0%, #134e4a 100%);
    color: #fff;
    padding: 28px 24px;
  }}
  .wrap {{ max-width: 1020px; margin: 0 auto; padding: 0 20px; }}
  header h1 {{ margin: 0 0 6px; font-size: 1.65rem; }}
  header p {{ margin: 0; color: #cbd5e1; font-size: 0.95rem; }}
  main {{ padding: 24px 0 48px; }}
  .kpis {{
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(210px, 1fr));
    gap: 14px;
    margin-bottom: 22px;
  }}
  .kpi {{
    background: var(--card);
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 14px 16px;
  }}
  .kpi .lbl {{ font-size: 0.8rem; color: var(--muted); text-transform: uppercase; letter-spacing: .04em; }}
  .kpi .val {{ font-size: 1.45rem; font-weight: 700; margin: 4px 0; color: var(--accent); }}
  .kpi .sub {{ font-size: 0.82rem; color: var(--muted); }}
  .tabs {{ display: flex; gap: 10px; margin-bottom: 18px; flex-wrap: wrap; }}
  .tab-btn {{
    border: 1px solid var(--border);
    background: var(--card);
    color: var(--text);
    padding: 9px 16px;
    border-radius: 8px;
    cursor: pointer;
    font-weight: 600;
    font-size: 0.92rem;
  }}
  .tab-btn.active {{
    background: var(--accent);
    color: #fff;
    border-color: var(--accent);
  }}
  .panel {{ display: none; }}
  .panel.active {{ display: block; }}
  .card {{
    background: var(--card);
    border: 1px solid var(--border);
    border-radius: 12px;
    padding: 18px;
    margin-bottom: 20px;
    box-shadow: 0 1px 2px rgba(15,23,42,0.04);
  }}
  table {{
    width: 100%;
    border-collapse: collapse;
    font-size: 0.88rem;
  }}
  th, td {{
    padding: 8px 10px;
    border-bottom: 1px solid var(--border);
    text-align: left;
  }}
  th {{ background: #f1f5f9; font-weight: 700; color: #334155; }}
  td.num, th.num {{ text-align: right; font-variant-numeric: tabular-nums; }}
  tr:hover td {{ background: #f8fafc; }}
  .note {{
    background: #f0fdfa;
    border-left: 4px solid var(--accent);
    padding: 12px 16px;
    border-radius: 6px;
    margin-bottom: 20px;
    font-size: 0.9rem;
  }}
</style>
</head>
<body>
<header>
  <div class="wrap">
    <h1>Consumo Energético — PQC no ATmega4809 (20 MHz)</h1>
    <p>Últimos experimentos com cobertura completa das 12 configurações e medição de energia via osciloscópio Keysight MSO-X 3014T (shunt 10 Ω)</p>
  </div>
</header>

<main class="wrap">
  <div class="note">
    <strong>Cobertura dos dados (04/12/2026):</strong> Os dois experimentos mais completos com consumo energético e todas as 12 configurações
    (<code>ctru-light</code>, <code>kyber512</code>, <code>ecdh</code> × <code>asm/ref</code> × <code>-O3/-Os</code>) são
    <code>exp_20261204_085810</code> (Final, 33/36 blocos, {d1['n_energy']} obs. com energia) e
    <code>exp_20261204_142208</code> (Pilot, 25/36 blocos, {d2['n_energy']} obs. com energia).
    Rodadas de <em>warm-up</em> foram excluídas. <code>ECDH ref encaps</code> (~14,3 s) excedeu a janela de captura do osciloscópio.
  </div>

  <div class="kpis">
    <div class="kpi">
      <div class="lbl">CTRU-Light asm -O3 (encaps)</div>
      <div class="val">{ctru_enc:.2f} mJ</div>
      <div class="sub">{kyb_enc/ctru_enc:.1f}× menor que Kyber512 asm -O3</div>
    </div>
    <div class="kpi">
      <div class="lbl">Kyber512 asm -O3 (encaps)</div>
      <div class="val">{kyb_enc:.2f} mJ</div>
      <div class="sub">{ecdh_enc/kyb_enc:.1f}× menor que ECDH asm -O3</div>
    </div>
    <div class="kpi">
      <div class="lbl">ECDH asm -O3 (encaps)</div>
      <div class="val">{ecdh_enc:.1f} mJ</div>
      <div class="sub">{ecdh_enc/ctru_enc:.0f}× maior que CTRU-Light</div>
    </div>
    <div class="kpi">
      <div class="lbl">Potência Ativa Média (8871)</div>
      <div class="val">{pw1:.1f} mW</div>
      <div class="sub">Idle baseline: {idle_pw1:.1f} mW (Δ +{pw1-idle_pw1:.1f} mW)</div>
    </div>
  </div>

  <div class="tabs">
    <button class="tab-btn active" onclick="showTab('tab8871', this)">Experimento 8871 (Final · 33/36 blocos)</button>
    <button class="tab-btn" onclick="showTab('tab1170', this)">Experimento 1170 (Pilot · 25/36 blocos)</button>
    <button class="tab-btn" onclick="showTab('tabcmp', this)">Comparação 8871 vs 1170</button>
  </div>

  <section id="tab8871" class="panel active">
    <div class="card">{svgs["pqc_energy_8871.svg"]}</div>
    <div class="card">{svgs["all_energy_log_8871.svg"]}</div>
    <div class="card">{svgs["msgcrypt_energy_8871.svg"]}</div>
    <div class="card">{svgs["tradeoff_energy_latency_8871.svg"]}</div>
    <div class="card">
      <h3 style="margin-top:0">Tabela Resumo — exp_20261204_085810 (Final)</h3>
      <div style="overflow-x:auto">
        <table>
          <thead>
            <tr>
              <th>Algoritmo</th><th>Variante</th><th>Otim.</th><th>Operação</th>
              <th class="num">n</th><th class="num">Energia (mJ)</th><th class="num">IC95 (mJ)</th>
              <th class="num">Potência (mW)</th><th class="num">Corrente (mA)</th><th class="num">Latência (ms)</th>
            </tr>
          </thead>
          <tbody>{render_table_rows(d1)}</tbody>
        </table>
      </div>
    </div>
  </section>

  <section id="tab1170" class="panel">
    <div class="card">{svgs["pqc_energy_1170.svg"]}</div>
    <div class="card">{svgs["all_energy_log_1170.svg"]}</div>
    <div class="card">{svgs["msgcrypt_energy_1170.svg"]}</div>
    <div class="card">{svgs["tradeoff_energy_latency_1170.svg"]}</div>
    <div class="card">
      <h3 style="margin-top:0">Tabela Resumo — exp_20261204_142208 (Pilot)</h3>
      <div style="overflow-x:auto">
        <table>
          <thead>
            <tr>
              <th>Algoritmo</th><th>Variante</th><th>Otim.</th><th>Operação</th>
              <th class="num">n</th><th class="num">Energia (mJ)</th><th class="num">IC95 (mJ)</th>
              <th class="num">Potência (mW)</th><th class="num">Corrente (mA)</th><th class="num">Latência (ms)</th>
            </tr>
          </thead>
          <tbody>{render_table_rows(d2)}</tbody>
        </table>
      </div>
    </div>
  </section>

  <section id="tabcmp" class="panel">
    <div class="card">{svgs["compare_8871_vs_1170.svg"]}</div>
  </section>
</main>

<script>
function showTab(id, btn) {{
  document.querySelectorAll('.panel').forEach(p => p.classList.remove('active'));
  document.querySelectorAll('.tab-btn').forEach(b => b.classList.remove('active'));
  document.getElementById(id).classList.add('active');
  btn.classList.add('active');
}}
</script>
</body>
</html>
"""
    HTML_OUT.write_text(html_doc, encoding="utf-8")
    print(f"Generated {len(svgs)} SVGs in {FIG_DIR}")
    print(f"Generated HTML report: {HTML_OUT}")


if __name__ == "__main__":
    main()
