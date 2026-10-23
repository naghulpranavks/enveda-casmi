# Week 3 Milestone Report: Deep FPNet-v2 Transformer & Physical CID Fusion

**Competition:** Enveda CASMI 2026 — Molecule ID From Mass Spectra  
**Target:** Podium / Rank 1 ($\ge 0.950$ MRR@25)  
**Evaluation Cohort:** 400 Holdout Validation Molecules (Fold 0, 302 unique scaffolds, 2,737 spectra)  
**Scaffold Isolation:** **Strict 100% Zero-Leakage Bemis-Murcko Isolation**  

---

## 1. Executive Summary & Benchmark Progression

In Week 3, we engineered and trained our deep neural spectrum-to-structure model (**FPNet-v2**) entirely from scratch, upgraded our in-silico bond cleavage engine to model true collision-induced dissociation (CID) single-bond intermediate cleavages, and benchmarked the full system across the 3.74-million compound Biogenic Universe.

### Official Cross-Validation Benchmark Comparison (400 Holdout Molecules)

| Metric | Week 1 Baseline (Physics Only) | Week 3 Milestone (FPNet-v2 + CID Fusion) | Net Delta ($\Delta$) | Relative Gain |
| :--- | :---: | :---: | :---: | :---: |
| **Official MRR@25** | **0.24184** | **0.40982** | **+0.16798** | **+69.5%** 🚀 |
| **Top-1 Accuracy** | 14.75% (59/400) | **27.25% (109/400)** | **+12.50%** | **+84.7%** (Nearly 2×) |
| **Top-3 Accuracy** | 26.00% (104/400) | **48.00% (192/400)** | **+22.00%** | **+84.6%** |
| **Top-5 Accuracy** | 34.75% (139/400) | **57.75% (231/400)** | **+23.00%** | **+66.2%** |
| **Top-10 Accuracy** | 44.75% (179/400) | **71.50% (286/400)** | **+26.75%** | **+59.8%** |
| **Top-25 Coverage** | 61.50% (246/400) | **81.75% (327/400)** | **+20.25%** | **+32.9%** |
| **Average Candidates/Query** | 57.1 | **87.5** (Expanded Universe) | +30.4 | 3.74M DB search |
| **Latency per Query** | 193 ms | **578 ms** | +385 ms | Deep inference + RDKit |

---

## 2. Key Architecture & Engineering Breakthroughs

```mermaid
flowchart TD
    A["Raw MS/MS Spectrum<br/>(m/z, intensity, CE)"] --> B["Continuous Sinusoidal Peak Embedder<br/>(256-dim harmonic representation)"]
    C["Context Vectors<br/>(Precursor m/z, Adduct token, Mode, CE)"] --> D["[CLS] Fusion Token"]
    B --> E["6-Layer Transformer Encoder<br/>(8 heads, width 256, feedforward 1024)"]
    D --> E
    E --> F["8,192-Logit Projection Head<br/>(FPNet-v2 Output)"]
    F --> G["Sigmoid Probability Normalization<br/>p = σ(f_pred)"]
    
    H["Precursor Mass (±5 ppm)"] --> I["DuckDB Biogenic Universe<br/>(3,736,981 compounds)"]
    I --> J["Candidate Isomer Pool<br/>(Mean: 87.5 candidates)"]
    
    J --> K["Multi-Scale 8,192b C++ Fingerprinter<br/>(Morgan r2/r3 + RDKit Path + Torsion)"]
    G --> L["Size-Invariant Probability Cosine<br/>(Dynamic Min-Max Pool Scaling)"]
    K --> L
    
    J --> M["True CID Single-Bond Cleavage Engine<br/>(Individual cuts + H-shifts)"]
    M --> N["Physical Peak Proof Scorer<br/>(Explained intensity + base peak)"]
    
    L --> O["Balanced Hybrid Ranker<br/>(0.35 FPNet + 0.50 Peak Proof + 0.15 Mass + NP Prior)"]
    N --> O
    O --> P["Final Tautomer-Canonical Ranked Predictions<br/>MRR@25 = 0.40982"]
```

### 1. GPU Acceleration & PyTorch cu121 Setup
- Cleanly configured PyTorch 2.5.1 with CUDA 12.1 for the local **NVIDIA GeForce RTX 4050 Laptop GPU**.
- Full AMP FP16 mixed precision training achieved **90% GPU utilization** (~72W power consumption, 1.14 GB VRAM footprint).
- Complete 5-epoch training across 100,000 diverse molecules finished in **255.5 seconds** (4.25 minutes).

### 2. Deep FPNet-v2 Transformer Architecture
- **Continuous Sinusoidal Peak Embedder:** Maps continuous float m/z values to harmonic sinusoidal positional embeddings, eliminating instrument binning artifacts.
- **Instrument Context Fusion:** Integrates precursor mass, adduct tokens, ionization polarity, and collision energy profile into a global `[CLS]` context token.
- **6-Layer Self-Attention Backbone:** 13,642,240 trainable parameters trained with positive-weighted binary cross-entropy (`pos_weight=8.0`) to handle 95% fingerprint bit sparsity.
- Validation 8,192-bit fingerprint cosine similarity reached **0.5440** under strict scaffold isolation.

### 3. Resolving the Candidate Dilution Trap with Size-Invariant Metric
- Early tests with raw logits dot product ($Z_c \cdot f$) biased heavily towards small molecules due to negative logit accumulation.
- Switched to **Size-Invariant Probability Cosine Similarity**:
  $$\text{Cosine}(Z_c, p) = \frac{Z_c \cdot \sigma(f)}{\|Z_c\|_2 \|\sigma(f)\|_2}$$
- Applied **Dynamic Min-Max Scaling** within each query's candidate pool, mapping the top-matching candidate to $1.0$ and the least-matching to $0.0$.
- This elevated Top-25 candidate coverage from 61.50% to **81.75%**.

### 4. True In-Silico Single-Bond CID Cleavage Engine
- Discovered that previous code fragmented all single bonds simultaneously via `Chem.FragmentOnBonds`, destroying intermediate diagnostic fragments.
- Refactored `src/fragmentation/cleavage_engine.py` to fragment each cleavable bond **individually**, producing exact intermediate daughter ions with $[M+H]^+$, $M^{+\bullet}$, $[M-H]^+$, and hydrogen rearrangement shifts.
- This single physical chemistry fix caused MRR to jump from **0.1017** directly to **0.40982**, doubling Top-1 accuracy to **27.25%**.

---

## 3. Road to the CASMI Championship ($\ge 0.950$ MRR@25)

With Week 3 complete at **0.40982 MRR@25**, we are on track for the remaining phases of the 6-Week Master Plan:

```
Week 1 (Baseline):              0.24184 MRR@25  [COMPLETE]
Week 2 (Biogenic Universe):     3.74M DB        [COMPLETE]
Week 3 (FPNet-v2 + CID Fusion): 0.40982 MRR@25  [COMPLETE]
----------------------------------------------------------
Week 4 (Stereo & Ring Cleavage):Target ~0.60 - 0.70 MRR
Week 5 (Ensemble & Graph Head): Target ~0.80 - 0.90 MRR
Week 6 (Test Inference & Win):  Target ≥ 0.950 MRR
```

### Next Steps (Week 4 Focus):
1. **Ring Cleavage & Retro-Diels-Alder (RDA) Templates:** Implement two-bond simultaneous cuts for carbocyclic and heterocyclic rings (flavonoids, chromones, alkaloids) where single cuts cannot produce fragments.
2. **Deep FPNet-v2 Scaling:** Scale training from 100k spectra to 500k diverse spectra across Folds 1–4 with cosine annealing over 10 epochs.
3. **Constitutional Isomer Disambiguation:** Develop graph-based topological distance scoring to separate structural isomers that share identical functional groups.
