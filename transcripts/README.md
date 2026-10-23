# Complete Competition Dialogue & Experimentation Archive

This directory permanently archives the full, unedited conversation history and engineering trajectory between the User and Antigravity throughout the **Enveda CASMI 2026** competition.

---

## 📚 Archive Structure

### 1. Human-Readable Chronological Volumes
For easy browsing directly in GitHub's web interface, the complete conversation is compiled into four chronologically segmented volumes:

1. [**Volume 1: Foundations, Exploration & Early SOTA (Week 3 to Hybrid v4)**](./chronology/Volume_1_Foundations_and_Hybrid_SOTA.md)
   - Initial project onboarding, dataset indexing, and pipeline foundation.
   - Discovery of tautomer canonicalization and the heavy-atom composition hash.
   - Evolution through Early Hybrid SOTA v1, v2, v3, and v4 ($0.122 \to 0.416$).
   - Multi-tier analog graph retrieval and precursor mass clustering.

2. [**Volume 2: Championship Iterations & Metric Scaling (v6 to v11.1)**](./chronology/Volume_2_Championship_v6_to_v11.md)
   - Integration of forward neural simulators (ICEBERG and GLACIER).
   - Ahmed Berat Özer's v4n/v7c and the Gated PubChem popularity merge.
   - Pushing the metric ceiling to $0.435 \to 0.446 \to 0.450$.
   - The multi-engine Rank 1 swap post-mortems and metric invariance proofs.

3. [**Volume 3: The AlphaMS Era, Rigorous Post-Mortems & 0.456 Benchmark**](./chronology/Volume_3_AlphaMS_Era_and_PostMortems.md)
   - Codification of the 12 Championship Problem-Solving Laws and the Anti-Regression Rules.
   - Post-mortem forensics: AlphaMS Monotonic ($0.456 \to 0.451$) and AlphaMS Pure ($0.456 \to 0.123$).
   - Tri-Consensus Arbiters and the verified $0.456$ anchor verification.

4. [**Volume 4: The 0.462–0.464 Breakthrough, Sovereign Engineering & Beyond**](./chronology/Volume_4_Breakthrough_0464_and_Sovereign.md)
   - Dismantling the evidence gap: achieving $0.462$ on public leaderboard.
   - Adoption of Dmitrii Gluzdov / amrkhalid124 v16 upstream data to score $0.464$.
   - Building Sovereign 0465 ($0.463$ test run) and proving Engine 2 Rank 2 optimality.
   - The Rank-1 Uniqueness discovery (Ahmed Berat Özer v25 UNQ) and full forward simulation budget.

---

### 2. Full Unified Markdown Log
- [**FULL_CONVERSATION.md**](./FULL_CONVERSATION.md): The entire, uninterrupted chronological record (2.98 MB) encompassing all 443 user messages and 7,555 agent responses.

---

### 3. Raw Telemetry Data (JSONL)
- `transcript_full.jsonl` (29.8 MB): Complete raw event stream containing all step indices, ISO timestamps, prompts, responses, tool invocation arguments, and stdout payloads.
- `transcript.jsonl` (22.4 MB): Compact representation of the trajectory.
