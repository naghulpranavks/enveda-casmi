# CASMI26 0.514 Guarded Baseline (`naghulpranavks/casmi26-0514-guarded`)

**Target Benchmark:** `0.514 MRR@25` (Public LB)  
**Source Lineage:** `kozykappa/casmi26-0-514-exp355-ice-gl-guarded-h1n1`  
**Status:** Staged locally (not yet pushed or run).

## Key Components Attached (17 Datasets + 1 Kernel Source)
1. **0.511 Bedrock:** Virtual Natural Products (`casmi26-vt0`, `casmi26-vtlp`) + `popwenman/casmi26-scorer-train-v80` + `ishankarnick/casmi-scorer-x1full` + `bgunshui/casmi26-scorer-v2-model`.
2. **External Spectral Libraries:** `samartalwar/casmi-2026-spectral-library-massbankharmonized` + `taeyangg4/casmi26-extlib-gnps-full`.
3. **Fragment & Network Rerankers:** D-L1 Test-Set Spectral Network (`lambda=0.35`), `taeyangg4/casmi26-fr3to25-clean`, `pxm_merge` + `MASS` timsTOF prior, and `P5` tail expansion.
4. **Guarded Forward MS/MS Isomer Fusion (Cell 29):** `ICEBERG 2.1` (`[M+H]+` / `[M+Na]+`) + `GLACIER` (`[M+H]+` + `H1N1` proxy only where `[M+H]+` is absent) reranking **same-formula isomer groups** inside top 25, with `8.75h` session guard and fail-closed validation.
