# CASMI26 0.514 + Sovereign Scorer V2 (`naghulpranavks/casmi26-0514-scorer-v2`)

**Base:** Verified `0.514` (`casmi26-0514-guarded`, Submission `59192301`)  
**Isolated Variable:** Adds `Sovereign Scorer V2` (`naghulpranavks/casmi26-sovereign-scorer-v2`, `best_val_model.pt`) cleanly into both neural scoring stages where `v80` runs:
1. **Cell 10 (`neural_candidate_features.parquet`):** Blends `0.25 * z(v1) + 0.25 * z(v80) + 0.50 * z(V2)` with per-molecule and run-level fail-closed fallback to `0.5 * z(v1) + 0.5 * z(v80)`.
2. **Cell 27 (`VT` virtual natural-product tier):** Appends `Sovereign Scorer V2` (`w = 0.25`) to `neural_rerank` over the top `NEURAL_K=40` novel derivatives per molecule, with fail-closed fallback to the 3 original `VT` scorers on scoring rerun.  
**Unchanged:** All other cells (`COMMIT_MODE = 'fast'`, `VT_RULE`, `APRIOR`, `UNIQ`, `NPX`, `NPF`, `E180X`, `FR 3-25`, `P5 tail`, `N-1c D-L1`, `ICEBERG 2.1 + GLACIER H1N1`).
