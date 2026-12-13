# CASMI26 0.514 + Cross-Adduct ExtLib (`naghulpranavks/casmi26-0514-cross-adduct-extlib`)

**Base:** Verified `0.514` (`casmi26-0514-guarded`, Submission `59192301`)  
**Isolated Variable:** Upgrades **only** Cell 18 (`_apex_extlib_overlay`) to adduct-aware neutral-mass matching across compatible adduct families (`POS_COMPAT` / `NEG_COMPAT`), fixing `[M+CH2O2-H]-` query neutral-mass calculation and tautomer-canonical deduplication on Rank-1/Rank-2 promotion. Requires zero new datasets.  
**Unchanged:** All other 29 cells (`COMMIT_MODE = 'fast'`, `v1 + v80`, `VT_RULE`, `APRIOR`, `UNIQ`, `NPX`, `NPF`, `E180X`, `FR 3-25`, `P5 tail`, `N-1c D-L1`, `ICEBERG 2.1 + GLACIER H1N1`).
