# Project Sovereign-AlphaMS: From-Scratch Championship System
## Complete Architectural Blueprint & Engineering Specification for Enveda CASMI 2026

---

## 1. Executive Directive & Strategic Pivot

We have formally retired the legacy baseline lineage (v3 $\to$ v4 $\to$ v8 $\to$ v11.1), keeping our **0.450 score safely locked on Kaggle** as our fallback floor. 

We are building **Project Sovereign-AlphaMS**: an entirely new, end-to-end deep learning foundation system designed from the ground up to solve the core chemical and physical challenges of tandem mass spectrometry.

### Why the Legacy Baseline Hit a Ceiling at 0.450
1. **The 1D Fingerprint Bottleneck:** Predicting 10,226 flat binary bits (FPNet) loses all structural context. Constitutional isomers share $>90\%$ of their fingerprint bits, making their predicted cosine similarities indistinguishable ($\Delta < 0.005$).
2. **Adduct Blindness:** Legacy forward models (GLACIER) only work on `[M+H]+`. 40% of test spectra (ammonium, sodiated, water loss, negative mode) were left completely blind.
3. **Patchwork Heuristics:** Stacking 14 hand-crafted GBDT features and scalar weights ($\alpha, \lambda$) produced diminishing returns and fragile public leaderboard overfitting.

---

## 2. Sovereign-AlphaMS System Architecture

```mermaid
flowchart TD
    subgraph Data_Pipeline["1. Multimodal Spectral Ingestion (2.54M Spectra)"]
        RAW["Raw MS/MS Spectra (m/z, Normalized Intensity)"]
        ADDUCT["Adduct & Charge Mode Token (+/-)"]
        CE["Continuous Collision Energy Token (eV)"]
        NL["Explicit Neutral Loss Peaks: Δm = Precursor - Peak_m/z"]
        RAW & ADDUCT & CE & NL --> TOKENIZER["Sinusoidal Fourier Spectral Tokenizer"]
    end

    subgraph Deep_Encoders["2. Deep Dual-Encoder Architecture"]
        TOKENIZER --> SPEC_ENC["PeakFormer Spectrum Transformer\n(12 Layers, 8 Heads, 512-dim, Rotary PE)"]
        MOL_INPUT["Candidate 2D Molecular Graph / SELFIES"] --> MOL_ENC["AttentiveFP / GIN Molecular Graph Encoder\n(6 Layers, Atom + Bond Features, Virtual Node)"]
    end

    subgraph Joint_Space["3. Continuous Contrastive Metric Space"]
        SPEC_ENC --> Z_SPEC["z_spec in R^512"]
        MOL_ENC --> Z_MOL["z_mol in R^512"]
        Z_SPEC & Z_MOL --> SIM["Temperature-Scaled Dot Product:\ns(spec, mol) = (z_spec · z_mol) / τ"]
    end

    subgraph Training_Objectives["4. Hard-Negative Training Objectives"]
        SIM --> INFONCE["InfoNCE Contrastive Loss with Hard Same-Formula Decoys\n(Forces Separation of Constitutional Isomers)"]
        Z_SPEC --> SUB_HEAD["Auxiliary Substructure Prediction Head\n(BCE on 1,024 Bioactive Functional Substructures)"]
    end

    subgraph Inference_Engine["5. Fast Vector Retrieval & Ranking Engine"]
        TEST_SPEC["Test Query Spectrum"] --> TEST_Z["z_query = PeakFormer(Test_Spec)"]
        PRECURSOR["Precursor Mass ± 10 ppm"] --> DB_CANDS["Candidate Index (PubChemLite + ChEBI + COCONUT)"]
        DB_CANDS --> EMB_LOOKUP["Pre-Encoded Candidate Embeddings Z_cands"]
        TEST_Z & EMB_LOOKUP --> TOP_K["GPU Dot-Product Ranker (1ms per molecule)"]
        TOP_K --> TAUTOMER_DEDUP["Tautomer Canonicalization to InChIKey14"]
        TAUTOMER_DEDUP --> FINAL_SUB["Final Submission Top-25 SMILES"]
    end
```

---

## 3. Detailed Component Specifications

### Component A: PeakFormer (Spectral Transformer Encoder)
Unlike legacy models that bin spectra into crude 0.1 Da bins or flat 10k vectors, PeakFormer treats mass spectra as variable-length sets of physical peaks:
- **Continuous Fourier Embeddings:** Every peak $m/z \in [0, 2000]$ is mapped to a 256-dimensional vector using high-frequency sinusoidal encodings, preserving accuracy down to **0.001 Da**.
- **Neutral Loss Tokenization:** For every peak $(m/z)_i$, the neutral loss $\Delta m_i = M_{\text{precursor}} - (m/z)_i$ is computed and embedded. In natural product mass spectrometry, neutral losses directly reveal functional groups ($-\text{H}_2\text{O} = 18.0106$, $-\text{CO}_2 = 43.9898$, $-\text{NH}_3 = 17.0265$, $-\text{hexose} = 162.0528$).
- **Physics Conditioning:** Collision energy (eV), precursor mass, adduct type, and ionization mode are injected as learned prefix tokens.
- **Backbone:** 12 Transformer layers with pre-LayerNorm, multi-head self-attention (8 heads), and GELU feed-forward networks (512-dim latent space).

### Component B: MolEncoder (Molecular Graph Transformer / GIN)
- **Input:** 2D molecular graph with atom features (atomic number, degree, formal charge, hybridization, aromaticity) and bond features (bond type, conjugation, ring membership).
- **Architecture:** 6-layer Graph Isomorphism Network (GIN) with edge-feature updates and global attention pooling.
- **Pre-Encoding:** Because candidate molecules are known in advance, **their molecular embeddings $\mathbf{z}_{\text{mol}}$ are pre-computed offline**. Inference requires only a single forward pass through the spectrum encoder, followed by an ultra-fast matrix multiplication.

### Component C: Hard-Negative Constitutional Isomer Training
The fundamental reason previous models failed to reach 0.460+ is that they never saw hard isomer decoys during training.
- **The Protocol:** For each training spectrum of molecule $M$ with formula $F$:
  1. Positive sample: $M$.
  2. In-batch negatives: Random molecules in the batch.
  3. **Hard Negatives:** 10 constitutional isomers from PubChem/COCONUT sharing the **exact same molecular formula $F$** but different graph connectivities.
- **The Loss:** InfoNCE contrastive loss forces the dot product $\mathbf{z}_{\text{spec}} \cdot \mathbf{z}_{\text{mol}}$ to be maximal for the true isomer and strictly suppressed for decoy isomers.

---

## 4. End-to-End Implementation Roadmap

```mermaid
flowchart LR
    S1["Phase 1: Dataset & Hard-Negative Bank Builder\n(Filter 2.54M spectra, build same-formula decoy pools)"] --> S2["Phase 2: Train PeakFormer & MolEncoder\n(Local RTX 4050 / Kaggle T4 Multi-GPU)"]
    S2 --> S3["Phase 3: Pre-Encode Candidate Universe\n(Pre-compute 512-dim vectors for PubChemLite + COCONUT)"]
    S3 --> S4["Phase 4: Build Standalone Inference Notebook\n(Zero external dependencies, pure PyTorch GPU matrix ranking)"]
    S4 --> S5["Phase 5: Local Validation on Scaffold Folds\n(Verify MRR@25 >= 0.460+ before Kaggle push)"]
```

### Phase 1: Dataset & Hard-Negative Decoy Bank (`scripts/prepare_alphams_dataset.py`)
- Ingest high-SNR spectra from `train.parquet` (2,539,608 available spectra across timsTOF and Orbitrap).
- Filter to unique `inchikey14` parent structures.
- Group by `molecular_formula` to construct hard-negative candidate pools.

### Phase 2: Dual-Encoder Model Training (`scripts/train_alphams.py`)
- Implementation: Pure PyTorch 2.5.1 + CUDA.
- Mixed Precision: `torch.amp.autocast(dtype=torch.float16)` for maximum throughput on RTX 4050 (local) and Tesla T4 (cloud).
- Batch Size: 128 spectra with 16 hard isomer negatives per spectrum.
- Training Budget: 25 epochs ($\sim 5$ hours on GPU).

### Phase 3: Candidate Universe Pre-Encoding (`scripts/encode_candidate_universe.py`)
- Encode all candidates from `biogenic_universe.duckdb`, COCONUT, ChEBI, and PubChemLite CC0 into 512-dim vectors.
- Save as compressed FP16 embedding blocks indexed by neutral mass.

### Phase 4: Standalone Kaggle Inference Notebook (`dist/alphams_sota_v1/`)
- Pure self-contained notebook:
  1. Loads `peakformer_weights.pt` and pre-encoded candidate index.
  2. Reads `test.parquet`.
  3. Encodes test spectra in 30 seconds.
  4. Mass-window query + PyTorch batch matrix multiplication: $\mathbf{S} = \mathbf{Z}_{\text{query}} \mathbf{Z}_{\text{cands}}^T$.
  5. Top-25 tautomer-canonical ranking.
  6. Zero complex shell scripts, zero fragile assertions, zero legacy v3 code.

### Phase 5: Empirical Validation on Disjoint Scaffold Benchmark
- Evaluated on our 5-fold scaffold cross-validation split (`data/processed/scaffold_folds.parquet`).
- Direct benchmark: Candidate MRR@25 on held-out scaffolds must strictly surpass **0.460+** locally before any submission is made.

---

## 5. Decision & Execution Gate

| Milestone | Deliverable | Success Criteria |
| :---: | :--- | :--- |
| **M1** | Hard-Negative Pair Generator | Prepares 150k high-quality training pairs with same-formula isomer decoys |
| **M2** | PeakFormer + MolEncoder Model Architecture | PyTorch module verified with forward/backward passes on RTX 4050 |
| **M3** | Training Run & Convergence | Training InfoNCE loss $< 0.85$, Top-1 retrieval accuracy $> 45\%$ |
| **M4** | Pre-Encoded Biogenic Universe | Fast vector database of candidates indexed by mass |
| **M5** | Standalone Kaggle Inference Script | Runs in $< 15$ minutes on Kaggle T4, producing certified submission |
