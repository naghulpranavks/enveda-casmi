"""
AlphaMS Engine 3: Molecular Graph Precomputation.
Extracts atom and bond graph features for all 275,810 competition molecules
into a compact memory-mapped numpy archive in under 60 seconds.
"""

import os
import sys
import time
import numpy as np
import polars as pl

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from rdkit import Chem, RDLogger
RDLogger.DisableLog('rdApp.*')

from src.models.neural_cfm import extract_atom_features, extract_bond_features


def precompute_molecular_graphs(
    folds_path: str = "data/processed/scaffold_folds.parquet",
    output_path: str = "data/processed/mol_graphs_packed.npz"
):
    print("=" * 80)
    print("   ALPHAMS: PRECOMPUTING MOLECULAR GRAPHS FOR ENGINE 3 (NEURAL-CFM)")
    print("=" * 80)
    t0 = time.time()
    
    df_folds = pl.read_parquet(folds_path)
    smiles_list = df_folds['smiles'].to_list()
    n_mols = len(smiles_list)
    print(f"Loaded {n_mols:,} molecules from {folds_path}.")
    
    all_atom_feats = []
    all_bond_feats = []
    all_src_nodes = []
    all_dst_nodes = []
    
    mol_atom_ptr = [0]
    mol_bond_ptr = [0]
    
    curr_atom_offset = 0
    curr_bond_offset = 0
    
    print("Extracting 2D atom and bond graphs...")
    for i, smi in enumerate(smiles_list):
        mol = Chem.MolFromSmiles(smi) if smi else None
        if mol is None:
            # Fallback single carbon
            atom_feats = [[1.0] + [0.0] * 37]
            bond_feats = []
            srcs = []
            dsts = []
        else:
            atom_feats = [extract_atom_features(a) for a in mol.GetAtoms()]
            bond_feats = []
            srcs = []
            dsts = []
            for b in mol.GetBonds():
                bf = extract_bond_features(b)
                u = b.GetBeginAtomIdx()
                v = b.GetEndAtomIdx()
                # Directed edge u -> v
                bond_feats.append(bf)
                srcs.append(u)
                dsts.append(v)
                # Directed edge v -> u
                bond_feats.append(bf)
                srcs.append(v)
                dsts.append(u)
                
        n_a = len(atom_feats)
        n_b = len(bond_feats)
        
        all_atom_feats.extend(atom_feats)
        all_bond_feats.extend(bond_feats)
        all_src_nodes.extend(srcs)
        all_dst_nodes.extend(dsts)
        
        curr_atom_offset += n_a
        curr_bond_offset += n_b
        mol_atom_ptr.append(curr_atom_offset)
        mol_bond_ptr.append(curr_bond_offset)
        
        if (i + 1) % 50000 == 0 or (i + 1) == n_mols:
            elapsed = time.time() - t0
            rate = (i + 1) / elapsed
            print(f"  Processed {i + 1:7d}/{n_mols:7d} molecules | Rate: {rate:6.0f} mols/s | Atoms: {curr_atom_offset:,} | Bonds: {curr_bond_offset:,}")
            
    print(f"\nConverting to contiguous uint8/int32 arrays...")
    atom_arr = np.array(all_atom_feats, dtype=np.float32)
    bond_arr = np.array(all_bond_feats, dtype=np.float32)
    src_arr = np.array(all_src_nodes, dtype=np.int32)
    dst_arr = np.array(all_dst_nodes, dtype=np.int32)
    atom_ptr_arr = np.array(mol_atom_ptr, dtype=np.int32)
    bond_ptr_arr = np.array(mol_bond_ptr, dtype=np.int32)
    
    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    print(f"Saving compressed archive to {output_path}...")
    np.savez_compressed(
        output_path,
        atom_feats=atom_arr,
        bond_feats=bond_arr,
        src_nodes=src_arr,
        dst_nodes=dst_arr,
        atom_ptr=atom_ptr_arr,
        bond_ptr=bond_ptr_arr
    )
    
    total_time = time.time() - t0
    file_size_mb = os.path.getsize(output_path) / (1024 ** 2)
    print(f"Precomputation Complete in {total_time:.1f}s ({total_time/60:.2f} mins)!")
    print(f"File Size: {file_size_mb:.1f} MB | Total Atoms: {len(atom_arr):,} | Total Directed Bonds: {len(bond_arr):,}")


if __name__ == '__main__':
    precompute_molecular_graphs()
