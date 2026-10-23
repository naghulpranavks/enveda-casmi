"""
Sovereign-MS Validation Engine: 5-Fold Bemis-Murcko Scaffold Partitioning.
Computes Bemis-Murcko scaffolds for all 275,810 unique training molecules,
performs multi-constraint greedy bin-packing to balance fold sizes,
verifies 100% scaffold isolation (zero data leakage),
and saves fold assignments to data/processed/scaffold_folds.parquet.
"""

import os
import sys
import time
from typing import List, Dict, Tuple
from collections import defaultdict
from multiprocessing import Pool, cpu_count
import polars as pl
import duckdb
import numpy as np

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from src.validation import extract_bemis_murcko_scaffold, greedy_stratified_scaffold_split


def _compute_scaffold_worker(smiles_chunk: List[str]) -> List[str]:
    return [extract_bemis_murcko_scaffold(s) for s in smiles_chunk]


def compute_scaffold_folds(
    db_path: str = "data/database/biogenic_universe.duckdb",
    output_parquet: str = "data/processed/scaffold_folds.parquet",
    n_splits: int = 5,
    random_seed: int = 42
):
    print("=== Computing Bemis-Murcko 5-Fold Scaffold Split ===")
    t0 = time.time()
    
    # 1. Fetch unique molecules from DuckDB
    con = duckdb.connect(db_path, read_only=True)
    rows = con.execute("SELECT inchikey14, smiles FROM candidates ORDER BY id").fetchall()
    con.close()
    
    n_mols = len(rows)
    print(f"Loaded {n_mols} unique structures from {db_path} in {time.time() - t0:.2f}s.")
    
    inchikeys = [r[0] for r in rows]
    smiles_list = [r[1] for r in rows]
    
    # 2. Parallel scaffold extraction
    n_workers = min(16, max(1, cpu_count() - 2))
    print(f"Extracting Bemis-Murcko scaffolds using {n_workers} worker processes...")
    t1 = time.time()
    
    chunk_size = max(1000, n_mols // (n_workers * 4))
    chunks = [smiles_list[i:i + chunk_size] for i in range(0, n_mols, chunk_size)]
    
    with Pool(processes=n_workers) as pool:
        scaffold_results = pool.map(_compute_scaffold_worker, chunks)
        
    all_scaffolds = []
    for sc_chunk in scaffold_results:
        all_scaffolds.extend(sc_chunk)
        
    print(f"Scaffolds computed in {time.time() - t1:.2f}s.")
    
    # 3. Build records for greedy bin-packing
    records = []
    for idx in range(n_mols):
        records.append({
            'index': idx,
            'inchikey14': inchikeys[idx],
            'smiles': smiles_list[idx],
            'scaffold': all_scaffolds[idx]
        })
        
    # Group by scaffold
    scaffold_to_indices = defaultdict(list)
    for rec in records:
        scaffold_to_indices[rec['scaffold']].append(rec['index'])
        
    n_unique_scaffolds = len(scaffold_to_indices)
    print(f"Total unique Bemis-Murcko scaffolds: {n_unique_scaffolds}")
    
    # 4. Greedy bin-packing across folds
    np.random.seed(random_seed)
    # Sort scaffolds by size descending
    sorted_scaffolds = sorted(
        scaffold_to_indices.keys(),
        key=lambda s: len(scaffold_to_indices[s]),
        reverse=True
    )
    
    fold_assignments = np.zeros(n_mols, dtype=np.int8)
    fold_sizes = np.zeros(n_splits, dtype=int)
    
    for scaff in sorted_scaffolds:
        indices = scaffold_to_indices[scaff]
        best_fold = int(np.argmin(fold_sizes))
        for idx in indices:
            fold_assignments[idx] = best_fold
        fold_sizes[best_fold] += len(indices)
        
    # 5. Rigorous validation of zero scaffold leakage
    print("\nAuditing scaffold isolation across all fold pairs...")
    for f in range(n_splits):
        val_mask = (fold_assignments == f)
        train_mask = ~val_mask
        
        val_scaffs = {all_scaffolds[i] for i in np.where(val_mask)[0]}
        train_scaffs = {all_scaffolds[i] for i in np.where(train_mask)[0]}
        
        leakage = val_scaffs.intersection(train_scaffs)
        assert len(leakage) == 0, f"FATAL: Scaffold leakage detected in fold {f}: {len(leakage)} shared scaffolds!"
        print(f"  Fold {f}: Val Molecules = {val_mask.sum():,} ({val_mask.sum()/n_mols*100:.1f}%), Scaffolds = {len(val_scaffs):,}, Overlap = 0")
        
    print("\n100% SCAFFOLD ISOLATION AUDIT PASSED! Zero leakage between any train and val splits.")
    
    # 6. Save to parquet
    df_folds = pl.DataFrame({
        'inchikey14': inchikeys,
        'smiles': smiles_list,
        'scaffold': all_scaffolds,
        'fold_id': fold_assignments
    })
    
    os.makedirs(os.path.dirname(output_parquet), exist_ok=True)
    df_folds.write_parquet(output_parquet)
    print(f"\nSaved scaffold fold assignments to: {output_parquet} (Shape: {df_folds.shape})")
    
    # 7. Update DuckDB with fold_id
    print(f"Updating {db_path} with fold_id column...")
    con_w = duckdb.connect(db_path, read_only=False)
    # Check if column exists
    cols = [col[0] for col in con_w.execute("DESCRIBE candidates").fetchall()]
    if 'fold_id' not in cols:
        con_w.execute("ALTER TABLE candidates ADD COLUMN fold_id TINYINT;")
        
    # Update via join with temporary table from parquet
    con_w.execute(f"""
        UPDATE candidates
        SET fold_id = f.fold_id
        FROM read_parquet('{output_parquet.replace(chr(92), '/')}') f
        WHERE candidates.inchikey14 = f.inchikey14;
    """)
    con_w.close()
    print("DuckDB candidates table successfully updated with fold_id!")
    print(f"Total time elapsed: {time.time() - t0:.2f} seconds.")


if __name__ == '__main__':
    compute_scaffold_folds()
