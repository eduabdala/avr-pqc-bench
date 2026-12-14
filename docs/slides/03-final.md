---
marp: true
theme: inf-ufrgs-light
style: |
  @import 'themes/inf-ufrgs-light.css';
  section {
    padding: 36px 56px !important;
  }
  code {
    white-space: nowrap;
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
Entrega Final — Análise Experimental e Resultados

**Eduardo Silva Abdala** (`esabdala@inf.ufrgs.br`)  
*Análise de Desempenho de Sistemas Computacionais (CMP223)*  
Porto Alegre, 2026

![logo](assets/logo_inf.png)

---

<style scoped>
h2 { margin-bottom: 14px; }
ul { font-size: 0.77em; line-height: 1.42; }
ul li { margin-bottom: 8px; }
</style>

## 1. Descrição do Ambiente e Ferramentas

<div style="display:grid;grid-template-columns:1.04fr 1fr;gap:22px;align-items:center">
<div>

![w:525](assets/slide_bench_diagram.svg)

</div>
<div>

- **Plataforma alvo (SUT):** Arduino Nano Every com **ATmega4809** (8 bits, 20 MHz, 6 KB SRAM, 48 KB Flash, sem FPU ou divisor).
- **Alimentação isolada:** Apenas a placa roda na bateria **18650** (3,6 V) com regulador boost (~5,3 V) e *shunt* de **10 Ω** (`10 × 1 Ω`); cabo USB conduz só dados e terra (`+5 V` cortado).
- **Instrumentação:** Osciloscópio **Keysight MSO-X 3014T** (16 bits) lê tensão no *shunt* (`CH3`, `CH1`) e janela digital `PA0` (`CH2`).
- **Ferramentas e reprodutibilidade:** Host Linux x86_64 com `avr-gcc 13.2`, `avrdude`, **Nix**, **Snakemake**, **pyDOE3** e **Quarto**.

</div>
</div>

---

<style scoped>
h2 { margin-bottom: 14px; }
ul { font-size: 0.77em; line-height: 1.42; }
ul li { margin-bottom: 8px; }
</style>

## 1. Projeto Fatorial e Métodos de Medição

<div style="display:grid;grid-template-columns:1.02fr 1fr;gap:22px;align-items:center">
<div>

![w:520](../../data/results/figures/slides/slide_oscillogram.png)

</div>
<div>

- **Desenho fatorial completo:** **Kyber-512** (NIST), **CTRU-Light** (AVR) e **ECDH P-256** (clássico) $\times$ `{C, assembly}` $\times$ `{-O3, -Os}` $\times$ `KeyGen / Encaps / Decaps` + cifra simétrica.
- **Tempo e Energia:** Bordas no pino `PA0` isolam só a operação (sem tráfego serial); energia obtida pela integral de potência no *shunt*.
- **Flash e SRAM real:** Tamanho em ROM via `avr-size`; SRAM total soma variáveis estáticas ao pico dinâmico de pilha (*stack watermarking* `0xAA`).
- **Validade:** Aquecimento descartado, entropia gerada fora da janela e conferência das chaves em 100% das rodadas.

</div>
</div>

---

<style scoped>
h2 { margin-bottom: 10px; }
ul { font-size: 0.78em; margin-top: 8px; }
ul li { margin-bottom: 6px; }
</style>

## 2. Resultados: Tempo de Execução

<div style="text-align: center;">

![w:615](../../data/results/figures/slides/slide_latency.png)

</div>

- **PQC supera ECDH por 10× a >100×:** Contas em anéis (16 bits) casam com o núcleo de 8 bits e em *assembly* (`-O3`), a troca completa fecha em **0,24 s** (CTRU-Light) e **0,84 s** (Kyber-512), contra **13,1–28,7 s** no ECDH.
- **Compilação e estabilidade:** *Assembly* dobra a velocidade e `-Os` custa <7%; o CTRU-Light é constante, enquanto o Kyber soma `+6,9 ms` em ~5% das rodadas por 1 passo extra de hash público (`SHAKE-128`).

---

<style scoped>
h2 { margin-bottom: 10px; }
ul { font-size: 0.78em; margin-top: 8px; }
ul li { margin-bottom: 6px; }
</style>

## 2. Resultados: Consumo Energético e Fatores Dominantes

<div style="text-align: center;">

![w:690](../../data/results/figures/slides/slide_energy_detailed.png)

</div>

- **Energia proporcional ao tempo (*race-to-sleep*):** Potência ativa fica estável em **~186 mW** (`R² > 0,99999`), reduzindo a troca de **2,43 J** (ECDH) para **157 mJ** (Kyber) e **44,6 mJ** (CTRU) — até **604 mil** trocas numa `18650`.
- **O que domina o desempenho (ANOVA):** A escolha do **algoritmo explica 92,9%** da variação e *assembly* **4,5%**; a flag `-Os` quase não muda tempo ou energia (`0,01%`).

---

<style scoped>
h2 { margin-bottom: 10px; }
ul { font-size: 0.78em; margin-top: 8px; }
ul li { margin-bottom: 6px; }
</style>

## 2. Resultados: Uso de Memória Flash e SRAM

<div style="display:grid;grid-template-columns:0.95fr 1.05fr;gap:18px;align-items:center">
<div>

![w:470](../../data/results/figures/slides/slide_flash.png)

</div>
<div>

![w:515](../../data/results/figures/slides/slide_energy_pareto.png)

</div>
</div>

- **Flash (48 KB):** Versões em C (`-O3`) chegam a **~45 KB** no limite; combinar **`assembly + -Os`** derruba todos os binários para **14–19 KB**.
- **SRAM (6 KB) inverte o cenário:** ECDH usa só **~20%** da RAM, mas PQC ocupa **88–97%** ao somar dados estáticos e pilha — CTRU deixa **>700 B livres**, enquanto Kyber deixa só **176 B**.

---

<style scoped>
h2 { margin-bottom: 18px; }
ul { font-size: 0.82em; line-height: 1.46; }
ul li { margin-bottom: 14px; }
</style>

## 3. Dificuldades em Aleatorização e Blocos de Execução

- **Por que não aleatorizar execução por execução?** Os 12 firmwares não cabem juntos em `48 KB` de Flash nem `6 KB` de SRAM, e regravar a placa antes de cada repetição causaria **centenas de ciclos de escrita na Flash** além de inviabilizar o tempo em bateria.
- **Uso de blocos aleatorizados (`pyDOE3`):** As repetições foram divididas em **36 blocos** (3 blocos independentes por firmware, com aquecimento descartado) sorteados em ordem aleatória e controlando deriva térmica/bateria (efeito de bloco `< 0,01%`) com desgaste mínimo de gravação.
- **Imprevistos na bancada e correções:** Um *timeout* USB encerrou a coleta principal antes dos 3 blocos finais (confirmados em sessão complementar com variação `1,5%`), exigiu pausas na serial (`64 B`), isolamento do gerador aleatório do CTRU e correção no *assembly* do ECDH.

---

<style scoped>
h2 { margin-bottom: 18px; }
ul { font-size: 0.82em; line-height: 1.46; }
ul li { margin-bottom: 14px; }
</style>

## 4. Conclusões: Aplicabilidade PQC vs. Pré-Quânticos

- **Viabilidade frente aos pré-quânticos:** Os esquemas em reticulados (**Kyber-512 / NIST FIPS 203** e **CTRU-Light**) superam o **ECDH P-256** por **10× a >100×** em tempo e bateria porque aritmética de 16 bits casa melhor com MCUs de 8 bits.
- **Novo limite de aplicabilidade:** O gargalo desloca-se da CPU para a **SRAM** (`176 B` livres no Kyber) e para o **tamanho de chaves/pacotes** (`512–800 B` vs. `64 B`), exigindo atenção ao tráfego e falta de paralelismo/DMA.
- **Recomendações do projeto:** Compilar com **`assembly + -Os`** (corta Flash pela metade mantendo economia *race-to-sleep*); adotar **CTRU-Light** para máxima folga em nós restritos ou **Kyber-512** quando o padrão **NIST** for exigido, reusando *buffers* estáticos na aplicação.

---

<!-- class: lead -->

# Obrigado! Perguntas?

**Eduardo Silva Abdala** (`esabdala@inf.ufrgs.br`)  
*Instituto de Informática — UFRGS | Repositório: `github.com/eduabdala/avr-pqc-bench`*

<div style="margin-top:26px;padding-left:26px;font-size:0.62em;color:#666666;line-height:1.45">
<strong>Referências:</strong> Jain (1991) · NIST FIPS 203 (2024) · Dong et al. (TCHES 2026) · Düll et al. (DCC 2015) · Millani & Schnorr (2017) · MacKay (micro-ecc)<br>
<strong>Uso de IA:</strong> Kiro e Antigravity em <em>pair programming</em>, com validação física integral em bancada pelo autor.
</div>

![logo](assets/logo_inf.png)
