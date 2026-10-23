"""
Unit tests for Sovereign-MS Physics & Signal Preprocessing Layer.
Executes against actual test.parquet data to verify 100% crash-free execution.
"""

import os
import sys
import polars as pl
import numpy as np

# Add project root to sys.path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from src.physics import (
    calibrate_timstof_mass,
    invert_adduct_to_neutral_mass,
    compute_molecule_consensus_mass,
    clean_spectrum,
    CleanedSpectrum
)


def test_tims_tof_calibration():
    mz = 300.0
    cal_mz = calibrate_timstof_mass(mz, apply_calibration=True)
    expected = 300.0 * (1.0 - 1.4e-6)
    assert abs(cal_mz - expected) < 1e-8, "Calibration offset calculation mismatch"
    print("test_tims_tof_calibration passed.")


def test_mass_inversion_known_adducts():
    # [M+H]+ at 301.0709
    hyps_pos = invert_adduct_to_neutral_mass(301.0709, "[M+H]+", "positive")
    assert len(hyps_pos) == 1
    assert hyps_pos[0].confidence == 1.0
    assert abs(hyps_pos[0].neutral_mass - 300.0636) < 0.01

    # [M-H]- at 299.0563
    hyps_neg = invert_adduct_to_neutral_mass(299.0563, "[M-H]-", "negative")
    assert len(hyps_neg) == 1
    assert abs(hyps_neg[0].neutral_mass - 300.0636) < 0.01
    print("test_mass_inversion_known_adducts passed.")


def test_unseen_adduct_fallback():
    # Unrecognized adduct should NOT crash, but return 3 hypothesis branches
    hyps = invert_adduct_to_neutral_mass(300.0, "[M+UNKNOWN]+", "positive")
    assert len(hyps) == 3, f"Expected 3 hypotheses for unseen adduct, got {len(hyps)}"
    assert hyps[0].is_fallback is True
    assert hyps[0].adduct == "[M+H]+"
    print("test_unseen_adduct_fallback passed.")


def test_clean_spectrum_bounds():
    # Sparse spectrum (< 50 peaks) -> no floor
    sparse_mzs = [100.0, 150.0, 200.0, 250.0]
    sparse_ints = [0.0005, 0.001, 0.5, 1.0] # 0.0005 is 0.05% of base peak
    cs_sparse = clean_spectrum("test_sparse", "m_001", 300.0, sparse_mzs, sparse_ints, [20.0])
    assert cs_sparse.cleaned_peak_count == 4, "Sparse spectrum should retain all peaks"

    # Dense spectrum (> 150 peaks) -> floor applied, capped to max_peaks=128
    dense_mzs = list(np.linspace(50.0, 400.0, 500))
    dense_ints = [float(x) for x in np.random.uniform(0.0001, 1.0, 500)]
    cs_dense = clean_spectrum("test_dense", "m_002", 410.0, dense_mzs, dense_ints, [20.0, 40.0, 60.0], max_peaks=128)
    assert cs_dense.cleaned_peak_count <= 128, "Dense spectrum must be capped to max_peaks"
    assert cs_dense.is_stepped_sweep is True
    print("test_clean_spectrum_bounds passed.")


def test_full_test_parquet_dataset():
    parquet_path = "test.parquet"
    assert os.path.exists(parquet_path), "test.parquet not found in working directory!"
    
    df = pl.read_parquet(parquet_path)
    total_rows = len(df)
    print(f"\nRunning full physics audit on all {total_rows} rows of test.parquet...")
    
    # 1. Test spectrum cleaner on all rows
    cleaned_spectra = []
    for row in df.iter_rows(named=True):
        cs = clean_spectrum(
            spectrum_id=row['spectrum_id'],
            molecule_id=row['molecule_id'],
            precursor_mz=row['precursor_mz'],
            raw_mzs=row['ms2_mzs'],
            raw_intensities=row['ms2_normalized_intensities'],
            raw_ce_list=row['collision_energy_ev'],
            max_peaks=128
        )
        assert cs.cleaned_peak_count > 0, f"Spectrum {row['spectrum_id']} resulted in 0 peaks"
        cleaned_spectra.append(cs)
        
    print(f"Successfully cleaned all {len(cleaned_spectra)} spectra with 0 errors!")
    
    # 2. Test multi-adduct consensus on all unique molecules
    unique_mols = df['molecule_id'].unique().to_list()
    print(f"Testing consensus mass inversion across all {len(unique_mols)} unique molecules...")
    
    consistent_count = 0
    for mol_id in unique_mols:
        mol_rows = df.filter(pl.col('molecule_id') == mol_id)
        records = [
            {
                'precursor_mz': r['precursor_mz'],
                'adduct': r['adduct'],
                'ionization_mode': r['ionization_mode']
            }
            for r in mol_rows.iter_rows(named=True)
        ]
        cons_mass, hyps, is_cons = compute_molecule_consensus_mass(records, max_ppm_delta=5.0)
        assert cons_mass > 0.0, f"Consensus mass invalid for {mol_id}"
        if is_cons:
            consistent_count += 1
            
    print(f"Consensus mass calculation completed: {consistent_count}/{len(unique_mols)} molecules show perfect sub-5ppm consistency!")
    print("\nALL PHYSICS & SIGNAL PREPROCESSING TESTS PASSED WITH 100% INTEGRITY!")


if __name__ == '__main__':
    test_tims_tof_calibration()
    test_mass_inversion_known_adducts()
    test_unseen_adduct_fallback()
    test_clean_spectrum_bounds()
    test_full_test_parquet_dataset()
