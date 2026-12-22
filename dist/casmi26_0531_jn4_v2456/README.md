# CASMI26 0.531 + Stratum-Gated JN4 & Sovereign Scorer V2.4+V2.5+V2.6 (`naghulpranavks/casmi26-0531-jn4-v2456`)

- Base: `casmi26-0531-anchor` (Cells 0-41 untouched)
- Post-Cell-41 Rank 2-25 reranker (`KEEP1=True`, `lib_max < 0.80`, `weak` untouched)
- `blind` (ICE-blind): `JN4` only (`V10, V9, CP, V11`)
- `notrest` non-blind: `0.50 * JN4 + 0.50 * V2.4+V2.5+V2.6` (linear z-score, `w_log=0.31`)
