# Roteiro Experimental Passo a Passo (Bancada + `Snakefile`)

Guia operacional completo em português para executar a campanha experimental definitiva do **avr-pqc-bench** utilizando exclusivamente os comandos do **`Snakefile`** na raiz do repositório.

> **Configuração física desta bancada:**
> - **Sistema sob teste (SUT):** Arduino Nano Every (`ATmega4809 @ 20 MHz`, `6 KB SRAM`, `48 KB Flash`)
> - **Alimentação isolada:** Bateria `18650 (3,6 V 2.600 mAh)` → módulo step-up `MT3608` ajustado em **`S+ ≈ 5,20 V`** → **`10× 1 Ω 1% 1/4 W` em série (`≈ 10,0 Ω`)** → pino `+5V` do Arduino (`S- ≈ 4,85–4,95 V`)
> - **Cabo USB do Arduino:** cabo **só dados** (`D+`, `D-`, `GND`; fio vermelho `+5V` desconectado)
> - **Calibração / Validação:** **Tektronix DMM4020** (5½ dígitos)
> - **Instrumento Principal:** **Keysight InfiniiVision DSOX1102G** (USBTMC/SCPI, `mode=highside_vdrop`)

---

## Fase 0 — Preparação antes de ir ao laboratório (5 min)

- [ ] **Carregar a 18650 até 100% (`~4,18–4,20 V`)** usando o módulo TP4056 + carregador `5 V`.
- [ ] **Desconectar completamente o carregador USB/tomada do TP4056** antes de qualquer medição (nunca medir com o carregador plugado na tomada, para evitar loop de terra e ruído de chaveamento).
- [ ] **Remover o analisador lógico FX2** da protoboard (não deixar ligado junto no pino `PA0`).
- [ ] **Notebook na tomada**, suspensão/hibernação desativadas e **≥ 8 GB livres** em disco (`df -h .`) para comportar a campanha SAFE + a campanha ROBUSTA + o bônus de frequência (~3,5–4,0 GB de formas de onda brutas).
- [ ] **Atualizar o repositório** no PC da bancada e garantir árvore Git limpa (`experiment_final` exige `git status` limpo):
  ```bash
  git pull origin main
  git status
  ```
- [ ] **Separar os cabos do DSOX1102G:**
  - Cabo **USB-B (quadrado, tipo impressora)** para a porta **traseira `USB DEVICE`** do osciloscópio (não usar a porta USB-A frontal).
  - **Duas pontas de prova (`CH1` e `CH2`)** com a chavinha física de **AMBAS** na posição **`10×`**.

---

## Fase 1 — Esquema elétrico e conexões do Keysight DSOX1102G

```text
                       S+ (saída regulada do MT3608 ≈ 5,20 V)
                                 │
[18650] ──▶ [MT3608] ────────────┴──[ 10× 1 Ω em série (~10 Ω) ]──┬──▶ [Arduino +5V]
               │                                                  │
             [GND]                                          CH1 ponta (S-)
               │
               ├──▶ [Arduino GND] ──▶ Cabo USB só dados (D+, D-, GND; +5V cortado!)
               ├──▶ Garra jacaré GND do CH1
               ├──▶ Garra jacaré GND do CH2
                                                           [Pino D2 (PA0)] ──▶ CH2 ponta
```

> **REGRA ANTI-CURTO (OBRIGATÓRIA):** **NUNCA** prenda nenhuma garra jacaré de GND do osciloscópio em `S+`, `S-` ou `+5V`. As malhas BNC do DSOX1102G são interligadas e aterradas pela tomada/USB. **Ambas as garras jacaré vão exclusivamente no trilho GND comum.**

### Onde ligar cada cabo do osciloscópio

| Canal | Ponta de prova (chavinha em `10×`) | Garra jacaré (GND) |
| :--- | :--- | :--- |
| **CH1 (amarelo)** | Pino **`+5V`** do Arduino Nano Every (nó `S-`, **DEPOIS** dos 10 resistores) | **GND comum** |
| **CH2 (verde)** | Pino **`D2` (`PA0`)** do Arduino Nano Every | **GND comum** |

> **O que configurar nos botões do DSOX1102G?** **Nada!** Você só precisa colocar as duas chavinhas físicas das pontas em **`10×`** e ligar o cabo USB-B traseiro no PC. O script `src/bench/oscilloscope.py` configura automaticamente via SCPI: modo `HRESolution` (16 bits), acoplamento `DC`, atenuação `10×`, escala `100 mV/div`, offset em ~`5,0 V`, trigger na borda de subida do `CH2` (`2,5 V`), captura `SINGLE` e a base de tempo horizontal de cada algoritmo/frequência.

---

## Fase 2 — Calibração metrológica com o Tektronix DMM4020 (5–10 min)

Antes de rodar qualquer experimento, meça e anote estes valores (eles serão usados nos comandos `snakemake` abaixo e documentam a seção de instrumentação do trabalho):

| Grandeza | Como medir | Valor anotado |
| :--- | :--- | :--- |
| **`shunt_ohm`** | **DMM4020 em `4W Ω` (faixa `200 Ω`)**, com 4 cabos (`INPUT HI/LO` + `SENSE HI/LO`) direto nas extremidades dos 10 resistores em série *(com a bateria desligada)* | `______ Ω` *(ex.: `10.042`)* |
| **`V_bat_inicial`** | **DMM4020 em `20 V DC`** nos polos da 18650 **com o Arduino ligado** (deve marcar `≥ 4,05 V` e cair `< 0,15 V` em relação à bateria desconectada) | `______ V` |
| **`S+` (DMM4020)** | **DMM4020 em `20 V DC`** entre `S+` (saída do MT3608, **antes** dos 10 resistores) e `GND` com o Arduino ligado | `______ V` *(≈ `5,200 V`)* |
| **`S+` no `CH1` (`vdd_v`)** | Encoste a ponta **`CH1`** (`10×`) por 5 s em **`S+`** e leia a média DC na tela do DSOX1102G → **use ESTE valor como `vdd_v`** no `snakemake` (cancela o erro de offset DC do próprio osciloscópio!) | `______ V` |
| **`I_ativo` (DMM4020)** | *(Validação cruzada, 1 min)* Coloque o DMM4020 em **`200 mA DC` em série** com o Arduino, compare com `current_ma_mean` do `osc_test`, e depois **retire o DMM4020 da série** antes da Fase 4 | `______ mA` |

Depois de medir `S+` no `CH1`, volte a ponta **`CH1`** para **`S-` (pino `+5V` do Arduino)**. Se desejar, deixe o DMM4020 em modo **`20 V DC` em paralelo entre `S+` e `GND`** (não interfere no circuito e permite acompanhar a estabilidade do MT3608 ao vivo).

---

## Fase 3 — Entrar no Nix e validar a bancada via `Snakefile` (5–10 min)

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

### Passo 3.2 — Testar a comunicação SCPI com o DSOX1102G (`osc_check`)

```bash
snakemake -j1 osc_check
```

- **O que faz:** envia `*IDN?` para `/dev/usbtmc0` e confirma que o Keysight InfiniiVision DSOX1102G está respondendo.

### Passo 3.3 — Testar o extremo RÁPIDO (`ctru-light asm -Os`, ~60–120 ms)

```bash
# 1. Compila e grava ctru-light asm -Os @ 20 MHz no Arduino Nano Every via UPDI
snakemake -j1 flash --config alg=ctru-light variant=asm opt=-Os clock=20

# 2. Executa 1 rodada completa (K -> E -> D -> M) com captura real no DSOX1102G
#    (Substitua vdd_v e shunt_ohm pelos valores anotados na Fase 2!)
snakemake -j1 osc_test --config \
  alg=ctru-light variant=asm opt=-Os clock=20 \
  osc_mode=highside_vdrop vdd_v=5.20 shunt_ohm=10.0 \
  osc_probe=10.0 osc_vscale=0.10 warmup=1
```

### Passo 3.4 — Testar o extremo LENTO (`ecdh ref -Os`, ~14,3 s no `Encaps`)

Este teste garante que a base de tempo longa (~20 s em captura `SINGLE`) e o timeout serial funcionam perfeitamente antes de disparar a campanha de 1h30:

```bash
# 1. Compila e grava ecdh ref -Os @ 20 MHz no Arduino Nano Every
snakemake -j1 flash --config alg=ecdh variant=ref opt=-Os clock=20

# 2. Executa 1 rodada completa (K -> E -> D -> M) no DSOX1102G
snakemake -j1 osc_test --config \
  alg=ecdh variant=ref opt=-Os clock=20 \
  osc_mode=highside_vdrop vdd_v=5.20 shunt_ohm=10.0 \
  osc_probe=10.0 osc_vscale=0.10 warmup=0
```

### Checklist de aprovação ("Sinal Verde") antes da Fase 4

- [ ] `KEM validation: OK` e `MsgCrypt: OK` nos dois testes (sem erros `TRUNCATED` ou `CRYPTO_FAIL`).
- [ ] **Nenhum** aviso `[OSC] WARNING: CH1 ADC clipping detected`.
- [ ] `current_ma_mean` coerente (**`~25–40 mA`**, batendo com o DMM4020) e `v_sut_v_mean` em **`~4,85–4,95 V`**.
- [ ] `t_osc` e `id_ref` preenchidos em todas as operações (inclusive no `ecdh ref Encaps` de ~14 s).
- [ ] Na tela do DSOX1102G: `CH1` (amarelo) bem enquadrado sem encostar nas bordas; `CH2` (verde) com pulsos de ID + pulso principal voltando a `0 V` antes da borda direita.

---

## Cronograma do Dia (Janela de 6 a 8 horas — Estratégia Progressiva)

A execução é dividida em **3 campanhas independentes em ordem crescente de risco/duração**. Assim, logo após a primeira ~1h40 você **já tem uma campanha `final` completa, válida e arquivada em disco** (SAFE), e usa o restante do dia para coletar a campanha **ROBUSTA** (que passa automaticamente a ser a principal em `analysis/analise.html`, mantendo a SAFE no histórico para validação cruzada) e o **bônus de frequência**:

| Etapa | Campanha (`iterations / blocks / warmup`) | Estrutura por configuração | Tempo estimado | Consumo 18650 | Disco (`osc_*.csv`) |
| :--- | :--- | :--- | :---: | :---: | :---: |
| **Fases 1–3** | Calibração DMM4020 + `osc_check` + `osc_test` | 2 extremos (`ctru-light` e `ecdh ref`) | ~20 min | ~25 mAh | — |
| **Fase 4A (SAFE)** | `experiment_final` @ `20 MHz` (`30 / 3 / 2`) | **3 blocos × 10 medidas/bloco = 30 medidas** (+ 2 warm-ups/bloco = 6 warm-ups; 36 flashes) | **~1h25 – 1h40** | ~140 mAh (~5%) | ~0,8 GB |
| **Fase 4B (ROBUSTA)** | `experiment_final` @ `20 MHz` (`90 / 6 / 2`) *(ou `60 / 6 / 2` se preferir terminar mais cedo)* | **6 blocos × 15 medidas/bloco = 90 medidas** (+ 2 warm-ups/bloco = 12 warm-ups; 72 flashes) | **~4h15 – 4h40** *(~3h10 p/ `60/6/2`)* | ~370 mAh (~14%) | ~2,4 GB |
| **Fase 6 (Bônus)** | `experiment` PQC @ `20, 10, 5 MHz` (`15 / 3 / 2`) | **3 blocos × 5 medidas/bloco = 15 medidas** por frequência (`kyber512` e `ctru-light`) | **~20 min** | ~30 mAh (~1%) | ~0,4 GB |
| **Total acumulado** | — | — | **~6h20 – 7h00** *(~5h10 c/ `60/6/2`)* | **~565 mAh (~22% da 18650)** | **~3,6 GB** |

---

## Fase 4A — Campanha SAFE Garantida (`experiment_final`, ~1h25–1h40)

1. Confirme que o **DMM4020 foi retirado da série** (desconectado ou apenas como voltímetro em `S+`).
2. Confirme `git status` limpo (`experiment_final` exige repositório limpo para garantir rastreabilidade do commit).
3. Deixe o Arduino ligado na bateria por **2 minutos** (estabilização térmica do oscilador RC `OSC20M`).
4. Dispare a campanha **SAFE** *(substitua `vdd_v` e `shunt_ohm` pelos seus valores medidos na Fase 2)*:

```bash
snakemake -j1 experiment_final --config \
  iterations=30 blocks=3 warmup=2 \
  osc_mode=highside_vdrop vdd_v=5.20 shunt_ohm=10.0 \
  osc_probe=10.0 osc_vscale=0.10 \
  tag=safe_dsox1102g_20mhz \
  notes="SAFE_30x3_18650_2600mAh_MT3608_5.20V_10x1Ohm_DMM4020"
```

### O que a Fase 4A garante em disco
- **Matriz fatorial completa:** `12 configurações` (`kyber512`, `ctru-light`, `ecdh` × `ref`, `asm` × `-O3`, `-Os` @ `20 MHz`), **`3 blocos × 10 repetições medidas/bloco = 30 medidas/config`** (`n = 30`, + `2` warm-ups/bloco = `6` warm-ups/config), `MsgCrypt` balanceado em `{16, 32, 64}` B.
- **Bundle arquival completo:** `observations.csv`, `baseline_idle.csv`, `raw/osc_*/osc_*.csv`, `bin/` (`.hex`, `.elf`, `.map`, `build_sizes.csv`), `code/src_snapshot.tar.gz`, `metadata.csv`, `SHA256SUMS` e `analysis/analise.html` já atualizado.

### Conferência rápida pós-SAFE (2 min, antes de iniciar a ROBUSTA)

```bash
(cd data/experiments/exp_*_final_safe_dsox1102g_20mhz_* && sha256sum -c SHA256SUMS)
head -n 35 data/experiments/exp_*_final_safe_dsox1102g_20mhz_*/metadata.csv
```

Verifique:
- [ ] `errors_truncated == 0`, `errors_crypto_fail == 0`, `osc_clipped_runs == 0`.
- [ ] `S+` no DMM4020 continua estável (`≤ 0,010 V` de variação) e `V_bat` da 18650 está `> 4,05 V`.

---

## Fase 4B — Campanha ROBUSTA Definitiva (`experiment_final`, ~4h15–4h40)

Com a **SAFE** 100% garantida e validada em disco, parta para a **ROBUSTA** com **6 blocos aleatorizados** (espalha cada configuração em 6 instantes distintos da linha do tempo) e **`n = 90` repetições medidas/config**:

```bash
# Opção principal (90 medidas/config = 6 blocos x 15 medidas/bloco, ~4h15-4h40):
# (allow_dirty_git=1 é necessário porque a Fase 4A acabou de gravar dados novos em data/experiments/ e catalog.csv)
snakemake -j1 experiment_final --config \
  iterations=90 blocks=6 warmup=2 \
  osc_mode=highside_vdrop vdd_v=5.20 shunt_ohm=10.0 \
  osc_probe=10.0 osc_vscale=0.10 allow_dirty_git=1 \
  tag=robusta_90x6_dsox1102g_20mhz \
  notes="ROBUSTA_90x6_18650_2600mAh_MT3608_5.20V_10x1Ohm_DMM4020"
```

*(Alternativa mais curta caso o relógio esteja apertado: troque apenas `iterations=60` e `tag=robusta_60x6_dsox1102g_20mhz` → **6 blocos × 10 medidas/bloco = 60 medidas/config**, **`~3h00–3h20`**.)*

> **Por que rodar duas `experiment_final` funciona perfeitamente:** em `analysis/prepare.py`, `select_main_experiment()` escolhe automaticamente a campanha `phase == "final"` **mais recente** como principal em `analysis/analise.html`. Se a ROBUSTA concluir, ela vira a principal e a SAFE fica preservada no histórico para validação entre campanhas; se algo interromper a ROBUSTA no meio, você pode retomá-la via `resume=...` **e** a SAFE já está 100% pronta e intacta!

---

## Fase 5 — Conferência Pós-Campanha ROBUSTA (3 min)

Logo ao terminar a Fase 4B (ainda com a bateria ligada):

1. Meça no DMM4020 e anote:
   - **`S+` final:** `______ V` *(ideal: diferença `≤ 0,010 V` em relação ao `S+` inicial)*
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

## Fase 6 — Bônus Opcional: Escalonamento de Frequência PQC (`20 / 10 / 5 MHz`, ~20–35 min)

> **Execute esta etapa SOMENTE depois que a Fase 4A e a Fase 4B estiverem 100% salvas e validadas.**

Este experimento complementar mede `kyber512` e `ctru-light` nas três frequências suportadas pelo prescaler `CLKCTRL.MCLKCTRLB` do ATmega4809 (`20`, `10` e `5 MHz`), excluindo o `ecdh` para rodar rápido:

```bash
# 15 medidas/config por frequência (3 blocos x 5 medidas/bloco, ~20 min):
# (Se sobrar 40 min, pode usar iterations=30 para 30 medidas/config por frequência)
snakemake -j1 experiment --config \
  algs="kyber512,ctru-light" clocks="20,10,5" \
  iterations=15 blocks=3 warmup=2 \
  osc_mode=highside_vdrop vdd_v=5.20 shunt_ohm=10.0 \
  osc_probe=10.0 osc_vscale=0.10 \
  tag=freq_scaling_pqc \
  notes="PQC_clock_20_10_5MHz_18650_5.20V_10x1Ohm"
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
| **DSOX1102G** | `use_osc`, `osc_mode`, `vdd_v`, `shunt_ohm`, `osc_probe`, `osc_vscale`, `osc_points`, `save_waveforms` | `1`, `highside_vdrop`, `5.20`, `10.0`, `10.0`, `0.10`, `20000`, `1` | `vdd_v=5.20 shunt_ohm=10.0 osc_probe=10.0` |
| **Analisador Lógico** | `use_la`, `la_rate` | `0`, `1000000` | `use_osc=0 use_la=1 la_rate=1000000` |
| **Controle** | `port`, `tag`, `notes`, `retries`, `resume`, `allow_dirty_git` | `/dev/ttyACM0`, `dsox1102g`, `""`, `3`, `""`, `0` | `resume=data/experiments/exp_...` |

---

## Cola de emergência (se algo acontecer durante a sessão)

| Sintoma | Causa provável | Ação imediata |
| :--- | :--- | :--- |
| **Campanha interrompida no meio** (cabo esbarrado, etc.) | Falha física temporária | Retomar exatamente de onde parou sem perder os blocos concluídos:<br>`snakemake -j1 experiment_final --config resume=data/experiments/exp_... vdd_v=5.20 shunt_ohm=10.0` |
| **`/dev/usbtmc0` não encontrado** | Cabo na USB frontal ou osciloscópio desligado | Plugar cabo USB-B na porta **traseira `USB DEVICE`** e conferir `ls /dev/usbtmc*` |
| **`CH1 ADC clipping detected`** | Ponta `CH1` em `1×` ou `vdd_v` distante de `S+` | Confirmar chavinha em **`10×`** e `vdd_v` lido no `CH1`; se persistir, usar `osc_vscale=0.20` |
| **`current_ma_mean` negativo ou absurdo** | `CH1` ligado em `S+` (antes do shunt) ou `vdd_v` com offset | Confirmar `CH1` em **`S-`** (pino `+5V` do Arduino) e recalibrar `vdd_v` lendo `S+` no próprio `CH1` |
| **Timeout esperando trigger (`CH2`)** | Ponta `CH2` solta, pino errado ou chavinha em `1×` | Confirmar `CH2` no pino **`D2` (`PA0`)**, garra no **GND comum**, chavinha em **`10×`** |
| **`Refusing to start archival run with dirty git`** | Arquivo alterado sem commit | Rodar `git status`; se precisar prosseguir no lab mesmo assim, passar `allow_dirty_git=1` |
