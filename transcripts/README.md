# Complete Competition Dialogue & Experimentation Archive

This directory permanently archives the full, unedited conversation history and engineering trajectory between the User and Antigravity throughout the **Enveda CASMI 2026** competition.

---

## 📚 Archive Structure

### 1. Human-Readable Chronological Volumes
For easy browsing directly in GitHub's web interface, the complete conversation is compiled into four chronologically segmented volumes:

1. [**Volume 1: Competition Understanding, Foundations & Early Baselines (Sept 28 - Oct 07)**](./chronology/Volume_1_Foundations_and_Early_Baselines.md)
   - Day 1 onboarding, problem definition, mass spectrometry physics, adducts, and MRR@25 metric.
   - Dataset schema, 105M PubChem exploration, reference spectral libraries, and tautomer canonicalization.
   - Initial binned cosine similarity and naive retrieval baselines ($0.036 \to 0.084$).
   - Discovery of tautomer canonicalization, heavy-atom composition hash, and InChIKey14 stripping ($0.084 \to 0.122 \to 0.173$).

2. [**Volume 2: Hybrid SOTA v1-v4 & Graph Analog Propagation (Oct 08 - Oct 14)**](./chronology/Volume_2_Hybrid_SOTA_and_Analog_Propagation.md)
   - Multi-seed analog graph expansion (4 seeds, 250 analogs) across natural product databases.
   - Precursor neutral mass clustering with 10 ppm snapping.
   - 3-tier cascade and adduct surrogate modeling: reaching Hybrid SOTA v4 ($0.416 \to 0.432$).
   - Integration of Gated PubChem candidate merging and scientific literature popularity priors.

3. [**Volume 3: Championship Scaling, Neural Forward Models & Forensic Post-Mortems (Oct 15 - Oct 19)**](./chronology/Volume_3_Championship_ForwardModels_and_PostMortems.md)
   - Integration of deep forward neural simulators (ICEBERG and GLACIER) and FPNet projections.
   - Pushing the metric ceiling to $0.435 \to 0.446 \to 0.450 \to 0.456$.
   - Forensic analysis of regressions: V6 (popularity saturation), V6.1 (untrained graph cleavage), and V11.1 (multi-engine Rank 1 demotions).
   - The AlphaMS era: AlphaMS Monotonic ($0.456 \to 0.451$), AlphaMS Pure ($0.456 \to 0.123$), and codification of the 12 Championship Problem-Solving Laws.

4. [**Volume 4: The 0.462-0.464 SOTA Breakthrough, Sovereign 0465 & Apex v25 UNQ (Oct 20 - Oct 23)**](./chronology/Volume_4_SOTA_Breakthrough_and_Sovereign_Apex.md)
   - Dismantling the evidence gap: N1 proxy rescoring and factorial shortlists achieving $0.462$ on public leaderboard.
   - Adoption of Dmitrii Gluzdov / amrkhalid124 v16 upstream data to reach the peak verified benchmark of **`0.464`**.
   - Sovereign 0465 ($0.463$ test run): proving Engine 2 Rank 2 unconditional placement is mathematically optimal.
   - The Rank-1 Uniqueness discovery (Ahmed Berat Özer v25 UNQ), lifted 86400s simulation budget, and production staging.

---

### 2. Full Unified Markdown Log
- [**FULL_CONVERSATION.md**](./FULL_CONVERSATION.md): The entire, uninterrupted chronological record (2.98 MB) encompassing all 443 user messages and 7,555 agent responses.

---

### 3. Raw Telemetry Data (JSONL)
- `transcript_full.jsonl` (29.8 MB): Complete raw event stream containing all step indices, ISO timestamps, prompts, responses, tool invocation arguments, and stdout payloads.
- `transcript.jsonl` (22.4 MB): Compact representation of the trajectory.
