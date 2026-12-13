# CASMI26 0516 Corrob + H1N1 + SDR (`naghulpranavks/casmi26-0516-corrob-sdr`)

**Target:** `0.516 MRR@25` (Public LB)  
**Source Lineage:** `adityaraj0612/casmi26-exp381-0516-corrob-h1n1-sdr`  
**Status:** Staged locally (not yet pushed or run).

## Additions Over `0.514` (`casmi26-0514-guarded`)
1. **Bounded Shortlist Reranker (`corroborated_challenger`, Cell 29):** Uses formula consensus, precursor mass accuracy, and independent documentation/source agreement.
2. **Guarded ICEBERG 2.1 + GLACIER (`H1N1`, Cell 30):** Same verified physical invariant as `0.514`.
3. **Scorer Disagreement Reranking (`SDR`, Cell 31):** Rank 1 locked (`SDR_MIN_RANK = 2`, `SDR_MAX_SHIFT = 3`, `SDR_BLEND = 0.25`) using `neural_public.parquet` + `neural_ours.parquet`.
