"""
AlphaMS Phase 1 Enhancement: Precompute Cleaned Test Molecules Master Table.
Compiles 400 test queries with:
- Outlier-resistant consensus neutral mass (timsTOF -1.4 ppm calibrated)
- Primary ionization mode & adduct
- High-fidelity multi-energy merged spectra (20 eV, 40 eV, 60 eV combined)
- Strict physical peak cleaning (m/z in [10.0, precursor_mz + 2.0], adaptive floor, 128 peaks)

Output: data/processed/test_molecules.parquet
"""

import os
import sys
import time
import numpy as np
import polars as pl
from typing import List, Dict, Tuple

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from src.physics.mass_inverter import (
    compute_molecule_consensus_mass,
    invert_adduct_to_neutral_mass
)
from src.physics.spectrum_cleaner import clean_spectrum

def merge_multi_ce_peaks(
    mzs_list: List[np.ndarray],
    ints_list: List[np.ndarray],
    precursor_mz: float,
    mz_tolerance: float = 0.005,
    max_peaks: int = 128
) -> Tuple[np.ndarray, np.ndarray]:
    """
    Merges multi-collision energy spectra for a single molecule:
    Combines low-energy diagnostic parent losses and high-energy ring cleavages.
    """
    all_mzs = []
    all_ints = []
    for m, it in zip(mzs_list, ints_list):
        if len(m) > 0:
            all_mzs.extend(m.tolist())
            all_ints.extend(it.tolist())
            
    if not all_mzs:
        return np.array([], dtype=np.float32), np.array([], dtype=np.float32)
        
    mzs_arr = np.array(all_mzs, dtype=np.float32)
    ints_arr = np.array(all_ints, dtype=np.float32)
    
    # Sort by m/z
    order = np.argsort(mzs_arr)
    mzs_sorted = mzs_arr[order]
    ints_sorted = ints_arr[order]
    
    merged_m = []
    merged_it = []
    cur_m = [mzs_sorted[0]]
    cur_it = [ints_sorted[0]]
    
    for i in range(1, len(mzs_sorted)):
        m = mzs_sorted[i]
        it = ints_sorted[i]
        if m - cur_m[-1] <= mz_tolerance:
            cur_m.append(m)
            cur_it.append(it)
        else:
            merged_m.append(float(np.average(cur_m, weights=cur_it)))
            merged_it.append(float(np.max(cur_it))) # Max pooling across collision energies
            cur_m = [m]
            cur_it = [it]
            
    if cur_m:
        merged_m.append(float(np.average(cur_m, weights=cur_it)))
        merged_it.append(float(np.max(cur_it)))
        
    res_m = np.array(merged_m, dtype=np.float32)
    res_it = np.array(merged_it, dtype=np.float32)
    
    # Strict physical boundary
    valid = (res_m >= 10.0) & (res_m <= precursor_mz + 2.0)
    res_m = res_m[valid]
    res_it = res_it[valid]
    
    if len(res_it) > 0 and np.max(res_it) > 0:
        res_it = res_it / np.max(res_it)
        
    if len(res_m) > max_peaks:
        top_idx = np.argsort(-res_it)[:max_peaks]
        top_idx = np.sort(top_idx)
        res_m = res_m[top_idx]
        res_it = res_it[top_idx]
        
    return res_m, res_it


def main():
    print("=" * 80)
    print("   ALPHAMS: PRECOMPUTING CLEANED TEST MOLECULES MASTER TABLE")
    print("=" * 80)
    t0 = time.time()
    
    test_path = "test.parquet"
    out_path = "data/processed/test_molecules.parquet"
    
    df_test = pl.read_parquet(test_path)
    mol_groups = df_test.partition_by('molecule_id', as_dict=True)
    n_mols = len(mol_groups)
    print(f"Loaded {len(df_test):,} spectra across {n_mols:,} unique test molecules.")
    
    records = []
    
    for m_id, group in mol_groups.items():
        spec_ids = group['spectrum_id'].to_list()
        adducts = group['adduct'].to_list()
        modes = group['ionization_mode'].to_list()
        pmzs = group['precursor_mz'].to_list()
        mzs_raw = group['ms2_mzs'].to_list()
        ints_raw = group['ms2_normalized_intensities'].to_list()
        ces_raw = group['collision_energy_ev'].to_list()
        
        # Primary metadata
        primary_mode = modes[0]
        primary_adduct = adducts[0]
        primary_pmz = float(pmzs[0])
        
        # Compute consensus neutral mass
        spec_dicts = [{'precursor_mz': p, 'adduct': a, 'ionization_mode': m} for p, a, m in zip(pmzs, adducts, modes)]
        cons_mass, hypotheses, is_consistent = compute_molecule_consensus_mass(spec_dicts, max_ppm_delta=5.0)
        
        # Standard deviation of replicate masses
        cal_masses = [h[0].neutral_mass for h in [invert_adduct_to_neutral_mass(p, a, m) for p, a, m in zip(pmzs, adducts, modes)]]
        std_mass = float(np.std(cal_masses)) if len(cal_masses) > 1 else 0.0
        
        # Clean each individual spectrum
        cleaned_m_list = []
        cleaned_it_list = []
        for s_i in range(len(group)):
            cs = clean_spectrum(
                spectrum_id=spec_ids[s_i],
                molecule_id=m_id,
                precursor_mz=pmzs[s_i],
                raw_mzs=mzs_raw[s_i],
                raw_intensities=ints_raw[s_i],
                raw_ce_list=ces_raw[s_i] or [],
                max_peaks=128
            )
            cleaned_m_list.append(cs.mzs)
            cleaned_it_list.append(cs.intensities)
            
        # Merge multi-CE spectra into consensus spectrum
        merged_m, merged_it = merge_multi_ce_peaks(
            cleaned_m_list, cleaned_it_list,
            precursor_mz=primary_pmz,
            mz_tolerance=0.005,
            max_peaks=128
        )
        
        records.append({
            'molecule_id': m_id,
            'consensus_neutral_mass': cons_mass,
            'mass_std_da': std_mass,
            'is_mass_consistent': is_consistent,
            'n_replicate_spectra': len(group),
            'primary_adduct': primary_adduct,
            'primary_mode': primary_mode,
            'primary_precursor_mz': primary_pmz,
            'spectrum_ids': spec_ids,
            'merged_mzs': merged_m.tolist(),
            'merged_intensities': merged_it.tolist(),
            'n_merged_peaks': len(merged_m)
        })
        
    df_out = pl.DataFrame(records).sort('molecule_id')
    df_out.write_parquet(out_path, compression="zstd")
    
    elapsed = time.time() - t0
    size_mb = os.path.getsize(out_path) / (1024 * 1024)
    print("\n" + "=" * 80)
    print(f"Successfully compiled Test Molecules Master Table in {elapsed:.2f}s!")
    print(f"  Saved to: {out_path} ({size_mb:.2f} MB)")
    print(f"  Molecules: {len(df_out):,}")
    print(f"  Avg merged peaks per molecule: {df_out['n_merged_peaks'].mean():.1f} peaks")
    print(f"  Mass consistency agreement: {df_out['is_mass_consistent'].mean()*100:.1f}%")
    print("=" * 80)

if __name__ == '__main__':
    main()
