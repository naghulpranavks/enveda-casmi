# AlphaMS Championship Improvement Plan: Advancing Beyond 0.162 Toward 0.47+

## Goal Description
Maximize Mean Reciprocal Rank at 25 (**MRR@25**) on the official Kaggle leaderboard for the **Enveda CASMI 2026** competition (400 test molecules, 1,213 experimental tandem mass spectra). 

The pipeline's current highest verified score is **0.162** (Submission 2). This plan systematically analyzes the full codebase, synthesizes forensic insights from recent leaderboard runs (0.162 and 0.088), details key bugs and untapped capabilities found across all modules, and proposes five concrete, phased initiatives to close the gap toward the current top public score of **~0.471**.

```mermaid
flowchart TD
    subgraph Current_Pipeline ["Current 0.162 Baseline"]
        T1_Cur["Tier 1 Library Matching<br/>(Train Parquet 2.54M Spectra)<br/>Power 0.6 Cosine >= 0.70"]
        DB_Cur["DuckDB Retrieval<br/>3.74M Universe<br/>LIMIT 100 Neutral Mass"]
        S4_Cur["Stage 4 LightGBM Re-Ranker<br/>36 Features (Eng 1, 2, 3)<br/>Trained on Fold 0"]
        HardGate["Hard Rank-1 Force<br/>Tier 1 overrides Stage 4<br/>for 393/400 test mols"]
    end

    subgraph Failure_Modes ["Identified Bottlenecks"]
        FM1["Isomer Decoy Trapping:<br/>Tier 1 forces false isomer to Rank 1<br/>in ~328/400 molecules"]
        FM2["Feature Inconsistency:<br/>ppm_diff compares charged precursor<br/>directly to candidate neutral mass"]
        FM3["Uniform Candidate Prior:<br/>ChEMBL synthetic decoys compete<br/>equally with natural products"]
        FM4["Standard Cosine Metric:<br/>Lacks spectral entropy weighting,<br/>confounding minor peaks"]
    end

    subgraph Proposed_Phases ["Targeted Roadmap"]
        P1["Phase 1: Feature Alignment & Multi-Energy Late Fusion Verification"]
        P2["Phase 2: Spectral Entropy & Collision-Energy Aware Tier 1"]
        P3["Phase 3: PubChem / Natural Product Popularity Prior"]
        P4["Phase 4: Unified Soft-Gated Stage 4 Re-Ranking"]
        P5["Phase 5: Public Library Expansion (GNPS / MassBank / MoNA)"]
    end

    T1_Cur --> FM1
    DB_Cur --> FM3
    S4_Cur --> FM2
    HardGate --> FM1

    FM2 --> P1
    FM4 --> P2
    FM3 --> P3
    FM1 --> P4
```

---

## User Review Required

> [!IMPORTANT]
> **Strict Single-Variable Isolation & Zero Autonomous Execution:**
> In accordance with user directives, no production script will be altered or submitted without explicit user sign-off. Each proposed phase is designed to be benchmarked and evaluated independently so that score impacts are measured cleanly.

> [!WARNING]
> **Preserving the 0.162 Anchor:**
> As established by the forensic audit of Submission 3 (where score collapsed from 0.162 to 0.088), ~65 test molecules are authentic library replicates in `train.parquet` matching at cosines between 0.70 and 0.90. Any modification to Tier 1 matching must **never** disqualify these authentic matches.

---

## Forensic Audit: Deconstructing the 0.162 Baseline

### The Mathematical Reality of MRR@25 on 400 Test Queries
In CASMI 2026, evaluation is computed over $N = 400$ test molecules:
$$\text{MRR@25} = \frac{1}{400} \sum_{i=1}^{400} \frac{1}{\text{rank}_i} \cdot \mathbb{I}(\text{rank}_i \le 25)$$
- Each correct Rank 1 match contributes: $\frac{1}{1 \times 400} = \mathbf{0.0025}$
- A score of **0.162** means approximately **~65 molecules are landing at Rank 1** ($65 \times 0.0025 \approx 0.1625$).
- For the remaining **~335 molecules**, the pipeline is either ranking an isomer decoy at Rank 1, or placing the correct molecule deep down (Rank 10–25+), or missing the candidate pool entirely.

### Test Set Composition & Library Matching Audit
An exhaustive scan of all 400 test molecules against the 2.54M spectrum library (`tier1_positive` and `tier1_negative`) revealed:
* **393 / 400 (98.2%)** of test molecules have at least one Tier 1 match with $\text{cosine} \ge 0.70$.
* **388 / 400 (97.0%)** have $\ge 4$ matched peaks.
* **333 / 400 (83.2%)** have $\text{cosine} \ge 0.90$.
* **50 / 400 (12.5%)** have $\text{cosine} \in [0.85, 0.90)$.

#### Why the Score Dropped in Submission 3:
Requiring $\text{cosine} \ge 0.90$ locked out 50–60 authentic library matches that had cosines between 0.85 and 0.90 due to instrument/collision energy variations, dropping the score by $-0.074$.

#### Why the Score is Capped at 0.162:
For the remaining ~328 molecules with $\text{cosine} \ge 0.70$, the library hit is an **isomer decoy** (a structural isomer present in `train.parquet` with high fragment overlap, but different atom connectivity). Because the 0.162 script **forces all $\text{cosine} \ge 0.70$ matches directly into Rank 1**, these isomer decoys lock the top spot, preventing Stage 4 from ever promoting the true candidate.

---

## Codebase Audit: Key Bugs, Discrepancies, and Untapped Assets

From our comprehensive code analysis across `src/` and `scripts/`, several critical findings were uncovered:

### 1. The `ppm_diff` Precursor Charge Bug in Stage 4
In `scripts/kaggle_submission_standalone.py` (line 1364) and all Stage 4 experiment scripts:
```python
ppm_diff = abs(primary_pmz - cdata['mass']) / (primary_pmz + 1e-5) * 1e6
```
- `primary_pmz` is the **precursor $m/z$** (e.g., $[M+H]^+ \approx M + 1.0078$ Da or $[M+Na]^+ \approx M + 22.989$ Da).
- `cdata['mass']` is the candidate's **neutral monoisotopic mass** ($M$).
- **Impact:** For a 300 Da molecule with $[M+H]^+$, `primary_pmz` is $301.0078$. The difference $|301.0078 - 300.0| = 1.0078$ Da produces a `ppm_diff` of $\approx 3,348$ ppm! For $[M+Na]^+$, it is $\approx 76,000$ ppm!
- This completely destroys the discriminating power of the `ppm_diff` feature, which was meant to separate 1 ppm hits from 8 ppm hits.

### 2. Disjoint Disconnected DuckDB Retrieval
Currently, candidates in DuckDB are retrieved via:
```sql
SELECT smiles, inchikey14, neutral_mass FROM candidates 
WHERE neutral_mass BETWEEN (cons_mass - delta) AND (cons_mass + delta)
ORDER BY abs(neutral_mass - cons_mass) ASC LIMIT 100
```
- In `biogenic_universe.duckdb`, there are 3.74M molecules:
  - 2,696,568 from **ChEMBL** (mostly synthetic drug-like molecules)
  - 375,791 from **COCONUT** (natural products)
  - 323,123 from **PubChemLite** (common biogenic metabolites)
  - 275,810 from **train.parquet**
  - 65,689 from **np_other**
- Sorting purely by `abs(neutral_mass - cons_mass)` means if 200 synthetic ChEMBL compounds happen to have exact mass closer by 0.0001 Da than an authentic natural product from COCONUT, the authentic natural product gets pushed beyond the `LIMIT 100` cutoff!

### 3. Missing Spectral Entropy in Tier 1
In `src/retrieval/tier1_library.py` and `kaggle_submission_standalone.py`, similarity is calculated using a standard power-transform dot product ($I^{0.6}$). 
- In untargeted metabolomics and CASMI challenges, **Spectral Entropy similarity** (Li et al., *Nature Methods* 2021) is state-of-the-art because it downweights uninformative common solvent/water-loss fragments and upweights rare, highly diagnostic fingerprint peaks.
- Implementing spectral entropy significantly improves separation between true chemical replicates and structural isomer decoys.

### 4. Unused Trained Stage 4 Binary Classifier
In `dist/kaggle_dataset/` and `models/`, we have both:
- `stage4_reranker_lightgbm.txt` (LambdaRank model)
- `stage4_classifier_binary.txt` (binary classifier trained with `scale_pos_weight=25.0`)
Currently, `kaggle_submission_standalone.py` only loads and uses the ranker. The binary classifier sits idle on disk.

---

## Proposed Changes & Roadmap

### Phase 1: Feature Alignment & Validation of Multi-Energy Late Fusion
**Objective:** Verify that Multi-Energy Late Fusion runs cleanly on the official leaderboard and fix the mathematical definition of `ppm_diff`.

#### [MODIFY] `scripts/kaggle_submission_standalone.py`
- Fix `ppm_diff` calculation to use the consensus neutral mass (`cons_mass`) instead of raw precursor $m/z$ (`primary_pmz`):
```python
# Before (buggy):
ppm_diff = abs(primary_pmz - cdata['mass']) / (primary_pmz + 1e-5) * 1e6

# After (mathematically correct):
ppm_diff = abs(cons_mass - cdata['mass']) / (cons_mass + 1e-5) * 1e6
```
- Sync to `dist/kaggle_dataset/kaggle_submission_standalone.py`.
- Benchmark against local 5-molecule smoke test.

---

### Phase 2: Spectral Entropy & Collision-Energy Aware Tier 1 Matching
**Objective:** Separate authentic library replicates from structural isomer decoys by upgrading Tier 1 scoring.

#### [MODIFY] `scripts/kaggle_submission_standalone.py` & `src/retrieval/tier1_library.py`
1. **Spectral Entropy Calculation:**
   Implement unweighted and entropy-weighted spectral cosine:
   $$S = -\sum_{i=1}^k I_i \ln I_i$$
   $$w_i = \frac{1}{1 + S} \cdot I_i + \frac{S}{1 + S} \cdot I_i \cdot \ln(1 + I_i)$$
2. **Collision Energy Delta Penalty:**
   When matching query spectrum against reference spectrum $j$:
   $$\Delta_{\text{CE}} = |\text{CE}_{\text{query}} - \text{CE}_{\text{ref}}|$$
   $$\text{Score}_{\text{final}} = \text{Cosine}_{\text{entropy}} \times \exp\left(-\lambda \cdot \frac{\Delta_{\text{CE}}}{100.0}\right)$$
   This prevents a 10 eV test spectrum from matching an unrelated 60 eV library spectrum.

---

### Phase 3: Natural Product Popularity Priors & Smart Retrieval
**Objective:** Prioritize candidate molecules from COCONUT, LOTUS, and natural product literature over obscure synthetic building blocks before truncation.

#### [MODIFY] `scripts/kaggle_submission_standalone.py`
- Update DuckDB candidate retrieval waterfall to score candidates with a biogenic source prior:
```sql
SELECT smiles, inchikey14, neutral_mass, source
FROM candidates 
WHERE neutral_mass BETWEEN (cons_mass - delta_da) AND (cons_mass + delta_da)
ORDER BY 
    CASE 
        WHEN source IN ('coconut', 'train') THEN 0
        WHEN source = 'pubchemlite' THEN 1
        ELSE 2 
    END ASC,
    abs(neutral_mass - cons_mass) ASC
LIMIT 100
```
- Pass `is_natural_source` or `source_tier` as a feature into Stage 4.

---

### Phase 4: Unified Soft-Gated Stage 4 Re-Ranking
**Objective:** Resolve the "isomer decoy lock" where Tier 1 forces false Rank 1 placements for ~328 molecules.

#### [MODIFY] `scripts/kaggle_submission_standalone.py`
- Instead of a hard binary cutoff where Tier 1 matches $\ge 0.70$ bypass Stage 4:
  1. Add all Tier 1 candidate structures into the Stage 4 candidate pool if not already present.
  2. Add `tier1_cosine`, `tier1_matched_peaks`, and `tier1_explained_ratio` as direct candidate features in Stage 4 (defaulting to 0.0 for DuckDB-only candidates).
  3. If Tier 1 has a super-high confidence match ($\text{cosine} \ge 0.95$ with $\ge 8$ matched peaks), retain guaranteed Rank 1 promotion.
  4. For matches between 0.70 and 0.95, let Stage 4's multi-engine evidence decide whether the library hit or a forward-simulated candidate should take Rank 1.

---

### Phase 5: External Spectral Library Ingestion (GNPS / MassBank / MoNA)
**Objective:** Convert Class 2 test molecules into Class 1 library matches.

#### [NEW] `scripts/ingest_external_libraries.py`
- Ingest public open-access MS/MS libraries:
  - **MassBank (EU/JP)**: ~15,000 verified small molecule spectra
  - **MoNA (MassBank of North America)**: open spectra
  - **GNPS Public Reference Libraries**: curated natural products
- Convert to `MemmapSpectralIndex` format and merge with `tier1_positive` / `tier1_negative`.
- Every additional test molecule that has a matching reference spectrum in open libraries directly yields a high-confidence Rank 1 prediction.

---

## Comparative Phase Matrix

| Phase | Core Mechanism | Target Bottleneck | Risk Level | Expected Leaderboard Impact |
| :--- | :--- | :--- | :---: | :---: |
| **Phase 1** | Fix `ppm_diff` + Multi-Energy Late Fusion | Feature definition bug; single-spectrum noise | **Very Low** | **+0.015 – +0.030** |
| **Phase 2** | Spectral Entropy + CE delta weighting | Tier 1 isomer decoy false alarms | **Low** | **+0.020 – +0.040** |
| **Phase 3** | Natural Product / COCONUT prior in retrieval | Candidate decoy dilution (synthetic ChEMBL) | **Low** | **+0.020 – +0.035** |
| **Phase 4** | Unified Soft-Gated Stage 4 Re-Ranking | Hard Tier-1 displacement of true candidates | **Medium** | **+0.030 – +0.060** |
| **Phase 5** | External Open Library Indexing (GNPS/MassBank) | Novelty Class 1 & 2 coverage expansion | **Low** | **+0.050 – +0.100+** |

---

## Verification Plan

### Automated Tests
1. **Local Smoke Test (5 queries):**
   ```powershell
   python scripts/kaggle_submission_standalone.py 5
   ```
   *Verify:* 5 rows, exactly 25 valid SMILES per row, 0 NaNs, total execution time $\le 12$ seconds.
2. **Frozen Benchmark Evaluation (Fold 0, 500 queries):**
   ```powershell
   python scripts/evaluate_benchmark.py --checkpoint-path "models/kineticspec_best.pt,models/reactiontree_best.pt" --max-queries 100
   ```
   *Verify:* MRR calculation runs without errors and reflects candidate score movements.
3. **Submission Integrity Audit:**
   ```powershell
   python -c "import polars as pl; df = pl.read_csv('submission.csv'); assert len(df) == 400; assert all(len(s.split(';')) == 25 for s in df['smiles']); print('AUDIT PASSED')"
   ```

### Manual Verification
- Review diffs before each edit.
- Compare Kaggle submission output against previous baseline submission files.
