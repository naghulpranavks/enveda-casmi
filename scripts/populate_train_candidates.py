"""
Sovereign-MS Database Pipeline: Populate DuckDB with 275k Training Structures.
Extracts unique structures from train.parquet, computes exact monoisotopic mass,
and inserts them into biogenic_universe.duckdb with B-Tree indexing.
"""

import os
import sys
import time
import polars as pl
from rdkit import Chem
from rdkit.Chem import Descriptors

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from src.database import DuckDBCandidateEngine


def main():
    train_path = "train.parquet"
    db_path = "data/database/biogenic_universe.duckdb"
    
    os.makedirs(os.path.dirname(db_path), exist_ok=True)
    if os.path.exists(db_path):
        os.remove(db_path)
        
    print(f"Reading unique structures from {train_path}...")
    t0 = time.time()
    
    # Extract unique structures
    unique_df = (
        pl.scan_parquet(train_path)
        .select(['inchikey14', 'normalized_smiles', 'molecular_formula'])
        .unique(subset=['inchikey14'])
        .collect()
    )
    
    n_structs = len(unique_df)
    print(f"Found {n_structs} unique structures in {time.time() - t0:.2f} seconds.")
    
    # Calculate exact neutral monoisotopic masses
    print("Computing exact monoisotopic masses via RDKit...")
    t1 = time.time()
    
    records = []
    skipped = 0
    for idx, row in enumerate(unique_df.iter_rows(named=True)):
        smi = row['normalized_smiles']
        mol = Chem.MolFromSmiles(smi)
        if mol is None:
            skipped += 1
            continue
            
        exact_m = float(Descriptors.ExactMolWt(mol))
        records.append({
            'id': idx + 1,
            'neutral_mass': exact_m,
            'inchikey14': row['inchikey14'],
            'formula_str': row['molecular_formula'],
            'smiles': smi,
            'is_natural_product': True
        })
        
        if (idx + 1) % 50000 == 0:
            print(f"  Processed {idx + 1}/{n_structs} structures...")
            
    print(f"Computed masses for {len(records)} structures ({skipped} invalid) in {time.time() - t1:.2f} seconds.")
    
    # Insert into DuckDB
    print(f"Inserting into {db_path}...")
    t2 = time.time()
    engine = DuckDBCandidateEngine(db_path=db_path, read_only=False)
    
    # Batch insertion in chunks of 50,000
    chunk_size = 50000
    for i in range(0, len(records), chunk_size):
        chunk = records[i:i + chunk_size]
        engine.insert_batch(chunk)
        print(f"  Inserted chunk {i // chunk_size + 1}/{(len(records) + chunk_size - 1) // chunk_size}...")
        
    print(f"Inserted all {len(records)} records in {time.time() - t2:.2f} seconds.")
    
    # Create indexes
    engine.create_indexes()
    engine.close()
    
    db_size_mb = os.path.getsize(db_path) / (1024 * 1024)
    print(f"\nDatabase compilation COMPLETE! DuckDB file size: {db_size_mb:.2f} MB.")


if __name__ == '__main__':
    main()
