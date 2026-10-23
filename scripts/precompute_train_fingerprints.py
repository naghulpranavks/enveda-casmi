"""
Sovereign-MS Feature Engine: Precompute 8,192-Bit Training Fingerprints.
Extracts all 275,810 unique training molecules from DuckDB, computes multi-scale
8,192-bit fingerprints in parallel across 16 CPU cores, packs them into uint8 bits,
and saves to data/processed/train_fingerprints_packed.npz (282 MB).
Enables zero-latency batch generation during deep Transformer training on GPU.
"""

import os
import sys
import time
from multiprocessing import Pool, cpu_count
from typing import List, Tuple
import duckdb
import numpy as np
from rdkit import Chem
from rdkit.Chem import rdFingerprintGenerator


def _fp_worker(smiles_chunk: List[str]) -> List[np.ndarray]:
    m2_gen = rdFingerprintGenerator.GetMorganGenerator(radius=2, fpSize=2048)
    m3_gen = rdFingerprintGenerator.GetMorganGenerator(radius=3, fpSize=2048)
    rk_gen = rdFingerprintGenerator.GetRDKitFPGenerator(fpSize=2048, maxPath=7)
    tt_gen = rdFingerprintGenerator.GetTopologicalTorsionGenerator(fpSize=2048)
    
    out = []
    zero_packed = np.zeros(1024, dtype=np.uint8)
    for smi in smiles_chunk:
        try:
            mol = Chem.MolFromSmiles(smi)
            if mol is None:
                out.append(zero_packed)
                continue
            fp_m2 = m2_gen.GetFingerprintAsNumPy(mol)
            fp_m3 = m3_gen.GetFingerprintAsNumPy(mol)
            fp_rk = rk_gen.GetFingerprintAsNumPy(mol)
            fp_tt = tt_gen.GetFingerprintAsNumPy(mol)
            
            # Full 8,192-bit binary array (uint8)
            full_fp = np.concatenate([fp_m2, fp_m3, fp_rk, fp_tt]).astype(np.uint8)
            # Pack 8,192 bits into 1,024 bytes (8x compression)
            packed = np.packbits(full_fp)
            out.append(packed)
        except Exception:
            out.append(zero_packed)
    return out


def precompute_train_fingerprints(
    db_path: str = "data/database/biogenic_universe.duckdb",
    output_npz: str = "data/processed/train_fingerprints_packed.npz"
):
    print("=== Sovereign-MS: Precomputing 8,192-Bit Training Fingerprints ===")
    t0 = time.time()
    
    # 1. Fetch training molecules from DuckDB
    con = duckdb.connect(db_path, read_only=True)
    rows = con.execute("SELECT inchikey14, smiles FROM candidates WHERE fold_id >= 0 ORDER BY id").fetchall()
    con.close()
    
    n_mols = len(rows)
    print(f"Loaded {n_mols:,} training structures from DuckDB in {time.time() - t0:.2f}s.")
    
    inchikeys = [r[0] for r in rows]
    smiles_list = [r[1] for r in rows]
    
    # 2. Parallel Fingerprint Computation
    n_workers = min(16, max(1, cpu_count() - 2))
    print(f"Computing 8,192-bit fingerprints using {n_workers} CPU worker processes...")
    t1 = time.time()
    
    chunk_size = max(1000, n_mols // (n_workers * 4))
    chunks = [smiles_list[i:i + chunk_size] for i in range(0, n_mols, chunk_size)]
    
    with Pool(processes=n_workers) as pool:
        results = pool.map(_fp_worker, chunks)
        
    all_packed = []
    for chunk_res in results:
        all_packed.extend(chunk_res)
        
    packed_matrix = np.vstack(all_packed).astype(np.uint8)
    print(f"Computed {len(packed_matrix):,} packed fingerprints in {time.time() - t1:.2f}s.")
    print(f"Matrix shape: {packed_matrix.shape} ({packed_matrix.nbytes / (1024*1024):.2f} MB).")
    
    # 3. Save to disk
    os.makedirs(os.path.dirname(output_npz), exist_ok=True)
    np.savez_compressed(
        output_npz,
        inchikey14=np.array(inchikeys, dtype='S14'),
        packed_fps=packed_matrix
    )
    
    file_size_mb = os.path.getsize(output_npz) / (1024 * 1024)
    print(f"\nSaved packed fingerprints to: {output_npz} ({file_size_mb:.2f} MB)")
    print(f"Total time elapsed: {time.time() - t0:.2f} seconds.")


if __name__ == '__main__':
    precompute_train_fingerprints()
