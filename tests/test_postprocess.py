"""
Unit tests for Sovereign-MS Post-Processing & Deduplication Engine.
Verifies:
1. Tautomer canonicalization invariance.
2. Complete deduplication of 2D skeletal structures.
3. 25-slot dynamic tail backfill (zero starvation).
"""

import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from src.ranking import (
    get_canonical_inchikey14,
    deduplicate_and_backfill_candidates,
    create_submission_dataframe
)


def test_tautomer_canonicalization():
    # Keto and Enol tautomers of Acetylacetone
    keto_smiles = "CC(=O)CC(=O)C"
    enol_smiles = "CC(=O)C=C(O)C"
    
    ik14_keto = get_canonical_inchikey14(keto_smiles)
    ik14_enol = get_canonical_inchikey14(enol_smiles)
    
    print(f"Keto InChIKey14: {ik14_keto}, Enol InChIKey14: {ik14_enol}")
    assert ik14_keto is not None
    assert ik14_keto == ik14_enol, "Keto and enol tautomers must resolve to identical InChIKey14!"
    print("test_tautomer_canonicalization passed.")


def test_deduplication_and_backfill():
    # Primary list contains 3 duplicates of Aspirin and 2 duplicates of Paracetamol
    aspirin = "CC(=O)Oc1ccccc1C(=O)O"
    paracetamol = "CC(=O)Nc1ccc(O)cc1"
    
    primary_list = [aspirin, aspirin, paracetamol, paracetamol, aspirin]
    
    # Fallback list has 30 unique alkane chains
    fallback_list = [f"CCCC{'C'*i}C(=O)O" for i in range(30)]
    
    result_str = deduplicate_and_backfill_candidates(
        ranked_smiles=primary_list,
        fallback_smiles=fallback_list,
        target_count=25
    )
    
    smiles_tokens = result_str.split(";")
    print(f"Emitted candidates count: {len(smiles_tokens)}")
    assert len(smiles_tokens) == 25, f"Expected exactly 25 candidates, got {len(smiles_tokens)}"
    
    # Verify all 25 candidates have unique InChIKey14
    ik14_set = set()
    for s in smiles_tokens:
        ik14 = get_canonical_inchikey14(s)
        assert ik14 is not None
        assert ik14 not in ik14_set, f"Duplicate InChIKey14 detected: {ik14}"
        ik14_set.add(ik14)
        
    assert len(ik14_set) == 25
    print("test_deduplication_and_backfill passed with 100% unique skeletons!")


def test_submission_dataframe_creation():
    mol_preds = {
        "m_001": ";".join(["CCO"] * 25),
        "m_002": ";".join(["CCN"] * 25)
    }
    df = create_submission_dataframe(mol_preds)
    assert df.columns == ["molecule_id", "smiles"]
    assert len(df) == 2
    print("test_submission_dataframe_creation passed.")


if __name__ == '__main__':
    test_tautomer_canonicalization()
    test_deduplication_and_backfill()
    test_submission_dataframe_creation()
