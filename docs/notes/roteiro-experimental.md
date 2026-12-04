# Roteiro Experimental Passo a Passo (Bancada + `Snakefile`)

Guia operacional completo em português para executar a campanha experimental definitiva do **avr-pqc-bench** utilizando exclusivamente os comandos do **`Snakefile`** na raiz do repositório.

> **Configuração física desta bancada:**
> - **Sistema sob teste (SUT):** Arduino Nano Every (`ATmega4809 @ 20 MHz`, `6 KB SRAM`, `48 KB Flash`)
> - **Alimentação isolada:** Bateria `18650 (3,6 V 2.600 mAh)` → módulo step-up `MT3608` ajustado em **`S+ ≈ 5,30 V`** → **`10× 1 Ω 1% 1/4 W` em série (`10,0 Ω ±0,32%`)** → pino `+5V` do Arduino (**`S- ≈ 4,90 V`**, queda de `~400 mV` ≈ `~40 mA`)
> - **Cabo USB do Arduino:** cabo **só dados** (`D+`, `D-`, `GND`; fio vermelho `+5V` desconectado)
> - **Conferência auxiliar:** multímetro comum
> - **Instrumento principal:** **Keysight InfiniiVision MSOX3014T** (USBTMC/SCPI, `osc_mode=three_channel`, 3 canais)

### Como a corrente é calculada

| Canal | Mede | Uso |
| :--- | :--- | :--- |
| `CH1` | `S-` (pino `+5V` do Arduino, **depois** do resistor) | Tensão no SUT, `V_SUT(t)` |
| `CH2` | `D2` (`PA0`) | Gatilho: pulsos de ID + janela de execução da operação criptográfica |
| `CH3` | `S+` (saída do MT3608, **antes** do resistor) | Tensão de entrada após o regulador |

`v_shunt(t) = V_CH3(t) − V_CH1(t) − osc_shunt_offset`, `I(t) = v_shunt(t) / shunt_ohm`, `P(t) = V_CH1(t) · I(t)` e `E_op = ∫ P(t) dt` dentro da janela do `PA0`. Como `S+` é medido amostra a amostra, a queda ou o ripple do regulador não distorcem mais a corrente. `vdd_v` passa a servir só para centralizar `CH1`/`CH3` na tela.

---

## Fase 0 — Preparação antes de ir ao laboratório (5 min)

- [ ] **Carregar a 18650 até 100% (`~4,18–4,20 V`)** usando o módulo TP4056 + carregador `5 V`.
- [ ] **Desconectar completamente o carregador USB/tomada do TP4056** antes de qualquer medição (evita loop de terra e ruído de chaveamento).
- [ ] **Remover o analisador lógico FX2** da protoboard (não deixar ligado junto no pino `PA0`).
- [ ] **Notebook na tomada**, suspensão/hibernação desativadas e **≥ 10 GB livres** em disco (`df -h .`). Com 3 canais, cada forma de onda salva fica ~1,5× maior que na versão de 2 canais.
- [ ] **Atualizar o repositório** no PC da bancada e garantir árvore Git limpa (`experiment_final` exige `git status` limpo):
  ```bash
  git pull origin main
  git status
  git log --oneline -1   # deve mostrar o commit mais recente do main
  ```
- [ ] **Separar os cabos do MSOX3014T:**
  - Cabo **USB-B (quadrado, tipo impressora)** para a porta **traseira `USB DEVICE`** do osciloscópio (não usar a porta USB-A frontal).
  - **Três pontas de prova (`CH1`, `CH2` e `CH3`)**, todas do mesmo modelo, com a chavinha física em **`10×`**.

---

## Fase 1 — Esquema elétrico e conexões do Keysight MSOX3014T

```text
                       S+ (saída regulada do MT3608 ≈ 5,30 V) ──▶ CH3 ponta
                                 │
[18650] ──▶ [MT3608] ────────────┴──[ 10× 1 Ω em série (10,0 Ω) ]──┬──▶ [Arduino +5V (≈ 4,90 V)]
               │                                                   │
             [GND]                                           CH1 ponta (S-)
               │
               ├──▶ [Arduino GND] ──▶ Cabo USB só dados (D+, D-, GND; +5V cortado!)
               ├──▶ Garra jacaré GND do CH1
               ├──▶ Garra jacaré GND do CH2
               ├──▶ Garra jacaré GND do CH3
                                                           [Pino D2 (PA0)] ──▶ CH2 ponta
```

> **REGRA ANTI-CURTO (OBRIGATÓRIA):** **NUNCA** prenda nenhuma garra jacaré de GND do osciloscópio em `S+`, `S-` ou `+5V`. As malhas BNC do MSOX3014T são interligadas e aterradas pela tomada/USB. **As três garras jacaré vão exclusivamente no trilho GND comum.**

### Onde ligar cada cabo do osciloscópio

| Canal | Ponta de prova (chavinha em `10×`) | Garra jacaré (GND) |
| :--- | :--- | :--- |
| **CH1 (amarelo)** | Pino **`+5V`** do Arduino Nano Every (nó `S-`, **DEPOIS** dos 10 resistores) | **GND comum** |
| **CH2 (verde)** | Pino **`D2` (`PA0`)** do Arduino Nano Every | **GND comum** |
| **CH3 (azul)** | Saída do **MT3608** (nó `S+`, **ANTES** dos 10 resistores) | **GND comum** |
| **CH4 (rosa)** | Não usado (o script desliga) | — |

> **O que configurar nos botões do MSOX3014T?** **Nada.** Basta colocar as três chavinhas das pontas em **`10×`** e ligar o cabo USB-B traseiro no PC. O script `src/bench/oscilloscope.py` configura via SCPI: modo `HRESolution`, acoplamento `DC`, atenuação `10×`, `CH1`/`CH3` em `100 mV/div` centrados em `vdd_v − 0,2 V`, `CH2` em `2 V/div`, trigger na borda de subida do `CH2` (`2,5 V`), captura `SINGLE` e a base de tempo de cada algoritmo/frequência. Ao terminar (ou falhar), o script devolve o osciloscópio ao modo `AUTO`/`RUN`.
>
> **Janela vertical de `CH1`/`CH3`:** com `vdd_v=5,30` e `osc_vscale=0,10`, a tela cobre de `4,70 V` a `5,50 V`. `S+` e `S-` precisam estar dentro dessa faixa. Se o traço sumir da tela ou aparecer aviso de *clipping*, ajuste `vdd_v` para o `S+` real ou use `osc_vscale=0.20`.

---

## Fase 2 — Conferência elétrica e calibração do offset (5 min)

### 2.1 — Valores no multímetro

| Grandeza | Como medir | Valor anotado |
| :--- | :--- | :--- |
| **`shunt_ohm`** | `10× 1 Ω 1%` em série tem valor nominal **`10.0 Ω ±0,32%`**. *(Se medir no multímetro com a bateria desligada, encoste as pontas uma na outra primeiro para descontar `R_pontas`: `shunt_ohm = R_lido − R_pontas`.)* | `10.0 Ω` *(ou medido)* |
| **`V_bat_inicial`** | Multímetro em `20 V DC` nos polos da 18650 **com o Arduino ligado** (deve marcar `≥ 4,05 V`) | `______ V` |
| **`S+` (`vdd_v`)** | Multímetro em `20 V DC` entre `S+` (saída do MT3608) e `GND` com o Arduino ligado → **use como `vdd_v`** | `______ V` *(≈ `5,30 V`)* |

### 2.2 — Calibrar o offset entre `CH1` e `CH3` (`osc_offset`)

A queda no resistor (~`400 mV`) é calculada pela diferença de dois canais. Um offset de `2 mV` entre eles já vira `0,2 mA` de erro. Por isso, meça o offset uma vez por sessão:

1. Entre no Nix (Passo 3.1) se ainda não entrou.
2. Encoste **as pontas de `CH1` e `CH3` no mesmo ponto `S+`** (garras no GND comum), com o Arduino ligado.
3. Rode:
   ```bash
   snakemake -j1 osc_offset --config vdd_v=5.30
   ```
4. Anote o valor de `osc_shunt_offset=` impresso (normalmente poucos mV, ex. `0.00150`). As 5 leituras `CH3-CH1` devem variar menos de `~1 mV` entre si.
5. **Volte a ponta de `CH1` para `S-`** (pino `+5V` do Arduino).
6. Use esse valor em **todos** os comandos seguintes: `osc_shunt_offset=<valor>`. Para não repetir, você também pode gravá-lo em `src/config.yaml` (`shunt_offset_v`) e commitar antes da Fase 4.

---

## Fase 3 — Entrar no Nix e validar a bancada via `Snakefile` (10–15 min)

### Passo 3.1 — Conferir portas no Linux e entrar no ambiente Nix

```bash
# Conferir se o Arduino (/dev/ttyACM0) e o Keysight (/dev/usbtmc0) foram reconhecidos
ls -l /dev/ttyACM* /dev/usbtmc*
```

Se `/dev/usbtmc0` acusar *Permission denied*, crie a regra `udev` uma única vez e reconecte o USB do osciloscópio:

```bash
echo 'SUBSYSTEM=="usbmisc", KERNEL=="usbtmc*", MODE="0666"' \
  | sudo tee /etc/udev/rules.d/99-usbtmc.rules
sudo udevadm control --reload-rules && sudo udevadm trigger
```

Agora entre no ambiente declarativo Nix (sempre a partir da **raiz do repositório**):

```bash
nix develop ./src --extra-experimental-features "nix-command flakes"
```

### Passo 3.2 — Testar a comunicação SCPI com o MSOX3014T (`osc_check`)

```bash
snakemake -j1 osc_check
```

- **Esperado:** `[OSC] Connected: KEYSIGHT TECHNOLOGIES,MSO-X 3014T,...`.

### Passo 3.3 — Testar o extremo RÁPIDO (`ctru-light asm -Os`, ~60–160 ms)

```bash
# 1. Compila e grava ctru-light asm -Os @ 20 MHz no Arduino Nano Every via UPDI
snakemake -j1 flash --config alg=ctru-light variant=asm opt=-Os clock=20

# 2. Executa 1 rodada completa (K -> E -> D -> M) com captura real nos 3 canais
snakemake -j1 osc_test --config \
  alg=ctru-light variant=asm opt=-Os clock=20 \
  osc_mode=three_channel vdd_v=5.30 shunt_ohm=10.0 osc_shunt_offset=0.0 \
  osc_probe=10.0 osc_vscale=0.10 warmup=1
```

*(Troque `vdd_v` e `osc_shunt_offset` pelos valores anotados na Fase 2.)*

### Passo 3.4 — Testar o extremo LENTO (`ecdh ref -Os`, ~14,3 s no `Encaps`)

Este teste garante que a base de tempo longa (~20 s em captura `SINGLE`) e o timeout serial funcionam antes de disparar as campanhas:

```bash
# 1. Compila e grava ecdh ref -Os @ 20 MHz no Arduino Nano Every
snakemake -j1 flash --config alg=ecdh variant=ref opt=-Os clock=20

# 2. Executa 1 rodada completa (K -> E -> D -> M)
snakemake -j1 osc_test --config \
  alg=ecdh variant=ref opt=-Os clock=20 \
  osc_mode=three_channel vdd_v=5.30 shunt_ohm=10.0 osc_shunt_offset=0.0 \
  osc_probe=10.0 osc_vscale=0.10 warmup=0
```

### Checklist de aprovação ("Sinal Verde") antes da Fase 4

- [ ] `KEM validation: OK` e `Msg validation: OK` nos dois testes (sem `TRUNCATED` ou `CRYPTO_FAIL`).
- [ ] **Todas** as operações (K, E, D e M) mostram uma linha `[OSC] E_op=... | t_osc=... | id_ref=...`.
- [ ] **Nenhum** aviso `[OSC] WARNING: oscilloscope timed out waiting for trigger`.
- [ ] **Nenhum** aviso `[OSC] WARNING: scope did not report armed`.
- [ ] **Nenhum** aviso `[OSC] WARNING: CH1/CH3 ADC clipping detected`.
- [ ] `I_mean` coerente (**`~30–45 mA`**) e positivo.
- [ ] `id_ref` **igual** (±0,05 ms) entre rodadas da mesma operação e configuração. O valor absoluto depende do firmware (o `delay_ms_approx` não é calibrado): no `ctru-light asm -Os`, cada pulso de ID leva ~7,6 ms e o intervalo final ~9,5 ms, então K≈17,1, E≈24,7, D≈32,3 e M≈39,9 ms. Se o `id_ref` de M alternar entre 17,1 / 24,7 / 32,3 ms, o osciloscópio está perdendo pulsos de ID (armação atrasada).
- [ ] Na tela: `CH1` (amarelo) e `CH3` (azul) dentro da tela sem encostar nas bordas; `CH2` (verde) com pulsos de ID + pulso principal voltando a `0 V` antes da borda direita.

Se algum item falhar, veja a **Cola de emergência** no fim deste roteiro antes de seguir.

---

## Cronograma do Dia (Janela de 6 a 8 horas — Estratégia Progressiva)

A execução é dividida em **3 campanhas independentes em ordem crescente de risco/duração**. Logo após a primeira ~1h40 você **já tem uma campanha `final` completa e arquivada em disco** (SAFE), e usa o restante do dia para coletar a campanha **ROBUSTA** (que passa automaticamente a ser a principal em `analysis/analise.html`, mantendo a SAFE no histórico para validação cruzada) e o **bônus de frequência**:

| Etapa | Campanha (`iterations / blocks / warmup`) | Estrutura por configuração | Tempo estimado | Consumo 18650 | Disco (`osc_*.csv`) |
| :--- | :--- | :--- | :---: | :---: | :---: |
| **Fases 1–3** | Multímetro + `osc_offset` + `osc_check` + `osc_test` | 2 extremos (`ctru-light` e `ecdh ref`) | ~20 min | ~25 mAh | — |
| **Fase 4A (SAFE)** | `experiment_final` @ `20 MHz` (`30 / 3 / 2`) | **3 blocos × 10 medidas/bloco = 30 medidas** (+ 2 warm-ups/bloco; 36 flashes) | **~1h30 – 1h50** | ~150 mAh (~6%) | ~1,2 GB |
| **Fase 4B (ROBUSTA)** | `experiment_final` @ `20 MHz` (`90 / 6 / 2`) *(ou `60 / 6 / 2`)* | **6 blocos × 15 medidas/bloco = 90 medidas** (+ 2 warm-ups/bloco; 72 flashes) | **~4h30 – 5h00** *(~3h20 p/ `60/6/2`)* | ~390 mAh (~15%) | ~3,6 GB |
| **Fase 6 (Bônus)** | `experiment` PQC @ `20, 10, 5 MHz` (`15 / 3 / 2`) | **3 blocos × 5 medidas/bloco = 15 medidas** por frequência (`kyber512` e `ctru-light`) | **~25 min** | ~30 mAh (~1%) | ~0,6 GB |
| **Total acumulado** | — | — | **~6h45 – 7h35** *(~5h35 c/ `60/6/2`)* | **~595 mAh (~23% da 18650)** | **~5,4 GB** |

*(Tempos e disco estimados a partir da versão de 2 canais, somando o download do `CH3` em cada operação. Confira o tempo real da SAFE antes de escolher `90` ou `60` na ROBUSTA.)*

---

## Fase 4A — Campanha SAFE Garantida (`experiment_final`, ~1h30–1h50)

1. Confirme `git status` limpo (`experiment_final` exige repositório limpo para garantir rastreabilidade do commit).
2. Deixe o Arduino ligado na bateria por **2 minutos** (estabilização térmica do oscilador RC `OSC20M`).
3. Dispare a campanha **SAFE** *(use `vdd_v` e `osc_shunt_offset` da Fase 2)*:

```bash
snakemake -j1 experiment_final --config \
  iterations=30 blocks=3 warmup=2 \
  osc_mode=three_channel vdd_v=5.30 shunt_ohm=10.0 osc_shunt_offset=0.0 \
  osc_probe=10.0 osc_vscale=0.10 \
  tag=safe_msox3014t_20mhz \
  notes="SAFE_30x3_18650_2600mAh_MT3608_5.30V_10x1Ohm_3ch"
```

### O que a Fase 4A garante em disco
- **Matriz fatorial completa:** `12 configurações` (`kyber512`, `ctru-light`, `ecdh` × `ref`, `asm` × `-O3`, `-Os` @ `20 MHz`), **`3 blocos × 10 repetições medidas/bloco = 30 medidas/config`** (`n = 30`, + `2` warm-ups/bloco), `MsgCrypt` balanceado em `{16, 32, 64}` B.
- **Bundle arquival completo:** `observations.csv` (com `v_sut_v_mean` e `v_supply_v_mean`), `baseline_idle.csv`, `raw/osc_*/osc_*.csv` (colunas `t_s,ch1_v,ch2_v,ch3_v`), `bin/` (`.hex`, `.elf`, `.map`, `build_sizes.csv`), `code/src_snapshot.tar.gz`, `metadata.csv`, `SHA256SUMS` e `analysis/analise.html` já atualizado.

### Conferência rápida pós-SAFE (2 min, antes de iniciar a ROBUSTA)

```bash
(cd data/experiments/exp_*_final_safe_msox3014t_20mhz_* && sha256sum -c SHA256SUMS)
head -n 35 data/experiments/exp_*_final_safe_msox3014t_20mhz_*/metadata.csv

# Diagnóstico do trigger em algumas formas de onda (borda inicial em ~0 ms, nº de pulsos de ID correto)
python3 src/bench/oscilloscope.py --inspect data/experiments/exp_*_final_safe_msox3014t_20mhz_*/raw/osc_*/osc_r001_*.csv
```

Verifique:
- [ ] `errors_truncated == 0`, `errors_crypto_fail == 0`, `osc_clipped_runs == 0`.
- [ ] No `--inspect`: `pretrigger_ms ≈ 0`, `starts_high == False`, `first_rise_ms ≈ 0`, `id_pulses_seen == id_pulses_expected` e `tail_margin_ms > 0`.
- [ ] `S+` no multímetro segue em `~5,30 V` e `V_bat` da 18650 está `> 4,05 V`.

---

## Fase 4B — Campanha ROBUSTA Definitiva (`experiment_final`, ~4h30–5h00)

Com a **SAFE** garantida e validada em disco, parta para a **ROBUSTA** com **6 blocos aleatorizados** e **`n = 90` repetições medidas/config**:

```bash
# Opção principal (90 medidas/config = 6 blocos x 15 medidas/bloco):
# (allow_dirty_git=1 é necessário porque a Fase 4A acabou de gravar dados novos em data/experiments/ e catalog.csv)
snakemake -j1 experiment_final --config \
  iterations=90 blocks=6 warmup=2 \
  osc_mode=three_channel vdd_v=5.30 shunt_ohm=10.0 osc_shunt_offset=0.0 \
  osc_probe=10.0 osc_vscale=0.10 allow_dirty_git=1 \
  tag=robusta_90x6_msox3014t_20mhz \
  notes="ROBUSTA_90x6_18650_2600mAh_MT3608_5.30V_10x1Ohm_3ch"
```

*(Alternativa mais curta: troque apenas `iterations=60` e `tag=robusta_60x6_msox3014t_20mhz` → **6 blocos × 10 medidas/bloco = 60 medidas/config**.)*

> **Por que rodar duas `experiment_final` funciona:** em `analysis/prepare.py`, `select_main_experiment()` escolhe automaticamente a campanha `phase == "final"` **mais recente** como principal em `analysis/analise.html`. Se a ROBUSTA concluir, ela vira a principal e a SAFE fica preservada no histórico; se algo interromper a ROBUSTA, você pode retomá-la via `resume=...` e a SAFE continua intacta.

---

## Fase 5 — Conferência Pós-Campanha ROBUSTA (3 min)

Logo ao terminar a Fase 4B (ainda com a bateria ligada):

1. Meça no multímetro e anote:
   - **`S+` final:** `______ V` *(ideal: continua em `~5,30 V`; com 3 canais a variação real fica registrada em `v_supply_v_mean`)*
   - **`V_bat` final (18650):** `______ V` *(após SAFE + ROBUSTA, deve continuar acima de `~3,90 V`)*
2. Valide os checksums e os contadores de integridade da campanha ROBUSTA:

```bash
(cd data/experiments/exp_*_final_robusta_* && sha256sum -c SHA256SUMS)
head -n 35 data/experiments/exp_*_final_robusta_*/metadata.csv
```

Conferir em `metadata.csv`:
- `errors_truncated == 0`
- `errors_crypto_fail == 0`
- `osc_clipped_runs == 0`

---

## Fase 6 — Bônus Opcional: Escalonamento de Frequência PQC (`20 / 10 / 5 MHz`, ~25–40 min)

> **Execute esta etapa SOMENTE depois que a Fase 4A e a Fase 4B estiverem salvas e validadas.**

Este experimento complementar mede `kyber512` e `ctru-light` nas três frequências suportadas pelo prescaler `CLKCTRL.MCLKCTRLB` do ATmega4809 (`20`, `10` e `5 MHz`), excluindo o `ecdh` para rodar rápido:

```bash
# 15 medidas/config por frequência (3 blocos x 5 medidas/bloco):
# (Se sobrar tempo, pode usar iterations=30)
snakemake -j1 experiment --config \
  algs="kyber512,ctru-light" clocks="20,10,5" \
  iterations=15 blocks=3 warmup=2 \
  osc_mode=three_channel vdd_v=5.30 shunt_ohm=10.0 osc_shunt_offset=0.0 \
  osc_probe=10.0 osc_vscale=0.10 \
  tag=freq_scaling_pqc_msox3014t \
  notes="PQC_clock_20_10_5MHz_18650_5.30V_10x1Ohm_3ch"
```

---

## Fase 7 — Gerar entregáveis finais (Análise, Artigo e Slides)

A qualquer momento (dentro de `nix develop ./src`):

```bash
snakemake -j1 analysis   # Atualiza catálogo, bases tidy (data/results/processed/) e analysis/analise.html
snakemake -j1 paper      # Compila o artigo ACM (docs/build/paper/main.pdf) com as novas tabelas/figuras
snakemake -j1 slides     # Compila os slides Marp (docs/build/slides/*.pdf)
```

---

## Referência rápida dos parâmetros configuráveis via `--config`

Qualquer parâmetro pode ser passado em `snakemake -j1 experiment --config chave=valor ...` (ou `experiment_final` / `bench`):

| Grupo | Parâmetro | Padrão | Exemplo |
| :--- | :--- | :--- | :--- |
| **Fatores (DoE)** | `algs`, `variants`, `opts`, `clocks` | `kyber512,ctru-light,ecdh`, `ref,asm`, `Os,O3`, `20` | `algs="kyber512,ctru-light" clocks="20,10,5"` |
| **Amostragem** | `iterations`, `blocks`, `warmup`, `seed` | `30`, `5`, `3`, *(aleatória)* | `iterations=30 blocks=3 warmup=2` |
| **Carga** | `msg_sizes`, `delay` | `16,32,64`, `0.05` | `msg_sizes="16,32,64"` (`0` desativa multi-tamanho) |
| **MSOX3014T** | `use_osc`, `osc_mode`, `vdd_v`, `shunt_ohm`, `osc_shunt_offset`, `osc_probe`, `osc_vscale`, `osc_points`, `save_waveforms` | `1`, `three_channel`, `5.30`, `10.0`, `0.0`, `10.0`, `0.10`, `20000`, `1` | `vdd_v=5.30 shunt_ohm=10.0 osc_shunt_offset=0.0015` |
| **Analisador Lógico** | `use_la`, `la_rate` | `0`, `1000000` | `use_osc=0 use_la=1 la_rate=1000000` |
| **Controle** | `port`, `tag`, `notes`, `retries`, `resume`, `allow_dirty_git` | `/dev/ttyACM0`, `msox3014t`, `""`, `3`, `""`, `0` | `resume=data/experiments/exp_...` |

Modos de `osc_mode`: `three_channel` (padrão; `CH1`=`S-`, `CH2`=`PA0`, `CH3`=`S+`), `highside_vdrop` (2 canais, `S+` assumido constante igual a `vdd_v`), `shunt_trigger` (amplificador INA180/INA240) e `diff`.

---

## Cola de emergência (se algo acontecer durante a sessão)

| Sintoma | Causa provável | Ação imediata |
| :--- | :--- | :--- |
| **Campanha interrompida no meio** (cabo esbarrado, etc.) | Falha física temporária | Retomar de onde parou sem perder os blocos concluídos:<br>`snakemake -j1 experiment_final --config resume=data/experiments/exp_... vdd_v=5.30 shunt_ohm=10.0 osc_shunt_offset=<valor> allow_dirty_git=1` |
| **`/dev/usbtmc0` não encontrado** | Cabo na USB frontal ou osciloscópio desligado | Plugar cabo USB-B na porta **traseira `USB DEVICE`** e conferir `ls /dev/usbtmc*` |
| **`Invalid SCPI waveform preamble (1 fields): '+1'`** | Código antigo no PC da bancada (leitura SCPI truncada) | `git pull origin main` e conferir `git log --oneline -1` |
| **`oscilloscope timed out waiting for trigger`** em operações alternadas | Osciloscópio armando depois dos pulsos do MCU (código antigo) ou `CH2` solto | `git pull origin main`; se persistir, conferir `CH2` no **`D2` (`PA0`)**, garra no **GND comum**, chavinha em **`10×`** |
| **`scope did not report armed`** | O osciloscópio não confirmou o estado armado em 3 s | Conferir se o painel não está em menu/`Stop` travado; apertar `Run/Stop` uma vez e repetir o `osc_test` |
| **Tela parada / traço some** | Captura `SINGLE` aguardando trigger, ou `S+`/`S-` fora da faixa `vdd_v − 0,6 V` a `vdd_v + 0,2 V` | Aguardar o fim da operação (o script volta o osciloscópio para `AUTO`); se o traço de `CH1`/`CH3` sumir, ajustar `vdd_v` ao `S+` real ou usar `osc_vscale=0.20` |
| **`CH1/CH3 ADC clipping detected`** | Ponta em `1×` ou `vdd_v` distante de `S+` | Confirmar chavinhas em **`10×`** e `vdd_v` igual ao `S+` do multímetro; se persistir, usar `osc_vscale=0.20` |
| **`I_mean` negativo** | Pontas de `CH1` e `CH3` trocadas | `CH1` em **`S-`** (pino `+5V` do Arduino) e `CH3` em **`S+`** (saída do MT3608) |
| **`I_mean` absurdo ou que muda de uma sessão para outra** | Offset entre canais sem calibrar | Refazer a Fase 2.2 (`osc_offset`) e usar o novo `osc_shunt_offset` |
| **`id_ref` muito diferente entre rodadas da mesma operação** | Osciloscópio armando depois dos primeiros pulsos de ID | `git pull origin main` (o código atual remove o pré-trigger de 10 % e espera a armação); conferir com `python3 src/bench/oscilloscope.py --inspect <osc_*.csv>` (`pretrigger_ms ≈ 0`, `starts_high == False`) |
| **`Refusing to start archival run with dirty git`** | Arquivo alterado sem commit | Rodar `git status`; se precisar prosseguir no lab, passar `allow_dirty_git=1` |
