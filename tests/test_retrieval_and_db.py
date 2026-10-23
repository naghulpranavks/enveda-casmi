"""
Unit tests for Tier 1 Library Matcher and DuckDB Candidate Database Engine.
"""

import os
import sys
import tempfile
import numpy as np

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from src.retrieval import (
    fast_spectral_cosine,
    SpectralLibraryIndex,
    LibraryMatchResult
)
from src.database import (
    DuckDBCandidateEngine,
    CandidateRecord
)


def test_fast_spectral_cosine():
    mzs1 = np.array([100.0, 150.0, 200.0], dtype=np.float32)
    ints1 = np.array([0.5, 0.8, 1.0], dtype=np.float32)

    # Identical spectra -> cosine == 1.0
    cos_ident, n_match, exp_ratio = fast_spectral_cosine(mzs1, ints1, mzs1, ints1, mz_tolerance=0.01)
    assert abs(cos_ident - 1.0) < 1e-5, f"Expected 1.0, got {cos_ident}"
    assert n_match == 3
    assert abs(exp_ratio - 1.0) < 1e-5

    # Completely disjoint spectra -> cosine == 0.0
    mzs2 = np.array([300.0, 350.0, 400.0], dtype=np.float32)
    ints2 = np.array([0.5, 0.8, 1.0], dtype=np.float32)
    cos_disjoint, n_match, _ = fast_spectral_cosine(mzs1, ints1, mzs2, ints2, mz_tolerance=0.01)
    assert cos_disjoint == 0.0
    assert n_match == 0

    # Within tolerance matching (diff = 0.005 Da < 0.01 Da)
    mzs3 = np.array([100.005, 150.004, 200.003], dtype=np.float32)
    cos_tol, n_match, _ = fast_spectral_cosine(mzs1, ints1, mzs3, ints1, mz_tolerance=0.01)
    assert abs(cos_tol - 1.0) < 1e-5
    assert n_match == 3

    print("test_fast_spectral_cosine passed.")


def test_spectral_library_index():
    # Construct small index of 5 reference spectra
    masses = np.array([250.1, 300.0636, 300.0640, 350.2, 400.3], dtype=np.float32)
    smiles = ["SMILES_A", "SMILES_TRUE", "SMILES_ISOMER", "SMILES_D", "SMILES_E"]
    ik14 = ["IK14_A", "IK14_TRUE", "IK14_ISOMER", "IK14_D", "IK14_E"]
    spec_ids = ["s_1", "s_2", "s_3", "s_4", "s_5"]
    
    mzs_list = [
        np.array([100.0, 150.0], dtype=np.float32),
        np.array([100.0, 150.0, 200.0], dtype=np.float32),
        np.array([105.0, 155.0, 205.0], dtype=np.float32),
        np.array([120.0, 180.0], dtype=np.float32),
        np.array([130.0, 190.0], dtype=np.float32),
    ]
    ints_list = [
        np.array([0.5, 1.0], dtype=np.float32),
        np.array([0.5, 0.8, 1.0], dtype=np.float32),
        np.array([0.5, 0.8, 1.0], dtype=np.float32),
        np.array([0.5, 1.0], dtype=np.float32),
        np.array([0.5, 1.0], dtype=np.float32),
    ]

    index = SpectralLibraryIndex(masses, smiles, ik14, spec_ids, mzs_list, ints_list)

    # Search for query at 300.0636 Da with spectrum matching s_2
    q_mass = 300.0636
    q_mzs = np.array([100.0, 150.0, 200.0], dtype=np.float32)
    q_ints = np.array([0.5, 0.8, 1.0], dtype=np.float32)

    results = index.search(q_mass, q_mzs, q_ints, max_ppm=8.5)
    assert len(results) > 0, "Expected at least 1 match"
    top_hit = results[0]
    print(f"Top Library Match: {top_hit.smiles} (cosine: {top_hit.cosine_similarity:.4f}, ik14: {top_hit.inchikey14})")
    assert top_hit.smiles == "SMILES_TRUE"
    assert abs(top_hit.cosine_similarity - 1.0) < 1e-4

    print("test_spectral_library_index passed.")


def test_duckdb_candidate_engine():
    tmp_db_path = os.path.join(tempfile.gettempdir(), f"test_duckdb_{os.getpid()}.duckdb")
    if os.path.exists(tmp_db_path):
        os.remove(tmp_db_path)

    try:
        # 1. Write mode
        writer = DuckDBCandidateEngine(db_path=tmp_db_path, read_only=False)
        batch = [
            {'id': 1, 'neutral_mass': 302.0426, 'inchikey14': 'IK14_QUERCETIN', 'formula_str': 'C15H10O7', 'smiles': 'O=C1C(O)=C(c2ccc(O)c(O)c2)Oc2cc(O)cc(O)c12', 'is_natural_product': True},
            {'id': 2, 'neutral_mass': 302.0428, 'inchikey14': 'IK14_ISOMER_B', 'formula_str': 'C15H10O7', 'smiles': 'SMILES_ISOMER_B', 'is_natural_product': True},
            {'id': 3, 'neutral_mass': 302.0435, 'inchikey14': 'IK14_DECOY_C', 'formula_str': 'C10H11ClN4O5', 'smiles': 'SMILES_DECOY_C', 'is_natural_product': False},
            {'id': 4, 'neutral_mass': 350.1000, 'inchikey14': 'IK14_OTHER', 'formula_str': 'C18H22O7', 'smiles': 'SMILES_OTHER', 'is_natural_product': True},
        ]
        writer.insert_batch(batch)
        writer.create_indexes()
        writer.close()

        # 2. Read-only query mode
        reader = DuckDBCandidateEngine(db_path=tmp_db_path, read_only=True)
        # Query mass 302.0426 within 5 ppm
        candidates = reader.query_candidates(target_mass=302.0426, ppm_window=5.0)
        assert len(candidates) >= 2, f"Expected at least 2 candidates, got {len(candidates)}"
        assert candidates[0].inchikey14 == 'IK14_QUERCETIN'
        assert candidates[0].is_natural_product is True
        print(f"DuckDB Query Success: Retrieved {len(candidates)} candidates in mass window (Top: {candidates[0].inchikey14}, mass err: {candidates[0].mass_error_ppm:.2f} ppm)")
        
        # Test with formula filter
        cands_formula = reader.query_candidates(target_mass=302.0426, ppm_window=5.0, formula_filter=['C15H10O7'])
        assert all(c.formula_str == 'C15H10O7' for c in cands_formula)
        assert len(cands_formula) == 2
        print("DuckDB formula filtering passed.")
        
        reader.close()
    finally:
        if os.path.exists(tmp_db_path):
            os.remove(tmp_db_path)

    print("test_duckdb_candidate_engine passed.")


def test_memmap_spectral_index():
    import json
    import shutil
    from src.retrieval import MemmapSpectralIndex

    tmp_dir = tempfile.mkdtemp(prefix="test_memmap_idx_")
    try:
        # Create small test index of 4 spectra
        # Mol 1 (IK14_A): fold 0, mass 300.0, 2 peaks [100, 200]
        # Mol 2 (IK14_B): fold 1, mass 300.001, 2 peaks [100, 200] (good match)
        # Mol 3 (IK14_B): fold 1, mass 300.001, 2 peaks [100, 150] (lower cosine match for same mol)
        # Mol 4 (IK14_C): fold 2, mass 400.0, 2 peaks [100, 200] (different mass)
        masses = np.array([300.000, 300.001, 300.001, 400.000], dtype=np.float64)
        folds = np.array([0, 1, 1, 2], dtype=np.int8)
        iks = np.array(['IK14_MOL_A___', 'IK14_MOL_B___', 'IK14_MOL_B___', 'IK14_MOL_C___'], dtype='S14')
        ces = np.array([20.0, 20.0, 40.0, 30.0], dtype=np.float32)
        offsets = np.array([0, 2, 4, 6, 8], dtype=np.int64)
        mzs = np.array([100.0, 200.0, 100.0, 200.0, 100.0, 150.0, 100.0, 200.0], dtype=np.float32)
        ints = np.array([1.0, 1.0, 1.0, 1.0, 1.0, 0.5, 1.0, 1.0], dtype=np.float32)

        masses.tofile(os.path.join(tmp_dir, "neutral_masses.bin"))
        folds.tofile(os.path.join(tmp_dir, "fold_ids.bin"))
        iks.tofile(os.path.join(tmp_dir, "inchikey14.bin"))
        ces.tofile(os.path.join(tmp_dir, "ces.bin"))
        offsets.tofile(os.path.join(tmp_dir, "offsets.bin"))
        mzs.tofile(os.path.join(tmp_dir, "mzs.bin"))
        ints.tofile(os.path.join(tmp_dir, "ints.bin"))

        with open(os.path.join(tmp_dir, "meta.json"), "w") as f:
            json.dump({"n_spectra": 4, "n_peaks": 8}, f)

        # 1. Search without fold exclusion
        idx = MemmapSpectralIndex(tmp_dir)
        q_mz = np.array([100.0, 200.0], dtype=np.float32)
        q_int = np.array([1.0, 1.0], dtype=np.float32)

        results_all = idx.search(query_mass=300.0, query_mzs=q_mz, query_ints=q_int, max_ppm=10.0)
        # Should return IK14_MOL_A___ and IK14_MOL_B___ (deduplicated)
        assert len(results_all) == 2, f"Expected 2 unique mol matches, got {len(results_all)}"
        assert results_all[0].cosine_similarity > 0.99
        print(f"Memmap search all passed: {len(results_all)} results.")

        # 2. Search with exclude_fold=0 (Fold 0 excluded, zero leakage)
        results_ex0 = idx.search(query_mass=300.0, query_mzs=q_mz, query_ints=q_int, max_ppm=10.0, exclude_fold=0)
        # Only IK14_MOL_B___ should be present (IK14_MOL_A___ belongs to fold 0)
        assert len(results_ex0) == 1, f"Expected 1 match, got {len(results_ex0)}"
        assert results_ex0[0].inchikey14 == "IK14_MOL_B___"
        # Verify deduplication kept the highest cosine match (1.0 vs lower)
        assert abs(results_ex0[0].cosine_similarity - 1.0) < 1e-5
        print(f"Memmap search exclude_fold=0 passed: 100% zero leakage verified.")

    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)

    print("test_memmap_spectral_index passed.")


if __name__ == '__main__':
    test_fast_spectral_cosine()
    test_spectral_library_index()
    test_duckdb_candidate_engine()
    test_memmap_spectral_index()
