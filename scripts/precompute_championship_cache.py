"""
AlphaMS Tri-Brid Championship Architecture: Phase 1 High-Throughput Tokenizer & Spectral Cache Engine.
Precomputes and memory-maps all 2,539,608 tandem mass spectra into contiguous zero-overhead binary arrays.

Output Artifacts:
- data/processed/cache_mzs.npy: shape (N, 128) float32 (top 128 peaks sorted by m/z)
- data/processed/cache_intensities.npy: shape (N, 128) float32 (normalized max=1.0)
- data/processed/cache_metadata.parquet: spectrum_idx, mol_idx, fold_id, num_peaks, precursor_mz, adduct_idx, mode_idx, ce_mean, ce_min, ce_max, ce_count
- data/processed/adduct_vocab.json: 122+ adduct token mapping
"""

import os
import sys
import time
import json
import numpy as np
import polars as pl

def main():
    print("=" * 80)
    print("   ALPHAMS: HIGH-THROUGHPUT TOKENIZER & MEMORY-MAPPED DATASET CACHE")
    print("=" * 80)
    t_start = time.time()
    
    train_parquet_path = "train.parquet"
    test_parquet_path = "test.parquet"
    folds_parquet_path = "data/processed/scaffold_folds.parquet"
    
    # 1. Load Scaffold Folds & Molecule Index Map
    print(f"\n[1/5] Loading scaffold folds from {folds_parquet_path}...")
    df_folds = pl.read_parquet(folds_parquet_path)
    n_unique_mols = len(df_folds)
    print(f"  Loaded {n_unique_mols:,} unique molecules across 5 folds.")
    
    ik_list = df_folds['inchikey14'].to_list()
    fold_list = df_folds['fold_id'].to_list()
    ik_to_mol_idx = {ik: i for i, ik in enumerate(ik_list)}
    ik_to_fold_id = {ik: fold_list[i] for i, ik in enumerate(ik_list)}
    
    # 2. Build Comprehensive Adduct Vocabulary across Train + Test
    print("\n[2/5] Building unified adduct vocabulary across train & test...")
    train_adducts = set(pl.scan_parquet(train_parquet_path).select(pl.col('adduct').unique()).collect()['adduct'].to_list())
    test_adducts = set(pl.scan_parquet(test_parquet_path).select(pl.col('adduct').unique()).collect()['adduct'].to_list())
    all_adducts = sorted(list(train_adducts.union(test_adducts)))
    
    # Reserve index 0 for unknown
    adduct_to_idx = {"[UNKNOWN]": 0}
    for i, add in enumerate(all_adducts, start=1):
        adduct_to_idx[add] = i
        
    vocab_path = "data/processed/adduct_vocab.json"
    with open(vocab_path, "w") as f:
        json.dump(adduct_to_idx, f, indent=2)
    print(f"  Saved {len(adduct_to_idx)} adduct mappings to {vocab_path}.")
    
    # 3. Scan Total Spectrum Count in train.parquet
    print(f"\n[3/5] Scanning {train_parquet_path}...")
    total_spectra = pl.scan_parquet(train_parquet_path).select(pl.len()).collect().item()
    print(f"  Total spectra to tokenize and cache: {total_spectra:,}")
    
    # 4. Allocate Contiguous Memory-Mapped Binary Arrays
    mzs_path = "data/processed/cache_mzs.npy"
    ints_path = "data/processed/cache_intensities.npy"
    meta_path = "data/processed/cache_metadata.parquet"
    
    print(f"\n[4/5] Allocating memory-mapped arrays on disk...")
    print(f"  - {mzs_path} (shape: {total_spectra:,} x 128, float32, ~1.30 GB)")
    print(f"  - {ints_path} (shape: {total_spectra:,} x 128, float32, ~1.30 GB)")
    
    mzs_mmap = np.lib.format.open_memmap(mzs_path, mode='w+', dtype=np.float32, shape=(total_spectra, 128))
    ints_mmap = np.lib.format.open_memmap(ints_path, mode='w+', dtype=np.float32, shape=(total_spectra, 128))
    
    # Metadata arrays
    meta_mol_idx = np.zeros(total_spectra, dtype=np.int32)
    meta_fold_id = np.zeros(total_spectra, dtype=np.int8)
    meta_num_peaks = np.zeros(total_spectra, dtype=np.uint8)
    meta_precursor_mz = np.zeros(total_spectra, dtype=np.float32)
    meta_adduct_idx = np.zeros(total_spectra, dtype=np.int16)
    meta_mode_idx = np.zeros(total_spectra, dtype=np.int8)
    meta_ce_mean = np.zeros(total_spectra, dtype=np.float32)
    meta_ce_min = np.zeros(total_spectra, dtype=np.float32)
    meta_ce_max = np.zeros(total_spectra, dtype=np.float32)
    meta_ce_count = np.zeros(total_spectra, dtype=np.float32)
    
    # 5. Stream and Tokenize in Fast Chunks
    chunk_size = 100000
    n_chunks = (total_spectra + chunk_size - 1) // chunk_size
    cols = [
        'inchikey14', 'adduct', 'ionization_mode', 'precursor_mz', 
        'collision_energy_ev', 'ms2_mzs', 'ms2_normalized_intensities'
    ]
    
    print(f"\n[5/5] Tokenizing {total_spectra:,} spectra in {n_chunks} chunks of {chunk_size:,}...")
    cursor = 0
    t_token_start = time.time()
    
    for chunk_i in range(n_chunks):
        t_c0 = time.time()
        offset = chunk_i * chunk_size
        df_chunk = (
            pl.scan_parquet(train_parquet_path)
            .select(cols)
            .slice(offset, chunk_size)
            .collect()
        )
        n_c = len(df_chunk)
        if n_c == 0:
            break
            
        mzs_chunk = np.zeros((n_c, 128), dtype=np.float32)
        ints_chunk = np.zeros((n_c, 128), dtype=np.float32)
        
        mzs_list = df_chunk['ms2_mzs'].to_list()
        ints_list = df_chunk['ms2_normalized_intensities'].to_list()
        iks = df_chunk['inchikey14'].to_list()
        adducts = df_chunk['adduct'].to_list()
        modes = df_chunk['ionization_mode'].to_list()
        precursors = df_chunk['precursor_mz'].to_numpy().astype(np.float32)
        ces = df_chunk['collision_energy_ev'].to_list()
        
        for i in range(n_c):
            # Tokenize & clean peaks
            raw_m = mzs_list[i]
            raw_it = ints_list[i]
            p = precursors[i]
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
                    
                    # Continuous adaptive noise floor with 35 Da neutral loss immunity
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
                    mzs_chunk[i, :n_p] = m
                    ints_chunk[i, :n_p] = it
                    meta_num_peaks[cursor + i] = n_p
                else:
                    meta_num_peaks[cursor + i] = 0
            else:
                meta_num_peaks[cursor + i] = 0
                
            # Molecule mapping
            ik = iks[i]
            m_idx = ik_to_mol_idx.get(ik, -1)
            meta_mol_idx[cursor + i] = m_idx
            meta_fold_id[cursor + i] = ik_to_fold_id.get(ik, -1)
            
            # Metadata
            meta_precursor_mz[cursor + i] = precursors[i]
            meta_adduct_idx[cursor + i] = adduct_to_idx.get(adducts[i], 0)
            meta_mode_idx[cursor + i] = 1 if modes[i] == 'negative' else 0
            
            # Collision energy
            ce_val = ces[i]
            if ce_val and len(ce_val) > 0:
                c_arr = [abs(float(x)) for x in ce_val]
                meta_ce_mean[cursor + i] = float(np.mean(c_arr))
                meta_ce_min[cursor + i] = float(np.min(c_arr))
                meta_ce_max[cursor + i] = float(np.max(c_arr))
                meta_ce_count[cursor + i] = float(len(c_arr))
            else:
                meta_ce_mean[cursor + i] = 35.0 # default nominal CID
                meta_ce_min[cursor + i] = 35.0
                meta_ce_max[cursor + i] = 35.0
                meta_ce_count[cursor + i] = 0.0
                
        # Write directly to memory-mapped arrays
        mzs_mmap[cursor:cursor + n_c] = mzs_chunk
        ints_mmap[cursor:cursor + n_c] = ints_chunk
        
        cursor += n_c
        elapsed_c = time.time() - t_c0
        rate = n_c / elapsed_c
        total_elapsed = time.time() - t_token_start
        total_rate = cursor / total_elapsed
        eta_sec = (total_spectra - cursor) / total_rate if total_rate > 0 else 0
        
        print(f"  Chunk {chunk_i + 1:2d}/{n_chunks} ({cursor:9,d}/{total_spectra:,} | {cursor/total_spectra*100:5.1f}%) | "
              f"Rate: {rate:6.0f} rows/s (Avg: {total_rate:6.0f} rows/s) | ETA: {eta_sec:4.0f}s")
              
    # Flush memory-mapped files to disk
    print("\nFlushing memory-mapped arrays to NVMe disk...")
    mzs_mmap.flush()
    ints_mmap.flush()
    del mzs_mmap
    del ints_mmap
    
    # Save Metadata Table
    print(f"Saving metadata to {meta_path}...")
    df_meta = pl.DataFrame({
        'spectrum_idx': np.arange(total_spectra, dtype=np.int32),
        'mol_idx': meta_mol_idx,
        'fold_id': meta_fold_id,
        'num_peaks': meta_num_peaks,
        'precursor_mz': meta_precursor_mz,
        'adduct_idx': meta_adduct_idx,
        'mode_idx': meta_mode_idx,
        'ce_mean': meta_ce_mean,
        'ce_min': meta_ce_min,
        'ce_max': meta_ce_max,
        'ce_count': meta_ce_count
    })
    df_meta.write_parquet(meta_path, compression="zstd")
    
    # Verification & Integrity Audit
    print("\n" + "=" * 80)
    print("   INTEGRITY & FIDELITY AUDIT")
    print("=" * 80)
    mzs_check = np.load(mzs_path, mmap_mode='r')
    ints_check = np.load(ints_path, mmap_mode='r')
    df_meta_check = pl.read_parquet(meta_path)
    
    print(f"1. Array Shapes:")
    print(f"   mzs.npy:         {mzs_check.shape} (dtype: {mzs_check.dtype})")
    print(f"   intensities.npy: {ints_check.shape} (dtype: {ints_check.dtype})")
    print(f"   metadata.parquet:{df_meta_check.shape}")
    
    assert mzs_check.shape == (total_spectra, 128)
    assert ints_check.shape == (total_spectra, 128)
    assert len(df_meta_check) == total_spectra
    
    print(f"2. Partition Distribution:")
    val_count = (df_meta_check['fold_id'] == 0).sum()
    train_count = (df_meta_check['fold_id'] != 0).sum()
    print(f"   Training spectra (Folds 1-4):   {train_count:,} ({train_count/total_spectra*100:.1f}%)")
    print(f"   Validation spectra (Fold 0):     {val_count:,} ({val_count/total_spectra*100:.1f}%)")
    
    print(f"3. Value Sanity Checks (Sample 10k):")
    sample_mzs = mzs_check[:10000]
    sample_ints = ints_check[:10000]
    print(f"   mzs range:         [{float(sample_mzs.min()):.2f}, {float(sample_mzs.max()):.2f}]")
    print(f"   intensities range: [{float(sample_ints.min()):.2f}, {float(sample_ints.max()):.2f}]")
    print(f"   Zero / NaN audit:  mzs NaNs={np.isnan(sample_mzs).sum()}, ints NaNs={np.isnan(sample_ints).sum()}")
    
    mzs_size_mb = os.path.getsize(mzs_path) / (1024 * 1024)
    ints_size_mb = os.path.getsize(ints_path) / (1024 * 1024)
    meta_size_mb = os.path.getsize(meta_path) / (1024 * 1024)
    print(f"4. Disk Space Footprint:")
    print(f"   {mzs_path}: {mzs_size_mb:.1f} MB")
    print(f"   {ints_path}: {ints_size_mb:.1f} MB")
    print(f"   {meta_path}: {meta_size_mb:.1f} MB")
    print(f"   TOTAL CACHE SIZE: {mzs_size_mb + ints_size_mb + meta_size_mb:.1f} MB")
    
    total_time = time.time() - t_start
    print(f"\n>>> High-Throughput Dataset Cache completed successfully in {total_time:.1f}s ({total_time/60:.2f} min)! <<<")
    print("=" * 80)

if __name__ == '__main__':
    main()
