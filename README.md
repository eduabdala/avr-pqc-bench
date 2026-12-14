# avr-pqc-bench — Desempenho de criptografia pós-quântica no ATmega4809

Trabalho de **CMP223 (Análise de Desempenho de Sistemas Computacionais)**,
INF/UFRGS, 2026. Autor: Eduardo Silva Abdala.

Este experimento mede latência pura de CPU, energia por operação ($\mu$J), pico de pilha (SRAM) e tamanho de
Flash ROM de dois KEMs pós-quânticos (**Kyber-512** e **CTRU-Light**) e de um
baseline clássico (**ECDH secp256r1**, `micro-ecc`) no Arduino Nano Every
(**ATmega4809**, 8 bits single-core, 20 MHz, 6 KB de SRAM, 48 KB de Flash), com
janela física de medição no pino GPIO `PA0` (`D2`), instrumentação principal via
osciloscópio **Keysight InfiniiVision MSOX3014T** (USBTMC/SCPI + shunt de precisão, 3 canais: CH1 pós-shunt, CH2 PA0, CH3 S+ pré-shunt)
e analisador lógico USB opcional para validação de temporização. O projeto é fatorial completo:
**algoritmo × implementação (`ref`, `asm`) × otimização (`-O3`, `-Os`) × operação (`keygen`, `encaps`, `decaps`)**.

O repositório é organizado em domínios independentes com um **`Snakefile`** fino na raiz e ambiente declarativo em **`src/flake.nix`**:
- `src/` concentra tudo do experimento: ambiente Nix (`src/flake.nix`), firmware bare-metal (`src/firmware/`), planejamento DoE (`src/config.yaml`, `src/bench/design.py`), executor (`src/bench/run_experiment.py`), driver UART/LA (`src/bench/trigger.py`) e `src/Makefile`;
- `data/` centraliza dados brutos (`data/experiments/`, imutáveis) e saídas derivadas da análise (`data/results/`, regeneráveis);
- `analysis/` reúne o pipeline reprodutível de dados (`analysis/Snakefile`): `analysis/catalog.py`, `analysis/prepare.py` (bases *tidy* em `data/results/processed/`) e `analysis/analise.qmd` (Quarto + R/tidyverse, gerando `analysis/analise.html`, tabelas LaTeX e figuras em `data/results/`);
- `docs/` mantém a documentação independente (em inglês), com `docs/Makefile` para gerar os slides (`docs/slides/`) sozinhos e o paper ACM (`docs/paper/`) lendo tabelas e figuras direto de `data/results/` (ou qualquer `RESULTS_DIR`).

## Metodologia

### Classificação da pesquisa

| Critério | Classificação | Por quê |
| :--- | :--- | :--- |
| Natureza | Aplicada | Busca uma resposta prática: qual KEM pós-quântico é viável num MCU de 8 bits. |
| Abordagem | Quantitativa | Mede variáveis numéricas (latência, pilha, Flash) e as analisa com estatística. |
| Objetivo | Explicativa, com parte descritiva | Descreve o desempenho de cada configuração e explica quanto cada fator contribui ($\eta^2$ da ANOVA). |
| Procedimento técnico | Experimental | O pesquisador manipula os fatores (algoritmo, implementação, otimização), controla as condições e mede o efeito. |
| Método científico | Hipotético-dedutivo | Parte de hipóteses (por exemplo, "o algoritmo domina a latência" ou "o assembly reduz o tempo") e as testa com Welch e ANOVA. |
| Desenho | Fatorial completo $3 \times 2 \times 2 \times 3$ com repetições (Jain) | Combina todos os níveis de todos os fatores. |
| Ambiente | Bancada, hardware real | É medição, não simulação nem modelagem analítica. |
| Coleta | Instrumentação | Janela de execução no pino `PA0` e energia em 3 canais no osciloscópio Keysight MSO-X 3014T (mais analisador lógico 24 MHz nas fases piloto); pilha por marcação (`0xAA`); Flash pelos `.hex`. |
| Análise | Estatística descritiva e inferencial | Verificação das hipóteses (4-plots, QQ-plots, covariáveis elétricas, `n_req` de Jain), média, IC 95%, Welch sobre $\log T$ e $\log E$, ANOVA tipo II e `emmeans`. |
| Recorte temporal | Sequencial em múltiplas fases | Campanhas evolutivas de bancada até a coleta final em 04/12 com bateria isolada e osciloscópio. |

Em resumo: é uma pesquisa aplicada, quantitativa e explicativa, de caráter experimental. Segue o método hipotético-dedutivo e um projeto fatorial completo, com medições em bancada num ATmega4809 e análise estatística inferencial.

### Etapas da metodologia

A metodologia segue a abordagem sistemática de avaliação de desempenho de Raj Jain (*The Art of Computer Systems Performance Analysis*, 1991): cap. 2 para as etapas, cap. 16 a 18 para o projeto fatorial e cap. 12 e 13 para a estatística.

| Etapa | No projeto |
| :--- | :--- |
| 1. Objetivo e sistema | Avaliar se o Kyber-512 e o CTRU-Light são viáveis num MCU de 8 bits, comparando com o ECDH. O sistema medido é o ATmega4809 (Arduino Nano Every). |
| 2. Serviços e resultados | KeyGen, Encaps, Decaps e MsgCrypt, cada um com resultado válido ou inválido. |
| 3. Métricas | Latência (`t_osc_ms`/`t_la_ms`), energia (`energy_uj`), potência, pico de pilha (e SRAM estática) e Flash ocupada. |
| 4. Parâmetros | Tudo o que afeta o desempenho: algoritmo, implementação, otimização, clock (`id_ref_ms`), tensão (`S+`/`S-`), temperatura (`mcu_temp_c`), entrada (`rng_seed`). |
| 5. Fatores e níveis | Algoritmo (3), implementação `ref`/`asm` (2), otimização `-O3`/`-Os` (2), operação (3). Demais parâmetros fixos (20 MHz, 5,29 V) ou registrados como covariáveis. |
| 6. Técnica de avaliação | Medição direta em hardware real. |
| 7. Carga de trabalho | Rodadas K → E → D → M (`{16, 32, 64}` B em ordem sorteada) com entropia externa e warm-up salvo (`is_warmup=true`). |
| 8. Planejamento | Fatorial completo em blocos randomizados (`experiment.csv` via `pyDOE3`) e blocos de gravação de firmware (`--blocks`). |
| 9. Coleta | O firmware abre a janela em `PA0` com `cli()`; o osciloscópio MSO-X 3014T (3 canais) captura tensão/corrente/tempo e o host registra telemetria e validação fora da janela. Dados brutos em `data/experiments/`. |
| 10. Análise e interpretação | Verificação das hipóteses (4-plots e testes de independência, estacionariedade e normalidade), descrição (média, IC 95%, mediana, CV), comparação (Welch sobre $\log T$), modelo fatorial (ANOVA tipo II sobre $\log T$ com $\eta^2$) e médias marginais (`emmeans`). |
| 11. Apresentação | Figuras, tabelas LaTeX, slides e artigo gerados a partir do caderno Quarto, com fluxo reprodutível (Nix + Snakemake). |

O método é cíclico: os diagnósticos das baterias #17 a #19 (seção 3.3 de `analysis/analise.qmd`) identificaram três pontos de controle — ordem executada vs. planejada, semente fixa em CTRU-Light/ECDH e deriva de clock do MCU — que retroalimentaram as etapas 4, 7 e 8 (RNG unificado no harness, registro de clock real pelo analisador e aleatorização em blocos).

---

## Como executar (Nix + Snakemake)

Todo o ambiente (toolchain AVR, `avrdude`, `sigrok-cli`, Python enxuto, R + `tidyverse`, Quarto, TeX Live, Snakemake e Node/Marp) é fornecido por [`src/flake.nix`](src/flake.nix), e a orquestração é dividida por domínio ([`src/Makefile`](src/Makefile), [`analysis/Snakefile`](analysis/Snakefile) e [`docs/Makefile`](docs/Makefile)) com um [`Snakefile`](Snakefile) fino na raiz:

```bash
# 1. Clonar o repositório
git clone https://github.com/eduabdala/avr-pqc-bench.git
cd avr-pqc-bench

# 2. Entrar no ambiente declarativo
nix develop ./src --extra-experimental-features "nix-command flakes"

# 3. Inspecionar ou executar o pipeline completo (sem precisar da placa)
snakemake -j1 experiment_final # Campanha final arquival (git limpo + code/ + .elf/.map + SHA256SUMS) + análise
snakemake -n                # Dry-run: exibe o grafo de dependências (DAG)
snakemake -j1               # Compila os 12 firmwares + design + catálogo + prepare + analise.qmd
snakemake -j1 clean         # Remove todos os artefatos gerados (preserva código e dados brutos)
```

### Alvos específicos

```bash
snakemake -j1 firmware       # Compila apenas os 12 firmwares bare-metal (.hex) (make -C src firmware)
snakemake -j1 flash          # Compila e grava um firmware específico via UPDI (--config alg=... variant=... opt=... clock=20)
snakemake -j1 design         # Gera experiment.csv tidy e aleatorizado em data/results/processed/experiment.csv
snakemake -j1 analysis       # Roda apenas o pipeline de dados (analysis/Snakefile)
snakemake -j1 slides         # Gera PDFs e HTMLs dos slides em docs/build/slides/ (make -C docs slides)
snakemake -j1 sut_figures    # Regenera as figuras vetoriais e o fluxo animado do SUT (make -C docs sut-figures)
snakemake -j1 paper          # Compila docs/build/paper/main.pdf (make -C docs paper [RESULTS_DIR=...])
snakemake -j1 osc_check        # Verifica comunicação USBTMC (*IDN?) com o Keysight MSOX3014T
snakemake -j1 osc_offset       # Mede o offset CH3-CH1 (as duas pontas em S+) -> osc_shunt_offset
snakemake -j1 osc_test         # Teste rápido de 1 rodada (K->E->D->M) com o Keysight MSOX3014T
snakemake -j1 bench            # Executa coleta piloto na bancada (ATmega4809 + Keysight MSOX3014T)
snakemake -j1 experiment       # Coleta piloto na bancada + atualiza catálogo e análise
snakemake -j1 experiment_final # Campanha final arquival (git limpo + code/ + .elf/.map + SHA256SUMS) + análise
snakemake -j1 experiment_O0    # Campanha complementar sem otimização (-O0 vs. controles -O3)
```

### Alternativa local via Docker / Podman (sem instalar Nix no host)

O [`Dockerfile`](Dockerfile) e o wrapper [`docker/run.sh`](docker/run.sh) materializam exatamente o mesmo ambiente de [`src/flake.nix`](src/flake.nix) + [`src/flake.lock`](src/flake.lock) (com Chromium + Fontconfig e cache `npm` pré-instalados para os slides Marp):

```bash
# Construir a imagem (ou rodar diretamente qualquer alvo, que constrói se faltar)
./docker/run.sh build

# Rodar exatamente a pipeline completa do CI (firmwares, análise HTML, slides PDF/HTML e papers EN/PT)
./docker/run.sh ci

# Exemplos pontuais ou shell interativo
./docker/run.sh snakemake -j1 analysis
./docker/run.sh snakemake -j1 paper paper_pt
./docker/run.sh                              # abre bash interativo em /work
./docker/run.sh --usb snakemake -j1 osc_check # repassa dispositivos USB/serial da bancada
```

### Passo a passo da execução na bancada (sempre dentro do Nix)

O **roteiro experimental completo em português** (com checklist físico da 18650 + MT3608 em 5,30 V + 10× 1 Ω + Keysight MSOX3014T com 3 canais e todos os comandos via `Snakefile`) está em [`docs/notes/roteiro-experimental.md`](docs/notes/roteiro-experimental.md) (versão técnica em inglês em [`docs/notes/bench-runbook.md`](docs/notes/bench-runbook.md)). Resumo operacional:

1. **Entrar no ambiente Nix** (na raiz do repositório — o flake está em `./src`):
   ```bash
   nix develop ./src --extra-experimental-features "nix-command flakes"
   ```
2. **Montagem elétrica (fronteira `full_board_5v_battery_mt3608_shunt_usb_data_only`):**
   - **Alimentação:** `Bateria → MT3608 (S+) → R_shunt → pino +5V do Nano Every (S-)`.
   - **Cabo USB:** fio `+5V`/VCC removido (mantendo apenas `D+`, `D-` e `GND`), garantindo zero fuga de corrente pela USB.
   - **Shunt recomendado sem amplificador:** `10× 1 Ω 1%` em série (`10,0 Ω`, $S^+ \approx 5{,}30\text{ V} \Rightarrow S^- \approx 5{,}00\text{ V}$).
   - **Sondas (todas em `10×`):** `CH1` → `S-` (pino `+5V` do Nano Every, depois do shunt), `CH2` → `D2`/`PA0` (gatilho e janela de execução), `CH3` → `S+` (saída do MT3608, antes do shunt).
   - **Garras GND das sondas:** conectar as garras de `CH1`, `CH2` e `CH3` (ou GND do analisador lógico) **exclusivamente no GND comum** (nunca no lado `+5V` do shunt).
   - **Corrente:** `I(t) = (V_CH3(t) − V_CH1(t) − osc_shunt_offset) / shunt_ohm`, amostra a amostra. `vdd_v` só centraliza `CH1`/`CH3` na tela.
3. **Cenário A — Piloto de validação com analisador lógico 24 MHz (8 canais, sem osciloscópio):**
   ```bash
   ls /dev/ttyACM* && sigrok-cli --scan
   snakemake -j1 experiment --config use_osc=0 use_la=1 la_rate=1000000 iterations=10 blocks=2 warmup=3 tag=piloto_bateria_la
   ```
   *(Usa `1 MHz` = `1 µs`, 10× melhor que as baterias `#17`–`#19` de 100 kHz, mantendo o tamanho dos blocos longos de ECDH gerenciável em memória/disco; `decode_la_pulses()` detecta automaticamente qual canal `D0`–`D7` está ligado ao `PA0`.)*
4. **Cenário B — Validação e Campanha Final com Keysight InfiniiVision MSOX3014T (`CH1` = `S-` pós-shunt, `CH2` = `PA0`, `CH3` = `S+` pré-shunt):**
   ```bash
   # Atualizar o código no PC da bancada
   git pull origin main

   # Conferir USBTMC
   snakemake -j1 osc_check

   # Calibrar o offset entre canais: pontas de CH1 e CH3 no MESMO ponto S+, depois voltar CH1 para S-
   snakemake -j1 osc_offset --config vdd_v=5.30

   # Gravar um firmware e testar 1 rodada (todas as operações devem mostrar E_op, sem "timed out")
   snakemake -j1 flash --config alg=ecdh variant=asm opt=-O3 clock=20
   snakemake -j1 osc_test --config alg=ecdh variant=asm opt=-O3 vdd_v=5.30 shunt_ohm=10.0 osc_shunt_offset=<valor>

   # Piloto (calibra escala, warm-up e N final)
   snakemake -j1 experiment --config iterations=15 blocks=3 warmup=3 vdd_v=5.30 shunt_ohm=10.0 osc_shunt_offset=<valor> tag=piloto_msox3014t

   # Campanha final arquival (exige git limpo; gera metadata.csv + code/ + .elf/.map + SHA256SUMS)
   snakemake -j1 experiment_final --config iterations=30 blocks=5 warmup=3 vdd_v=5.30 shunt_ohm=10.0 osc_shunt_offset=<valor> tag=definitiva
   ```
   *(`osc_mode=three_channel` é o padrão. Use as três sondas em **`10×`** com `osc_vscale=0.10`: a tela de `CH1`/`CH3` cobre `vdd_v − 0,6 V` a `vdd_v + 0,2 V`. Com sondas em `1×`, use `osc_vscale=0.20`. Para diagnosticar o trigger em capturas salvas: `python3 src/bench/oscilloscope.py --inspect data/experiments/<exp>/raw/osc_*/osc_r001_*.csv`.)*

- **Aleatorização em blocos e warm-up salvo:** as `-n` repetições de cada uma das 12 configurações são divididas em `--blocks` blocos sorteados (`experiment.csv` / `schedule.csv`), precedidos por `warmup` rodadas extras gravadas integralmente com `is_warmup=true` nos dados brutos e descartadas apenas no tratamento (`analysis/prepare.py`).
- **Campanha complementar (`-O0`):** `snakemake -j1 experiment_O0` mede `-O0` e controles `-O3` em blocos sorteados na mesma sessão. Configurações inviáveis ficam em `raw/build_failures.csv` e são puladas (`--skip-unbuildable --drop-unpaired --keep-going`). O resultado aparece na seção 10 de `analysis/analise.qmd`.

---

## Estrutura do repositório

| Caminho | Conteúdo |
| :--- | :--- |
| `Snakefile` | Orquestrador fino na raiz: importa `analysis/Snakefile` (via `module`) e delega para `src/Makefile` e `docs/Makefile` |
| `Dockerfile`, `.dockerignore`, `docker/` | Container reproduzível (Docker/Podman) pré-carregando o devShell de `src/flake.nix`, cache `npm` e Chromium/Fontconfig para Marp ([`docker/run.sh`](docker/run.sh)) |
| `.github/workflows/build.yml` | CI reprodutível no GitHub Actions via `nix develop ./src` (gera firmwares, análise HTML, slides e `docs/build/paper/main.pdf`) |
| `src/flake.nix`, `src/flake.lock` | Ambiente declarativo Nix (`nix develop ./src`): `avr-gcc 13.2.0`, `avrdude`, `sigrok-cli`, Snakemake, Python (`numpy`, `pandas`, `pyyaml`, `matplotlib`, `pillow`, `pyDOE3`), R (`tidyverse`, `patchwork`, `ggdist`, `car`, `emmeans`, `tikzDevice`), Quarto, TeX Live e Node.js |
| `src/Makefile`, `src/config.yaml` | Orquestração do experimento (firmwares, DoE e coleta física) e matriz de fatores |
| `src/bench/design.py` | Gera `experiment.csv` (tidy e sempre aleatorizado a partir de `src/config.yaml`, via `pyDOE3`) |
| `src/bench/firmware.py` | Compilação `.hex`/`.elf`/`.map` (`avr-gcc`), `avr-size` (`build_sizes.csv`) e gravação UPDI (`avrdude`) |
| `src/bench/oscilloscope.py` | Driver USBTMC/SCPI para **Keysight InfiniiVision MSOX3014T** (também compatível com DSOX1102G; `HRESolution`, modos `three_channel`, `highside_vdrop`, `shunt_trigger` e `diff`, calibração de offset `--offset`, diagnóstico de trigger `--inspect`, interpolação sub-amostra, `id_ref_ms`, detecção de *clipping* e integrador trapezoidal) |
| `src/bench/provenance.py` | Empacotamento arquival reprodutível: `metadata.csv`, snapshot `code/src_snapshot.tar.gz` e `SHA256SUMS` |
| `src/bench/serial_io.py`, `logic_analyzer.py`, `crypto_check.py` | Transporte UART POSIX, validação opcional via `sigrok-cli` e conferência ECDH P-256 no host |
| `src/bench/trigger.py` | CLI enxuta de disparo serial + Keysight MSOX3014T (e LA opcional para validação) |
| `src/bench/run_experiment.py` | Executor de bancada: lê/gera `experiment.csv`, compila, grava blocos sorteados e salva `raw/observations.csv` tidy |
| `src/firmware/atmega4809/` | Firmware bare-metal (`main.c`, `Makefile`) e o DFP Microchip 3.3.279 |
| `src/firmware/common/` | Interface KEM comum (`kem.h`), adaptadores por algoritmo e `rng_glue.c` |
| `src/firmware/pqc/` | Fontes em C e Assembly AVR (`kyber512`, `ctru-light`, `ecdh`), cada uma com `VENDOR.txt`, e `src/firmware/vendor-pqc.sh` |
| `analysis/Snakefile` | Pipeline reprodutível de dados (`catalog` → `prepare` → `quarto render`) |
| `analysis/catalog.py` | Audita `data/experiments/` pela presença de telemetria bruta (`bench`) e gera `catalog.csv` |
| `analysis/prepare.py` | Ingestão dos dados brutos de `data/experiments/` para bases *tidy* em `data/results/processed/` (aceita `--experiment` / `MAIN_EXPERIMENT`) |
| `analysis/analise.qmd` | Caderno Quarto em R (orquestra as seções modulares em `analysis/sections/`): diagnósticos, estatística descritiva, IC 95%, Welch, ANOVA tipo II, `emmeans`, tabelas LaTeX e figuras |
| `analysis/R/` | Utilitários R: `helpers.R` (carregamento *tidy* e diretórios) e `tema.R` (tema `ggplot2` + exportação TikZ/PDF/PNG/slides) |
| `data/` | Camada de dados centralizada ([`data/README.md`](data/README.md)): campanhas brutas em `data/experiments/` (24 campanhas até 04/12 + `catalog.csv`) e saídas geradas em `data/results/` (`processed/`, `figures/`, `tables/`) |
| `docs/` | Documentação independente (`Makefile`, `README.md`, `marp.config.mjs`, `package.json`, `notes/`, `slides/`, relatórios ACM EN/PT em `paper/`) |

---

## Notas técnicas e Uso de Ferramentas de IA (Req. 5.3)

- **Isolamento da janela física (`PA0`):** o analisador lógico de 24 MHz (fases piloto) e o osciloscópio Keysight MSO-X 3014T (campanhas finais em 3 canais) medem a largura exata do pulso no pino `PA0` (`D2`) com interrupções mascaradas (`cli()`/`sei()`), eliminando os 16 a 32 ms de atraso da serialização UART e pulsos de ID.
- **Adequação aos 48 KB de Flash e assistência de IA:** a implementação original em C de referência do Kyber-512 ocupava ~79 KB de Flash e o CTRU-Light `ref -O3` excedia os 48 KB por 148 bytes no `avr-gcc 13.2.0`. Ferramentas de IA foram utilizadas como assistência de *pair programming* para migrar tabelas constantes para `PROGMEM`, unificar buffers intermediários, ajustar flags de *linker relaxation* (`-mrelax -mcall-prologues`) e automatizar a decodificação dos pulsos do `sigrok-cli`. Toda a montagem física da bancada, execução nas placas e análise estatística foram conduzidas e conferidas pelo autor.

## Fontes de terceiros

| Fonte | Uso | Commit / Versão |
| :--- | :--- | :--- |
| [CTRU-Light-and-PQC-on-AVR](https://github.com/whYBeKim/CTRU-Light-and-PQC-on-AVR) (MIT) | Kyber-512 e CTRU-Light, `ref` e `asm` | `fb07b9573fcdb0f4f662ad6594191fc09597907a` |
| [micro-ecc](https://github.com/kmackay/micro-ecc) (BSD-2) | ECDH secp256r1, `ref` e `asm` | `541b3a78026420a3e369c4c9281c396b5e531113` |
| Microchip ATmega DFP 3.3.279 (Apache-2.0) | Headers, startup e specs do ATmega4809 | `src/firmware/atmega4809/.dfp/include/component-version.h` |
| ACM Primary Article Template (`acmart`) | Classe e estilo bibliográfico do artigo | v2.14 (`e95a605018`) |
