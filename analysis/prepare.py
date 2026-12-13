"""Ingestão dos dados brutos para a análise em R (analysis/analise.qmd).

Lê apenas os arquivos brutos versionados em data/experiments/ e grava as bases
tidy em data/results/processed/, separando a ingestão da estatística, tabelas e
figuras produzidas pelo caderno Quarto (analysis/analise.qmd).

Saídas (data/results/processed/):
  bench_history_tidy.csv   todas as observações das campanhas de bancada, com
                           run_order, block, block_order e repetition
                           (reconstruídos dos timestamps nas campanhas antigas)
  campaigns_history.csv    uma linha por campanha (volume e instrumentação)
  bench_tidy.csv           campanha #17 (analisador lógico), base da análise
  la_vs_uart_overhead.csv  pulso no PA0 vs. tempo serial no host (asm -O3)
  flash_sizes.csv          Flash ocupada, lida dos .hex gravados (todas as otimizações)
  bench_O0_tidy.csv        campanha complementar sem otimização (-O0 + controles -O3)
  build_failures.csv       configurações que não compilaram (ex.: -O0 estoura a Flash)
  la_clock.csv             por operação, dos CSVs do analisador: largura da janela e
                           duração do trecho de ciclos fixos antes dela (pulsos de
                           ID), que mede o clock real do MCU; e a taxa de amostragem

Uso (a partir da raiz do repositório):
  python3 analysis/prepare.py [--experiment exp_...]

A campanha principal pode ser fixada via `--experiment` ou variável de ambiente
`MAIN_EXPERIMENT`; sem ela, seleciona automaticamente a campanha completa de LA
mais recente.
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import re
from pathlib import Path

import numpy as np
import pandas as pd

LA_EXP = "exp_20261108_155653_bench_campanha_completa_la_nix_8289"
OPS = {"K": "keygen", "E": "encaps", "D": "decaps", "M": "msgcrypt"}
TELEMETRY = re.compile(
    r"telemetry_(?P<alg>kyber512|ctru-light|ecdh)_(?P<variant>asm|ref)"
    r"(?:_(?P<opt>O[0-3sgz])_(?P<clk>[\d.]+)MHz)?(?:_b(?P<block>\d+))?\.(?:csv|json)"
)
CONFIG = ["algorithm", "variant", "optimization", "clock_mhz"]
HEX = re.compile(
    r"firmware-(?P<alg>kyber512|ctru-light|ecdh)-(?P<variant>asm|ref)-[\d.]+MHz-(?P<opt>O[0-3sgz])\.hex"
)
FLASH_TOTAL_B = 49152
LA_CSV = re.compile(
    r"la_(?P<alg>kyber512|ctru-light|ecdh)_(?P<variant>asm|ref)"
    r"(?:_(?P<opt>O[0-3sgz])_(?P<clk>[\d.]+)MHz)?(?:_b(?P<block>\d+))?\.csv"
)
LA_OPS = {1: "keygen", 2: "encaps", 3: "decaps", 4: "msgcrypt"}


def find_root(start: Path) -> Path:
    root = start.resolve()
    while not (root / "data" / "experiments").is_dir() and root != root.parent:
        root = root.parent
    return root


def _read_telemetry(path: str) -> list[dict]:
    if path.endswith(".csv"):
        return pd.read_csv(path).replace({np.nan: None}).to_dict(orient="records")
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def load_history(exp_dir: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    cat = pd.read_csv(exp_dir / "catalog.csv")
    bench_exps = cat.loc[cat.source == "bench", "experiment"].tolist()

    rows, campaigns = [], []
    for idx, e in enumerate(bench_exps, start=1):
        obs_csv = exp_dir / e / "raw" / "observations.csv"
        files_csv = sorted(glob.glob(str(exp_dir / e / "raw" / "telemetry_*.csv")))
        files_json = sorted(glob.glob(str(exp_dir / e / "raw" / "telemetry_*.json")))
        files = files_csv if files_csv else files_json
        la_files = sorted(glob.glob(str(exp_dir / e / "raw" / "la_*.csv")))
        algs_e, opts_e, n_e, has_t_la, has_osc = set(), set(), 0, False, False

        if obs_csv.is_file():
            obs_df = add_telemetry_fields(pd.read_csv(obs_csv), files)
            n_e = len(obs_df)
            algs_e.update(obs_df["algorithm"].astype(str).unique())
            opts_e.update(obs_df["optimization"].astype(str).unique())
            has_t_la = "t_pa0_ms" in obs_df and obs_df["t_pa0_ms"].notna().any()
            has_osc = ("energy_uj" in obs_df and obs_df["energy_uj"].notna().any()) or (
                "t_osc_ms" in obs_df and obs_df["t_osc_ms"].notna().any()
            )
            for i, r in enumerate(obs_df.to_dict(orient="records")):
                t_exec = float(r["t_uart_ms"]) if pd.notna(r.get("t_uart_ms")) else np.nan
                t_la = float(r["t_pa0_ms"]) if pd.notna(r.get("t_pa0_ms")) else np.nan
                t_osc = float(r["t_osc_ms"]) if pd.notna(r.get("t_osc_ms")) else np.nan
                lat = t_osc if not np.isnan(t_osc) else (t_la if not np.isnan(t_la) else t_exec)
                rows.append({
                    **r, "experiment": e, "campaign_idx": idx, "seq": i,
                    "is_warmup": bool(r["is_warmup"]) if pd.notna(r.get("is_warmup")) else False,
                    "stack_peak": r.get("stack_peak_b"),
                    "t_osc_ms": t_osc, "t_exec_ms": t_exec, "t_la_ms": t_la,
                    "latency_ms": lat,
                })
            n_configs = int(obs_df[["algorithm", "variant", "optimization"]].drop_duplicates().shape[0])
        else:
            for f in files:
                m = TELEMETRY.match(os.path.basename(f)).groupdict()
                algs_e.add(m["alg"])
                opt = "-" + (m["opt"] or "O3")
                opts_e.add(opt)
                data = _read_telemetry(f)
                n_e += len(data)
                for i, r in enumerate(data):
                    t_exec = float(r["t_exec_ms"])
                    t_la = float(r["t_la_ms"]) if r.get("t_la_ms") is not None else np.nan
                    t_osc = float(r["t_osc_ms"]) if r.get("t_osc_ms") is not None else np.nan
                    if not np.isnan(t_la):
                        has_t_la = True
                    if not np.isnan(t_osc) or r.get("energy_uj") is not None:
                        has_osc = True
                    lat = t_osc if not np.isnan(t_osc) else (t_la if not np.isnan(t_la) else t_exec)
                    rows.append({
                        **r, "experiment": e, "campaign_idx": idx, "seq": i,
                        "algorithm": m["alg"], "variant": m["variant"],
                        "optimization": opt, "clock_mhz": float(m["clk"] or 20),
                        "block": int(m["block"]) if m["block"] else 1,
                        "is_warmup": bool(r.get("is_warmup", False)),
                        "operation": OPS[r["cmd"]], "t_osc_ms": t_osc,
                        "t_exec_ms": t_exec, "t_la_ms": t_la,
                        "latency_ms": lat,
                    })
            n_configs = len(files)

        m_dt = re.match(r"exp_(\d{4})(\d{2})(\d{2})_(\d{2})(\d{2})\d{2}_(.+)_\d{4}", e)
        dt_str = f"{m_dt.group(3)}/{m_dt.group(2)} {m_dt.group(4)}:{m_dt.group(5)}" if m_dt else e
        meta_path = exp_dir / e / "metadata.csv"
        osc_label = "Osciloscópio"
        if meta_path.is_file():
            meta_df = pd.read_csv(meta_path)
            meta_map = dict(zip(meta_df["key"], meta_df["value"].astype(str)))
            osc_idn = meta_map.get("osc_idn", "")
            osc_mode = meta_map.get("oscilloscope.mode", "")
            if "MSO-X 3014T" in osc_idn or "MSOX3014T" in osc_idn:
                osc_label = "MSO-X 3014T (3ch)" if osc_mode == "three_channel" else "MSO-X 3014T"
            elif "DSOX1102G" in osc_idn:
                osc_label = "DSOX1102G"
        if has_osc and has_t_la:
            metodo = f"{osc_label} + LA + UART"
        elif has_osc:
            metodo = f"{osc_label} + UART"
        elif has_t_la:
            # O analisador suporta 24 MHz, mas as campanhas foram amostradas a
            # --la-rate (padrão 100 kHz); a taxa real vem do cabeçalho do CSV.
            taxas = set()
            for f in la_files:
                with open(f, encoding="ascii") as fh:
                    mt = re.search(r"samplerate_hz=(\d+)", fh.readline())
                if mt:
                    taxas.add(int(mt.group(1)))
            taxa = f"{min(taxas) // 1000} kHz" if taxas else "taxa ?"
            metodo = f"LA {taxa} (PA0) + UART"
        elif la_files:
            metodo = "LA CSV parcial + UART"
        else:
            metodo = "UART (host)"
        campaigns.append({
            "campanha": f"#{idx:02d}", "experiment": e, "data_hora": dt_str,
            "configs": n_configs, "algoritmos": ", ".join(sorted(algs_e)),
            "flags": ", ".join(sorted(opts_e)), "observacoes": n_e, "instrumentacao": metodo,
        })
    return add_execution_order(pd.DataFrame(rows)), pd.DataFrame(campaigns)


TELEMETRY_EXTRA = [
    "timestamp",
    "t_total_ms",
    "t_osc_ms",
    "id_ref_ms",
    "is_warmup",
    "current_ma_mean",
    "current_ma_peak",
    "v_sut_v_mean",
    "power_mw_mean",
    "energy_uj",
    "shunt_ohm",
    "osc_clipped_samples",
    "mcu_temp_c",
    "kem_rc",
    "ecdh_host_check",
    "rng_seed",
]


def add_telemetry_fields(obs: pd.DataFrame, files: list[str]) -> pd.DataFrame:
    """Completa o observations.csv com campos que só existem na telemetria.

    O observations.csv das campanhas novas não traz timestamp nem t_total_ms
    (necessários para a ordem real e a carga de trabalho). Cada telemetry_*.json
    é uma configuração (e bloco), na ordem de execução; as linhas da mesma
    configuração no observations.csv, ordenadas por run_order, correspondem
    a ela registro a registro.
    """
    falta = [c for c in TELEMETRY_EXTRA if c not in obs]
    if not falta or not files:
        return obs
    obs = obs.copy()
    for c in falta:
        obs[c] = None
    chave = ["algorithm", "variant", "optimization"]
    tem_bloco = "block" in obs
    for f in files:
        m = TELEMETRY.match(os.path.basename(f))
        if not m:
            continue
        g = m.groupdict()
        sel = ((obs.algorithm == g["alg"]) & (obs.variant == g["variant"])
               & (obs.optimization == "-" + (g["opt"] or "O3")))
        if tem_bloco and g["block"]:
            sel &= obs.block == int(g["block"])
        idx = obs.loc[sel].sort_values("run_order").index
        tel = _read_telemetry(f)
        if len(tel) != len(idx):
            print(f"[prepare] aviso: {os.path.basename(f)} tem {len(tel)} registros e o "
                  f"observations.csv {len(idx)}; campos da telemetria não copiados")
            continue
        for c in falta:
            obs.loc[idx, c] = [r.get(c) for r in tel]
    return obs


def add_execution_order(hist: pd.DataFrame) -> pd.DataFrame:
    """Garante run_order, block, block_order e repetition em todas as campanhas.

    Campanhas com observations.csv já trazem essas colunas. Nas que só têm
    telemetry_*.json, elas são reconstruídas a partir dos timestamps:
      run_order    ordem global de execução dentro da campanha
      block        bloco da configuração (sufixo _bNN do arquivo; 1 se não houver)
      block_order  posição do bloco na campanha (ordem do 1º timestamp do bloco)
      repetition   repetição da operação dentro da configuração, somando os blocos
    """
    cols = ["run_order", "block", "block_order", "repetition"]
    for col in cols:
        if col not in hist:
            hist[col] = np.nan
    falta = hist.groupby("experiment")[cols].transform(lambda s: s.isna().any()).any(axis=1)
    if falta.any():
        h = hist.loc[falta].copy()
        if h.run_order.isna().any():
            h["_ts"] = pd.to_datetime(h.timestamp, format="ISO8601")
            h = h.sort_values(["experiment", "_ts"], kind="stable")
            h["run_order"] = h.groupby("experiment").cumcount() + 1
        h = h.sort_values(["experiment", "run_order"], kind="stable")
        h["block"] = h.block.fillna(1)
        inicio = h.groupby(["experiment", *CONFIG, "block"])["run_order"].transform("min")
        h["block_order"] = h.assign(_ini=inicio).groupby("experiment")["_ini"].rank(method="dense")
        h["repetition"] = h.groupby(["experiment", *CONFIG, "operation"]).cumcount() + 1
        hist.loc[h.index, cols] = h[cols]
    for col in cols:
        hist[col] = hist[col].astype("Int64")
    return hist


def la_clock_file(path: str) -> tuple[pd.DataFrame, int]:
    """Extrai, de um CSV do analisador, uma linha por operação medida.

    Antes de cada janela o firmware emite n pulsos de ID (n = 1..4 para
    K/E/D/M) gerados por delay_ms_approx(), um laço com número fixo de ciclos.
    O trecho da 1ª subida de ID até a subida da janela (ref_ms) tem, portanto,
    duração proporcional ao período do clock do MCU: ref_ms / mediana(ref_ms)
    é o clock relativo da operação (> 1 = MCU mais lento).
    """
    with open(path, encoding="ascii") as fh:
        m = re.search(r"samplerate_hz=(\d+)", fh.readline())
    rate = int(m.group(1)) if m else -1
    la = pd.read_csv(path, comment="#", header=0, usecols=[1, 2], names=["t", "d"],
                     dtype={"t": "float64", "d": "int8"}, engine="c")
    d = la.d.to_numpy()
    idx = np.flatnonzero(np.diff(d) != 0) + 1
    t, v = la.t.to_numpy()[idx], d[idx]
    sub, des = t[v == 1], t[v == 0]
    if len(sub) == 0:
        return pd.DataFrame(), rate
    des = des[des > sub[0]]
    k = min(len(sub), len(des))
    w = (des[:k] - sub[:k]) * 1000
    s0 = sub[:k]
    # Pulsos de ID: alguns ms (o laço de atraso muda com -O3/-Os). Janelas: > 40 ms
    # (K/E/D) ou ~0,02 ms (M).
    eh_id = (w > 0.5) & (w < 20)
    rows, j = [], 0
    while j < k:
        if not eh_id[j]:
            j += 1
            continue
        j0 = j
        while j < k and eh_id[j]:
            j += 1
        if j < k and (j - j0) in LA_OPS:
            rows.append((LA_OPS[j - j0], (s0[j] - s0[j0]) * 1000, w[j], s0[j]))
        j += 1
    out = pd.DataFrame(rows, columns=["operation", "ref_ms", "lat_la_ms", "t_s"])
    out["i"] = out.groupby("operation").cumcount()
    return out, rate


def load_la_clock(exp_dir: Path, cache: Path | None = None) -> pd.DataFrame:
    """la_clock_file() para todos os CSVs do analisador, com cache por data de modificação."""
    files = sorted(glob.glob(str(exp_dir / "exp_*" / "raw" / "la_*.csv")))
    if cache is not None and cache.is_file() and files and \
            cache.stat().st_mtime > max(os.path.getmtime(f) for f in files):
        return pd.read_csv(cache)
    parts = []
    for f in files:
        m = LA_CSV.match(os.path.basename(f))
        if not m:
            continue
        g = m.groupdict()
        ops, rate = la_clock_file(f)
        if ops.empty:
            continue
        parts.append(ops.assign(
            experiment=Path(f).parts[-3], algorithm=g["alg"], variant=g["variant"],
            optimization="-" + (g["opt"] or "O3"), clock_mhz=float(g["clk"] or 20),
            block=int(g["block"]) if g["block"] else 1, samplerate_hz=rate))
    res = pd.concat(parts, ignore_index=True) if parts else pd.DataFrame()
    if cache is not None:
        res.to_csv(cache, index=False)
    return res


def hex_bytes(path: str) -> int:
    """Soma os bytes dos registros de dados (tipo 00) de um Intel HEX."""
    n = 0
    with open(path, encoding="ascii") as fh:
        for line in fh:
            if line.startswith(":") and line[7:9] == "00":
                n += int(line[1:3], 16)
    return n


def load_flash(exp_dir: Path) -> pd.DataFrame:
    hx = []
    for bcsv in sorted(glob.glob(str(exp_dir / "exp_*" / "raw" / "builds.csv"))):
        bdf = pd.read_csv(bcsv)
        bdf["src"] = Path(bcsv).parts[-3]
        hx.extend(bdf.to_dict(orient="records"))
    for f in sorted(glob.glob(str(exp_dir / "exp_*" / "bin" / "*.hex"))):
        m = HEX.match(os.path.basename(f))
        if m:
            d = m.groupdict()
            hx.append({
                "algorithm": d["alg"],
                "variant": d["variant"],
                "optimization": "-" + d["opt"],
                "flash_b": hex_bytes(f),
                "src": Path(f).parts[-3],
            })
    flash = (pd.DataFrame(hx)
             .groupby(["algorithm", "variant", "optimization"], as_index=False)
             .last())
    flash["flash_kb"] = (flash.flash_b / 1024.0).round(2)
    flash["flash_free_pct"] = (100 * (FLASH_TOTAL_B - flash.flash_b) / FLASH_TOTAL_B).round(2)
    return flash


def select_main_experiment(hist: pd.DataFrame, requested: str | None = None, exp_dir: Path | None = None) -> str:
    """Seleciona a campanha principal: fixada > última 'final' completa > última com osciloscópio > última LA."""
    if requested:
        if requested not in set(hist["experiment"].unique()):
            raise SystemExit(f"[prepare] erro: experimento '{requested}' não encontrado em data/experiments/")
        return requested

    phase_map: dict[str, str] = {}
    if exp_dir is not None and (exp_dir / "catalog.csv").is_file():
        cat = pd.read_csv(exp_dir / "catalog.csv")
        if "phase" in cat:
            phase_map = dict(zip(cat["experiment"], cat["phase"]))

    has_hw = hist["t_la_ms"].notna()
    if "t_osc_ms" in hist:
        has_hw |= hist["t_osc_ms"].notna()
    if "energy_uj" in hist:
        has_hw |= hist["energy_uj"].notna()

    hw = hist[has_hw]
    if hw.empty:
        return LA_EXP
    perfil = hw.groupby("experiment").agg(
        n_alg=("algorithm", "nunique"),
        n_obs=("experiment", "size"),
        opts=("optimization", lambda s: set(s)),
        has_osc=("energy_uj", lambda s: s.notna().any()) if "energy_uj" in hw else ("experiment", lambda _: False),
    )
    perfil["n_cfg"] = hw.groupby("experiment").apply(
        lambda g: len(g[["algorithm", "variant", "optimization"]].drop_duplicates())
    )
    principal = perfil[
        (perfil.n_alg >= 3) & (perfil.n_cfg >= 12) & perfil.opts.map(lambda o: {"-O3", "-Os"} <= o and "-O0" not in o)
    ]
    if principal.empty:
        principal = perfil[
            (perfil.n_alg >= 3) & perfil.opts.map(lambda o: {"-O3", "-Os"} <= o and "-O0" not in o)
        ]
    final_principal = principal[principal.index.map(lambda e: phase_map.get(e) == "final")]
    if len(final_principal):
        return sorted(final_principal.index)[-1]
    osc_principal = principal[principal.has_osc]
    if len(osc_principal):
        return sorted(osc_principal.index)[-1]
    return sorted(principal.index)[-1] if len(principal) else LA_EXP


def main() -> None:
    ap = argparse.ArgumentParser(description="Ingestão de dados brutos -> data/results/processed/")
    ap.add_argument(
        "--experiment",
        default=os.environ.get("MAIN_EXPERIMENT") or None,
        help="Fixa a campanha principal (padrão: env MAIN_EXPERIMENT ou última campanha completa de LA)",
    )
    args = ap.parse_args()

    root = find_root(Path(__file__).parent)
    exp_dir = root / "data" / "experiments"
    results_dir = Path(os.environ.get("RESULTS_DIR", root / "data" / "results"))
    if not results_dir.is_absolute():
        results_dir = root / results_dir
    out = results_dir / "processed"
    out.mkdir(parents=True, exist_ok=True)

    hist, campaigns = load_history(exp_dir)
    hist.to_csv(out / "bench_history_tidy.csv", index=False)
    campaigns.to_csv(out / "campaigns_history.csv", index=False)

    # Campanha principal: fixada via --experiment/MAIN_EXPERIMENT ou a mais recente completa de hardware
    # (prioriza osciloscópio, fallback LA; sem -O0). A campanha -O0 vai para bench_O0_tidy.csv.
    hw = hist[hist.t_osc_ms.notna() | hist.t_la_ms.notna()]
    perfil = hw.groupby("experiment").agg(
        n_alg=("algorithm", "nunique"), opts=("optimization", lambda s: set(s)))
    la_exp = select_main_experiment(hist, requested=args.experiment, exp_dir=exp_dir)

    # Descarta rodadas de aquecimento (is_warmup) e quadros seriais truncados
    # (status != "OK") nas bases analíticas, preservando ambos em bench_history_tidy.csv.
    not_warmup = ~hist["is_warmup"].fillna(False).astype(bool) if "is_warmup" in hist else pd.Series(True, index=hist.index)
    status_ok = (hist["status"].fillna("OK") == "OK") if "status" in hist else pd.Series(True, index=hist.index)

    def _tag_timing_source(frame: pd.DataFrame) -> pd.Series:
        return np.where(
            frame["t_osc_ms"].notna(),
            "osc_pa0",
            np.where(frame["t_la_ms"].notna(), "la_pa0", "uart_host"),
        )

    df = hist[(hist.experiment == la_exp) & not_warmup & status_ok].copy()
    df["t_uart_host_ms"] = df["t_exec_ms"]
    df["timing_source"] = _tag_timing_source(df)
    df["t_exec_ms"] = df["latency_ms"]
    df.to_csv(out / "bench_tidy.csv", index=False)

    o0_exps = sorted(perfil[perfil.opts.map(lambda o: "-O0" in o)].index)
    o0 = hist[(hist.experiment == o0_exps[-1]) & not_warmup & status_ok].copy() if o0_exps else hist.iloc[0:0].copy()
    o0["t_uart_host_ms"] = o0["t_exec_ms"]
    o0["timing_source"] = _tag_timing_source(o0)
    o0["t_exec_ms"] = o0["latency_ms"]
    o0.to_csv(out / "bench_O0_tidy.csv", index=False)

    falhas = sorted(glob.glob(str(exp_dir / "exp_*" / "raw" / "build_failures.csv")))
    bf = (pd.concat([pd.read_csv(f).assign(src=Path(f).parts[-3]) for f in falhas])
          .drop_duplicates(["algorithm", "variant", "optimization"], keep="last")
          if falhas else pd.DataFrame(columns=["algorithm", "variant", "optimization",
                                               "clock_mhz", "reason", "src"]))
    bf.to_csv(out / "build_failures.csv", index=False)

    sub = hist[(hist.experiment == la_exp) & not_warmup & (hist.variant == "asm") & (hist.optimization == "-O3")]
    overhead = sub.groupby(["algorithm", "operation"]).agg(
        la_gpio_ms=("latency_ms", "mean"),
        uart_host_ms=("t_exec_ms", "mean"),
        payload_bytes=("payload_bytes", "first"),
    ).reset_index()
    overhead["overhead_uart_ms"] = overhead.uart_host_ms - overhead.la_gpio_ms
    overhead.round(2).to_csv(out / "la_vs_uart_overhead.csv", index=False)

    load_flash(exp_dir).to_csv(out / "flash_sizes.csv", index=False)

    clk = load_la_clock(exp_dir, cache=out / "la_clock.csv")

    print(f"[prepare] {len(campaigns)} campanhas, {len(hist)} observações; "
          f"campanha LA: {len(df)} observações; campanha -O0: {len(o0)} observações; "
          f"la_clock: {len(clk)} operações -> {out}")


if __name__ == "__main__":
    main()
