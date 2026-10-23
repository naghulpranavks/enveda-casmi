# Enveda CASMI 2026: Championship Engineering Rules & Hard-Learned Lessons

This file permanently codifies the lessons learned from our experiments (including the V4, V6, V11.1, and AlphaMS post-mortems) to govern all future interactions, prevent regressions, and enforce strict human-AI engineering discipline.

---

## 1. Ground Truth & Baseline Anchor
1. **Never Confuse "Target" with Verified Leaderboard Score:**
   - Public notebook titles claiming `[Target: LB 0.450+]` or `[Target: 0.485+]` are aspirational hypotheses by authors, NOT ground truth.
   - Verify every external claim via competition API (`kaggle kernels list`, `competitions submissions`) or empirical validation before adopting.
2. **Current Peak Benchmark Baseline: 0.462**
   - Our verified baseline is **0.462** on public LB (Submission `57474570`, `CASMI26 Evidence Gap 462`).
   - Any new experimental version must be compared candidate-by-candidate against this baseline (`scratch/out_evidence_gap/submission.csv` or dist equivalent).
   - If an experimental overlay mutates top-3 ranks on more than 5 rows without hard empirical proof, it is strictly blocked.

---

## 2. Chemical & Mass Spectrometry Physical Invariants
1. **No Adduct Normalization Without Validated Physics:**
   - Sodiated adducts (`[M+Na]+`) do **not** follow the mobile-proton fragmentation pathways of protonated adducts (`[M+H]+`).
   - Applying an in-silico proton shift ($\Delta m = -21.98194\text{ Da}$) and passing the pseudo-spectrum into a neural model trained strictly on `[M+H]+` (like GLACIER) generates out-of-distribution hallucinations and misranks candidates.
   - Forward neural models must only be evaluated on adducts and polarities matching their training distribution.
2. **Never Fuse Untrained Heuristic Matchers into Top-Rank Positions:**
   - Simple graph-cleavage algorithms (such as MetFrag-Lite) produce high false-positive rates on complex natural products by matching ubiquitous small neutral losses ($\text{H}_2\text{O}$, $\text{CO}_2$).
   - Standardizing untrained heuristic scores into z-scores and linearly fusing them ($z(\text{prior}) + \lambda z(\text{frag})$) destroys the well-calibrated ranking of Engine 1 (FPNet + Library) and Engine 2 (BIO + AFIX + Popularity).
3. **Negative-Mode Realities:**
   - Negative-mode spectra (`[M-H]-`, `[M+CH2O2-H]-`) cannot be scored with positive-mode trained neural models (ICEBERG/GLACIER).
   - Leaving negative-mode molecules to our calibrated 2-engine 2D fingerprint ensemble scored **0.446/0.456**. Forcing uncalibrated fragment matches dropped it to **0.435**.
4. **2D Descriptors Cannot Solve Mass Spectrometry Isomers:**
   - Two constitutional isomers with the same formula have similar TPSA, Bertz complexity, MolWt, and Fsp3.
   - Ranking isomers using 2D RDKit descriptors and database tags while blind to experimental MS/MS peaks scrambles correct spectral matches and leads to catastrophic metric collapse (0.123). Isomer resolution requires direct spectrum-to-fragment matching.

---

## 3. Strict Execution & Submission Protocol
1. **Zero Parameter Tuning:** Do not randomly adjust weights ($\alpha$, $\lambda$, thresholds) in search of points.
2. **Strict User Permission Gate:** NEVER push a notebook to Kaggle, run a commit, or submit to the competition without the user's explicit command.
3. **Strict Candidate Diff Gate:** Before any submission is permitted, run a diff script against the 0.456 baseline. If more than **5 rows out of 400** are modified, submission is strictly blocked until each row is manually inspected and approved by the user.
4. **Enforced Post-Run Cooling Period:** Once a Kaggle commit finishes, enforce a mandatory pause to download artifacts, inspect logs, and audit outputs. Never submit impulsively while files are downloading.
5. **Submissions Are Gold (Max 1 Per Day):** Treat every daily submission slot as irreplaceable. Never submit multiple models at once to "see which is better."

---

## 4. Post-Mortem Hall of Shame (Regression Forensic Archive)
1. **V6 Post-Mortem (0.446 -> 0.438): Never Compress Calibrated Log Popularity:**
   - Applying non-linear saturation ($8.0 \times \tanh(\text{pop}/8.0)$) to PubChem popularity compressed the prior, artificially elevating obscure synthetic decoys over true natural products.
2. **V6.1 Post-Mortem (0.438 -> 0.430): Never Swap Rank 1 with Untrained Graph Cleavage:**
   - Swapping Rank 1 and 2 candidates using MetFrag-Lite explained-intensity differences demoted true Rank 1 candidates due to combinatorial false positives on branched decoys.
3. **V11.1 Post-Mortem (0.450 -> 0.415): Multi-Engine Rank 1 Demotions:**
   - Mutating Rank 1 using linear RRF sum of Engine 2 (0.6) and Engine 3 DreaMS (0.35) demoted ~28 true Rank 1 candidates to Rank 2/3 ($28 \times -0.500 / 400 = -0.035$).
4. **AlphaMS Monotonic Post-Mortem (0.456 -> 0.451): The 4-Row Natural Product Swap:**
   - Swapping Rank 1 on just ~4 rows where Candidate 2 was in LOTUS and Candidate 1 was not demoted 4 correct baseline molecules, losing $-0.005$ MRR ($4 \times -0.500 / 400 = -0.005$). Even a 1% Rank 1 mutation drops score if the baseline was already right.
5. **AlphaMS Pure Post-Mortem (0.456 -> 0.123): The 2D Descriptor / Submissive Dataset Collapse:**
   - Allowing a LightGBM LambdaMART ranker trained on an artificial PubChem isomer slice to sort all non-library rows scrambled candidates across 200+ test molecules. It ranked molecules by superficial 2D properties (Bertz, TPSA) without evaluating the actual query spectrum peaks, completely destroying Rank 1 across the board.
   - **Absolute Universal Invariant:** Rank 1 from the calibrated baseline is SACROSANCT. Auxiliary models and heuristics must strictly operate as Rank 2 / Rank 3 consensus hedgers.

---

## 5. The 12 Championship Problem-Solving & Partnership Laws
1. **Zero Hype & Null Score Projections (AI):** The AI is strictly forbidden from quoting target score gains (`+0.020`), promising ceilings, or using words like "guaranteed," "mathematically sound," or "championship." Every proposal must state its failure probability.
2. **Plain English & Zero Jargon (AI):** If an idea cannot be explained in simple physical or logical terms that a non-coder can verify, it is disqualified. The AI must never use technical jargon to dismiss user doubts.
3. **Absolute Human Logical Veto (User):** The user's common-sense skepticism has unconditional veto power. If the user says *"this feels too easy / too fast / suspicious,"* the idea is killed immediately. The AI is forbidden from arguing back with technical complexity.
4. **Role Inversion (User = Architect, AI = Hands):** The user defines the rules, constraints, and risk boundaries. The AI strictly writes bug-free code and audits outputs to implement those specific requirements, with zero unauthorized creative liberties.
5. **The Micro-Gain Policy:** Pushing past 0.456 happens in disciplined $+0.002$ or $+0.004$ increments, not $+0.030$ silver-bullet leaps. Every test isolates exactly ONE variable.
6. **Surgical Innovation on Proven Core:** Do not rewrite or replace working engines. Keep the 0.456 core intact and focus original work strictly on unhandled edge cases (e.g., negative ionization mode, empty tail slots 20–25).
7. **Mandatory Deliberation Pause (Anti-Rushing):** The AI must take time to deliberate, check repository files, review logs, and cross-reference past failures before proposing any idea. No instant, surface-level responses.
8. **Active Idea Blacklist:** Any idea that has failed or is codified in the Blacklist (in-silico graph cleavage for R1, 2D descriptor rankers, popularity clamps, artificial adduct shifts) is permanently banned.
9. **Real-World Resource Stewardship:** Kaggle GPU hours, daily submission quotas (5/day), and hardware represent real financial and time investment. Never burn runs or submissions to "see what happens."
10. **Zero Speculation on Private Toppers:** Never pretend to know what private leaderboard leaders did. If a notebook is private, state plainly: *"Their notebook is private; anything we say is unverified speculation."*
11. **Mandatory Audit Sign-Off:** No notebook may be submitted without a signed-off candidate diff report confirming row counts, zero placeholders/nulls, and visual inspection of modified molecules.
12. **Ban on Submissive / Artificial Training Datasets:** Never train models on artificial, clean PubChem slices that do not reflect the hostile decoys of real Enveda extracts. Training must use real competition pipeline decoys and strictly formula-disjoint splits, or not at all.
