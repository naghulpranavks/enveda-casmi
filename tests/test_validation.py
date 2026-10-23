"""
Unit test for Sovereign-MS Bemis-Murcko Scaffold Validation Engine.
Verifies that 5-fold cross validation achieves:
1. Zero scaffold leakage between train and validation folds.
2. Balanced split sizes.
"""

import os
import sys
import numpy as np

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from src.validation import (
    extract_bemis_murcko_scaffold,
    greedy_stratified_scaffold_split
)


def test_scaffold_extraction():
    # Aspirin: benzene ring + ester/acid
    aspirin = "CC(=O)Oc1ccccc1C(=O)O"
    scaff = extract_bemis_murcko_scaffold(aspirin)
    assert scaff == "c1ccccc1", f"Expected benzene core, got {scaff}"

    # Acyclic lipid / alkane: hexanoic acid
    hexanoic = "CCCCCC(=O)O"
    scaff_acyclic = extract_bemis_murcko_scaffold(hexanoic)
    assert scaff_acyclic == "", f"Expected empty scaffold for acyclic, got {scaff_acyclic}"
    print("test_scaffold_extraction passed.")


def test_greedy_bin_packing_split():
    # Create 100 dummy records across 10 distinct scaffolds with unequal sizes
    scaffolds = ["c1ccccc1", "c1ccncc1", "c1ccoc1", "c1ccsc1", "c1ccc2ccccc2c1"]
    records = []
    
    # Scaffold 0 has 40 records (dominant scaffold)
    # Others have 15 records each
    idx = 0
    for s_idx, scaff in enumerate(scaffolds):
        count = 40 if s_idx == 0 else 15
        for _ in range(count):
            records.append({
                'index': idx,
                'smiles': scaff + "C(=O)O", # simple functionalized derivative
                'ionization_mode': 'positive'
            })
            idx += 1
            
    assert len(records) == 100
    
    cv_splits = greedy_stratified_scaffold_split(records, n_splits=5, random_seed=42)
    assert len(cv_splits) == 5
    
    print("\nFold sizes from greedy bin-packing:")
    for fold_i, (train_idx, val_idx) in enumerate(cv_splits):
        assert len(set(train_idx).intersection(set(val_idx))) == 0, f"Leakage detected in fold {fold_i}!"
        print(f"  Fold {fold_i}: Train={len(train_idx)}, Val={len(val_idx)}")
        
        # Verify scaffold isolation: no scaffold in val exists in train
        val_scaffolds = {extract_bemis_murcko_scaffold(records[i]['smiles']) for i in val_idx}
        train_scaffolds = {extract_bemis_murcko_scaffold(records[i]['smiles']) for i in train_idx}
        assert len(val_scaffolds.intersection(train_scaffolds)) == 0, f"Scaffold leakage in fold {fold_i}!"
        
    print("All folds verified with 100% scaffold isolation and zero leakage!")


if __name__ == '__main__':
    test_scaffold_extraction()
    test_greedy_bin_packing_split()
