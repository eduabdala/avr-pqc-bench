---
marp: true
theme: inf-ufrgs-light
style: |
  @import 'themes/inf-ufrgs-light.css';
  section {
    padding: 36px 56px !important;
  }
  footer {
    bottom: 12px !important;
    font-size: 0.58em !important;
  }
paginate: true
_paginate: false
footer: 'CMP223 - Apresentação Final | INF-UFRGS'
---

<!-- class: lead -->

# Desempenho e Consumo Energético de Criptografia Pós-Quântica em MCUs de 8 bits
Apresentação Final — Trabalho Extraclasse (Etapa 3)

**Eduardo Silva Abdala** (`esabdala@inf.ufrgs.br`)  
*Análise de Desempenho de Sistemas Computacionais (CMP223 / INF01146)*  
Porto Alegre, Dezembro de 2026

![logo](assets/logo_inf.png)

---

<style scoped>
h2 { margin-bottom: 12px; }
ul { font-size: 0.80em; }
ul li { margin-bottom: 8px; }
</style>

## 1. Problema, Objetivo e Objeto Computacional

- **Contexto:** Padrão **NIST FIPS 203 (ML-KEM)** e ameaça *harvest now, decrypt later* exigem migração de dispositivos IoT legados para criptografia pós-quântica (PQC).
- **Pergunta de Pesquisa:** Qual é o limite prático de **tempo, energia, SRAM e Flash** para executar KEMs pós-quânticos em um microcontrolador de 8 bits?
- **SUT:** **Arduino Nano Every (ATmega4809)** — 8 bits AVRxt, **20 MHz**, **6 KB SRAM**, **48 KB Flash**, multiplicador $8\times 8$ bits, sem FPU nem divisor em hardware.
- **Desenho Fatorial Completo ($3 \times 2 \times 2 \times 3$ — Raj Jain):**
  - **Algoritmos:** **Kyber-512** (ML-KEM Nível 1), **CTRU-Light** (LWC p/ AVR) e **ECDH secp256r1** (baseline clássico P-256).
  - **Implementação:** Assembly AVR (`asm`) vs. C de referência (`ref`).
  - **Otimização:** `-O3` vs. `-Os` *(+ estudo complementar `-O0`)*.
  - **Serviços:** `KeyGen`, `Encaps`, `Decaps` + `MsgCrypt` balanceado (`16`, `32`, `64` B).

---

<style scoped>
h2 { margin-bottom: 10px; }
ul { font-size: 0.74em; }
ul li { margin-bottom: 5px; }
</style>

## 2. Bancada Física e Instrumentação de 3 Canais

<div style="display:grid;grid-template-columns:1.15fr 1fr;gap:18px;align-items:center">
<div>

- **Alimentação isolada:** Bateria **18650 (3,6 V, 2.600 mAh)** $\rightarrow$ boost **MT3608** ($S^+ \approx 5{,}29\text{ V}$) $\rightarrow$ **shunt $10{,}0\,\Omega$** (`10× 1 Ω 1%` em série) $\rightarrow$ Nano Every `+5V` ($S^- \approx 4{,}90\text{ V}$).
- **USB só dados:** fio `+5V` desconectado (zero fuga de corrente pelo host).
- **Osciloscópio Keysight MSO-X 3014T (USBTMC/SCPI, 16-bit HRES, 20.000 pts/canal):**
  - **`CH3`:** tensão pré-shunt $V_{S^+}(t)$
  - **`CH1`:** tensão pós-shunt $V_{S^-}(t)$
  - **`CH2`:** janela física no pino `PA0` (`D2`, `cli`, *toggle* 1 ciclo) + pulsos de ID (`id_ref_ms`)
- **Energia integrada ponto a ponto:**
  $$I(t) = \frac{V_{\text{CH3}} - V_{\text{CH1}} - \Delta V_{\text{off}}}{10{,}0\,\Omega}, \quad E = \int_{t_0}^{t_1} V_{\text{CH1}}(t)\,I(t)\,dt$$

</div>
<div>

![w:430](assets/sut_schematic_v3.svg)

</div>
</div>

---

<style scoped>
h2 { margin-bottom: 10px; }
table { font-size: 0.68em; margin-top: 6px; margin-bottom: 8px; }
th, td { padding: 5px 8px; }
ul { font-size: 0.75em; }
ul li { margin-bottom: 5px; }
</style>

## 3. Controle Experimental e Evolução Metodológica

Auditorias iterativas (4-plots e campanhas piloto `#17`–`#20`) corrigiram **3 defeitos críticos** antes da campanha final de 04/12:

| Defeito detectado nos pilotos | Causa raiz identificada | Solução aplicada & verificação |
| :--- | :--- | :--- |
| **Bimodalidade `+10 ms`** no CTRU-Light (`CV = 3–6%`) | `randombytes.c` executava PRNG `surf()` de 64 B **dentro** de `PA0` | Entropia externa unificada (`rng_glue.c`) fora de `PA0` $\rightarrow$ **`CV ≤ 0,02%`** |
| **0% de validação** no `ecdh asm` | *Inline assembly* da `micro-ecc` sem *clobber* `"memory"` e corrupção de `r1` | Patch em `asm_avr.inc` + verificação no host $\rightarrow$ **100% válido** |
| **Ordem fixa + perdas UART** | Blocos sem aleatorização e estouro no SAMD11 | Blocos sorteados (`pyDOE3` + `seed`), `warmup` salvo (`is_warmup=True`) e pausa UART 1 ms/64 B |

- **Auditoria de campanhas de 04/12 (MSO-X 3014T):**
  - **Principal (`8871`):** `33/36` blocos, `12/12` configs, **1.980 obs. medidas** (**1.930** com `energy_uj`), **`0` *clipping***, **`0` falhas criptográficas**, $V_{S^+} \in [5{,}273;\,5{,}292]\text{ V}$.
  - **Reprodutibilidade (`1170`):** `25/36` blocos (`1.500` obs.) confirmando o ranking e evidenciando sensibilidade à queda de $V_{S^+}$.

---

<style scoped>
h2 { margin-bottom: 8px; }
table { font-size: 0.68em; margin-top: 4px; margin-bottom: 8px; }
th, td { padding: 4px 7px; }
ul { font-size: 0.75em; }
ul li { margin-bottom: 4px; }
</style>

## 4. Resultados — Latência em Hardware (`t_osc_ms`, 20 MHz)

| Algoritmo | Var. / Flag | KeyGen (ms) | Encaps (ms) | Decaps (ms) | CV (%) |
| :--- | :---: | ---: | ---: | ---: | :---: |
| **CTRU-Light** | `asm -O3` | **61,76** ± 0,01 | **58,71** ± 0,01 | **119,41** ± 0,01 | 0,01–0,02 |
| CTRU-Light | `ref -O3` | 162,12 ± 0,02 | 106,98 ± 0,01 | 240,96 ± 0,02 | 0,02 |
| **Kyber-512** | `asm -O3` | **239,93** ± 1,00 | **315,26** ± 1,00 | **287,80** ± 0,99 | 0,68–0,89 |
| Kyber-512 | `ref -O3` | 471,95 ± 1,12 | 594,99 ± 1,13 | 586,46 ± 1,13 | 0,51–0,63 |
| **ECDH (P-256)** | `asm -O3` | **3.265,4** ± 0,35 | **6.530,5** ± 0,58 | **3.265,1** ± 0,31 | 0,02–0,03 |
| ECDH (P-256) | `ref -O3` | 6.981,2 ± 0,46 | *13.987,6* (UART) | 6.981,2 ± 0,65 | 0,02–0,03 |

- **PQC é uma a duas ordens de grandeza mais rápido que ECDH:**
  - **Kyber-512:** **10,7× – 23,5×** mais rápido que ECDH.
  - **CTRU-Light:** **26,5× – 132,6×** mais rápido que ECDH (**2,4× – 5,7×** sobre Kyber-512).
- **Efeito dos fatores (Welch em $\log T$ e pareado por bloco):** `asm` acelera **1,82× – 2,63×**; `-Os` custa apenas **+0,33% a +6,80%** frente a `-O3`.

---

<style scoped>
h2 { margin-bottom: 6px; }
ul { font-size: 0.74em; }
ul li { margin-bottom: 4px; }
</style>

## 5. Resultados — Consumo Energético e *Race-to-Sleep*

<div style="display:grid;grid-template-columns:1.25fr 1fr;gap:16px;align-items:center">
<div>

![w:540](../../data/results/figures/slides/slide_energy.png)

</div>
<div>

- **Handshake completo (`K+E+D`, `asm -O3`):**
  - **CTRU-Light:** **44,65 mJ** (`11,44 + 10,91 + 22,30`)
  - **Kyber-512:** **157,86 mJ** (`44,95 + 59,01 + 53,90`)
  - **ECDH P-256:** **2.433,9 mJ** (**54,5×** CTRU-Light!)
- **Potência ativa quase invariante (`full_board_5v`):**
  - *Idle* (`baseline_idle.csv`): **181,64 mW** (`36,92 mA`)
  - Ativo: **186,3 – 187,2 mW** (`38,0 – 38,2 mA`)
- **Regressão linear ($n = 940$):**
  $$E_{\text{mJ}} = 0{,}23 + 186{,}26\,\text{mW}\cdot T_{\text{s}}, \quad R^2 = 0{,}999993$$
- **Consequência prática:** reduzir tempo (`asm` + `-O3` + PQC) reduz energia na mesma proporção (**1,83× – 2,66×** com `asm`; **≤6,5%** de custo no `-Os`).

</div>
</div>

---

<style scoped>
h2 { margin-bottom: 10px; }
table { font-size: 0.72em; margin-top: 6px; margin-bottom: 10px; }
th, td { padding: 5px 8px; }
ul { font-size: 0.76em; }
ul li { margin-bottom: 6px; }
</style>

## 6. Escalonamento Simétrico (`MsgCrypt`: 16, 32 e 64 B)

Payload sorteado em ordem aleatória a cada rodada com conteúdo ASCII fresco (verificação byte a byte ponta a ponta):

| Otimização | 16 bytes | 32 bytes | 64 bytes | Razão 64 B / 16 B |
| :--- | :---: | :---: | :---: | :---: |
| **`-O3`** | `16,87 µs` / **`3,16 µJ`** | `33,69 µs` / **`6,31 µJ`** | `67,25 µs` / **`12,61 µJ`** | **3,99×** |
| **`-Os`** | `19,52 µs` / **`3,63 µJ`** | `38,76 µs` / **`7,22 µJ`** | `77,18 µs` / **`14,39 µJ`** | **3,96×** |

- **Linearidade perfeita** no tempo e na energia (`~0,20 µJ/byte` em `-O3`).
- **Ordem de grandeza:** cifrar 64 B consome **~1.000× a 100.000× menos energia** que o estabelecimento de chave KEM — validando que o gargalo energético de sessões efêmeras está integralmente no *handshake* assimétrico.

---

<style scoped>
h2 { margin-bottom: 8px; }
table { font-size: 0.66em; margin-top: 4px; margin-bottom: 8px; }
th, td { padding: 4px 7px; }
ul { font-size: 0.74em; }
ul li { margin-bottom: 4px; }
</style>

## 7. O Verdadeiro Gargalo da PQC: SRAM Total e Flash ROM

<div style="display:grid;grid-template-columns:1.1fr 1fr;gap:14px;align-items:center">
<div>

| Algoritmo | SRAM Estática (`.bss`) | Pilha (máx.) | **SRAM Total (/ 6 KB)** | **Livre (B)** | Flash `asm -Os` |
| :--- | ---: | ---: | :---: | ---: | ---: |
| **Kyber-512** | **4.931 B** | 1.037 B | **94,3–97,1%** | **176–350 B** | **13,98 KB** |
| **CTRU-Light** | 2.227–2.483 B | 3.182 B | **78,6–88,0%** | **735–1.315 B** | 19,20 KB |
| **ECDH (P-256)** | 391 B | 834 B | **16,4–19,9%** | **~5.000 B** | 8,76 KB |

- **Descoberta crítica:** auditar apenas o *stack watermarking* escondia os **4,9 KB em `.bss`** do Kyber-512!
- **Flash (`48 KB`):** `ref -O3` beira o limite (**44,7 KB** Kyber; **44,3 KB** CTRU) e `-O0` **estoura os 48 KB**; `asm -Os` libera **60–71%** da ROM!

</div>
<div>

![w:440](../../data/results/figures/slides/slide_flash.png)

</div>
</div>

---

<style scoped>
h2 { margin-bottom: 8px; }
ul { font-size: 0.75em; }
ul li { margin-bottom: 5px; }
</style>

## 8. Modelagem Linear, Parcimônia e Diagnóstico (Aulas 22, 24–25)

<div style="display:grid;grid-template-columns:1.2fr 1fr;gap:14px;align-items:center">
<div>

![w:520](../../data/results/figures/residuals.png)

</div>
<div>

- **Seleção por parcimônia em $\log T$:**
  - Aditivo (`alg + var + opt + op`): $R^2 > 0{,}98$
  - Interações 2ª ordem: $R^2 > 0{,}999$
  - Fatorial completo: **$R^2 = 0{,}999997$** ($F$-test $p < 10^{-15}$)
- **Alocação de variação ($\eta^2$, ANOVA tipo II):**
  - **Algoritmo:** **>92%** em $\log T$ e em $\log E$
  - **Implementação (`asm`/`ref`):** 2ª maior fatia
  - **Otimização (`-O3`/`-Os`):** **<1%**
- **3 pressupostos auditados nos resíduos:** homocedasticidade nas células de tempo constante, independência em `run_order` (blocos sorteados!) e cauda positiva isolada ao *rejection sampling* SHAKE-128 do Kyber (`+6,9 ms`, ~5–7%).

</div>
</div>

---

<style scoped>
h2 { margin-bottom: 10px; }
ul { font-size: 0.78em; }
ul li { margin-bottom: 7px; }
</style>

## 9. Discussão Crítica e Limitações do Estudo

1. **Interrupção antes dos 3 blocos finais (`33/36` no `8871`):** três células ficaram com $N = 20$ e nove com $N = 30$; o leve desbalanceamento é tratado sem viés pela ANOVA tipo II e testes de Welch.
2. **`ECDH ref Encaps` fora da janela do osciloscópio (`~14,0–14,3 s`):** latência medida via UART (overhead $<0{,}2\%$); energia omitida da integral direta (estimada em `~2,61–2,67 J` pelo modelo $E \sim T$).
3. **Fronteira `full_board_5v` vs. MCU isolado:** inclui `~181,6 mW` da ponte SAMD11 e reguladores; comprime a variação relativa de potência entre instruções, mas preserva o ranking *race-to-sleep*.
4. **Sensibilidade à tensão de alimentação (`1170`):** queda de $V_{S^+}$ de `5,267 V` para `5,212 V` deslocou a energia em `-1,3%` a `-2%` — validando a necessidade da medição simultânea em 3 canais (`CH3` e `CH1`).
5. **Escopo do baseline e frequência:** ECDH usa P-256 (não X25519); `MsgCrypt` é XOR de validação (não AEAD); coleta física feita a 20 MHz (10 e 5 MHz já prontos no firmware/`Snakefile` para trabalhos futuros).

---

<style scoped>
h2 { margin-bottom: 10px; }
ul { font-size: 0.80em; }
ul li { margin-bottom: 8px; }
</style>

## 10. Conclusões e Recomendações Práticas

- **PQC em 8 bits é viável e vence o ECDH clássico em tempo e bateria:** reduções de **10,7× a 111,5×** em energia por operação no ATmega4809.
- **Recomendações de engenharia para sistemas embarcados restritos:**
  1. **Sempre usar assembly AVR + `-Os`:** corta latência e energia pela metade (`~2×`) e libera até **21,6 KB** de Flash pagando menos de `7%` de desempenho.
  2. **Escolher CTRU-Light quando SRAM e bateria forem o gargalo:** **44,65 mJ/handshake** e **735–1.315 B** de SRAM livre para drivers e pilha de rede.
  3. **Escolher Kyber-512 (ML-KEM) quando padronização NIST for mandatória:** **157,86 mJ/handshake** e apenas **13,98 KB** de Flash (`asm -Os`), exigindo **reutilização de buffers estáticos** devido à ocupação de **94–97% da SRAM**.

---

<style scoped>
h2 { margin-bottom: 10px; }
ul { font-size: 0.74em; }
ul li { margin-bottom: 5px; }
</style>

## 11. Reprodutibilidade e Transparência no Uso de IA (Req. 5.2 e 5.3)

- **Reprodutibilidade total (`Nix + Snakemake + Quarto + Git + SHA256SUMS + .tgz`):**
  - `nix develop ./src` $\rightarrow$ `snakemake -j1`, `paper`, `paper_pt`, `slides`, `package`.
  - Todos os CSVs brutos, formas de onda, binários `.hex`/`.elf`/`.map` e `src_snapshot.tar.gz` versionados.
- **Uso Transparente de Ferramentas de IA (Seção 5.3 de `Projeto.pdf`):**
  1. **Agentes:** Kiro (Claude Opus) e Antigravity (Google DeepMind).
  2. **Condições:** *pair programming* interativo passo a passo com revisão e aprovação humana em cada edição/commit.
  3. **Dados fornecidos:** código-fonte, CSVs brutos de bancada, logs, medições de multímetro e material da disciplina.
  4. **Metodologia e critérios:** prompt $\rightarrow$ proposta $\rightarrow$ teste físico em hardware e auditoria estatística; hipóteses inconsistentes com os dados foram rejeitadas e corrigidas (ex.: causa da bimodalidade do CTRU-Light e identificação P-256 vs. X25519).
  5. **Validação humana:** montagem física, calibração, execução de todas as campanhas no MSO-X 3014T e conferência de todos os números/equações contra os CSVs brutos.
  6. **Escopo assistido:** modularização `src/bench/`, patches de firmware (`asm_avr.inc`, `rng_glue.c`, UART/ADC), `Snakefile`/CI, caderno `analise.qmd` e apoio à redação do relatório ACM e slides.

---

<!-- class: lead -->

# Obrigado! Perguntas?

**Repositório completo e reprodutível:**  
`github.com/eduabdala/avr-pqc-bench`

**Referências principais:**  
Jain (1991) • NIST FIPS 203 (2024) • Dong et al. (CTRU-Light AVR, 2026) • MacKay (`micro-ecc`, 2014) • Aguilar et al. (Experiments as Code, 2022)

![logo](assets/logo_inf.png)
