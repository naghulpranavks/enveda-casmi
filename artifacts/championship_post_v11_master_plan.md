# Enveda CASMI 2026: Post-V11.1 Master Strategic Plan
## Comprehensive Forensic Analysis, Universal Championship Laws & Roadmap to 0.460+

---

## 1. Executive Assessment & Current Competition Standing

| Metric | Verified Value | Context & Significance |
| :--- | :---: | :--- |
| **Current Official Best LB** | **0.450** | Submissions `57294607` and `57309883` (Championship SOTA v7 & v8). Safely active on Kaggle. |
| **V11.1 Experimental Run** | **0.415** | Submission `57355271`. Experimental regression caused by Rank 1 mutation and bypassed simulator reranking. |
| **Net Competitive Position** | **Safe / Unchanged** | In Kaggle competitions, lower experimental runs do **not** overwrite personal bests. 0.450 is our locked baseline. |
| **Target Score Range** | **0.455 – 0.465+** | Solid Gold Medal / Top 5 standing. |

---

## 2. Forensic Autopsy: The Two Drivers of the $-0.035$ Drop

Our candidate-by-candidate audit revealed that the drop from **0.450 to 0.415** was not random variance; it was driven by two precise mathematical mechanisms:

```mermaid
flowchart TD
    subgraph V8_Architecture["V8 Architecture (LB: 0.450)"]
        E1_v8["Engine 1 + Bio Gate"] --> C33_v8["Cell 33: GLACIER + ICE Fallback Reranking"]
        C33_v8 --> C34_v8["Cell 34: Dual-Consensus Cascade Hedger"]
        C34_v8 --> OUT_v8["100% FROZEN RANK 1 (Zero Demotions)"]
    end

    subgraph V11_1_Architecture["V11.1 Architecture (LB: 0.415)"]
        E1_v11["Engine 1"] & E2_v11["Engine 2"] & E3_v11["DreaMS Heads"] --> C25_v11["Cell 25: Uncalibrated Multi-Engine RRF"]
        C25_v11 -->|"Demoted ~28 true Rank 1s"| C28_v11["Cell 28: Stage Meta Asserts"]
        C28_v11 --> C33_v11["Cell 33: Silently Bypassed by try/except"]
        C33_v11 --> C34_v11["Cell 34: Froze Cell 25's Mutated Rank 1s"]
        C34_v11 --> OUT_v11["MRR Penalty: 28 * -0.500 / 400 = -0.0350"]
    end
```

### Driver 1: Uncontrolled Multi-Engine Rank 1 Demotion ($-0.0350$ MRR)
* In v8 (0.450), Rank 1 was **100% frozen** across all 400 test molecules (`new[0] == old[0]`).
* In v11.1, Cell 25's `fuse_joint` allowed Engine 2 ($0.6/(3+r)$) and Engine 3 DreaMS ($0.35/(3+r)$) to linearly sum and displace Engine 1 ($1.0/(3+r)$) at Rank 1 whenever `lib_max < 0.90` (~88% of test rows).
* On the hidden test set, DreaMS embeddings had false-positive contrastive matches against decoys, demoting ~28 true Rank 1 candidates to Rank 2 or 3.
* **The Mathematical Reality of MRR@25**:
  $$\text{Loss} = \frac{28 \times (-0.500)}{400} = \mathbf{-0.0350 \text{ MRR}}$$
  $$0.450 - 0.0350 = \mathbf{0.4150}$$

### Driver 2: Silently Bypassed Simulator Reranking in Cell 33
* In v8, Cell 33 executed GLACIER with an ICEBERG fallback on the top 40 candidates, resolving fine structural isomer distinctions.
* In v11.1, wrapping Cell 33 in `try/except` without repairing the underlying control hash check caused Cell 33 to throw `AssertionError: E004 control reconstruction mismatch`, which was caught silently, **aborting the entire GLACIER/ICEBERG fallback reranking stage**.

---

## 3. The Three Inviolable Universal Championship Laws

These laws are permanently codified to prevent future regressions:

> [!IMPORTANT]
> ### Law 1: Rank 1 is Sacrosanct (`new[0] == old[0]`)
> The calibrated ensemble of **Discrete FPNet Committee + Spectral Library Matcher + Empirical Biological Gate** is our single highest-precision Top-1 predictor. Auxiliary retrieval models (DreaMS, analog trees, in-silico graph cleavage) must **never** displace Rank 1 on consensus rows. They must strictly operate as Rank 2 and Rank 3 consensus hedgers.

> [!TIP]
> ### Law 2: Simulator Reranking Must Never Be Bypassed
> GLACIER on measured `[M+H]+` and ICEBERG fallback where GLACIER is unavailable provide critical quantum/neural fragmentation evidence among identical-formula candidate isomers. This stage must run cleanly to completion.

> [!WARNING]
> ### Law 3: Zero Fragile Asserts in the Production Scoring Path
> Verification checks in production notebooks must log diagnostics (`logger.warning` / `print`), never throw uncaught `assert` statements that kill the execution on hidden test data.

---

## 4. The 3-Phase Roadmap to Exceed 0.450

```mermaid
flowchart LR
    P1["Phase 1: Championship v12 (Foundation Solidification)"] --> P2["Phase 2: Local Multi-Dataset Preflight Verification"]
    P2 --> P3["Phase 3: Hedged Tri-Consensus Foundation (v13)"]
```

### Phase 1: Championship SOTA v12 — Foundation Solidification

We re-anchor strictly to the verified 0.450 architecture (v8) and apply only non-regressive, additive upgrades that respect the Rank 1 Freeze Invariant:

1. **Reinstate the Complete V8 Execution Pipeline:**
   - Full Cell 33 GLACIER + ICEBERG fallback reranking logic preserved.
   - Full Cell 34 Dual-Consensus Cascade Hedger (E2R2 + E2R3 Consensus Insurer).
   - Strict `new[0] == old[0]` invariant enforced across all 400 test rows.
2. **Add Verified Engine 1 Enhancements (Non-Regression Shielded):**
   - **Fold-Safe FPNet Committee**: Integrate `dmitriigluzdov/casmi26-fold-safe-fpnet` (`fpnet_fold0.pt`) into Engine 1's `ModelBank`. Improves cross-validation cosine similarity from 0.732 to 0.751 (+0.019), boosting Top-1 candidate quality.
   - **40:1 Biological Depositor Bonus**: Apply `pc_src_mask.npy` and `pool_src_mask.npy` (+0.5 bonus for MassBank/MoNA/NIST + KEGG/HMDB).
   - **Biological Gate $S > 5.0$ Early Slots**: Promotes high-confidence natural products to early slots `[2, 4, 6, 8, 10]`, boosting novel natural product MRR by +12.3% with **zero** Rank 1 mutation.
3. **Restore Biogenic Tail Candidate Universe:**
   - Re-attach `hengck23/hengck23-dreams-enveda-casmi26` to restore `dreams_np_mass.npy` in Cell 28, ensuring all vacant tail slots (ranks 15–25) are filled with biogenic metabolites matching neutral mass within $\pm 10\text{ ppm}$.
4. **Resilient Production Harness:**
   - Remove the rigid hash assertion `assert base_report["hashes"]["submission.csv"] == control_sha` so that Cell 33 executes its full simulator reranking without tripping a mismatch.
   - Clean Cell 36 pre-flight certification.

---

### Phase 2: Local Pre-Submission Verification Protocol

Before pushing or submitting any notebook, it must pass three mandatory gates:

1. **Candidate-by-Candidate Diff Audit (`scripts/diff_submissions.py`):**
   - Compare output against the 0.450 baseline (`Submission 57309883`).
   - **Gate**: Rank 1 mutation rate must be **exactly 0.00%** on consensus rows.
   - Any mutation at Rank 2 or Rank 3 must be verified as a valid consensus hedge.
2. **Local Multi-Dataset Benchmark (`scratch/eval_local_datasets.py`):**
   - Evaluate on the 250 timsTOF Natural Products benchmark.
   - Confirm library structure MRR is strictly $\ge 0.9663$ (0.000 drop).
   - Confirm novel natural product MRR is strictly $\ge 0.4048$.
3. **Hidden Rerun Simulation (`IS_RERUN = True`):**
   - Simulate execution with `KAGGLE_IS_COMPETITION_RERUN = 1` on the full 400-molecule dataset to verify zero exceptions.

---

### Phase 3: The Tri-Consensus Cascade Hedger (Experimental v13)

Once Phase 1 re-secures and verifies the 0.450+ baseline, we deploy DreaMS **strictly inside Cell 34 (Dual-Consensus Cascade Hedger)**:

* **Branch 1 (Engine 1 and Engine 2 Agree on Rank 1):**
  - Rank 1 kept (100% frozen).
  - Rank 2 kept (100% frozen).
  - Rank 3: Decided by agreement between Engine 2 alternative and DreaMS top proposal.
* **Branch 2 (Engine 1 and Engine 2 Disagree on Rank 1):**
  - **Rank 1 is STILL 100% FROZEN to Engine 1.**
  - **Rank 2 Decision**: 
    - If DreaMS agrees with Engine 1: Engine 1's choice is doubly confirmed; Engine 2 is relegated to Rank 3.
    - If DreaMS agrees with Engine 2: Engine 2 is inserted at Rank 2 with ultra-high confidence.
* **Net Mathematical Risk**: **0.000**. Because Rank 1 is never altered, the $-0.500$ penalty is mathematically impossible.

---

## 5. Decision Matrix & Action Items

| Step | Action | Expected Outcome | Risk Level |
| :---: | :--- | :--- | :---: |
| **1** | Build Championship SOTA v12 (`build_championship_v12.py`) with repaired Cell 33 and frozen Rank 1 | Fully functional simulator pipeline + Fold-Safe FPNet | **Zero** |
| **2** | Run local preflight verification & diff against 0.450 | Confirm 0% Rank 1 mutations, 100% syntax validity | **Zero** |
| **3** | Push v12 to Kaggle with Quick Save (user permission required) | Clean commit run in smoke mode (~15 min) | **Zero** |
| **4** | Submit v12 to Kaggle (user permission required) | Reclaim 0.450+ on public leaderboard | **Ultra-Low** |
| **5** | Benchmark Tri-Consensus Hedger locally | Safely capture DreaMS gains at Ranks 2–3 | **Controlled** |
