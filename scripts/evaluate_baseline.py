"""
Sovereign-MS End-to-End Baseline Inference Pipeline.
Runs on test.parquet to generate submission.csv:
1. Inverts adducts to consensus neutral mass with sub-5ppm consistency.
2. Cleans spectra with continuous adaptive windowing and precursor loss immunity.
3. Queries DuckDB candidate universe within mass window.
4. Scores candidates with in-silico peak proof (explained intensity + mass accuracy).
5. Deduplicates by canonical InChIKey14 and dynamically backfills to exactly 25 candidates.
6. Writes valid submission.csv.
"""

import os
import sys
import time
from typing import Dict, List
import polars as pl
import numpy as np
from rdkit import Chem

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from src.physics import (
    compute_molecule_consensus_mass,
    clean_spectrum,
    CleanedSpectrum
)
from src.database import DuckDBCandidateEngine
from src.features import MultiScaleFingerprinter
from src.fragmentation import score_candidate_peak_proof
from src.ranking import (
    get_canonical_inchikey14,
    deduplicate_and_backfill_candidates,
    create_submission_dataframe
)


def run_pipeline(
    test_parquet_path: str = "test.parquet",
    duckdb_path: str = "data/database/biogenic_universe.duckdb",
    output_csv_path: str = "submission.csv"
):
    print(f"=== Starting Sovereign-MS Inference Pipeline ===")
    t_start = time.time()
    
    # 1. Load test spectra
    df_test = pl.read_parquet(test_parquet_path)
    unique_mol_ids = df_test['molecule_id'].unique().to_list()
    print(f"Loaded {len(df_test)} spectra across {len(unique_mol_ids)} test molecules.")
    
    # 2. Connect to DuckDB candidate engine in read-only mode
    assert os.path.exists(duckdb_path), f"Candidate database {duckdb_path} does not exist!"
    db_engine = DuckDBCandidateEngine(db_path=duckdb_path, read_only=True)
    
    # 3. Process each query molecule
    predictions: Dict[str, str] = {}
    total_candidates_evaluated = 0
    zero_candidate_count = 0
    
    print("\nRunning inference loop across test molecules...")
    for mol_idx, mol_id in enumerate(unique_mol_ids):
        mol_rows = df_test.filter(pl.col('molecule_id') == mol_id)
        
        # A. Consensus Neutral Mass
        records = [
            {
                'precursor_mz': r['precursor_mz'],
                'adduct': r['adduct'],
                'ionization_mode': r['ionization_mode']
            }
            for r in mol_rows.iter_rows(named=True)
        ]
        cons_mass, hyps, is_cons = compute_molecule_consensus_mass(records, max_ppm_delta=5.0)
        
        # B. Clean Spectra for this molecule
        cleaned_spectra: List[CleanedSpectrum] = []
        for r in mol_rows.iter_rows(named=True):
            cs = clean_spectrum(
                spectrum_id=r['spectrum_id'],
                molecule_id=mol_id,
                precursor_mz=r['precursor_mz'],
                raw_mzs=r['ms2_mzs'],
                raw_intensities=r['ms2_normalized_intensities'],
                raw_ce_list=r['collision_energy_ev'],
                max_peaks=128
            )
            cleaned_spectra.append(cs)
            
        # C. Query DuckDB Candidates (Primary: 6.5 ppm, Fallback: 15 ppm)
        candidates = db_engine.query_candidates(target_mass=cons_mass, ppm_window=6.5, limit=200)
        if len(candidates) == 0:
            candidates = db_engine.query_candidates(target_mass=cons_mass, ppm_window=15.0, limit=200)
            
        if len(candidates) == 0:
            zero_candidate_count += 1
            # Fallback placeholder if completely outside database mass range
            predictions[mol_id] = ";".join(["CCO"] * 25)
            continue
            
        total_candidates_evaluated += len(candidates)
        
        # D. Score Candidates via In-Silico Peak Proof & Mass Accuracy
        # Use primary spectrum with largest peak count for peak proof
        primary_spec = max(cleaned_spectra, key=lambda s: s.cleaned_peak_count)
        primary_mode = mol_rows['ionization_mode'][0]
        
        scored_candidates = []
        for cand in candidates:
            mol = Chem.MolFromSmiles(cand.smiles)
            if mol is None:
                continue
                
            exp_ratio, n_match, base_exp = score_candidate_peak_proof(
                mol,
                primary_spec.mzs,
                primary_spec.intensities,
                ionization_mode=primary_mode,
                timeout_ms=5.0
            )
            
            # Composite score: explained intensity + base peak match - mass error penalty
            mass_score = np.exp(-0.5 * (cand.mass_error_ppm / 3.0) ** 2)
            composite_score = (exp_ratio * 0.6) + (base_exp * 0.2) + (mass_score * 0.2)
            scored_candidates.append((cand.smiles, composite_score))
            
        # Sort by descending score
        scored_candidates.sort(key=lambda x: x[1], reverse=True)
        ranked_smiles = [c[0] for c in scored_candidates]
        
        # E. Deduplicate by Canonical InChIKey14 and Backfill to 25
        formatted_smiles_str = deduplicate_and_backfill_candidates(
            ranked_smiles=ranked_smiles,
            fallback_smiles=["CCO", "CCN", "CCOC(=O)C", "CC(=O)O", "c1ccccc1"] * 5,
            target_count=25
        )
        predictions[mol_id] = formatted_smiles_str
        
        if (mol_idx + 1) % 100 == 0:
            elapsed = time.time() - t_start
            print(f"  Processed {mol_idx + 1}/{len(unique_mol_ids)} molecules ({elapsed:.1f}s, {elapsed/(mol_idx+1)*1000:.1f} ms/mol)...")

    # 4. Generate Submission DataFrame & Save
    sub_df = create_submission_dataframe(predictions)
    sub_df.write_csv(output_csv_path)
    
    total_time = time.time() - t_start
    print(f"\n=== Inference Complete! ===")
    print(f"Total Time: {total_time:.2f} seconds ({total_time/len(unique_mol_ids)*1000:.1f} ms/molecule)")
    print(f"Average candidates evaluated per query: {total_candidates_evaluated / max(1, len(unique_mol_ids)):.1f}")
    print(f"Molecules with 0 database candidates: {zero_candidate_count}/{len(unique_mol_ids)}")
    print(f"Saved submission file to: {output_csv_path} (Shape: {sub_df.shape})")
    
    # 5. Sanity check submission
    assert len(sub_df) == len(unique_mol_ids), "Submission row count mismatch!"
    assert sub_df['smiles'].null_count() == 0, "Submission contains null SMILES!"
    print("ALL SUBMISSION INTEGRITY CHECKS PASSED!")
    db_engine.close()


if __name__ == '__main__':
    run_pipeline()
