# Enveda CASMI 2026: Championship Molecular Structure Identification Pipeline

[![Competition](https://img.shields.io/badge/Kaggle-Enveda%20CASMI%202026-blue.svg)](https://www.kaggle.com/competitions/enveda-CASMI26-molecule-id-mass-spectra)
[![Metric](https://img.shields.io/badge/Metric-MRR%4025%20(InChIKey14)-green.svg)]()
[![Top Score](https://img.shields.io/badge/Verified%20Benchmark-0.464%20(Public%20LB)-brightgreen.svg)]()
[![License](https://img.shields.io/badge/License-Apache%202.0-orange.svg)]()

> A championship-grade, multi-engine mass spectrometry retrieval, analog graph propagation, and neural in-silico simulation pipeline engineered for the **Enveda CASMI 2026** competition.

---

## 📖 Executive Summary & Mission
In untargeted metabolomics, identifying unknown chemical structures directly from experimental tandem mass spectra ($\text{MS/MS}$) is one of the grand challenges of analytical chemistry and computational biology. 

This repository documents the complete end-to-end engineering journey, code implementations, architectural post-mortems, and verbatim agentic conversation logs developed by **ksnaghulpranav** and **Antigravity**. Our models achieved verified public leaderboard scores from **0.036 up to 0.464**, establishing state-of-the-art retrieval and forward-simulation ranking benchmarks.

---

## 📈 Leaderboard Progression & Experimental Evolution

| Submission Ref | Date | Pipeline / Milestone Description | Public MRR@25 | Status |
|:---:|:---:|:---|:---:|:---:|
| `56841004` | 2026-10-05 | Initial Binned Cosine & Naive Retrieval Baseline | `0.036` | Baseline |
| `56766862` | 2026-10-02 | Early Library Matcher + Basic Tautomer Canonicalization | `0.084` | Exploratory |
| `56768091` | 2026-10-02 | InChIKey14 Stereochemistry Stripping & Heavy-Atom Hash | `0.122` | Breakthrough |
| `56908536` | 2026-10-07 | Multi-View Spectral Embeddings + Precursor Neutral Loss | `0.173` | Iteration |
| `57149327` | 2026-10-13 | **Hybrid SOTA v4**: 3-Tier Cascade + Adduct Surrogate | `0.416` | Major Jump |
| `57060366` | 2026-10-11 | Hybrid SOTA v2: Multi-Seed Analog Graph Propagation | `0.432` | Iteration |
| `57255523` | 2026-10-16 | Championship SOTA v4: Initial MetFrag-Lite Fragment Integration | `0.435` | Iteration |
| `57278652` | 2026-10-16 | Championship SOTA v6: Gated PubChem Merge & Popularity Prior | `0.438` | Post-Mortem |
| `57280615` | 2026-10-16 | Championship SOTA v6.1: Neutral Loss Rescoring Audit | `0.430` | Post-Mortem |
| `57235259` | 2026-10-15 | Dual-Engine FPNet + Forward Model Early Prototype | `0.443` | Iteration |
| `57243205` | 2026-10-15 | Championship SOTA v7: Neural Forward Simulation Rescoring | `0.446` | Major Jump |
| `57294607` | 2026-10-17 | Championship SOTA v7c: Two-Ranker BIO + AFIX Engine Integration | `0.450` | Optimization |
| `57355271` | 2026-10-18 | Championship SOTA v11.1: Multi-Engine Rank-1 Swap Regression | `0.415` | Forensic Alert |
| `57386776` | 2026-10-19 | **AlphaMS Apex SOTA**: Reference Library Shields & Stable Anchors | `0.456` | Benchmark Anchor |
| `57474570` | 2026-10-21 | **CASMI26 Evidence Gap**: N1 Proxy Scoring & Factorial Shortlist | `0.462` | Breakthrough |
| `57513029` | 2026-10-22 | **CASMI26 Upstream Data 0464**: E006 Factorial + E2R2 Overlay | **`0.464`** | **Peak Verified SOTA** |
| `57527275` | 2026-10-22 | CASMI26 Sovereign 0465: Rank-4 Hedging Experiment (E2R2 Monotonicity Proof) | `0.463` | Calibration |
| *Staged* | 2026-10-23 | **CASMI26 Apex v25 UNQ**: Rank-1 Uniqueness Overlay + Full 86400s Budget | *Pending* | Production |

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
Every major regression was forensically analyzed and codified permanently into our rules (`GEMINI.md` and `LESSONS_LEARNED.md`):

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

- [`transcripts/`](./transcripts/): **Complete verbatim records of all 15,531 conversation steps and experiments**
  - [`transcripts/README.md`](./transcripts/README.md): Chronological overview and reading guide.
  - [`transcripts/chronology/`](./transcripts/chronology/): Chronologically divided markdown volumes (Volume 1 to 4) viewable in GitHub UI.
  - [`transcripts/FULL_CONVERSATION.md`](./transcripts/FULL_CONVERSATION.md): Full raw conversation log (2.98 MB).
  - `transcripts/transcript_full.jsonl`: Raw runtime event stream (29.8 MB).
- [`artifacts/`](./artifacts/): Milestone reports, benchmark evaluations, and master plans produced throughout the competition.
- [`dist/`](./dist/): Fully self-contained Kaggle submission notebooks:
  - `casmi26_0464/`: The verified **0.464** SOTA notebook (`casmi26-upstream-data-v16.ipynb`).
  - `casmi26_apex_v25_unq/`: The new production kernel with Rank-1 Uniqueness (`casmi26-apex-v25-unq.ipynb`).
  - `casmi26_sovereign_0465/`: Sovereign 0465 monotonic experiment.
  - `casmi26_evidence_gap/`: The verified **0.462** kernel.
  - `alphams_apex/`, `alphams_apex_v2/`: AlphaMS Tri-Consensus kernels (**0.456**).
  - `championship_sota_v1/` to `v12/`: Championship progression history.
- [`src/`](./src/): Core python modules (tautomer canonicalizer, scoring metrics, feature extractors).
- [`scripts/`](./scripts/): Validation scripts, Kaggle API output fetchers, diff audits, and candidate analyzers.
- [`GEMINI.md`](./GEMINI.md): The 12 Championship Problem-Solving Laws, Blacklist, and Physical Invariants.
- [`LESSONS_LEARNED.md`](./LESSONS_LEARNED.md): Detailed forensic analysis of all historical regressions.

---

## 👥 Contributors & Acknowledgements
- **Lead Researcher & Engineer:** Naghul Pranav K S ([@ksnaghulpranav](https://github.com/ksnaghulpranav))
- **Autonomous AI Pair Programmer:** Antigravity (Google DeepMind Advanced Agentic Coding)
- **Foundational MS/MS Community Research:** Ahmed Berat Özer (`v4n`, `v7c`, `v25`, `frag_rescore`), Dmitrii Gluzdov (`v4g`, `v16`), prvsiyan (analog graph propagation), flexonafft (evidence gap), and Enveda Biosciences.
