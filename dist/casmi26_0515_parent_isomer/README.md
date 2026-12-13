# CASMI26 0515 Parent + Isomer (`naghulpranavks/casmi26-0515-parent-isomer`)

**Target:** Push past our `0.514` anchor (Rank 153) toward `0.515+` (Top 100).  
**Status:** Staged locally (not yet pushed or run).

## What This Adds Over `0.514`
1. **Parent-Spectrum Evidence (`ishankarnick/casmi26-vtpid`, `PS`):** Scores virtual natural-product derivatives using modified cosine against their parent structure's reference spectrum in `train.parquet` (`w=1.0`, `minm=4`).
2. **Linked-Neighbour Analogue Candidates (`Ranks 3+`, `I1_CFG`):** When two test queries match (`cosine >= 0.6`, `>= 6` peaks) and one has a confident library hit (`>= 0.825`), single-step RDKit edits (`±CH3`, `±OH`, `±Ac`, `±hexose`, `±deoxyhexose`, `±H2`) matching the neighbor's precursor (`<= 10 ppm`) are inserted at Rank 3. **Ranks 1 and 2 never change.**
3. **Guarded ICEBERG 2.1 + GLACIER Isomer Rerank (`H1N1` policy):** Explicitly attaches `ahmedberatozer/casmi26-glacier` and `ahmedberatozer/casmi26-iceberg` alongside all 16 other datasets + `popwenman/casmi26-scorer-train-v80`.
