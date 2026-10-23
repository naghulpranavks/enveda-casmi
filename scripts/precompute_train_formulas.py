"""
Precompute exact elemental formula ground truth counts (C, H, N, O, S, P, Cl, Br, F)
for all 275,810 unique training molecules in scaffold_folds.parquet.
Saves contiguous array to data/processed/train_formulas.npy.
"""
import os
import sys
import time
import numpy as np
import polars as pl
from rdkit import Chem
from concurrent.futures import ProcessPoolExecutor

ELEMENTS = ['C', 'H', 'N', 'O', 'S', 'P', 'Cl', 'Br', 'F']
ELEM_TO_IDX = {e: i for i, e in enumerate(ELEMENTS)}

def process_chunk(smiles_chunk):
    results = []
    for smi in smiles_chunk:
        counts = [0] * len(ELEMENTS)
        if smi:
            try:
                mol = Chem.MolFromSmiles(smi)
                if mol is not None:
                    mol_h = Chem.AddHs(mol)
                    for atom in mol_h.GetAtoms():
                        idx = ELEM_TO_IDX.get(atom.GetSymbol())
                        if idx is not None:
                            counts[idx] += 1
            except Exception:
                pass
        results.append(counts)
    return results

def main():
    print("=" * 70)
    print("   PRECOMPUTING ELEMENTAL FORMULA TARGETS (275,810 MOLECULES)")
    print("=" * 70)
    t0 = time.time()
    
    df = pl.read_parquet("data/processed/scaffold_folds.parquet")
    smiles_list = df['smiles'].to_list()
    n = len(smiles_list)
    print(f"Loaded {n:,} molecules from scaffold_folds.parquet in {time.time()-t0:.2f}s.")
    
    chunk_size = 10000
    chunks = [smiles_list[i:i+chunk_size] for i in range(0, n, chunk_size)]
    print(f"Splitting into {len(chunks)} chunks across workers...")
    
    all_counts = []
    # Use max workers
    n_workers = min(os.cpu_count() or 4, 8)
    print(f"Processing with {n_workers} parallel CPU workers...")
    
    with ProcessPoolExecutor(max_workers=n_workers) as executor:
        for chunk_res in executor.map(process_chunk, chunks):
            all_counts.extend(chunk_res)
            
    formulas_arr = np.array(all_counts, dtype=np.float32)
    assert formulas_arr.shape == (n, 9), f"Unexpected shape {formulas_arr.shape}!"
    
    out_path = "data/processed/train_formulas.npy"
    np.save(out_path, formulas_arr)
    print(f"\nSuccessfully computed {formulas_arr.shape} elemental formulas in {time.time()-t0:.1f}s!")
    print(f"Saved to {out_path}.")
    print("Sample formula counts for first 3 molecules:")
    for i in range(3):
        print(f"  {df['inchikey14'][i]}: {ELEMENTS} -> {formulas_arr[i].astype(int).tolist()}")
    print("=" * 70)

if __name__ == '__main__':
    main()
