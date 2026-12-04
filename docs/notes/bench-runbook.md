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

# Keysight MSOX3014T (USBTMC)
echo 'SUBSYSTEM=="usbmisc", KERNEL=="usbtmc*", MODE="0666"' \
  | sudo tee /etc/udev/rules.d/99-usbtmc.rules

# Reload udev rules (re-plug USB cables afterward)
sudo udevadm control --reload-rules && sudo udevadm trigger
```

---

## 2. Physical Bench Wiring & Power Boundary

The SUT power boundary recorded in `metadata.csv` is **`full_board_5v_battery_mt3608_shunt_usb_data_only`**:

```text
                       S+ (regulator output, before R_shunt) ──▶ CH3 probe tip
                                       │
[Battery] ──▶ [MT3608 Step-Up] ────────┴──[ R_shunt ]──┬──▶ [Arduino Nano Every +5V pin]
                     │                                 │
                   [GND]                         CH1 probe tip (S-, post-shunt)
                     │
                     ├──▶ [Arduino Nano Every GND] ──▶ Data-only USB cable (D+, D-, GND; +5V/VCC disconnected!)
                     ├──▶ CH1 probe GND clip
                     ├──▶ CH2 and CH3 probe GND clips (or Logic Analyzer GND)
                                                  [Pin D2 (PA0)] ──▶ CH2 probe tip (or Logic Analyzer D0)
```

### Critical electrical checks before powering on

1. **Data-only USB cable (VCC disconnected, GND kept):**
   - Disconnect the red `+5V` wire in the USB cable so 100% of board current flows from the battery through the MT3608 and `R_shunt` (zero current leakage from the host USB rail).
   - Keep **USB GND** connected to the common GND rail so UART (`TX`/`RX`) and UPDI flashing work reliably.
2. **Probe ground safety (Keysight MSOX3014T):**
   - `CH1`, `CH2` and `CH3` BNC shields are tied together and to mains earth/USB GND.
   - Connect **both probe GND clips exclusively to common GND** — never across the high-side shunt (`+5V`).
3. **Shunt sizing (`1 Ω 1% 1/4 W` metal-film resistors):**
   - With `mode: "three_channel"` (no current-sense amplifier), the Nano Every board draws ~`25–40 mA`.
   - **Recommended:** **10× `1 Ω 1%` in series (`10.0 Ω ±0.32%`)** with MT3608 trimpot set to **`5.30 V`** at `S+` → `~300 mV` drop across the shunt and `~5.00 V` at the board `+5V` pin (`S-`).
   - *(Alternative: 5× `1 Ω` in series = `5.0 Ω` with `S+ ≈ 5.15 V` → `~150 mV` drop. A single `1 Ω` resistor yields only `~30 mV` over a `5 V` rail and is best paired with a GND-referenced high-side amplifier such as INA180/INA240 using `osc_mode=shunt_trigger`.)*
   - Add a `100 µF` electrolytic + `100 nF` ceramic decoupling capacitor on `S+` (MT3608 output, before the shunt) to smooth the 1.2 MHz switching ripple.
4. **MSOX3014T physical setup (rear USB-B, `10×` probes & anti-short rule):**
   - **Rear USB-B (`USB DEVICE`) port:** Connect the Linux host to the **rear-panel square USB-B port** on the Keysight MSOX3014T (not the front USB-A host port).
   - **All probes on `10×`:** Set `CH1`, `CH2` and `CH3` probes physically to `10×` (`osc_probe=10.0`, default). The script configures `:CHANnelN:PROBe 10` for the three channels automatically, and `10×` is required to apply a `~5.1 V` vertical offset at `v_scale_v=0.10` (`100 mV/div`, offset range ±20 V). *(If forced to use `1×` probes, set `osc_probe=1.0 osc_vscale=0.20` on all probes and CLI.)*
   - **Zero manual front-panel scaling needed:** `oscilloscope.py` automatically configures DC coupling, 16-bit High-Resolution mode (`HRESolution`), vertical scales/offsets, `CH2` rising-edge trigger (`2.5 V`), `SINGLE` capture, and per-operation/per-clock horizontal timebase via SCPI.
   - **Probe connection table (NEVER clip GND onto `+5V` / `S+` / `S-`):**
     - `CH1` (yellow) tip → Arduino Nano Every `+5V` pin (`S-`, post-shunt) | `CH1` GND clip → **common GND**
     - `CH2` (green) tip → Arduino Nano Every `D2` (`PA0`) | `CH2` GND clip → **common GND**
     - `CH3` (blue) tip → `S+` (regulator output, before `R_shunt`) | `CH3` GND clip → **common GND**
   - **Current calculation:** `v_shunt(t) = V_CH3(t) − V_CH1(t)` and `I(t) = v_shunt(t) / shunt_ohm`, sample by sample. `vdd_v` only centers the `CH1`/`CH3` vertical window; it no longer enters the current. Keep `CH1` and `CH3` on the same probe type and scale, and run a zero-current check (`osc_shunt_offset`) to cancel any inter-channel offset.
   - **Charger module (e.g. TP4056) isolation rule:** Charge the 18650 cell to `4.20 V` **before** the session, then **unplug the charger USB/mains cable completely** during measurements so the battery remains galvanically isolated (no mains ground loop or switching noise).
5. **Multimeter calibration before each campaign:**
   - Start with a **fully charged battery** (e.g., 18650 3.6 V 2600 mAh at `≥ 4.10 V` under load; check `V_open - V_load < 0.15 V`).
   - Wait **~2 minutes** powered on for thermal stabilization of the ATmega4809 `OSC20M` internal RC oscillator.
   - Measure actual `shunt_ohm` and the nominal `vdd_v` (`S+` at MT3608 output) under load, pass them via `--config`, and re-check `S+` and `V_bat` at the end of the campaign.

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

## 4. Scenario B — Pilot & Archival Final Campaign with Keysight MSOX3014T

Once Scenario A passes, connect the **Keysight InfiniiVision MSOX3014T** via USB (`CH1` = Nano Every `+5V` post-shunt, `CH2` = `PA0`/`D2`, `CH3` = `S+` before the shunt, all GND clips on common GND).

### Step 1: Verify USBTMC connectivity, calibrate the CH3−CH1 offset & 1-round smoke test

```bash
# On the bench PC, make sure the latest code is checked out:
git pull origin main

# Inside `nix develop ./src`:
snakemake -j1 osc_check

# Offset calibration: put BOTH the CH1 and CH3 tips on S+, run this, note `osc_shunt_offset=`,
# then move the CH1 tip back to S- (Nano Every +5V pin).
snakemake -j1 osc_offset --config vdd_v=5.30

# Flash and test ECDH asm (zero ADC clipping, valid crypto, every op captured)
snakemake -j1 flash --config alg=ecdh variant=asm opt=-O3 clock=20
snakemake -j1 osc_test --config \
  alg=ecdh variant=asm opt=-O3 \
  osc_mode=three_channel vdd_v=5.30 shunt_ohm=10.0 osc_shunt_offset=<value>
```

Check console output:
- `KEM validation : OK` and no `[ERROR] ECDH` lines.
- Every operation (K, E, D, M) prints `[OSC] E_op=...`; no `timed out waiting for trigger` and no `scope did not report armed`.
- No `[OSC] WARNING: CH1/CH3 ADC clipping detected`.
- `t_osc` and `id_ref` are reported alongside `E_op`, `I_mean`, `P_mean`, and `id_ref` is identical (±0.05 ms) across rounds of the same operation and build. Its absolute value depends on the firmware build (`delay_ms_approx` is uncalibrated; ~7.6 ms per ID pulse + ~9.5 ms gap on `ctru-light asm -Os`).
- Saved traces can be checked with `python3 src/bench/oscilloscope.py --inspect <osc_*.csv>` (`pretrigger_ms ≈ 0`, `starts_high == False`, `id_pulses_seen == id_pulses_expected`).

### Step 2: Refined MSOX3014T pilot (size `N` and verify warm-up)

```bash
snakemake -j1 experiment --config \
  iterations=15 blocks=3 warmup=3 \
  osc_mode=three_channel vdd_v=5.30 shunt_ohm=10.0 osc_shunt_offset=<value> \
  tag=piloto_msox3014t
```

Inspect `raw/baseline_idle.csv`, `metadata.csv` (`osc_clipped_runs == 0`), warm-up stability (`is_warmup == True` rows), and Jain Cap. 13.9 required sample size $n = (100\, z\, s / (r\, \bar{y}))^2$ for both latency and `energy_uj`.

### Step 3: Archival Final Campaign (`experiment_final`)

1. Commit any config adjustments (`src/config.yaml`) so `git status` is **100% clean** (`experiment_final` enforces `--require-clean-git`).
2. Run with a freshly charged battery:

```bash
snakemake -j1 experiment_final --config \
  iterations=30 blocks=5 warmup=3 \
  osc_mode=three_channel vdd_v=5.30 shunt_ohm=10.0 osc_shunt_offset=<value> \
  tag=definitiva
```

This produces a self-contained pure-CSV archival bundle under `data/experiments/exp_<ts>_final_definitiva_<id>/`:
- `metadata.csv` (tidy `section,key,value`: git HEAD, Nix `flake.lock` hash, `avr-gcc`/`avrdude`/OS versions, SUT power boundary, MSOX3014T `*IDN?`, integrity counters)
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
| **Scenario B — MSOX3014T pilot** | `15` | `3` | `5` | `3` | `24` | `36` (~4 min) | **~50–60 min** |
| **Scenario B — Archival final (`config.yaml`)** | `30` | `5` | `6` | `3` | `45` | `60` (~7 min) | **~1h35–1h55** |
| **Scenario B — Archival final (fewer warm-ups)** | `30` | `3` | `10` | `3` | `39` | `36` (~4 min) | **~1h20–1h35** |

### Experimental sizing rules (Raj Jain, Ch. 13 & 16–18)
1. **Why `blocks = 3..5` (never `1`):** interleaving each configuration across 3–5 randomized blocks breaks confounding between execution time and factor levels, enabling direct block-drift estimation (`block_order`) while using `<0.6%` of the ATmega4809's 10,000-cycle Flash endurance.
2. **Validating `warmup = 3`:** inspect `mcu_temp_c` and `id_ref_ms` across rounds `1..8` of each pilot block (especially `ctru-light`, where 3 rounds last only ~1.5–2.5 s vs. ~40–85 s for `ecdh`). Increase to `warmup = 5` if `ctru-light` still shows transient clock drift after round 3.
3. **Validating `iterations` ($N$) from the MSOX3014T pilot:** apply Jain's sample-size formula $n = (100\, z_{0.975}\, s / (r\, \bar{y}))^2$ for **both** latency and `energy_uj` (target precision $r = 1\%$). `N = 30` satisfies CLT and ±1% latency precision; increase `N` (e.g., `50` across `5` blocks) only if energy CV exceeds ~2.5%.
4. **Battery & disk budget:** a 2-hour final run draws `~150–200 mAh` from a 3.6 V 18650 (2600 mAh) cell (`< 8%` of capacity; even a 5-hour 100-rep run draws only `~400 mAh`, ~15% of capacity, staying well inside the MT3608's flat regulation band) and writes `~1.0–1.3 GB` of pure CSV waveforms (`~3,240` traces × `20,000` points for `30/5/3`, or `~3.0 GB` for `100/5/3`). Keep `observations.csv`, `metadata.csv`, `code/`, `bin/`, and `SHA256SUMS` in Git; archive large raw `osc_*.csv` traces compressed or in a release/Zenodo bundle.

---

## 6. Complete Configurable Parameters Reference (`snakemake --config ...`)

Every experimental factor, workload knob, and instrument parameter can be overridden directly via `snakemake -j1 experiment --config key=value ...` (or `experiment_final` / `bench`):

| Category | Parameter (`--config`) | Default (`src/config.yaml`) | Example / Notes |
| :--- | :--- | :--- | :--- |
| **Factors** | `algs` (or `algorithms`) | `kyber512,ctru-light,ecdh` | `algs="kyber512,ctru-light"` (comma-separated subset) |
| | `variants` | `ref,asm` | `variants="asm"` |
| | `opts` (or `optimization`) | `Os,O3` | `opts="O3,Os"` or `opts="O3"` (leading `-` optional) |
| | `clocks` (or `clock_mhz`) | `20` | `clocks="20,10,5"` (ATmega4809 `CLKCTRL` prescaler: `20`, `10`, `5` MHz; auto-scales scope timebase & serial timeout) |
| **Design (Jain)** | `iterations` | `30` | Measured reps per config (e.g. `30`, `50`, `100`) |
| | `blocks` | `5` | Randomized Flash blocks per config (`3`–`5` recommended) |
| | `warmup` | `3` | Extra warm-up rounds per block (saved with `is_warmup=True`) |
| | `seed` | *(random)* | Fixed integer RNG seed for block schedule replay |
| **Workload** | `msg_sizes` | `16,32,64` | Balanced randomized `MsgCrypt` sizes in bytes (`1..64`; `msg_sizes=0` disables multi-size and sends 1 fixed `M`) |
| | `delay` | `0.05` | Pause in seconds between consecutive commands |
| **MSOX3014T** | `use_osc` | `1` | `1` = enabled, `0` = disabled (LA-only or UART-only) |
| | `osc_dev` | `/dev/usbtmc0` | Linux USBTMC device node |
| | `osc_mode` | `three_channel` | `three_channel` (CH1 S-, CH2 PA0, CH3 S+), `highside_vdrop`, `shunt_trigger`, or `diff` |
| | `vdd_v` | `5.30` | Nominal `S+` voltage (V); centers `CH1`/`CH3` in `three_channel`, constant supply in the 2-channel modes |
| | `shunt_ohm` | `10.0` | Multimeter-measured shunt resistance (Ω) |
| | `shunt_gain` | `1.0` | Amplifier gain (`1.0` direct shunt; `20.0`/`50.0` for INA180/240) |
| | `osc_probe` | `10.0` | Physical probe switch attenuation (`10.0` or `1.0`) |
| | `osc_vscale` | `0.10` | `CH1`/`CH3` vertical scale in V/div (`0.10` for `10×`, `≥0.20` for `1×`) |
| | `osc_trig_level` | `2.5` | Rising-edge trigger threshold on `CH2` (`PA0`) in V |
| | `osc_points` | `20000` | Waveform points per channel (`16-bit WORD HRES`) |
| | `osc_shunt_offset` | `0.0` | `CH3 − CH1` offset (V) measured by `snakemake -j1 osc_offset` with both tips on `S+` |
| | `save_waveforms` | `1` | `1` = save `raw/osc_*/osc_*.csv`, `0` = save only integrated metrics |
| **Logic Analyzer** | `use_la` | `0` | `1` = enable FX2LAFW validation capture |
| | `la_rate` | `1000000` | Sample rate in Hz (`1000000` = 1 MHz) |
| **Execution** | `port` | `/dev/ttyACM0` | Arduino Nano Every serial port |
| | `phase` | `pilot` | `pilot`, `final`, or `exploratory` (`experiment_final` forces `final`) |
| | `tag` | `msox3014t` | Label appended to campaign directory name |
| | `notes` | `""` | Free-text operator notes persisted in `metadata.csv` |
| | `retries` | `3` | Max flash+collect retries per block |
| | `resume` | `""` | Path to an interrupted campaign directory to resume |
| | `allow_dirty_git` | `0` | `1` = allow `experiment_final` on a dirty working tree |
| | `snapshot_code` | `1` | `1` = archive `code/src_snapshot.tar.gz` (always on for `final`) |

