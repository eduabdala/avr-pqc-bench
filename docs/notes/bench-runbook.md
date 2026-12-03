# Bench Execution Runbook (`avr-pqc-bench`)

Step-by-step operational guide to run controlled hardware campaigns on the **Arduino Nano Every (ATmega4809 @ 20 MHz)** inside the declarative Nix shell (`src/flake.nix`) via the root `Snakefile`.

---

## 1. Environment Setup (Always Inside Nix)

All tools (`snakemake`, `avr-gcc`, `avrdude`, `sigrok-cli`, `python3` + `pyyaml`/`pandas`/`pyDOE3`, `R` + `tidyverse`, `quarto`, `texlive`) are pinned by `src/flake.nix` and `src/flake.lock`.

From the **repository root**:

```bash
nix develop ./src --extra-experimental-features "nix-command flakes"
```

### One-time Linux device permissions (udev)

If opening `/dev/ttyACM0`, `/dev/usbtmc0`, or the FX2 logic analyzer reports *Permission denied*:

```bash
# Serial port (Arduino Nano Every)
sudo usermod -aG dialout "$USER"

# Keysight DSOX1102G (USBTMC)
echo 'SUBSYSTEM=="usbmisc", KERNEL=="usbtmc*", MODE="0666"' \
  | sudo tee /etc/udev/rules.d/99-usbtmc.rules

# Reload udev rules (re-plug USB cables afterward)
sudo udevadm control --reload-rules && sudo udevadm trigger
```

---

## 2. Physical Bench Wiring & Power Boundary

The SUT power boundary recorded in `metadata.csv` is **`full_board_5v_battery_mt3608_shunt_usb_data_only`**:

```text
                       S+ (regulated MT3608 output, measured with multimeter -> vdd_v)
                                       │
[Battery] ──▶ [MT3608 Step-Up] ────────┴──[ R_shunt ]──┬──▶ [Arduino Nano Every +5V pin]
                     │                                 │
                   [GND]                         CH1 probe tip (S-, post-shunt)
                     │
                     ├──▶ [Arduino Nano Every GND] ──▶ Data-only USB cable (D+, D-, GND; +5V/VCC disconnected!)
                     ├──▶ CH1 probe GND clip
                     ├──▶ CH2 probe GND clip (or Logic Analyzer GND)
                                                  [Pin D2 (PA0)] ──▶ CH2 probe tip (or Logic Analyzer D0)
```

### Critical electrical checks before powering on

1. **Data-only USB cable (VCC disconnected, GND kept):**
   - Disconnect the red `+5V` wire in the USB cable so 100% of board current flows from the battery through the MT3608 and `R_shunt` (zero current leakage from the host USB rail).
   - Keep **USB GND** connected to the common GND rail so UART (`TX`/`RX`) and UPDI flashing work reliably.
2. **Probe ground safety (Keysight DSOX1102G):**
   - `CH1` and `CH2` BNC shields are tied together and to mains earth/USB GND.
   - Connect **both probe GND clips exclusively to common GND** — never across the high-side shunt (`+5V`).
3. **Shunt sizing (`1 Ω 1% 1/4 W` metal-film resistors):**
   - With `mode: "highside_vdrop"` (no current-sense amplifier), the Nano Every board draws ~`25–40 mA`.
   - **Recommended:** **10× `1 Ω 1%` in series (`10.0 Ω ±0.32%`)** with MT3608 trimpot set to **`5.30 V`** at `S+` → `~300 mV` drop across the shunt and `~5.00 V` at the board `+5V` pin (`S-`).
   - *(Alternative: 5× `1 Ω` in series = `5.0 Ω` with `S+ ≈ 5.15 V` → `~150 mV` drop. A single `1 Ω` resistor yields only `~30 mV` over a `5 V` rail and is best paired with a GND-referenced high-side amplifier such as INA180/INA240 using `osc_mode=shunt_trigger`.)*
   - Add a `100 µF` electrolytic + `100 nF` ceramic decoupling capacitor on `S+` (MT3608 output, before the shunt) to smooth the 1.2 MHz switching ripple.
4. **DSOX1102G vertical offset limit (`10×` vs `1×` probe):**
   - To center `CH1` around `~5 V` in `highside_vdrop` mode:
     - **Probe switch `10×`** (`probe_attenuation: 10.0`, default): supports `v_scale_v: 0.10` (`100 mV/div`, offset range ±20 V).
     - **Probe switch `1×`** (`probe_attenuation: 1.0`): offset range is ±2 V at `≤100 mV/div`, so set **`v_scale_v: 0.20`** (`200 mV/div`, offset range ±25 V).
5. **Multimeter calibration before each campaign:**
   - Start with a **fully charged battery**.
   - Measure actual `shunt_ohm` and `vdd_v` (`S+` at MT3608 output) under load, update `src/config.yaml` (or pass via `--config`), and verify `S+` again at the end of the campaign.

---

## 3. Scenario A — Validation Pilot with 24 MHz 8-Channel Logic Analyzer (No Oscilloscope)

Use this run to verify the complete hardware/software stack (battery + shunt + data-only USB + randomized blocks + saved warm-up + `ecdh asm` fix + UART pacing + `mcu_temp_c`) before connecting the oscilloscope.

### Step-by-step

```bash
# 1. Enter Nix shell (from repo root)
nix develop ./src --extra-experimental-features "nix-command flakes"

# 2. Verify board serial port and FX2LAFW 24 MHz logic analyzer
ls /dev/ttyACM*
sigrok-cli --scan

# 3. (Optional) Pre-check that all 12 firmwares compile cleanly
snakemake -j1 firmware

# 4. Run validation pilot (10 measured reps in 2 blocks + 3 saved warm-ups/block @ 1 MHz)
snakemake -j1 experiment --config \
  use_osc=0 use_la=1 la_rate=1000000 \
  iterations=10 blocks=2 warmup=3 \
  tag=piloto_bateria_la
```

### Why `la_rate=1000000` (1 MHz) on a 24 MHz 8-channel FX2 analyzer?
- `sigrok-cli` records continuously at 1 byte/sample across the entire block (`D0`–`D7` packed in 1 byte; active channel auto-detected by `decode_la_pulses()`).
- At **1 MHz (`1 µs` resolution)**: 10× finer than legacy 100 kHz campaigns (`#17`–`#19`), matches the 6-decimal-place `t_s` precision in `save_la_csv()`, and keeps each long `ECDH ref` block (~225 s) around ~225 MB (vs. ~5.4 GB at 24 MHz).
- If USB bandwidth warnings appear, lower to `la_rate=500000` (`2 µs` resolution).

### What to verify after Scenario A finishes
1. Open `data/experiments/exp_*_pilot_piloto_bateria_la_*/metadata.csv`:
   - `errors_truncated == 0`
   - `errors_crypto_fail == 0` (confirms `ecdh asm` passes 100% validation!)
   - `warmup_observations` and `measured_observations` match expectations.
2. Open `analysis/analise.html`:
   - `segue_plano == TRUE` (randomized block order verified).
   - CTRU-Light `+10 ms` artificial bimodality is gone.
   - `mcu_temp_c` recorded in `raw/observations.csv` and `is_warmup=True` rows preserved in raw data but excluded from `bench_tidy.csv`.

---

## 4. Scenario B — Pilot & Archival Final Campaign with Keysight DSOX1102G

Once Scenario A passes, connect the **Keysight InfiniiVision DSOX1102G** via USB (`CH1` = Nano Every `+5V` post-shunt, `CH2` = `PA0`/`D2`, both GND clips on common GND).

### Step 1: Verify USBTMC connectivity & 1-round smoke test

```bash
# Inside `nix develop ./src`:
snakemake -j1 osc_check

# Test ECDH asm + CH1 vertical scale (check zero ADC clipping & valid crypto)
snakemake -j1 osc_test --config \
  alg=ecdh variant=asm opt=-O3 \
  osc_mode=highside_vdrop vdd_v=5.30 shunt_ohm=10.0
```

Check console output:
- `KEM validation : OK` and no `[ERROR] ECDH` lines.
- No `[OSC] WARNING: CH1 ADC clipping detected`.
- `t_osc` and `id_ref` are reported alongside `E_op`, `I_mean`, `P_mean`.

### Step 2: Refined DSOX1102G pilot (size `N` and verify warm-up)

```bash
snakemake -j1 experiment --config \
  iterations=15 blocks=3 warmup=3 \
  osc_mode=highside_vdrop vdd_v=5.30 shunt_ohm=10.0 \
  tag=piloto_dsox1102g
```

Inspect `raw/baseline_idle.csv`, `metadata.csv` (`osc_clipped_runs == 0`), warm-up stability (`is_warmup == True` rows), and Jain Cap. 13.9 required sample size $n = (100\, z\, s / (r\, \bar{y}))^2$ for both latency and `energy_uj`.

### Step 3: Archival Final Campaign (`experiment_final`)

1. Commit any config adjustments (`src/config.yaml`) so `git status` is **100% clean** (`experiment_final` enforces `--require-clean-git`).
2. Run with a freshly charged battery:

```bash
snakemake -j1 experiment_final --config \
  iterations=30 blocks=5 warmup=3 \
  osc_mode=highside_vdrop vdd_v=5.30 shunt_ohm=10.0 \
  tag=definitiva
```

This produces a self-contained pure-CSV archival bundle under `data/experiments/exp_<ts>_final_definitiva_<id>/`:
- `metadata.csv` (tidy `section,key,value`: git HEAD, Nix `flake.lock` hash, `avr-gcc`/`avrdude`/OS versions, SUT power boundary, DSOX1102G `*IDN?`, integrity counters)
- `config.yaml`, `experiment.csv`, `schedule.csv`, `SHA256SUMS`
- `code/` (`git_commit.txt`, `git_diff.patch`, `src_snapshot.tar.gz`)
- `bin/` (`.hex`, `.elf`, `.map`, `build_sizes.csv`)
- `raw/` (`observations.csv`, `baseline_idle.csv`, `telemetry_*.csv`, `console_*.log`, pure CSV `osc_*/osc_*.csv` traces)

And automatically updates `data/experiments/catalog.csv`, `data/results/`, and `analysis/analise.html` (prioritizing `phase == "final"`).

### Step 4: Verify checksums & build final paper/slides

```bash
(cd data/experiments/exp_*_final_* && sha256sum -c SHA256SUMS)
snakemake -j1 paper slides
```

---

## 5. Workload, Block Sizing, Warm-up & Duration Budget (Jain Steps 7–8)

### Workload definition & Jain Ch. 4–5 justification (1 round = `BM`)
Under Raj Jain's taxonomy (Ch. 4–5), this is a **synthetic protocol benchmark** declared in `src/config.yaml` (`workload:`) and persisted in `metadata.csv`:
- **Services exercised:** full `K (KeyGen)` → `E (Encaps)` → `D (Decaps)` → `M (MsgCrypt)` with end-to-end secret validation (functional service equivalence for ECDH `secp256r1`). On every round, `M` executes the balanced payload levels `{16, 32, 64}` B (within the 64 B `msg_buf` SRAM ceiling) in randomized order with fresh random printable ASCII content, verified byte-for-byte on the host and analyzed as separate homogeneous cells by `payload_bytes`.
- **Level of detail:** fixed intra-round order `K → E → D → M` (required by cryptographic data dependencies between `pk`, `ct`, and `ss`), while inter-configuration blocks are randomized; measuring each service individually allows composing arbitrary IoT session profiles (ephemeral 1:1:1 vs. static-key 1:N).
- **Representativeness & repeatability:** fresh host entropy (`os.urandom`) is injected via `'S'` (`64 B` for Kyber-512/ECDH, `128 B` for CTRU-Light) **outside** the `PA0` window and logged in `rng_seed` for bit-exact replay; die temperature (`'T'`, `mcu_temp_c`) is read once per round outside `PA0`, with a fixed `--delay 0.05` (50 ms) between commands.

Approximate wall-clock cost per round across all 12 configurations (`3 algs × 2 variants × 2 opts`):
- `ctru-light asm`: ~0.5 s | `ctru-light ref`: ~0.8 s
- `kyber512 asm`: ~1.2 s | `kyber512 ref`: ~2.0 s
- `ecdh asm`: ~13.2 s | `ecdh ref`: ~28.5 s
- **Total for 1 round across all 12 configs:** `~92 s` (~1.54 min).

### Recommended sizing per phase

Each block runs `warmup + (iterations / blocks)` rounds, so each configuration executes `iterations + blocks × warmup` total rounds (warm-up rows are saved with `is_warmup=true` and excluded only in `analysis/prepare.py`).

| Phase | `iterations` (measured) | `blocks` | Measured / block | `warmup` / block | Total rounds / config | Total Flash writes (`12 × blocks`) | Est. wall-clock time |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **Scenario A — LA validation pilot** | `10` | `2` | `5` | `3` | `16` | `24` (~3 min) | **~30 min** |
| **Scenario B — DSOX1102G pilot** | `15` | `3` | `5` | `3` | `24` | `36` (~4 min) | **~50–60 min** |
| **Scenario B — Archival final (`config.yaml`)** | `30` | `5` | `6` | `3` | `45` | `60` (~7 min) | **~1h35–1h55** |
| **Scenario B — Archival final (fewer warm-ups)** | `30` | `3` | `10` | `3` | `39` | `36` (~4 min) | **~1h20–1h35** |

### Experimental sizing rules (Raj Jain, Ch. 13 & 16–18)
1. **Why `blocks = 3..5` (never `1`):** interleaving each configuration across 3–5 randomized blocks breaks confounding between execution time and factor levels, enabling direct block-drift estimation (`block_order`) while using `<0.6%` of the ATmega4809's 10,000-cycle Flash endurance.
2. **Validating `warmup = 3`:** inspect `mcu_temp_c` and `id_ref_ms` across rounds `1..8` of each pilot block (especially `ctru-light`, where 3 rounds last only ~1.5–2.5 s vs. ~40–85 s for `ecdh`). Increase to `warmup = 5` if `ctru-light` still shows transient clock drift after round 3.
3. **Validating `iterations` ($N$) from the DSOX1102G pilot:** apply Jain's sample-size formula $n = (100\, z_{0.975}\, s / (r\, \bar{y}))^2$ for **both** latency and `energy_uj` (target precision $r = 1\%$). `N = 30` satisfies CLT and ±1% latency precision; increase `N` (e.g., `50` across `5` blocks) only if energy CV exceeds ~2.5%.
4. **Battery & disk budget:** a 2-hour final run draws `~150 mAh` from a 3.7 V Li-Ion pack (well inside the MT3608's flat regulation band) and writes `~1.0–1.3 GB` of pure CSV waveforms (`2,160` traces × `20,000` points). Keep `observations.csv`, `metadata.json`, `code/`, `bin/`, and `SHA256SUMS` in Git; archive large raw `osc_*.csv` traces compressed or in a release/Zenodo bundle.

