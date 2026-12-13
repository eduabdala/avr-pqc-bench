---
marp: true
theme: inf-ufrgs-light
style: |
  @import 'themes/inf-ufrgs-light.css';
  section {
    padding: 34px 52px !important;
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
Apresentação Final — Trabalho Extraclasse (Etapa 3)

**Eduardo Silva Abdala** (`esabdala@inf.ufrgs.br`)  
*Análise de Desempenho de Sistemas Computacionais (CMP223 / INF01146)*  
Porto Alegre, Dezembro de 2026

![logo](assets/logo_inf.png)

---

<style scoped>
h2 { margin-bottom: 18px; }
ul { font-size: 0.88em; line-height: 1.48; }
ul li { margin-bottom: 12px; }
</style>

## 1. Problema, Alvo e Desenho Experimental

- **Motivação:** a padronização **NIST FIPS 203 (ML-KEM)** exige migrar dispositivos legados de 8 bits, com pouca memória e bateria limitada.
- **Pergunta central:** onde ficam os gargalos reais — **tempo, energia ou memória**?
- **Hardware avaliado:** **Arduino Nano Every** (ATmega4809 a 20 MHz, 6 KB SRAM, 48 KB Flash, multiplicador $8\times 8$ bits).
- **Desenho fatorial completo (Raj Jain):**
  - **Algoritmos:** **Kyber-512** (padrão NIST), **CTRU-Light** (focado em AVR) e **ECDH P-256** (linha de base clássica).
  - **Fatores:** Assembly vs. C (`asm`/`ref`), flags `-O3` vs. `-Os` e operações `KeyGen`, `Encaps`, `Decaps` + `MsgCrypt`.

---

<style scoped>
h2 { margin-bottom: 10px; }
ul { font-size: 0.76em; line-height: 1.38; }
ul li { margin-bottom: 6px; }
</style>

## 2. Bancada Física e Instrumentação (`PA0`)

<div style="display:grid;grid-template-columns:1fr 1.15fr;gap:18px;align-items:center">
<div>

![w:470](assets/sut_schematic_v3.svg)

$$I(t) = \frac{V_{\text{CH3}} - V_{\text{CH1}}}{10\,\Omega}, \quad E = \int_{t_0}^{t_1} V_{\text{CH1}}\,I\,dt$$

</div>
<div>

![w:610](../../data/results/figures/slides/slide_bancada_setup.png)

- **Alimentação isolada:** bateria 18650 + *shunt* de **10 $\Omega$** e cabo USB **só dados** (+5 V cortado).
- **Medição sem interferência:** janela `PA0` com interrupções desligadas e serial enviada fora do pulso.

</div>
</div>

---

<style scoped>
h2 { margin-bottom: 10px; }
table { font-size: 0.66em; margin-bottom: 10px; }
th, td { padding: 4px 6px; }
ul { font-size: 0.75em; line-height: 1.38; }
ul li { margin-bottom: 6px; }
</style>

## 3. Controle Experimental e Evolução

<div style="display:grid;grid-template-columns:1.05fr 1fr;gap:16px;align-items:center">
<div>

| Problema nos pilotos | Solução aplicada |
| :--- | :--- |
| **Falso salto de +10 ms** no CTRU-Light | Entropia movida para fora de `PA0` $\rightarrow$ **unimodal** |
| **Falha total** no assembly do ECDH | Correção de registradores $\rightarrow$ **100% válido** |
| **Ordem fixa e perda serial** | Blocos sorteados e pausa UART fora da janela |

- **Campanha final:** 1.975 execuções completas, sem saturação de ADC e com folga amostral ($n_{\text{req}} \le 5$).
- **Saneamento:** separação explícita de 5 quadros truncados, saltos `SHAKE-128` e dois surtos breves na linha DC.

</div>
<div>

![w:510](../../data/results/figures/slides/historico_todos_experimentos.png)

</div>
</div>

---

<style scoped>
h2 { margin-bottom: 10px; }
ul { font-size: 0.78em; line-height: 1.38; }
ul li { margin-bottom: 5px; }
</style>

## 4. Latência e Dispersão Temporal (`SHAKE-128`)

<div style="display:grid;grid-template-columns:1fr 1fr;gap:14px;align-items:center;margin-bottom:8px">
<div>

![w:550](../../data/results/figures/slides/slide_latency.png)

</div>
<div>

![w:550](../../data/results/figures/slides/slide_bimodality.png)

</div>
</div>

- **PQC é 1–2 ordens mais rápida:** CTRU-Light (`~0,24 s`) e Kyber-512 (`~0,84 s`) vs. ECDH P-256 (`13–28 s`).
- **Efeito da compilação:** `asm` acelera **~2×** sobre C; usar `-Os` custa menos de **7%** de latência.
- **Unimodalidade vs. `SHAKE-128`:** CTRU é 100% unimodal; ~5% das sementes do Kyber somam `+6,9 ms` (sem canal lateral).

---

<style scoped>
h2 { margin-bottom: 10px; }
ul { font-size: 0.78em; line-height: 1.38; }
ul li { margin-bottom: 5px; }
</style>

## 5. Consumo Energético, Regressão Linear e Predição

<div style="display:grid;grid-template-columns:1fr 1fr;gap:14px;align-items:center;margin-bottom:8px">
<div>

![w:550](../../data/results/figures/slides/slide_energy_waveforms.png)

</div>
<div>

![w:550](../../data/results/figures/slides/slide_prediction.png)

</div>
</div>

- **Troca completa (`asm -O3`):** CTRU-Light (**44,6 mJ**), Kyber-512 (**157,0 mJ**) e ECDH (**2.434 mJ**); potência ativa **~186–188 mW**.
- **Predição ($E \sim T$ fora da faixa):** reta treinada só em PQC ($\le 0{,}62\text{ s}$) prevê ECDH até 12× adiante com erro **< 0,8%** (`IC`/`IP 95%`).
- **`MsgCrypt` (16–64 B):** escala linear ($E \approx 0{,}20\text{ µJ/byte}$ sob `-O3`), desprezível frente à troca de chaves.

---

<style scoped>
h2 { margin-bottom: 10px; }
ul { font-size: 0.78em; line-height: 1.38; }
ul li { margin-bottom: 5px; }
</style>

## 6. O Verdadeiro Gargalo: Memória SRAM Total e Flash

<div style="display:grid;grid-template-columns:1.08fr 1fr;gap:14px;align-items:center;margin-bottom:8px">
<div>

![w:545](../../data/results/figures/slides/slide_energy_pareto.png)

</div>
<div>

![w:505](../../data/results/figures/slides/slide_flash.png)

</div>
</div>

- **Kyber-512:** ocupa **95–97% dos 6 KB** de SRAM (buffers estáticos + pilha), deixando ~200 B livres.
- **CTRU-Light:** ocupa **87–90%**, preservando ~750 B livres em `asm`.
- **Flash (48 KB):** C `-O3` beira o teto (~45 KB); **`asm` + `-Os`** encolhe para **14–19 KB**.

---

<style scoped>
h2 { margin-bottom: 10px; }
table { font-size: 0.64em; margin-bottom: 10px; }
th, td { padding: 3px 6px; }
ul { font-size: 0.74em; line-height: 1.36; }
ul li { margin-bottom: 6px; }
</style>

## 7. Regressão Linear Múltipla, Predição e Conclusões

<div style="display:grid;grid-template-columns:1.25fr 1fr;gap:16px;align-items:center">
<div>

![w:585](../../data/results/figures/slides/slide_residuals.png)

</div>
<div>

| Regressão `lm` sobre $\log T$ | Parâm. | $R^2_{\text{aj}}$ | Erro LOBO |
| :--- | ---: | ---: | ---: |
| Aditivo (efeitos principais) | 7 | 0,9777 | 22,9% |
| **Interações de 2ª ordem** | **20** | **0,9995** | **6,0%** |
| Fatorial completo (4ª ordem) | 36 | 1,0000 | — |

- **Diagnóstico & ANOVA:** algoritmo explica **92,9%**; resíduos normais e estáveis ($T/\hat{T} \approx 1{,}0000$); modelo de 2ª ordem prevê builds inéditos com **6%** de erro.
- **Recomendação:** PQC é viável em 8 bits — usar **`asm` + `-Os`**; CTRU-Light para bateria/RAM críticas e Kyber-512 para **FIPS 203**.
- **Limitações:** 33/36 blocos principais (+3 em sessão extra); `ECDH ref Encaps` predito via regressão linear.

</div>
</div>

---

<style scoped>
h2 { margin-bottom: 10px; }
ol { font-size: 0.67em; line-height: 1.38; margin-bottom: 12px; }
ol li { margin-bottom: 5px; }
ul { font-size: 0.70em; line-height: 1.35; }
ul li { margin-bottom: 5px; }
</style>

## Referências, Reprodutibilidade e Uso de IA

1. **Jain, R.** *The Art of Computer Systems Performance Analysis*. John Wiley & Sons, 1991.
2. **NIST.** *Module-Lattice-Based Key-Encapsulation Mechanism Standard (FIPS 203)*. 2024.
3. **Dong et al.** *Lightweight PQ KEM and Hybrid MQTT Protocol for 8-bit AVR Sensor Nodes*. IACR TCHES, 2026.
4. **Düll et al.** *High-Speed Curve25519 on 8-bit, 16-bit, and 32-bit Microcontrollers*. DCC, 2015.
5. **Millani, L. F.; Schnorr, L. M.** *Computation-Aware Dynamic Frequency Scaling: Parsimonious Evaluation...* Euro-Par, 2017.
6. **MacKay, K.** *micro-ecc: ECDH and ECDSA for 8-bit, 32-bit, and 64-bit processors*. GitHub, 2014.

- **Reprodutibilidade:** container Nix + Snakemake + Quarto e dados brutos versionados em `github.com/eduabdala/avr-pqc-bench`.
- **Uso transparente de IA (Sec. 5.3):** Kiro e Antigravity em *pair programming* com validação física integral em bancada pelo autor.

<div style="margin-top:10px;padding-top:8px;border-top:2px solid #b51f1f;font-size:0.86em;font-weight:700;color:#222">
Obrigado! Perguntas? — Eduardo Silva Abdala (<code style="font-weight:400">esabdala@inf.ufrgs.br</code>)
</div>
