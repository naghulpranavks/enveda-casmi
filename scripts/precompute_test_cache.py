"""
AlphaMS Phase 1 Enhancement: Precompute Test Set Cache.
Tokenizes all 1,213 spectra in test.parquet using the identical 128-peak tokenizer
and unified adduct dictionary established for train.parquet.

Output:
- data/processed/test_cache_mzs.npy: shape (1213, 128) float32
- data/processed/test_cache_intensities.npy: shape (1213, 128) float32
- data/processed/test_cache_metadata.parquet: 1,213 rows with molecule_id, spectrum_id, adduct_idx, mode_idx, etc.
"""

import os
import sys
import json
import time
import numpy as np
import polars as pl

def main():
    print("=" * 80)
    print("   ALPHAMS: TEST SET PRECOMPUTATION & CACHING")
    print("=" * 80)
    t0 = time.time()
    
    test_parquet_path = "test.parquet"
    vocab_path = "data/processed/adduct_vocab.json"
    
    if not os.path.exists(test_parquet_path):
        raise FileNotFoundError(f"Test dataset not found at {test_parquet_path}")
    if not os.path.exists(vocab_path):
        raise FileNotFoundError(f"Adduct vocab not found at {vocab_path}")
        
    with open(vocab_path, "r") as f:
        adduct_to_idx = json.load(f)
        
    df_test = pl.read_parquet(test_parquet_path)
    n_test = len(df_test)
    print(f"Loaded {n_test:,} test spectra across {df_test['molecule_id'].n_unique():,} test molecules.")
    
    out_mzs = np.zeros((n_test, 128), dtype=np.float32)
    out_ints = np.zeros((n_test, 128), dtype=np.float32)
    out_np = np.zeros(n_test, dtype=np.uint8)
    out_pmz = df_test['precursor_mz'].to_numpy().astype(np.float32)
    out_adduct = np.zeros(n_test, dtype=np.int16)
    out_mode = (df_test['ionization_mode'] == 'negative').to_numpy().astype(np.int8)
    
    out_ce_mean = np.zeros(n_test, dtype=np.float32)
    out_ce_min = np.zeros(n_test, dtype=np.float32)
    out_ce_max = np.zeros(n_test, dtype=np.float32)
    out_ce_count = np.zeros(n_test, dtype=np.float32)
    
    mzs_list = df_test['ms2_mzs'].to_list()
    ints_list = df_test['ms2_normalized_intensities'].to_list()
    adducts = df_test['adduct'].to_list()
    ces = df_test['collision_energy_ev'].to_list()
    
    for i in range(n_test):
        raw_m = mzs_list[i]
        raw_it = ints_list[i]
        p = out_pmz[i]
        if raw_m and len(raw_m) > 0:
            m = np.asarray(raw_m, dtype=np.float32)
            it = np.asarray(raw_it, dtype=np.float32)
            
            # Strict physical validity: m/z in [10.0, precursor_mz + 2.0]
            valid = (m >= 10.0) & (m <= p + 2.0) & (it > 0.0)
            m = m[valid]
            it = it[valid]
            
            if len(m) > 0:
                max_i = np.max(it)
                if max_i > 0:
                    it = it / max_i
                    
                floor = 0.002 if len(m) >= 150 else (0.0 if len(m) <= 50 else (float(len(m) - 50) * 2e-5))
                int_mask = (it >= floor) | (m >= (p - 35.0))
                m = m[int_mask]
                it = it[int_mask]
                
                if len(m) > 128:
                    top_idx = np.argsort(-it)[:128]
                    top_idx = np.sort(top_idx)
                    m = m[top_idx]
                    it = it[top_idx]
                n_p = len(m)
                out_mzs[i, :n_p] = m
                out_ints[i, :n_p] = it
                out_np[i] = n_p
            
        out_adduct[i] = adduct_to_idx.get(adducts[i], 0)
        
        ce_val = ces[i]
        if ce_val and len(ce_val) > 0:
            c_arr = [abs(float(x)) for x in ce_val]
            out_ce_mean[i] = float(np.mean(c_arr))
            out_ce_min[i] = float(np.min(c_arr))
            out_ce_max[i] = float(np.max(c_arr))
            out_ce_count[i] = float(len(c_arr))
        else:
            out_ce_mean[i] = 35.0
            out_ce_min[i] = 35.0
            out_ce_max[i] = 35.0
            out_ce_count[i] = 0.0
            
    # Save files
    mzs_path = "data/processed/test_cache_mzs.npy"
    ints_path = "data/processed/test_cache_intensities.npy"
    meta_path = "data/processed/test_cache_metadata.parquet"
    
    np.save(mzs_path, out_mzs)
    np.save(ints_path, out_ints)
    
    df_meta = pl.DataFrame({
        'spectrum_idx': np.arange(n_test, dtype=np.int32),
        'molecule_id': df_test['molecule_id'],
        'spectrum_id': df_test['spectrum_id'],
        'num_peaks': out_np,
        'precursor_mz': out_pmz,
        'adduct': df_test['adduct'],
        'adduct_idx': out_adduct,
        'mode_idx': out_mode,
        'ce_mean': out_ce_mean,
        'ce_min': out_ce_min,
        'ce_max': out_ce_max,
        'ce_count': out_ce_count
    })
    df_meta.write_parquet(meta_path, compression="zstd")
    
    print(f"\nSuccessfully cached test dataset in {time.time() - t0:.2f}s!")
    print(f"  mzs.npy:          {out_mzs.shape} ({os.path.getsize(mzs_path)/(1024*1024):.2f} MB)")
    print(f"  intensities.npy:  {out_ints.shape} ({os.path.getsize(ints_path)/(1024*1024):.2f} MB)")
    print(f"  metadata.parquet: {df_meta.shape} ({os.path.getsize(meta_path)/1024:.2f} KB)")
    print("=" * 80)

if __name__ == '__main__':
    main()
