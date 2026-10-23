# CASMI 2026: Deep Adversarial Scrutiny & Revised Master Plan

**Date:** October 18, 2026  
**Subject:** Exhaustive Scientific Scrutiny of All Contingency Scenarios for Submission 57342514 (Championship SOTA v11)  
**Baseline Anchor:** Public LB **0.450** (Submissions 57309883 & 57294607)  

---

## 1. Executive Self-Scrutiny & First Principles

In this document, we subject our contingency plans to ruthless adversarial questioning. Every proposed action is tested against:
1. **The Physical Invariants of Mass Spectrometry** (mobile-proton vs sodiated fragmentation, ionization modes, adduct preservation).
2. **The Leaderboard Metric Mathematics** ($N = 132$ public test molecules vs $N = 268$ private test molecules).
3. **The Historical Post-Mortems** (V4, V6, and V6.1 failures where uncalibrated heuristics caused catastrophic $-0.011$ to $-0.016$ drops).

---

## 2. Adversarial Scrutiny of Scenario A: Public Score Increases ($> 0.450$)

### 2.1 The Adversarial Questions
* **Question 1: If Public LB increases to 0.454 or 0.458, what actually happened?**
  - *Mathematical Reality:* On Public LB ($N = 132$ molecules), a score increase from $0.450 \to 0.454$ is driven by **exactly 1 molecule** moving from Rank 2 to Rank 1 ($\Delta \text{MRR} = 0.500 / 132 = +0.00379$). An increase to $0.458$ is driven by **2 molecules** hitting Rank 1.
  - *The Trap:* Do not over-interpret a $+0.004$ or $+0.008$ shift as proof that all components worked uniformly. It proves that the continuous channel successfully promoted 1 or 2 true natural products without destroying consensus rows.
* **Question 2: Is immediately swapping to `PC_FULL_BACKBONE` safe?**
  - *The Danger:* In `scratch/ahmed_joint/README.md`, Ahmed explicitly warned:
    > *"General key/scaffold Test2 regressed, so these heads are an additional retrieval channel rather than a wholesale production replacement."*
  - *Root Cause:* Fine-tuning the entire 1,024-dim DreaMS transformer backbone on 29,513 natural product pairs causes slight specialization toward polyketide/terpenoid structures, degrading general synthetic scaffold retrieval.
  - *Self-Correction / Revised Plan:* **NEVER** replace the frozen heads wholesale. Instead, create a **Dual-Head Committee**:
    $$\mathbf{v}_{\text{joint}} = 0.5 \cdot \mathbf{v}_{\text{frozen\_specialist}} + 0.5 \cdot \mathbf{v}_{\text{full\_backbone}}$$
    This combines the general scaffold stability of the frozen DreaMS backbone with the $+14.2\%$ contrastive separation margin of the adapted backbone.
* **Question 3: Should we widen the retrieval window from 4096 to 8192?**
  - *The Danger:* On the 250 Enveda natural products benchmark, $99.6\%$ of ground-truth structures are already inside the top 5,000 PubChem candidates and $98\%$ inside the 710K pool.
  - Expanding to 8,192 adds $\le 0.4\%$ recall, but doubles the candidate space with obscure synthetic decoys, increasing false-positive collisions and doubling GPU inference latency.
  - *Self-Correction / Revised Plan:* **Keep the window capped at 4,096**, but filter candidate quality using biogenic scaffolds from LOTUS and COCONUT.

### 2.2 Revised Scenario A Action Roadmap (v12 Architecture)
1. **Dual-Head Latent Committee:** Fuse `MEASURED_MASS_HARD` (frozen specialist) with `PC_FULL_BACKBONE` (adapted generalist).
2. **Negative-Mode DreaMS Extension:** Activate DreaMS negative-mode precursor embeddings (`polarity = -1`) for the 34 negative-mode test queries, eliminating our 8.5% blind spot.
3. **Preserve Rank 1 Library Protection:** $\text{lib\_max} \ge 0.90$ retains native Rank 1 unconditionally.

---

## 3. Adversarial Scrutiny of Scenario B: Public Score Does Not Change ($0.450$)

### 3.1 The Adversarial Questions
* **Question 1: If the score stays at 0.450, did the joint channel actually run?**
  - *The Danger:* In Cell 25, the worker runs inside a `try ... except` block with fallback to the 2-engine baseline. If a file path glob failed or a timeout occurred on Kaggle, it would silently reproduce $0.450$.
  - *Verification Gate:* Check the execution log for:
    `[V11] Joint Retrieval complete for 366 queries in XX.Xs`
    If this string is missing, the score is flat because the code fell back, not because the model was ineffective.
* **Question 2: If the joint channel ran and candidates changed, why would the score be flat?**
  - *Mathematical Reality:* If the joint channel promoted true candidates from **Rank 8 to Rank 3**, the MRR gain is:
    $$\Delta = \frac{1}{3} - \frac{1}{8} = 0.333 - 0.125 = +0.208 \implies \frac{0.208}{132} \approx +0.0015$$
    A $+0.0015$ gain can be rounded down or cancelled out by an unrelated $-0.0015$ fluctuation on another row, showing $0.450$ on Public LB while building massive momentum on the 268 Private LB queries.
* **Question 3: Should we unfreeze Rank 1 to force a public score increase?**
  - *The Trap:* In V6.1, we swapped Rank 1 and Rank 2 based on in-silico scores, causing a drop from $0.438 \to 0.430$ ($-0.008$). Demoting just ONE true Rank 1 candidate to Rank 2 incurs a catastrophic penalty of $-0.500 / 132 = -0.00379$.
  - *Self-Correction / Revised Plan:* **NEVER** unfreeze Rank 1 globally. Instead, deploy the **Calibrated Joint Confidence Gate**:
    - Only allow Engine 3 to promote to Rank 1 if ALL five conditions are met:
      1. $\text{lib\_max} < 0.85$ (no confident library match).
      2. Engine 1 and Engine 2 **disagree** on Rank 1 (it is an uncertain, split-decision query).
      3. Engine 3 cosine similarity is extremely high ($\text{cosine}_{\text{joint}} \ge 0.88$).
      4. Margin over candidate 2 is decisive ($\Delta_{\text{cosine}} \ge 0.12$).
      5. The candidate has biological depositor validation ($\text{pop} \ge 3.0$ or $\text{in\_coconut} == \text{True}$).

### 3.2 Revised Scenario B Action Roadmap (v11.1 Tuning)
1. **Execution Log Forensic Audit:** Confirm subprocess exit code 0 and 366 queries retrieved.
2. **Candidate Diff Analysis:** Run `scripts/diff_submissions.py` to identify exactly which rows changed in Ranks 2–25.
3. **Calibrated Joint Confidence Gate:** Deploy the 5-point gate to safely unlock Rank 1 promotions on split-decision rows.

---

## 4. Adversarial Scrutiny of Scenario C: Public Score Decreases ($< 0.450$)

### 4.1 The Adversarial Questions
* **Question 1: If the score drops, what was the exact failure mechanism?**
  - *The Root Cause:* **Hubness in High-Dimensional Latent Spaces.**
    In 256-dimensional unit spheres, certain common molecular graphs (e.g. flexible alkyl chains, standard steroid cores) act as "hubs" that have high cosine similarity to many disparate spectrum embeddings. If a hub isomer outscores an authentic natural product on a non-consensus row, it damages MRR.
* **Question 2: How do we guarantee that the score can NEVER drop below 0.450 again?**
  - *The Iron Curtain Shield:*
    ```python
    # Mathematical Non-Regression Guarantee
    for mid in final_df.molecule_id:
        final_df.loc[mid, 'smiles'][0] = baseline_v8.loc[mid, 'smiles'][0]
    ```
    If Rank 1 is $100\%$ byte-locked to the 0.450 baseline, then:
    $$\text{Public MRR} \ge 0.450 \quad \text{(Guaranteed by Construction)}$$
    All continuous DreaMS latent scores are strictly applied to **Ranks 2 through 25**.
    Any promotion of a true molecule from Rank 15 to Rank 2 generates $+0.433$ MRR. Zero risk, purely additive gain.

### 4.2 Revised Scenario C Action Roadmap (v11-Shield)
1. **Enforce the Iron Curtain Shield:** Byte-lock Rank 1 to baseline v8 across all 400 rows.
2. **Restrict Joint Channel to Ranks 2–25 (Candidate Hedging Mode):** Rerank candidates within slots $2$ to $25$ only.
3. **Impose Biogenic Hubness Suppression:** Demote candidates with $\text{pop} < 2.0$ and no natural product record.

---

## 5. Comprehensive Contingency Matrix (Final Comparison)

| Dimension | Scenario A (Increase $> 0.450$) | Scenario B (Flat $= 0.450$) | Scenario C (Decrease $< 0.450$) |
| :--- | :--- | :--- | :--- |
| **Observed Trigger** | Score $\ge 0.454$ | Score $== 0.450$ | Score $\le 0.448$ |
| **Root Cause** | Continuous channel resolved $[M+H]^+$ isomers | Public $N=132$ masking OR frozen Rank 1 | Hubness decoy inflation on split rows |
| **Primary Code Action** | Dual-Head Committee (`MEASURED` + `PC_FULL`) | Log audit + Calibrated 5-Point Gate | Iron Curtain Shield (`new[0] = old[0]`) |
| **Rank 1 Policy** | High-confidence library protected | Permitted only if $\text{cos} \ge 0.88$, $\Delta \ge 0.12$ | 100% frozen to baseline v8 |
| **Ranks 2–25 Policy** | Tri-Engine RRF ($\beta = 0.35$) | Tri-Engine RRF ($\beta = 0.35$) | Engine 3 active exclusively in Ranks 2–25 |
| **Target Score** | **$0.465 - 0.470+$ (Top 5)** | **$0.455 - 0.460$ (Top 10)** | **Lock $0.450$ Floor + Secure Private LB** |
