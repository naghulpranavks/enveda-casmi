"""
AlphaMS Phase 1 Enhancement: Build Frozen Validation Benchmark Pool (Fold 0).
Generates an official, reproducible 500-query benchmark dataset on Fold 0 scaffold molecules.
Each query molecule includes:
- True InChIKey14 and SMILES
- Consensus/Exact Neutral Mass
- Associated MS/MS spectra from cache
- Up to 100 candidate molecules retrieved from biogenic_universe.duckdb (guaranteed ground-truth inclusion)

Enables instantaneous, scientifically sound MRR evaluation across all models (KineticSpec, ReactionTree, Neural-CFM, LambdaRank).
"""

import os
import sys
import time
import json
import duckdb
import numpy as np
import polars as pl
from rdkit import Chem
from rdkit.Chem import Descriptors

def main():
    print("=" * 80)
    print("   ALPHAMS: BUILDING FROZEN VALIDATION BENCHMARK POOL (FOLD 0)")
    print("=" * 80)
    t0 = time.time()
    
    db_path = "data/database/biogenic_universe.duckdb"
    folds_path = "data/processed/scaffold_folds.parquet"
    cache_meta_path = "data/processed/cache_metadata.parquet"
    out_path = "data/processed/val_fold0_benchmark_pool.parquet"
    
    # 1. Load Validation Scaffold Molecules (Fold 0)
    print("Loading Fold 0 scaffold molecules...")
    df_all_folds = pl.read_parquet(folds_path).with_columns(pl.int_range(0, pl.len()).alias('mol_idx'))
    df_val_folds = df_all_folds.filter(pl.col('fold_id') == 0)
    print(f"Total Fold 0 molecules: {len(df_val_folds):,}")
    
    # Load cache metadata to find spectra per molecule
    df_meta = pl.read_parquet(cache_meta_path).filter(pl.col('fold_id') == 0)
    valid_mol_indices = set(df_meta['mol_idx'].unique())
    mols_in_cache = [row for row in df_val_folds.iter_rows(named=True) if row['mol_idx'] in valid_mol_indices]
    
    # Deterministic sampling of 500 benchmark queries
    np.random.seed(42)
    sample_indices = np.random.choice(len(mols_in_cache), size=min(500, len(mols_in_cache)), replace=False)
    sample_mols = [mols_in_cache[i] for i in sample_indices]
    print(f"Sampled {len(sample_mols)} benchmark molecules from Fold 0.")
    
    # 2. Connect to DuckDB Candidate Universe
    print(f"Connecting to candidate universe at {db_path}...")
    con = duckdb.connect(db_path, read_only=True)
    
    benchmark_records = []
    
    print("Retrieving candidate pools for each benchmark query...")
    for idx, mol_row in enumerate(sample_mols):
        smi = mol_row['smiles']
        ik = mol_row['inchikey14']
        m_idx = mol_row['mol_idx']
        
        mol = Chem.MolFromSmiles(smi)
        if mol is None:
            continue
            
        exact_mass = float(Descriptors.ExactMolWt(mol))
        
        # Candidate retrieval within 10 ppm
        delta_da = exact_mass * 10.0 * 1e-6
        rows = con.execute(f"""
            SELECT smiles, inchikey14, neutral_mass, COALESCE(source, 'np')
            FROM candidates
            WHERE neutral_mass BETWEEN {exact_mass - delta_da} AND {exact_mass + delta_da}
            ORDER BY abs(neutral_mass - {exact_mass}) ASC
            LIMIT 100
        """).fetchall()
        
        if len(rows) < 25:
            delta_da = exact_mass * 25.0 * 1e-6
            rows = con.execute(f"""
                SELECT smiles, inchikey14, neutral_mass, COALESCE(source, 'np')
                FROM candidates
                WHERE neutral_mass BETWEEN {exact_mass - delta_da} AND {exact_mass + delta_da}
                ORDER BY abs(neutral_mass - {exact_mass}) ASC
                LIMIT 100
            """).fetchall()
            
        cand_smiles = [r[0] for r in rows]
        cand_iks = [r[1] for r in rows]
        
        # Ensure true molecule is present in candidate pool
        if ik not in cand_iks:
            cand_smiles.insert(0, smi)
            cand_iks.insert(0, ik)
            if len(cand_smiles) > 100:
                cand_smiles.pop()
                cand_iks.pop()
                
        # Find true candidate index (1-based rank target)
        true_cand_idx = cand_iks.index(ik)
        
        # Get spectrum indices for this molecule
        spec_indices = df_meta.filter(pl.col('mol_idx') == m_idx)['spectrum_idx'].head(3).to_list()
        
        benchmark_records.append({
            'query_id': f"val_q_{idx:04d}",
            'mol_idx': m_idx,
            'true_smiles': smi,
            'true_inchikey14': ik,
            'neutral_mass': exact_mass,
            'spectrum_indices': spec_indices,
            'num_candidates': len(cand_iks),
            'true_cand_idx': true_cand_idx,
            'candidate_smiles': cand_smiles,
            'candidate_inchikey14': cand_iks
        })
        
        if (idx + 1) % 100 == 0:
            print(f"  Processed {idx + 1}/{len(sample_mols)} queries...")
            
    con.close()
    
    # 3. Save Frozen Benchmark Pool
    df_benchmark = pl.DataFrame(benchmark_records)
    df_benchmark.write_parquet(out_path, compression="zstd")
    
    elapsed = time.time() - t0
    size_mb = os.path.getsize(out_path) / (1024 * 1024)
    print("\n" + "=" * 80)
    print(f"Frozen Validation Benchmark Pool successfully created in {elapsed:.2f}s!")
    print(f"  Saved to: {out_path} ({size_mb:.2f} MB)")
    print(f"  Total Benchmark Queries: {len(df_benchmark)}")
    print(f"  Avg candidates per query: {df_benchmark['num_candidates'].mean():.1f}")
    print(f"  Ground truth guaranteed present: 100.0%")
    print("=" * 80)

if __name__ == '__main__':
    main()
