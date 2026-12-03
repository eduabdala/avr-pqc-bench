# avr-pqc-bench — Desempenho de criptografia pós-quântica no ATmega4809

Trabalho de **CMP223 (Análise de Desempenho de Sistemas Computacionais)**,
INF/UFRGS, 2026. Autor: Eduardo Silva Abdala.

Este experimento mede latência pura de CPU, energia por operação ($\mu$J), pico de pilha (SRAM) e tamanho de
Flash ROM de dois KEMs pós-quânticos (**Kyber-512** e **CTRU-Light**) e de um
baseline clássico (**ECDH secp256r1**, `micro-ecc`) no Arduino Nano Every
(**ATmega4809**, 8 bits single-core, 20 MHz, 6 KB de SRAM, 48 KB de Flash), com
janela física de medição no pino GPIO `PA0` (`D2`), instrumentação principal via
osciloscópio **Keysight InfiniiVision DSOX1102G** (USBTMC/SCPI + shunt de precisão)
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
| Coleta | Instrumentação | Latência por analisador lógico no pino `PA0`; pilha por marcação da memória (`0xAA`); Flash pelos `.hex`. |
| Análise | Estatística descritiva e inferencial | Média, IC 95%, Welch sobre $\log T$, ANOVA tipo II e `emmeans`. |
| Recorte temporal | Transversal, com várias sessões | 19 campanhas entre 04/11 e 13/11, sem acompanhamento longitudinal como objetivo. |

Em resumo: é uma pesquisa aplicada, quantitativa e explicativa, de caráter experimental. Segue o método hipotético-dedutivo e um projeto fatorial completo, com medições em bancada num ATmega4809 e análise estatística inferencial.

### Etapas da metodologia

A metodologia segue a abordagem sistemática de avaliação de desempenho de Raj Jain (*The Art of Computer Systems Performance Analysis*, 1991): cap. 2 para as etapas, cap. 16 a 18 para o projeto fatorial e cap. 12 e 13 para a estatística.

| Etapa | No projeto |
| :--- | :--- |
| 1. Objetivo e sistema | Avaliar se o Kyber-512 e o CTRU-Light são viáveis num MCU de 8 bits, comparando com o ECDH. O sistema medido é o ATmega4809 (Arduino Nano Every). |
| 2. Serviços e resultados | KeyGen, Encaps, Decaps e MsgCrypt, cada um com resultado válido ou inválido. |
| 3. Métricas | Latência, pico de pilha e Flash ocupada. |
| 4. Parâmetros | Tudo o que afeta o desempenho: algoritmo, implementação, otimização, clock, tensão, temperatura, entrada. |
| 5. Fatores e níveis | Algoritmo (3), implementação `ref`/`asm` (2), otimização `-O3`/`-Os` (2), operação (3). Os demais parâmetros ficam fixos (20 MHz, 5 V). |
| 6. Técnica de avaliação | Medição em hardware real. |
| 7. Carga de trabalho | Rodadas K → E → D → M com intervalo fixo, repetidas *n* vezes por configuração. |
| 8. Planejamento | Fatorial completo com repetições (30, depois 150), ordem sorteada (`schedule.json`) e blocos por gravação de firmware (`--blocks`). |
| 9. Coleta | O firmware abre uma janela no `PA0`, o analisador lógico mede a largura do pulso, e a telemetria segue pela UART com a validação do KEM. Os dados brutos ficam versionados em `data/experiments/`. |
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
snakemake -n                # Dry-run: exibe o grafo de dependências (DAG)
snakemake -j1               # Compila os 12 firmwares + design + catálogo + prepare + analise.qmd
snakemake -j1 clean         # Remove todos os artefatos gerados (preserva código e dados brutos)
```

### Alvos específicos

```bash
snakemake -j1 firmware       # Compila apenas os 12 firmwares bare-metal (.hex) (make -C src firmware)
snakemake -j1 design         # Gera experiment.csv tidy e aleatorizado em data/results/processed/experiment.csv
snakemake -j1 analysis       # Roda apenas o pipeline de dados (analysis/Snakefile)
snakemake -j1 slides         # Gera PDFs e HTMLs dos slides em docs/build/slides/ (make -C docs slides)
snakemake -j1 sut_figures    # Regenera as figuras vetoriais e o fluxo animado do SUT (make -C docs sut-figures)
snakemake -j1 paper          # Compila docs/build/paper/main.pdf (make -C docs paper [RESULTS_DIR=...])
snakemake -j1 osc_check        # Verifica comunicação USBTMC (*IDN?) com o Keysight DSOX1102G
snakemake -j1 osc_test         # Teste rápido de 1 rodada (K->E->D->M) com o Keysight DSOX1102G
snakemake -j1 bench            # Executa coleta piloto na bancada (ATmega4809 + Keysight DSOX1102G)
snakemake -j1 experiment       # Coleta piloto na bancada + atualiza catálogo e análise
snakemake -j1 experiment_final # Campanha final arquival (git limpo + code/ + .elf/.map + SHA256SUMS) + análise
snakemake -j1 experiment_O0    # Campanha complementar sem otimização (-O0 vs. controles -O3)
```

Parâmetros de coleta podem ser sobrescritos via `--config` (ou diretamente via `make -C src bench`), por exemplo:

```bash
snakemake -j1 osc_test --config alg=ecdh variant=asm opt=-O3 osc_mode=highside_vdrop vdd_v=5.0 shunt_ohm=10.0
snakemake -j1 experiment --config port=/dev/ttyACM0 iterations=15 blocks=3 tag=piloto_dsox1102g
snakemake -j1 experiment_final --config iterations=30 blocks=5 tag=definitiva
```

> **Conexão elétrica segura (Keysight DSOX1102G + MT3608 + shunt high-side):** como os terras BNC de `CH1` e `CH2` são interligados ao terra da rede/USB, **conecte as duas garras GND exclusivamente ao GND comum** (nunca no lado `+5V` do shunt). No modo padrão `highside_vdrop` (`MT3608 +5V -> R_shunt -> pino +5V do Nano Every`): `CH1` mede o pino `+5V` do Nano Every (após o shunt, contra GND) e `CH2` mede `PA0` (`D2`, contra GND). Se usar amplificador de corrente referenciado a GND (ex.: INA180/INA240), use `osc_mode=shunt_trigger` com `shunt_gain=<ganho>`.

- **Aleatorização em blocos:** as `-n` repetições de cada uma das 12 configurações são divididas em `--blocks` blocos (padrão 5 no `Snakefile`/`src/Makefile`, 1 na CLI) e a ordem de todos os blocos é sorteada com `--seed`. O `schedule.json` registra o plano e o status de cada bloco, e os arquivos brutos levam o sufixo `_bNN`.
- **Campanha complementar (`-O0`):** `snakemake -j1 experiment_O0` mede `-O0` e controles `-O3` em blocos sorteados na mesma sessão. Configurações inviáveis (Kyber-512 `ref` e CTRU-Light `ref` excedem 48 KB de Flash; ECDH `asm` conflita com o registrador `Y`) ficam em `raw/build_failures.csv` e são puladas (`--skip-unbuildable --drop-unpaired --keep-going`). O resultado aparece na seção 10 de `analysis/analise.qmd`.

---

## Estrutura do repositório

| Caminho | Conteúdo |
| :--- | :--- |
| `Snakefile` | Orquestrador fino na raiz: importa `analysis/Snakefile` (via `module`) e delega para `src/Makefile` e `docs/Makefile` |
| `.github/workflows/build.yml` | CI reprodutível no GitHub Actions via `nix develop ./src` (gera firmwares, análise HTML, slides e `docs/build/paper/main.pdf`) |
| `src/flake.nix`, `src/flake.lock` | Ambiente declarativo Nix (`nix develop ./src`): `avr-gcc 13.2.0`, `avrdude`, `sigrok-cli`, Snakemake, Python (`numpy`, `pandas`, `pyyaml`, `matplotlib`, `pillow`, `pyDOE3`), R (`tidyverse`, `patchwork`, `ggdist`, `car`, `emmeans`, `tikzDevice`), Quarto, TeX Live e Node.js |
| `src/Makefile`, `src/config.yaml` | Orquestração do experimento (firmwares, DoE e coleta física) e matriz de fatores |
| `src/bench/design.py` | Gera `experiment.csv` (tidy e sempre aleatorizado a partir de `src/config.yaml`, via `pyDOE3`) |
| `src/bench/firmware.py` | Compilação `.hex` (`avr-gcc`), leitura de Flash e gravação UPDI (`avrdude`) |
| `src/bench/oscilloscope.py` | Driver USBTMC/SCPI para **Keysight InfiniiVision DSOX1102G** (`HRESolution` 16-bit, modos `diff` e `shunt_trigger`) e integrador trapezoidal de energia |
| `src/bench/serial_io.py`, `logic_analyzer.py`, `crypto_check.py` | Transporte UART POSIX, validação opcional via `sigrok-cli` e conferência ECDH P-256 no host |
| `src/bench/trigger.py` | CLI enxuta de disparo serial + Keysight DSOX1102G (e LA opcional para validação) |
| `src/bench/run_experiment.py` | Executor de bancada: lê/gera `experiment.csv`, compila, grava blocos sorteados e salva `raw/observations.csv` tidy |
| `src/firmware/atmega4809/` | Firmware bare-metal (`main.c`, `Makefile`) e o DFP Microchip 3.3.279 |
| `src/firmware/common/` | Interface KEM comum (`kem.h`), adaptadores por algoritmo e `rng_glue.c` |
| `src/firmware/pqc/` | Fontes em C e Assembly AVR (`kyber512`, `ctru-light`, `ecdh`), cada uma com `VENDOR.txt`, e `src/firmware/vendor-pqc.sh` |
| `analysis/Snakefile` | Pipeline reprodutível de dados (`catalog` → `prepare` → `quarto render`) |
| `analysis/catalog.py` | Audita `data/experiments/` pela presença de telemetria bruta (`bench`) e gera `catalog.csv` |
| `analysis/prepare.py` | Ingestão dos dados brutos de `data/experiments/` para bases *tidy* em `data/results/processed/` (aceita `--experiment` / `MAIN_EXPERIMENT`) |
| `analysis/analise.qmd` | Caderno Quarto em R (orquestra as seções modulares em `analysis/sections/`): diagnósticos, estatística descritiva, IC 95%, Welch, ANOVA tipo II, `emmeans`, tabelas LaTeX e figuras |
| `analysis/R/` | Utilitários R: `helpers.R` (carregamento *tidy* e diretórios) e `tema.R` (tema `ggplot2` + exportação TikZ/PDF/PNG/slides) |
| `data/` | Camada de dados centralizada ([`data/README.md`](data/README.md)): campanhas brutas em `data/experiments/` (19 campanhas + `catalog.csv`) e saídas geradas em `data/results/` (`processed/`, `figures/`, `tables/`) |
| `docs/` | Documentação independente em inglês (`Makefile`, `README.md`, `marp.config.mjs`, `package.json`, `notes/`, `slides/`, `paper/`) |

---

## Notas técnicas e Uso de Ferramentas de IA (Req. 5.3)

- **Isolamento da janela física (`PA0`):** o analisador lógico de 24 MHz (amostrado via `sigrok-cli`) mede a largura exata do pulso no pino `PA0` (`D2`) com interrupções mascaradas (`cli()`/`sei()`), eliminando os 22 a 31 ms de atraso da serialização UART.
- **Adequação aos 48 KB de Flash e assistência de IA:** a implementação original em C de referência do Kyber-512 ocupava ~79 KB de Flash e o CTRU-Light `ref -O3` excedia os 48 KB por 148 bytes no `avr-gcc 13.2.0`. Ferramentas de IA foram utilizadas como assistência de *pair programming* para migrar tabelas constantes para `PROGMEM`, unificar buffers intermediários, ajustar flags de *linker relaxation* (`-mrelax -mcall-prologues`) e automatizar a decodificação dos pulsos do `sigrok-cli`. Toda a montagem física da bancada, execução nas placas e análise estatística foram conduzidas e conferidas pelo autor.

## Fontes de terceiros

| Fonte | Uso | Commit / Versão |
| :--- | :--- | :--- |
| [CTRU-Light-and-PQC-on-AVR](https://github.com/whYBeKim/CTRU-Light-and-PQC-on-AVR) (MIT) | Kyber-512 e CTRU-Light, `ref` e `asm` | `fb07b9573fcdb0f4f662ad6594191fc09597907a` |
| [micro-ecc](https://github.com/kmackay/micro-ecc) (BSD-2) | ECDH secp256r1, `ref` e `asm` | `541b3a78026420a3e369c4c9281c396b5e531113` |
| Microchip ATmega DFP 3.3.279 (Apache-2.0) | Headers, startup e specs do ATmega4809 | `src/firmware/atmega4809/.dfp/include/component-version.h` |
| ACM Primary Article Template (`acmart`) | Classe e estilo bibliográfico do artigo | v2.14 (`e95a605018`) |
