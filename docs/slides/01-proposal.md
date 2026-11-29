---
marp: true
theme: inf-ufrgs-light
style: @import 'themes/inf-ufrgs-light.css';
paginate: true
_paginate: false
footer: 'CMP223 - Final Project Proposal | INF-UFRGS'
---

<!-- class: lead -->

# Performance and Energy Analysis of PQC Algorithms on 8-bit MCUs
Final Project Proposal

**Eduardo Silva Abdala**  
*Computer System Performance Analysis (CMP223)*  
Porto Alegre, 2026

![logo](assets/logo_inf.png)

---

## System Under Study

- **Object of Study:** Kyber-512 (ML-KEM, NIST standard) vs. CTRU-Light (LWC), with classical ECDH as the control baseline.
- **Constrained Environment:** ATmega4809 microcontroller (6 KB SRAM, 48 KB Flash, 20 MHz).
- **Problem:** Global PQC standards were designed for modern platforms, overlooking the physical constraints of legacy and resource-constrained MCUs.
- **Goal:** Determine the feasibility limit of Kyber-512, quantifying energy cost and evaluating the operational headroom (free CPU and SRAM) left for concurrent tasks (sensing, MQTT, RTOS).

---

## Factors and Variables

- **Algorithms:** ECDH vs. CTRU-Light vs. Kyber-512.
- **Implementation Strategies:** Pure reference C vs. optimized AVR assembly.
- **Cryptographic Phase:** Key Generation (KeyGen), Encapsulation (Encaps), and Decapsulation (Decaps).

---

## Evaluation Method and Justification

- **Selected Method:** Physical measurement.
- **Rationale:**
  - **Fidelity:** Captures real current transitions and battery drain.
  - **Observer Effect Mitigation:** External instrumentation (*shunt* resistor, oscilloscope, logic analyzer, and *stack watermarking*).

---

## Methodology and Pipeline Diagram

<div style="text-align: center;">

![pipeline](assets/pipeline.png)

</div>

---

| Metric | Unit | Measurement Procedure | Formula |
| :--- | :---: | :--- | :--- |
| **Energy** ($E_{\text{op}}$) | $\mu\text{J}$ | Shunt resistor + oscilloscope (GPIO trigger) | $\int_{t_0}^{t_1} V_{\text{cc}} \cdot \frac{v_{\text{shunt}}(t)}{R_{\text{shunt}}} dt$ |
| **Latency** ($T_{\text{exec}}$) | ms | Logic analyzer on GPIO toggle pin | $t_1 - t_0$ |
| **Cycles** ($K_{\text{cycles}}$) | k-cycles | Time base with fixed $f_{\text{cpu}}$ | $(T_{\text{exec}} \cdot f_{\text{cpu}}) / 1000$ |
| **Stack** | Bytes | Stack watermarking (`0xAA` pattern) | $\text{RAMEND} - \text{Addr}_{\min}$ |
| **Code** (ROM) | KB | Static inspection of compiled binary | `avr-size` (`.text` + `.rodata`) |
| **Free CPU** | % | Node operational window ($T_{\text{cycle}}$) | $(1 - T_{\text{exec}}/T_{\text{cycle}}) \times 100$ |
| **Free SRAM** | % / B | Physical volatile memory headroom | $\text{SRAM}_{\text{tot}} - (\text{Stack} + \text{Static})$ |

---

<!-- class: lead -->

# Questions & Suggestions

**Eduardo Silva Abdala**  
*Institute of Informatics - UFRGS*

![logo](assets/logo_inf.png)
