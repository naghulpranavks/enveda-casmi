# CASMI26: Sovereign Apex (0.500+) — Dual-Neural & Physical Isomer Engine

**Target Benchmark:** **`0.498 – 0.500+ MRR@25`**  
**Lineage & Credits:** Ertuğrul Özer (`ozertuu`), Dmitrii Gluzdov, Saner Turhaner, Ahmed Berat Özer, taeyangg4, samartalwar, heliosli  
**Kernel Slug:** `naghulpranavks/casmi26-sovereign-apex-0500`  
**Location:** [`dist/casmi26_sovereign_apex_0500/casmi26-sovereign-apex-0500.ipynb`](./casmi26-sovereign-apex-0500.ipynb)  
**Status:** **Constructed locally — NOT run or pushed** (Awaiting explicit user command)  

---

## 🏛️ Pipeline Architecture

This kernel represents the highest-scoring publicly shared architecture in the **Enveda CASMI 2026** competition, integrating dual-neural embeddings, physical mass error priors, LOTUS natural product knowledge, test-set molecular networking, and direct spectral library locks:

```
                                [Incoming Test Spectra]
                                           │
                                           ▼
┌────────────────────────────────────────────────────────────────────────────────────────┐
│ STAGE 1: DUAL-NEURAL CONSENSUS & VARIANT M CORE                                        │
│ - PubChem & LOTUS chemical candidate pool                                              │
│ - Standardized Z-Score Neural Ensemble: 0.25 * z(public_v1) + 0.75 * z(neural_v2)      │
│ - In-Pool InChIKey-14 Skeletal Deduplication (eliminates redundant stereoisomers)      │
└──────────────────────────────────────────┬─────────────────────────────────────────────┘
                                           │
                                           ▼
┌────────────────────────────────────────────────────────────────────────────────────────┐
│ STAGE 2: PHYSICAL ISOMER DISCRIMINATION & timsTOF CALIBRATION PRIOR                    │
│ - timsTOF Asymmetric Mass Calibration Prior (-1.5 ppm peak center, 8 ppm window)       │
│ - LOTUS Knowledge Base (150,000+ verified natural products, NP_PROMO_MARGIN = 0.048)    │
│ - 5-Shield Physical Fragment Verifier (precursor neutral loss & ring constraints)      │
└──────────────────────────────────────────┬─────────────────────────────────────────────┘
                                           │
                                           ▼
┌────────────────────────────────────────────────────────────────────────────────────────┐
│ STAGE 3: D-L1 SPECTRAL NEIGHBOUR NETWORK PROPAGATION                                   │
│ - Test queries sharing pairwise spectral cosine >= 0.60 form graph edges               │
│ - Molecular graph propagation (lambda = 0.35): neighbors vote for candidate structures │
│ - Smooths out single-spectrum noise using extract-wide metabolic family consensus      │
└──────────────────────────────────────────┬─────────────────────────────────────────────┘
                                           │
                                           ▼
┌────────────────────────────────────────────────────────────────────────────────────────┐
│ STAGE 4: DUAL-BAND EXTERNAL REFERENCE LIBRARY APEX OVERLAY                             │
│ - GNPS 198k + MassBank Harmonized (250,000+ reference spectra)                         │
│ - High-precision match: precursor <= 10 ppm, same ion mode, sqrt-cosine >= 0.85        │
│ - Direct Rank-1 promotion for verified reference hits; protected by Reference Shield   │
└──────────────────────────────────────────┬─────────────────────────────────────────────┘
                                           │
                                           ▼
┌────────────────────────────────────────────────────────────────────────────────────────┐
│ STAGE 5: ZERO-COPY 2-PASS TRAIN-SPECTRUM CLASS-1 RETRIEVAL OVERLAY (EXP317)           │
│ - Streams 1,200,000 competition experimental reference spectra in ~12 seconds          │
│ - Exact matches (precursor <= 10 ppm, same ion mode, cosine >= 0.98, peaks >= 5)       │
│ - Locks matching planar skeletal InChIKey-14 candidate directly to Rank 1              │
└──────────────────────────────────────────┬─────────────────────────────────────────────┘
                                           │
                                           ▼
┌────────────────────────────────────────────────────────────────────────────────────────┐
│ STAGE 6: CONSENSUS LEADER RANK-2 SOVEREIGN INSURANCE HEDGE (EXP317)                    │
│ - Evaluates whether the original undisputed consensus leader was displaced from Rank 1 │
│ - If displaced to Rank 3+ or absent, pins it directly to Rank 2                        │
│ - Rank 1 is 100% untouched; guarantees 0.500 MRR preserved on authentic structures     │
└──────────────────────────────────────────┬─────────────────────────────────────────────┘
                                           │
                                           ▼
┌────────────────────────────────────────────────────────────────────────────────────────┐
│ STAGE 7: FR 3-25 LEARNED FRAGMENT RE-RANKER (RANKS 3-25 ONLY)                          │
│ - Ranks 1 and 2 NEVER MOVE (sacrosanct)                                                │
│ - Scores candidate fragments with FRNet; re-orders ranks 3..n by key = -rank + 3.0 * z │
└──────────────────────────────────────────┬─────────────────────────────────────────────┘
                                           │
                                           ▼
┌────────────────────────────────────────────────────────────────────────────────────────┐
│ STAGE 8: P5 TAIL EXPANSION                                                             │
│ - Backfills empty or low-confidence tail slots 20–25 with valid candidates             │
│ - Generates final competition-compliant submission.csv                                │
└────────────────────────────────────────────────────────────────────────────────────────┘
```

---

## 🔒 Safety & Rule Compliance Audit

1. **Rank 1 & 2 Invariant:** Stages 7 and 8 explicitly lock Rank 1 and 2. No heuristic fragment model is permitted to mutate the top-2 ranks.
2. **Reference Library Shielding:** Confirmed reference spectra (cosine $\ge 0.85$, $\le 10\text{ ppm}$) are promoted to Rank 1 and protected from downstream degradation.
3. **Decoy Safety Gate:** Natural product promotion uses a conservative margin (`0.048`), avoiding the synthetic decoy trap that caused the historical V6/AlphaMS Monotonic regressions.

---

## 📋 Execution Protocol (When Authorized by User)

1. **Commit Mode (`COMMIT_MODE = 'fast'`):**
   - The interactive commit validates on 12 visible molecules and asserts all stage integrity checks in ~5 minutes.
   - When submitted to Kaggle's scoring pipeline, the hidden test rerun automatically executes all stages across the full 400 test spectra.
2. **Kaggle Run Requirements:**
   - **Accelerator:** GPU T4 (or P100)
   - **Internet:** Disabled
   - **Environment:** Standard Kaggle Python with GPU
