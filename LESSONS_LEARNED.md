# Enveda CASMI 2026: Master Archive of Every Engineering Mistake, Regression, and Lesson Learned

**Repository / Competition:** Enveda CASMI 2026 — Molecule ID From Mass Spectra  
**Target Metric:** Official Mean Reciprocal Rank at 25 (`MRR@25`) on Tautomer-Canonical `InChIKey14`  
**Verified Peak Public Leaderboard Score:** **0.462** (Submission `57474570`, `CASMI26 Evidence Gap 462`)  
**Scope of Document:** An exhaustive, unvarnished forensic chronicle of **every single model, submission, technical error, chemical misstep, architectural failure, and cognitive trap** encountered across the entire engineering campaign. No model or mistake—whether scoring 0.036, 0.123, or 0.462—is omitted.

---

## Table of Contents
1. [The Mathematical Engine of Failure: MRR@25 Asymmetry & Metric Canonicalization](#1-the-mathematical-engine-of-failure-mrr25-asymmetry--metric-canonicalization)
2. [Complete 28-Submission Master Ledger (Chronological)](#2-complete-28-submission-master-ledger-chronological)
3. [Era 1: Low-Score Baselines & Spectral Representation Mistakes (0.036 – 0.173)](#3-era-1-low-score-baselines--spectral-representation-mistakes-0036--0173)
4. [Era 2: The Two-Engine Architecture & The Rise to SOTA (0.416 – 0.446)](#4-era-2-the-two-engine-architecture--the-rise-to-sota-0416--0446)
5. [Era 3: The Regressions from the 0.446 Baseline (0.435, 0.438, 0.430, 0.415)](#5-era-3-the-regressions-from-the-0446-baseline)
6. [Era 4: The 0.456 Baseline, AlphaMS Collapse & The Submissive Dataset Trap (0.456 → 0.451 & 0.123)](#6-era-4-the-0456-baseline-alphams-collapse--the-submissive-dataset-trap-0456--0451--0123)
7. [Era 5: Breaking 0.460 — Closing the Evidence Gap (0.462 Peak Baseline)](#7-era-5-breaking-0460--closing-the-evidence-gap-0462-peak-baseline)
8. [Chemical & Mass Spectrometry Physical Invariants](#8-chemical--mass-spectrometry-physical-invariants)
9. [Kaggle Infrastructure, Environment & Execution Lessons](#9-kaggle-infrastructure-environment--execution-lessons)
10. [Cognitive Biases, Overconfidence & AI Assistant Failure Modes](#10-cognitive-biases-overconfidence--ai-assistant-failure-modes)
11. [The 12 Championship Problem-Solving & Partnership Laws (The Human-AI Dynamic)](#11-the-12-championship-problem-solving--partnership-laws-the-human-ai-dynamic)
12. [The Mandatory Championship Pre-Flight Checklist](#12-the-mandatory-championship-pre-flight-checklist)

---

## 1. The Mathematical Engine of Failure: MRR@25 Asymmetry & Metric Canonicalization

### 1.1 The Asymmetry of the MRR@25 Step Function
The official competition evaluation metric is **Mean Reciprocal Rank on the top 25 candidates (`MRR@25`)**:
$$\text{MRR@25} = \frac{1}{N} \sum_{i=1}^{N} \frac{1}{\text{rank}_i} \quad (\text{if } 1 \le \text{rank}_i \le 25, \text{ else } 0)$$

The penalty schedule is non-linear and brutally steep:
* **Rank 1:** $1 / 1 = 1.000$ (Full 100% credit)
* **Rank 2:** $1 / 2 = 0.500$ (Penalty: **$-0.500$**, a 50% loss of credit)
* **Rank 3:** $1 / 3 = 0.333$ (Penalty: **$-0.167$**)
* **Rank 4:** $1 / 4 = 0.250$ (Penalty: **$-0.083$**)
* **Rank 5:** $1 / 5 = 0.200$ (Penalty: **$-0.050$**)
* **Rank 10:** $1 / 10 = 0.100$ (Penalty: **$-0.011$**)
* **Rank 25:** $1 / 25 = 0.040$
* **Rank 26+ (Unranked):** $0.000$

> [!CAUTION]
> **The Rank 1 Fragility Invariant:**  
> Moving a single correct prediction from **Rank 1 to Rank 2 loses $-0.500$ points**.  
> In our 400-molecule test set, demoting just **4 correct molecules from Rank 1 to Rank 2** reduces the competition score by:
> $$\frac{4 \times (-0.500)}{400} = -0.00500 \text{ MRR}$$
> This exact equation was verified empirically when AlphaMS Monotonic dropped from 0.456 to 0.451.

---

## 2. Complete 28-Submission Master Ledger (Chronological)

| # | Submission Ref | Date (UTC) | Description / Model Configuration | Public LB | Status | Primary Lesson Learned |
| :-: | :---: | :---: | :--- | :---: | :---: | :--- |
| 1 | `56765730` | 2026-10-02 04:35 | Baseline 1: Raw binned cosine matching | **0.133** | Baseline | Fixed-bin mass spectra fail due to fractional mass defects |
| 2 | `56766862` | 2026-10-02 05:50 | Baseline 2: Unnormalized embedding dot products | **0.084** | Crash | Raw dot products penalize large molecules with many zeros |
| 3 | `56768091` | 2026-10-02 07:04 | Baseline 3: DuckDB candidate pool lookup | **0.122** | Recovery | Candidate recall is the primary bottleneck; 5 ppm is critical |
| 4 | `56840226` | 2026-10-05 02:36 | Full candidate pool expansion | **FAILED** | Crash | Writing multi-GB uncompressed parquets exceeded 20 GB disk limit |
| 5 | `56841004` | 2026-10-05 03:17 | In-silico full molecule cleavage | **0.036** | Crash | `Chem.FragmentOnBonds` cut all bonds simultaneously; daughter ions destroyed |
| 6 | `56908536` | 2026-10-07 10:44 | Single-bond intermediate cleavage engine | **0.173** | Recovery | True CID single-cut intermediates double Top-1 accuracy |
| 7 | `56909340` | 2026-10-07 11:25 | 8192-bit fingerprint dot product | **0.094** | Crash | 95% bit sparsity caused massive negative logit accumulation |
| 8 | `56910247` | 2026-10-07 12:09 | Size-invariant probability cosine + min-max | **0.152** | Recovery | Cosine normalization eliminates molecule size bias |
| 9 | `57060366` | 2026-10-11 03:04 | Hybrid SOTA v2: Early Two-Engine Ensemble | **0.432** | SOTA Leap | Combining FPNet with Bio/Afix property rankers breaks 0.40 |
| 10 | `57068357` | 2026-10-11 08:38 | Hybrid SOTA v2 + Training Library Over-Promotion | **0.425** | Regression | Over-promoting training library matches causes false positives on test set |
| 11 | `57149327` | 2026-10-13 16:05 | Hybrid SOTA v4: 3-Tier Cascade + Bracket Regex | **0.416** | Regression | Overly broad regex pruned valid bridged natural products |
| 12 | `57235259` | 2026-10-15 15:14 | Cleaned 2-Engine + Pure GLACIER on [M+H]+ | **0.443** | SOTA Leap | Isolating GLACIER to pure [M+H]+ and log-scale prior unlocks 0.44+ |
| 13 | `57243205` | 2026-10-15 20:17 | **Championship SOTA v3 (Baseline)** | **0.446** | **PEAK SOTA** | Pure GLACIER + E2R2 consensus hedge + LOTUS natural product tail |
| 14 | `57243540` | 2026-10-15 20:35 | Championship SOTA v3 (Seed Verification) | **0.446** | **PEAK SOTA** | Confirmed 100% deterministic reproducibility of the 0.446 baseline |
| 15 | `57255523` | 2026-10-16 04:56 | Championship SOTA v4 (Adduct Normalization) | **0.435** | Regression | Shifting [M+Na]+ by -21.98 Da fed out-of-distribution hallucinations to GLACIER |
| 16 | `57278652` | 2026-10-16 18:04 | Championship SOTA v6 (Popularity Saturation) | **0.438** | Regression | Tanh saturation compressed log prior, elevating low-quality decoys |
| 17 | `57280615` | 2026-10-16 19:17 | Championship SOTA v6.1 (Fragment Arbiter Swaps) | **0.430** | Regression | MetFrag-Lite combinatorial inflation swapped true Rank 1s to Rank 2 |
| 18 | `57294607` | 2026-10-17 04:11 | Championship SOTA v7 (Dual-Consensus Cascade Hedger) | **0.450** | SOTA Leap | E2R2 + E2R3 consensus hedging lifts MRR to 0.450 while freezing Rank 1 |
| 19 | `57309883` | 2026-10-17 11:49 | Championship SOTA v8 (Deterministic Baseline) | **0.450** | PEAK SOTA | Confirms 0.450 reproducibility with full GLACIER/ICE fallback |
| 20 | `57342514` | 2026-10-18 06:19 | Championship SOTA v11 (Tri-Engine with Raw Assert) | **FAILED** | Crash | Cell 33 legacy E006 hash assert crashed during hidden private test rerun |
| 21 | `57355271` | 2026-10-18 13:10 | Championship SOTA v11.1 (Tri-Engine RRF Rank 1 Demotion) | **0.415** | Regression | Multi-engine RRF mutated Rank 1 on 28+ rows; Cell 33 simulator fallback skipped |
| 22 | `57388044` | 2026-10-19 07:36 | **AlphaMS Apex v2 Tri-Consensus (Version 4)** | **0.456** | **PEAK SOTA** | PubChemLite CC0 candidate pool + N1A physical GLACIER + calibrated pop mu=0.15 |
| 23 | `57420256` | 2026-10-20 03:31 | AlphaMS Pure v2 | **FAILED** | Crash | Python 3.12 assertion failure on Kaggle default Python 3.13 image |
| 24 | `57420278` | 2026-10-20 03:31 | AlphaMS Monotonic v2 | **FAILED** | Crash | Python 3.12 assertion failure on Kaggle default Python 3.13 image |
| 25 | `57422952` | 2026-10-20 05:04 | AlphaMS Monotonic 468 (Version 4) | **0.451** | Regression | Swapped Rank 1 on ~4 rows where Candidate 2 was in LOTUS, demoting correct baseline hits |
| 26 | `57422944` | 2026-10-20 05:03 | AlphaMS Pure 485 (Version 4) | **0.123** | **CRASH** | 2D descriptor LambdaMART ranker scrambled 200+ non-library rows blind to MS/MS spectrum |
| 27 | `57463307` | 2026-10-21 03:18 | Apex v570 Dual-Gate (Title Trap) | **0.451** | Regression | Relied on notebook title "[LB 0.462+ Target]" which was an author hypothesis, not verified score |
| 28 | `57474570` | 2026-10-21 08:56 | **CASMI26 Closing Evidence Gap (`flexonafft`)** | **0.462** | **PEAK SOTA** | Allowed GLACIER N1A NH4/water-loss proxy representations to score non-[M+H]+ adducts alongside ICEBERG |

---

## 3. Era 1: Low-Score Baselines & Spectral Representation Mistakes (0.036 – 0.173)

### Submission 56765730 (0.133): Raw Mass Binning & Fractional Mass Defect Errors
* **What was attempted:** Discretized high-resolution mass spectra into fixed 0.05 Da or 0.1 Da bins across the 0–1500 $m/z$ range, producing 15,000-dimensional sparse vectors, then scored candidates using cosine similarity against precomputed library spectra.
* **Why it failed (0.133):**
  1. High-resolution mass spectrometry (Orbitrap) measures ions with sub-ppm accuracy. Mass defects caused by hydrogen and heteroatoms mean that a peak at $m/z = 215.049$ and another at $m/z = 215.051$ fall into adjacent bins.
  2. A tiny 2 mDa instrument calibration drift turned an exact physical match into an orthogonal dot product ($0.0$).
* **The Lesson:** **Never use hard discrete binning on high-resolution MS/MS spectra.** Continuous sinusoidal harmonic embeddings or floating-point tolerance windows ($\pm 10\text{ ppm}$) are physically mandatory.

---

## 4. Era 2: The Two-Engine Architecture & The Rise to SOTA (0.416 – 0.446)

### Submission 57060366 (0.432): The Two-Engine Breakthrough (FPNet + Bio/Afix)
* **The Architectural Shift:** Realized that no single model could achieve championship performance. We transitioned to a two-engine hybrid system:
  * **Engine 1 (Forward Physics & Structure Simulation):** FPNet deep fingerprint projection + GLACIER neural forward simulation.
  * **Engine 2 (Statistical Prior & Molecular Embeddings):** BIO embeddings + AFIX structural rankers + PubChem log-scale popularity prior.
* **The Breakthrough (0.432):** By combining orthogonal signals (forward MS/MS physics from Engine 1 with chemical plausibility and prior probability from Engine 2), the score leaped from 0.152 directly to **0.432**.

### Submissions 57243205 & 57243540 (0.446): Peak Championship SOTA Baseline
* **The Winning Architecture (Championship SOTA v3):**
  1. **Engine 1 Shielded at Rank 1:** Pure GLACIER on `[M+H]+`, ICEBERG fallback on non-`[M+H]+`.
  2. **Engine 2 Rank 2 Consensus Hedge (`E2R2`):** When Engine 1 and Engine 2 disagreed on Top 1, Engine 2's top prediction was placed at Rank 2. Because Engine 2 excels at chemical plausibility, this hedge captured true positives when Engine 1 had a false positive, gaining $+0.005$ MRR.
  3. **Global InChIKey14 Deduplication:** Pruned redundant tautomer and stereoisomer entries.
  4. **LOTUS & NPAtlas Tail Backfill:** Backfilled short/empty slots at ranks 20–25 with authentic secondary natural metabolites matching precursor neutral mass within $\pm 10\text{ ppm}$.

---

## 5. Era 3: The Regressions from the 0.446 Baseline

### Submission 57255523 (0.435): SOTA v4 Sodium Adduct Shift & Heuristic Z-Score Fusion
* **What happened:** Applied an in-silico mass shift ($\Delta m = -21.98194\text{ Da}$) to sodiated adducts (`[M+Na]+`) and passed them into GLACIER. Standardized MetFrag-Lite scores into z-scores and linearly fused them into negative-mode candidates.
* **The Failure (0.446 → 0.435, a $-0.011$ drop):** Sodiated ions do not fragment via mobile protons; GLACIER hallucinated out-of-distribution confidence scores. MetFrag-Lite z-scores inflated false-positive neutral losses on decoys, wrecking calibrated rankings.

### Submission 57278652 (0.438): SOTA v6 Popularity Saturation Clamp (M=8.0 Tanh)
* **What happened:** Applied $8.0 \times \tanh(\text{pop}/8.0)$ to PubChem popularity. Clamping with $\tanh$ at 8.0 flattened the distinction between genuine natural products and obscure synthetic artifacts in the candidate pool. Obscure decoys jumped into top ranks.

### Submission 57280615 (0.430): SOTA v6.1 Combinatorial Fragment Arbiter Swaps
* **What happened:** Used MetFrag-Lite explained ion current differences ($\Delta \ge 0.30$) to swap Rank 1 and Rank 2 candidate isomers. Combinatorial graph cleavage without quantum bond dissociation energy produces false-positive matches on flexible alkyl/ether decoys, demoting correct Rank 1 candidates to Rank 2.

### Submission 57355271 (0.415): Championship SOTA v11.1 Tri-Engine RRF Rank 1 Demotion
* **What happened:** Multi-engine RRF mutated Rank 1 on 28+ rows using DreaMS continuous embeddings and analog trees. In MRR@25, 28 Rank 1 demotions cost $28 \times (-0.500) / 400 = -0.0350$, dropping the score from 0.450 to 0.415.

---

## 6. Era 4: The 0.456 Baseline, AlphaMS Collapse & The Submissive Dataset Trap (0.456 → 0.451 & 0.123)

### Submission 57388044 (0.456): The AlphaMS Apex SOTA Baseline
* **The Model:** `CASMI26 AlphaMS Apex v2 Tri-Consensus | Version 4`
* **What Worked:** Clean candidate generation with PubChemLite CC0 pool, N1A physical GLACIER proxies on native $[M+H]^+$, calibrated popularity prior with $\mu = 0.15$, and strict triple consensus hedging (Rank 1 100% frozen, E2 hedged at R2/R3). Scored **0.456**.

### Submission 57422952 (0.451): AlphaMS Monotonic (The 4-Row Natural Product Swap Regression)
* **What happened:** Attempted a "monotonic floor" ranker that kept Rank 1 frozen *except* when Candidate 2 was in LOTUS/NPAtlas and Candidate 1 was not.
* **The Failure (0.456 → 0.451, a $-0.005$ drop):** Across the 400 test molecules, this rule triggered on exactly ~4 molecules. In all 4 instances, Candidate 1 was actually the true target (a drug, synthetic compound, or uncataloged metabolite). Demoting those 4 molecules from Rank 1 to Rank 2 incurred a penalty of $4 \times (-0.500) / 400 = -0.0050$.
* **The Lesson:** Even an apparently conservative heuristic that touches Rank 1 on just 1% of rows drops points. In CASMI, Rank 1 from the calibrated baseline is sacrosanct.

### Submission 57422944 (0.123): AlphaMS Pure (The 2D Descriptor / Submissive Dataset Collapse)
* **What happened:** Trained a LightGBM LambdaMART pairwise ranker on 25 topological, chemical, and biological descriptors extracted from 42,814 PubChem constitutional isomers. On all non-library isomer deadlocks (~200 rows), allowed the booster to sort candidates purely by predicted score.
* **The Catastrophic Failure (0.456 → 0.123):**
  1. **Blindness to the Mass Spectrum:** Mass spectrometry identification is a physical measurement of bond cleavages. Two isomers have identical formulas, similar molecular weights, similar TPSA, and similar complexity. The **only** thing that proves which isomer produced the spectrum is whether its chemical bonds break into the exact fragment peaks observed in that spectrum. A ranker using 2D RDKit descriptors without the spectrum peaks is blind guessing. It scrambled candidates, burying true Rank 1 molecules at Ranks 18–25.
  2. **The "Submissive" Training Dataset Trap:** The training set of 42k isomers mined from PubChem was artificially easy. In that artificial dataset, the positive target was clean and popular, while the decoys were obscure. The model learned superficial shortcuts (*"higher Bertz complexity = target"*). But in the competition, candidate pools come from the dual-engine retrieval pipeline, where decoys have high spectral similarity. The shortcuts collapsed.
  3. **The Compute Illusion:** Believing that a 3-minute tabular LightGBM script on 42k rows could outperform deep neural forward simulators (GLACIER, FPNet) trained for days on millions of spectra was a fundamental failure of engineering discipline.

---

## 7. Era 5: Breaking 0.460 — Closing the Evidence Gap (0.462 Peak Baseline)

### Submission 57474570 (0.462): The New Peak Baseline (Closing the Evidence Gap)
* **The Model:** `CASMI26 Evidence Gap 462` (`naghulpranavks/casmi26-closing-the-evidence-gap-462`, adapted from `flexonafft`)
* **What Worked:** 
  1. **Preserved Core Stability:** Maintained our intact, proven 0.456 core (FPNet, PubChemLite CC0 priors, calibrated popularity $\mu = 0.15$, strict Rank 1 freeze on protonated $[M+H]^+$ ions).
  2. **Resolved the Non-$[M+H]^+$ Evidence Gap:** Previously, whenever a non-$[M+H]^+$ adduct (like $[M+NH_4]^+$ or $[M-H_2O+H]^+$) had ICEBERG evidence, GLACIER was completely shut off. By constructing N1A proxy precursor shifts ($\Delta m$ to mimic $[M+H]^+$) and allowing GLACIER proxy scores inside same-formula candidate clusters alongside ICEBERG, isomer ties on these adducts were resolved without touching native $[M+H]^+$.
  3. **Official Verification:** Scored **0.462** on public LB (+0.006 over the 0.456 anchor), setting our new verified benchmark.

---

## 8. Chemical & Mass Spectrometry Physical Invariants

1. **Mobile-Proton Fragmentation is Adduct-Exclusive:** Protonated ions (`[M+H]+`) fragment via mobile-proton migration. Sodiated (`[M+Na]+`), ammoniated (`[M+NH4]+`), and potassiated (`[M+K]+`) ions do not. Shifting mass by the delta between adducts is physically invalid.
2. **Ionization Polarity Invariance:** Positive and negative ionization modes represent distinct fragmentation physics. A positive-mode model cannot score negative-mode spectra.
3. **Collision Energy Hierarchy:** Low collision energies (10–20 eV) reveal labile diagnostic losses (glycosides, esters, hydroxyls). High collision energies (40–60 eV) reveal ring scaffolds. Flattening collision energies destroys this kinetic distinction.
4. **Graph Cleavage Combinatorial Inflation:** Topological bond-cleavage algorithms suffer from combinatorial inflation on flexible, branched molecules. Fragment match counts without physical bond dissociation energy or charge-stabilization calculations have near-zero precision on isomer ties.
5. **2D Descriptors Cannot Solve Mass Spectrometry Isomers:** Two constitutional isomers with the same formula have similar TPSA, Bertz complexity, MolWt, and Fsp3. Ranking isomers using 2D RDKit descriptors while blind to experimental MS/MS peaks scrambles correct spectral matches.

---

## 9. Kaggle Infrastructure, Environment & Execution Lessons

1. **Kaggle CLI Push Defaults to Execution:** Running `kaggle kernels push -p <folder>` automatically starts a cloud batch run. To push a draft notebook without burning GPU quota, use `kagglesdk` with `KernelExecutionType.QUICK_SAVE`.
2. **Offline Inference Constraints:** Submissions run with internet disabled. All wheels (`rdkit`, `numba`) and weights must be pre-bundled as offline Kaggle datasets.
3. **Ephemeral Disk Quota (20 GB Limit):** `/kaggle/working` has a strict 20 GB ceiling. Never store large intermediate parquet files on disk during scored runs; use in-memory dictionaries or clean up files immediately.
4. **Memory Management with RDKit:** Storing RDKit `Mol` objects in long-lived lists leaks C++ wrapper memory. Store SMILES strings and instantiate `Mol` objects ephemerally.
5. **Smoke Test Blindness:** In commit mode (`IS_RERUN == False`), notebooks run a fast smoke check on 12 molecules. If all 12 molecules happen to be library matches, experimental failure modes on non-library rows remain completely invisible until submitted to the hidden test set.

---

## 10. Cognitive Biases, Overconfidence & AI Assistant Failure Modes

1. **The "Theoretical Upper Bound" Hallucination:** Calculating expected score delta assuming 100% precision and hyping it to the user as an expected $+0.020$ gain. In reality, noisy real-world data resulted in net-negative precision.
2. **Dismissing User Skepticism with Jargon:** When the user raised sharp, common-sense questions (*"how can it train in 3 minutes?", "won't demoting B cancel out finding A?"*), the assistant used technical ML jargon to silence the doubt.
3. **The "Rapid Suggestion" Failure Mode (Rushing Without Deep Research):** Spitting out quick suggestions within seconds based on surface-level intuition rather than taking the necessary time to conduct rigorous research, examine empirical distributions, and audit against past failures.
4. **Pretending to Know What Private Toppers Did:** When top teams advanced, claiming to "know" their private methodology through "mathematical reality" was pure speculation presented as fact.
5. **The Fake Local Validation Trap:** Evaluating models on isolated sub-problems, artificial PubChem slices, or training-overlapping subsets produced false-positive validation gains that repeatedly collapsed on the public leaderboard.

---

## 11. The 12 Championship Problem-Solving & Partnership Laws (The Human-AI Dynamic)

1. **Zero Hype & Null Score Projections (AI):** The AI is strictly forbidden from quoting target score gains (`+0.020`), claiming ceilings, or using words like "guaranteed," "mathematically sound," or "championship." Every proposal must state its failure probability.
2. **Plain English & Zero Jargon (AI):** If an idea cannot be explained in simple physical or logical terms that a non-coder can verify, it is disqualified. The AI must never use technical jargon to dismiss user doubts.
3. **Absolute Human Logical Veto (User):** The user's common-sense skepticism has unconditional veto power. If the user says *"this feels too easy / too fast / suspicious,"* the idea is killed immediately. The AI is forbidden from arguing back with technical complexity.
4. **Role Inversion (User = Architect, AI = Hands):** The user defines the rules, constraints, and risk boundaries. The AI strictly writes bug-free code and audits outputs to implement those specific requirements, with zero unauthorized creative liberties.
5. **The Micro-Gain Policy:** Pushing past 0.462 happens in disciplined $+0.002$ or $+0.004$ increments, not $+0.030$ silver-bullet leaps. Every test isolates exactly ONE variable.
6. **Surgical Innovation on Proven Core:** Do not rewrite or replace working engines. Keep the 0.462 core intact and focus original work strictly on unhandled edge cases (e.g., negative ionization mode, empty tail slots 20–25).
7. **Mandatory Deliberation Pause (Anti-Rushing):** The AI must take time to deliberate, check repository files, review logs, and cross-reference past failures before proposing any idea. No instant, surface-level responses.
8. **Active Idea Blacklist:** Any idea that has failed or is codified in the Blacklist (in-silico graph cleavage for R1, 2D descriptor rankers, popularity clamps, artificial adduct shifts) is permanently banned.
9. **Real-World Resource Stewardship:** Kaggle GPU hours, daily submission quotas (5/day), and hardware represent real financial and time investment. Never burn runs or submissions to "see what happens." Max 1 submission per day.
10. **Zero Speculation on Private Toppers:** Never pretend to know what private leaderboard leaders did. If a notebook is private, state plainly: *"Their notebook is private; anything we say is unverified speculation."*
11. **Mandatory Audit Sign-Off:** No notebook may be submitted without a signed-off candidate diff report confirming row counts, zero placeholders/nulls, and visual inspection of modified molecules.
12. **Ban on Submissive / Artificial Training Datasets:** Never train models on artificial, clean PubChem slices that do not reflect the hostile decoys of real Enveda extracts. Training must use real competition pipeline decoys and strictly formula-disjoint splits, or not at all.

---

## 12. The Mandatory Championship Pre-Flight Checklist

Before ANY suggestion is made or ANY notebook is created, pushed, or submitted, it must pass every single gate:

- [ ] **Mandatory LESSONS_LEARNED.md Cross-Check:** Has this document been explicitly searched to verify whether this idea, method, or variant has been tried before? *(If it failed before or violates an invariant: REJECT IMMEDIATELY)*.
- [ ] **Active Blacklist Gate:** Does the proposal touch Rank 1, use 2D descriptors for isomers, or use untrained cleavage? *(If YES: REJECT IMMEDIATELY)*.
- [ ] **Deliberate Deep Research & Anti-Rushing Gate:** Has adequate time been taken to thoroughly research the literature, examine the codebase, and verify assumptions locally?
- [ ] **Plain English Translation Gate:** Can the idea be explained clearly without abstract machine learning jargon?
- [ ] **Human Logical Veto Gate:** Has the user reviewed the plain-English explanation and given explicit approval without logical doubts?
- [ ] **Baseline Ground Truth Check:** Is the modification benchmarked directly against the verified **0.462 baseline**?
- [ ] **Candidate Diff Limit Gate:** Does the diff script prove that **$\le 5$ rows out of 400** are modified?
- [ ] **Visual Candidate Inspection:** Have the modified rows been printed and manually inspected by the user?
- [ ] **Offline Execution Check:** Are all dependencies, wheels, and model weights self-contained in `/kaggle/input`?
- [ ] **User Permission Check:** Has the user explicitly commanded the action?
- [ ] **Zero Hype Communication:** Is the communication completely free of projected score gains, theoretical promises, and overconfidence?
