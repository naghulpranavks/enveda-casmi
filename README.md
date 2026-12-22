# Enveda CASMI 2026: Championship Molecular Structure Identification Pipeline

[![Competition](https://img.shields.io/badge/Kaggle-Enveda%20CASMI%202026-blue.svg)](https://www.kaggle.com/competitions/enveda-CASMI26-molecule-id-mass-spectra)
[![Metric](https://img.shields.io/badge/Metric-MRR%4025%20(InChIKey14)-green.svg)]()
[![Top Score](https://img.shields.io/badge/Verified%20Benchmark-0.464%20(Public%20LB)-brightgreen.svg)]()
[![License](https://img.shields.io/badge/License-Apache%202.0-orange.svg)]()

> A championship-grade, multi-engine mass spectrometry retrieval, analog graph propagation, and neural in-silico simulation pipeline engineered for the **Enveda CASMI 2026** competition.

---

## 📖 Executive Summary & Mission
In untargeted metabolomics, identifying unknown chemical structures directly from experimental tandem mass spectra ($\text{MS/MS}$) is one of the grand challenges of analytical chemistry and computational biology. 

This repository documents the complete end-to-end engineering journey, code implementations, and architectural post-mortems developed by **naghulpranavks**. Our models achieved verified public leaderboard scores from **0.036 up to 0.464**, establishing state-of-the-art retrieval and forward-simulation ranking benchmarks.

---

## 📈 Leaderboard Progression & Experimental Evolution

| Submission Ref | Date | Pipeline / Milestone Description | Public MRR@25 | Status |
|:---:|:---:|:---|:---:|:---:|
| `56766862` | 2026-10-02 | Early Library Matcher + Basic Tautomer Canonicalization | `0.084` | Exploratory |
| `56768091` | 2026-10-02 | InChIKey14 Stereochemistry Stripping & Heavy-Atom Hash | `0.122` | Breakthrough |
| `56841004` | 2026-10-05 | Initial Binned Cosine & Naive Retrieval Baseline | `0.036` | Baseline |
| `56908536` | 2026-10-07 | Multi-View Spectral Embeddings + Precursor Neutral Loss | `0.173` | Iteration |
| `57060366` | 2026-10-11 | Hybrid SOTA v2: Multi-Seed Analog Graph Propagation | `0.432` | Iteration |
| `57149327` | 2026-10-13 | **Hybrid SOTA v4**: 3-Tier Cascade + Adduct Surrogate | `0.416` | Major Jump |
| `57235259` | 2026-10-15 | Dual-Engine FPNet + Forward Model Early Prototype | `0.443` | Iteration |
| `57243205` | 2026-10-15 | Championship SOTA v7: Neural Forward Simulation Rescoring | `0.446` | Major Jump |
| `57255523` | 2026-10-16 | Championship SOTA v4: Initial MetFrag-Lite Fragment Integration | `0.435` | Iteration |
| `57278652` | 2026-10-16 | Championship SOTA v6: Gated PubChem Merge & Popularity Prior | `0.438` | Post-Mortem |
| `57280615` | 2026-10-16 | Championship SOTA v6.1: Neutral Loss Rescoring Audit | `0.430` | Post-Mortem |
| `57294607` | 2026-10-17 | Championship SOTA v7c: Two-Ranker BIO + AFIX Engine Integration | `0.450` | Optimization |
| `57355271` | 2026-10-18 | Championship SOTA v11.1: Multi-Engine Rank-1 Swap Regression | `0.415` | Forensic Alert |
| `57386776` | 2026-10-19 | **AlphaMS Apex SOTA**: Reference Library Shields & Stable Anchors | `0.456` | Benchmark Anchor |
| `57474570` | 2026-10-21 | **CASMI26 Evidence Gap**: N1 Proxy Scoring & Factorial Shortlist | `0.462` | Breakthrough |
| `57513029` | 2026-10-22 | **CASMI26 Upstream Data 0464**: E006 Factorial + E2R2 Overlay | **`0.464`** | **Peak Verified SOTA** |
| `57527275` | 2026-10-22 | CASMI26 Sovereign 0465: Rank-4 Hedging Experiment (E2R2 Monotonicity Proof) | `0.463` | Calibration |

### Post-Anchor Research (`0.531` Public Baseline + Sovereign Scorer Overlays)

In December 2026, I built a local validation harness and custom `Sovereign Scorer V2.4–V2.6` neural models on top of reproduced public baselines. These entries are kept strictly separate from the custom `0.036 → 0.464` pipeline milestone above:

| Submission Ref / Artifact | Date | Description & Attribution | Score | Scope / Status |
|:---:|:---:|:---|:---:|:---|
| `59192301` | 2026-12-01 | `casmi26-0514-guarded` (`CASMI26 0514 Guarded v1`, adapted from `kozykappa` `0.514` guarded ICE/GL baseline) | `0.514` | Public LB (Reproduced Baseline) |
| `59550008` | 2026-12-08 | [`casmi26_0531_anchor/`](./dist/casmi26_0531_anchor/) (`CASMI26 0531 Anchor v1`, verbatim private copy of `sanpier/casmi26-lb-0-531-neural-rank-1-swap`, building on `jnliang` `0.526` and `yunlong` `0.527`) | `0.531` | Public LB (Reproduced Public Anchor) |
| `59613826` | 2026-12-09 | [`casmi26_0531_scorer_v2_c2/`](./dist/casmi26_0531_scorer_v2_c2/) (`CASMI26 0531 Scorer V2.2 C2 v1`, `Sovereign Scorer V2` added as 5th voter in Cell 41 `C2` swap) | `0.527` | Public LB (Regression Test, `-0.004`) |
| `59627696` | 2026-12-10 | [`casmi26_0531_scorer_v2_vt/`](./dist/casmi26_0531_scorer_v2_vt/) (`CASMI26 0531 Scorer V2.4+V2.5 VT v2`, `Sovereign Scorer V2.4+V2.5` added in Cell 34 `VT` reranker) | `0.524` | Public LB (Regression Test, `-0.007`) |
| *Local Val* | 2026-12 | [`casmi26_0531_jn4_v2456/`](./dist/casmi26_0531_jn4_v2456/) (Stratum-gated `JN4 + V2.4+V2.5+V2.6` post-Cell-41 Rank 2–25 reranker; see local metrics below) | `0.89273` (local) | Local Validation Only (`200` mols, Not Public LB) |

**Local Validation Findings (`200` Held-Out `enveda-np-examples` Molecules, `casmi26-0531-val-harness` — Local Only, Not Public LB):**
- **Tautomer-consistent `0.531` baseline** (`scripts/ablate_v2456_on_0531.py`): `0.88981 MRR@25` (`Top1 = 80.50%`, `161/200`, `Top5 = 99.50%`; original raw-key harness report: `0.82631`).
- **Zero-leakage standalone `Sovereign Scorer V2` (`scripts/test_v2_bce_and_r1.py`, 200 unseen molecules):** `V2.4+V2.5+V2.6` achieves `0.27305` (`raw_dot`, `pos=0.2873`, `dual=0.2750`, `blind=0.1837`) and `0.27483` (`sig_cos`), vs `0.25313` for `V2.4+V2.5`.
- **Stratum-gated `JN4 + V2.4+V2.5+V2.6` (`scripts/ablate_v2456_on_0531.py`):** Under strict `KEEP1=True` (`lib_max < 0.80`, `weak` untouched, `V2` gated off on `blind` negative-only, `w_v2=0.50`, `w_log=0.31`), local `MRR@25` reaches `0.89273` (`+0.00292`, 95% CI `[+0.00042, +0.00625]`, `4/0 W/L`), with 5-fold OOF `0.89190` (`+0.00208`, `4/1 W/L`); in `scripts/test_v2_bce_and_r1.py`, adding a guarded unanimous Rank-1 swap (`margin >= 0.8, min >= 0.25`) reaches `0.89523` (`+0.00542`, 1 flip).

---

## 🏛️ System Architecture

The pipeline combines experimental physical chemistry with deep learning, graph propagation, and post-processing calibration:

```mermaid
flowchart TD
    Query["Experimental MS/MS Query Spectra<br/>(Peaks, Intensities, Precursor m/z, Adduct)"] --> Pre["Adduct Cluster Reconciliation<br/>(10 ppm Neutral Mass Snapping)"]
    
    Pre --> E1["Engine 1: Primary Feature Ranker<br/>- Deep FPNet Fingerprint Projection<br/>- Derivative Evidence Priors<br/>- 4-Booster LightGBM Ensemble"]
    Pre --> E2["Engine 2: Multi-Seed Analog Graph Engine<br/>- Vectorized Spectral Entropy Kernels<br/>- COCONUT, ChEBI, LIPID MAPS<br/>- Gradient Boosted Ranker (BIO + AFIX)"]
    Pre --> PC["PubChem External Search<br/>- 105M Chemical Space<br/>- Scientific Popularity Priors<br/>(Substances + PubMed Citations)"]

    E1 --> Merge["Gated Candidate Merge & Outlier Promotion<br/>(lib_max >= 0.90 Reference Shield)"]
    PC --> Merge
    
    Merge --> RRF["Weighted Reciprocal Rank Fusion (RRF)<br/>Score = 1/(3 + r_main) + 0.6/(3 + r_eng2)"]
    E2 --> RRF
    
    RRF --> Neural["Neural In-Silico Forward Simulators<br/>- GLACIER: [M+H]+ and N1 Proxy Rescoring<br/>- ICEBERG: Cross-Adduct Fragmentation Modeling"]
    
    Neural --> Post["Post-Processing & Monotonic Overlay<br/>- Factorial Shortlist Window (E006/E007)<br/>- Engine 2 Rank 2 Unconditional Placement (E2R2)<br/>- Rank-1 Uniqueness Collision Resolver (v25 UNQ)<br/>- DreaMS Neutral-Mass Tail Backfill (Dense 25)"]
    
    Post --> Sub["Final Metric-Sanitized Submission<br/>(Tautomer-Canonical InChIKey-14 Format)"]
```

---

## 🔬 Core Innovations & Chemical Invariants

### 1. Tautomer-Canonical Metric Invariance
The competition metric evaluates `MRR@25` on tautomer-canonical `InChIKey14`. Stereochemistry is removed before tautomer enumeration to ensure identical 2D structural graphs map to the same ground truth key regardless of drawing conventions or protonation states:
```python
def canonicalize_smiles_to_ik14(smiles: str) -> str:
    mol = Chem.MolFromSmiles(smiles)
    if mol is None: return None
    Chem.RemoveStereochemistry(mol)
    canonical_mol = _tautomer_canonicalizer.Canonicalize(mol)
    return Chem.MolToInchiKey(canonical_mol)[:14]
```

### 2. Multi-Seed Analog Chemical Graph Propagation (Engine 2)
Engine 2 expands the query precursor mass across graph neighborhoods (`N_ANALOG = 250`, 4 independent seed runs) across natural product databases (COCONUT, ChEBI, LIPID MAPS) with multi-shift library searching and MetFrag-lite fragment decomposition.

### 3. Scientific Literature & Popularity Priors
To distinguish true isolated natural products from obscure synthetic decoys in the 105M PubChem database, candidate scores fuse neural fingerprint projections with citation and substance evidence:
$$\text{Score} = z(f \cdot z) + 0.25 \cdot \Big(\log(1 + \#\text{PubChem substances}) + \log(1 + \#\text{PubMed papers})\Big)$$

### 4. Neural In-Silico Forward Simulation (GLACIER & ICEBERG)
Constitutional isomers sharing identical 2D molecular formulas have identical molecular weights and similar physical descriptors. Resolving them requires comparing experimental fragmentation against predicted spectra from neural models (`GLACIER` and `ICEBERG`) trained on mobile-proton dissociation pathways.

### 5. Rank-1 Uniqueness Overlay (`v25 UNQ`)
In CASMI 2026, every test molecule represents a distinct physical entity. Two test queries cannot share the same ground-truth structure. When two queries predict the same high-popularity structure at Rank 1, one is guaranteed to be a false positive. The UNQ overlay keeps Rank 1 for the query with higher spectral evidence and swaps Rank 1 & 2 for the duplicate, providing major upside without sacrificing calibration.

---

## 🛑 Post-Mortem Forensic Archive (Lessons Learned)
Every major regression was forensically analyzed and codified permanently in [`LESSONS_LEARNED.md`](./LESSONS_LEARNED.md):

1. **V6 Post-Mortem (0.446 $\to$ 0.438): Popularity Saturation Clamping**
   - Non-linear compression ($8.0 \times \tanh(\text{pop}/8.0)$) artificially elevated obscure decoys over genuine natural products.
2. **V6.1 Post-Mortem (0.438 $\to$ 0.430): Untrained Heuristic Graph Cleavage**
   - Swapping Rank 1 candidates using crude fragment-matching caused combinatorial false positives on branched natural products.
3. **V11.1 Post-Mortem (0.450 $\to$ 0.415): Multi-Engine Rank 1 Swap**
   - Mutating Rank 1 using linear RRF demoted ~28 verified Rank 1 matches, incurring a $-0.035$ MRR penalty.
4. **AlphaMS Pure Post-Mortem (0.456 $\to$ 0.123): 2D Descriptors Cannot Solve Isomers**
   - Training a LightGBM LambdaMART ranker on superficial 2D properties (Bertz, TPSA) without MS/MS spectral matching scrambled candidates across 200+ test molecules.
5. **Sovereign 0465 Monotonicity Post-Mortem (0.464 $\to$ 0.463): Rank 2 Hedging**
   - Hedging Engine 2's top pick to Rank 4 when unsupported by Engine 1 dropped exactly one true Rank 2 hit, proving Engine 2's unconditional Rank 2 placement is optimal.

---

## 📂 Repository Navigation

- [`artifacts/`](./artifacts/): Milestone reports, benchmark evaluations, and master plans produced throughout the competition.
- [`dist/`](./dist/): Fully self-contained Kaggle submission notebooks:
  - `casmi26_0531_anchor/`: Reproduced `0.531` public baseline anchor (`sanpier/casmi26-lb-0-531-neural-rank-1-swap` copy).
  - `casmi26_0531_scorer_v2_c2/`: Cell 41 `C2` Rank-1 swap overlay testing `Sovereign Scorer V2` as a 5th voter (`0.527` public LB).
  - `casmi26_0531_scorer_v2_vt/`: Cell 34 `VT` reranker overlay injecting `Sovereign Scorer V2.4+V2.5` (`0.524` public LB).
  - `casmi26_0531_jn4_v2456/`: Stratum-gated `JN4 + Sovereign Scorer V2.4+V2.5+V2.6` overlay built on the `0.531` baseline (with local ablation and packaging scripts in `scripts/`).
  - `casmi26_0464/`: The verified **0.464** SOTA notebook (`casmi26-upstream-data-v16.ipynb`).
  - `casmi26_apex_v25_unq/`: Offline experiment with Rank-1 Uniqueness (`casmi26-apex-v25-unq.ipynb`).
  - `casmi26_sovereign_0465/`: Sovereign 0465 monotonic experiment.
  - `casmi26_evidence_gap/`: The verified **0.462** kernel.
  - `alphams_apex/`, `alphams_apex_v2/`: AlphaMS Tri-Consensus kernels (**0.456**).
  - `archive/`: Archived championship progression history (`championship_sota` and `v2`–`v12`).
- [`src/`](./src/): Core python modules (tautomer canonicalizer, scoring metrics, feature extractors).
- [`scripts/`](./scripts/): Validation scripts, Kaggle API output fetchers, diff audits, and candidate analyzers.
- [`LESSONS_LEARNED.md`](./LESSONS_LEARNED.md): Detailed forensic analysis of all historical regressions.

---

## 👥 Contributors & Acknowledgements
- **Lead Researcher & Engineer:** Naghul Pranav K S ([@naghulpranavks](https://github.com/naghulpranavks))
- **Foundational MS/MS Community Research:** Ahmed Berat Özer (`v4n`, `v7c`, `v25`, `frag_rescore`), Dmitrii Gluzdov (`v4g`, `v16`), prvsiyan (analog graph propagation), flexonafft (evidence gap), and Enveda Biosciences.
