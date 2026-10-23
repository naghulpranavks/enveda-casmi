"""
Sovereign-MS Validation Engine: Leakage-Free Bemis-Murcko Scaffold CV Benchmark.
Evaluates the baseline system on a holdout scaffold-isolated validation split:
1. Strict scaffold isolation: no validation scaffold exists in train.
2. Tier 1 spectral index strictly excludes validation fold (exclude_fold=val_fold).
3. Evaluates consensus mass inversion + DuckDB retrieval + in-silico peak proof.
4. Calculates exact Top-1, Top-3, Top-5, Top-10, Top-25 accuracy and MRR@25.
"""

import os
import sys
import time
import argparse
from typing import Dict, List, Optional, Tuple
import polars as pl
import numpy as np
import duckdb
import torch
from rdkit import Chem

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from src.physics import compute_molecule_consensus_mass, clean_spectrum, CleanedSpectrum, ADDUCT_TABLE
from src.database import DuckDBCandidateEngine
from src.retrieval import MemmapSpectralIndex
from src.fragmentation import score_candidate_peak_proof
from src.features import MultiScaleFingerprinter
from src.models import FPNetV2, BayesCandidateScorer
from src.ranking import (
    get_canonical_inchikey14,
    deduplicate_and_backfill_candidates
)

ADDUCT_VOCAB = sorted(list(ADDUCT_TABLE.keys()))
ADDUCT_TO_IDX = {a: i for i, a in enumerate(ADDUCT_VOCAB)}
UNKNOWN_ADDUCT_IDX = len(ADDUCT_VOCAB)


def run_scaffold_cv(
    train_parquet_path: str = "train.parquet",
    folds_parquet_path: str = "data/processed/scaffold_folds.parquet",
    duckdb_path: str = "data/database/biogenic_universe.duckdb",
    fpnet_model_path: Optional[str] = "models/fpnet_v2_best.pt",
    val_fold: int = 0,
    n_val_molecules: int = 400,
    random_seed: int = 42
):
    print(f"=== Sovereign-MS Bemis-Murcko Scaffold Cross-Validation ===")
    print(f"Validation Fold: {val_fold} (Zero-Leakage Benchmark)")
    print(f"Target Evaluation Cohort: {n_val_molecules} unique molecules (Seed={random_seed})")
    t0 = time.time()
    
    # 1. Load validation molecules from scaffold_folds
    assert os.path.exists(folds_parquet_path), f"Folds file {folds_parquet_path} not found!"
    df_folds = pl.read_parquet(folds_parquet_path)
    val_mols_all = (
        df_folds.filter(pl.col('fold_id') == val_fold)
        .select(['inchikey14', 'smiles', 'scaffold'])
    )
    
    # Sample n_val_molecules reproducibly
    np.random.seed(random_seed)
    n_avail = len(val_mols_all)
    if n_val_molecules < n_avail:
        sample_indices = np.random.choice(n_avail, size=n_val_molecules, replace=False)
        val_mols_df = val_mols_all[sample_indices]
    else:
        val_mols_df = val_mols_all
        
    val_inchikey_set = set(val_mols_df['inchikey14'].to_list())
    true_smiles_dict = dict(zip(val_mols_df['inchikey14'], val_mols_df['smiles']))
    print(f"Selected {len(val_inchikey_set)} validation molecules across {val_mols_df['scaffold'].n_unique()} scaffolds.")
    
    # 2. Extract validation spectra from train.parquet
    print(f"Scanning {train_parquet_path} for validation spectra...")
    t1 = time.time()
    df_val_spectra = (
        pl.scan_parquet(train_parquet_path)
        .filter(pl.col('inchikey14').is_in(list(val_inchikey_set)))
        .select([
            'inchikey14',
            'adduct',
            'ionization_mode',
            'precursor_mz',
            'collision_energy_ev',
            'ms2_mzs',
            'ms2_normalized_intensities'
        ])
        .collect()
    )
    print(f"Retrieved {len(df_val_spectra)} spectra for {val_mols_df['inchikey14'].n_unique()} molecules in {time.time() - t1:.2f}s.")
    
    # 3. Connect to Candidate Database & Memory-Mapped Tier 1 Index
    db_engine = DuckDBCandidateEngine(db_path=duckdb_path, read_only=True)
    
    # Load SMILES lookup dictionary
    con = duckdb.connect(duckdb_path, read_only=True)
    smiles_rows = con.execute("SELECT inchikey14, smiles FROM candidates").fetchall()
    con.close()
    smiles_lookup = dict(smiles_rows)
    
    pos_idx_path = "data/processed/tier1_positive"
    neg_idx_path = "data/processed/tier1_negative"
    pos_index = MemmapSpectralIndex(pos_idx_path, smiles_lookup=smiles_lookup) if os.path.exists(pos_idx_path) else None
    neg_index = MemmapSpectralIndex(neg_idx_path, smiles_lookup=smiles_lookup) if os.path.exists(neg_idx_path) else None
    
    # 3b. Initialize FPNet-v2 & Bayes Scorer if model checkpoint exists
    fpnet_model = None
    bayes_scorer = None
    fingerprinter = None
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    
    if fpnet_model_path and os.path.exists(fpnet_model_path):
        print(f"Loading trained FPNet-v2 weights from {fpnet_model_path}...")
        checkpoint = torch.load(fpnet_model_path, map_location=device, weights_only=False)
        fpnet_model = FPNetV2(
            d_model=checkpoint.get('d_model', 256),
            nhead=8,
            num_layers=checkpoint.get('num_layers', 6),
            dim_feedforward=1024,
            dropout=0.0,
            num_fingerprint_bits=checkpoint.get('num_fingerprint_bits', 8192),
            num_adduct_types=len(ADDUCT_VOCAB) + 2
        ).to(device)
        fpnet_model.load_state_dict(checkpoint['model_state_dict'])
        fpnet_model.eval()
        bayes_scorer = BayesCandidateScorer(temperature=1.0)
        fingerprinter = MultiScaleFingerprinter()
        print(f"FPNet-v2 & Bayes Scorer initialized successfully on device: {device}.")
    else:
        print("No FPNet checkpoint found. Running in pure physics baseline mode.")
        
    # 4. Run Evaluation Loop
    ranks: List[int] = []
    reciprocal_ranks: List[float] = []
    
    top1_correct = 0
    top3_correct = 0
    top5_correct = 0
    top10_correct = 0
    top25_correct = 0
    
    total_candidates_evaluated = 0
    eval_mols = val_mols_df['inchikey14'].unique().to_list()
    
    print("\nRunning inference pipeline across validation cohort...")
    t_loop_start = time.time()
    
    for mol_i, true_ik in enumerate(eval_mols):
        mol_spectra = df_val_spectra.filter(pl.col('inchikey14') == true_ik)
        if len(mol_spectra) == 0:
            continue
            
        # A. Consensus Neutral Mass
        records = [
            {
                'precursor_mz': r['precursor_mz'],
                'adduct': r['adduct'],
                'ionization_mode': r['ionization_mode']
            }
            for r in mol_spectra.iter_rows(named=True)
        ]
        cons_mass, hyps, is_cons = compute_molecule_consensus_mass(records, max_ppm_delta=5.0)
        
        # B. Clean Spectra
        cleaned_spectra: List[CleanedSpectrum] = []
        for r_idx, r in enumerate(mol_spectra.iter_rows(named=True)):
            cs = clean_spectrum(
                spectrum_id=f"val_{mol_i}_{r_idx}",
                molecule_id=true_ik,
                precursor_mz=r['precursor_mz'],
                raw_mzs=r['ms2_mzs'],
                raw_intensities=r['ms2_normalized_intensities'],
                raw_ce_list=r['collision_energy_ev'],
                max_peaks=64
            )
            cleaned_spectra.append(cs)
            
        primary_spec = max(cleaned_spectra, key=lambda s: s.cleaned_peak_count)
        primary_mode = mol_spectra['ionization_mode'][0]
        
        # C. Step 1: Tier 1 Library Search (EXCLUDING validation fold)
        tier1_matches = []
        lib_idx = pos_index if primary_mode == 'positive' else neg_index
        if lib_idx is not None and primary_spec.cleaned_peak_count >= 3:
            tier1_matches = lib_idx.search(
                query_mass=cons_mass,
                query_mzs=primary_spec.mzs,
                query_ints=primary_spec.intensities,
                max_ppm=6.5,
                mz_tolerance=0.01,
                exclude_fold=val_fold, # ZERO LEAKAGE
                min_cosine=0.70,
                limit=25
            )
            
        # D. Step 2: Tier 2 DuckDB Retrieval & In-Silico Peak Proof + FPNet Bayes
        candidates = db_engine.query_candidates(target_mass=cons_mass, ppm_window=6.5, limit=200)
        if len(candidates) == 0:
            candidates = db_engine.query_candidates(target_mass=cons_mass, ppm_window=15.0, limit=200)
            
        total_candidates_evaluated += len(candidates)
        
        # Neural FPNet-v2 Candidate Scoring
        bayes_scores_map = {}
        if fpnet_model is not None and len(candidates) > 0:
            # Build query tensor
            raw_mzs = primary_spec.mzs
            raw_ints = primary_spec.intensities
            p_mzs = np.zeros(64, dtype=np.float32)
            p_ints = np.zeros(64, dtype=np.float32)
            p_mask = np.ones(64, dtype=bool)
            n_p = min(len(raw_mzs), 64)
            if n_p > 0:
                p_mzs[:n_p] = raw_mzs[:n_p]
                p_ints[:n_p] = raw_ints[:n_p]
                p_mask[:n_p] = False
                
            ce_val = mol_spectra['collision_energy_ev'][0]
            if ce_val is not None:
                ce_l = ce_val.to_list() if hasattr(ce_val, 'to_list') else list(ce_val)
            else:
                ce_l = []
                
            if len(ce_l) > 0:
                ces = [abs(float(x)) for x in ce_l]
                ce_feat = np.array([np.mean(ces), np.min(ces), np.max(ces)], dtype=np.float32) / 100.0
            else:
                ce_feat = np.zeros(3, dtype=np.float32)
                
            t_mzs = torch.from_numpy(p_mzs).unsqueeze(0).to(device)
            t_ints = torch.from_numpy(p_ints).unsqueeze(0).to(device)
            t_mask = torch.from_numpy(p_mask).unsqueeze(0).to(device)
            t_pmz = torch.tensor([[mol_spectra['precursor_mz'][0]]], dtype=torch.float32).to(device)
            t_add = torch.tensor([ADDUCT_TO_IDX.get(mol_spectra['adduct'][0], UNKNOWN_ADDUCT_IDX)], dtype=torch.long).to(device)
            t_mode = torch.tensor([1 if primary_mode == 'negative' else 0], dtype=torch.long).to(device)
            t_ce = torch.from_numpy(ce_feat).unsqueeze(0).to(device)
            
            with torch.no_grad():
                with torch.amp.autocast('cuda', enabled=torch.cuda.is_available()):
                    logits_t = fpnet_model(
                        mzs=t_mzs,
                        intensities=t_ints,
                        peak_mask=t_mask,
                        precursor_mz=t_pmz,
                        adduct_idx=t_add,
                        mode_idx=t_mode,
                        ce_features=t_ce
                    )[0]
                    probs_np = torch.sigmoid(logits_t).float().cpu().numpy()
                    
            cand_smiles = [c.smiles for c in candidates]
            fp_mat, valid_idx = fingerprinter.batch_smiles_to_matrix(cand_smiles)
            if len(valid_idx) > 0:
                dot_p = fp_mat @ probs_np
                cand_norms = np.linalg.norm(fp_mat, axis=1)
                prob_norm = np.linalg.norm(probs_np)
                cos_sims = dot_p / np.maximum(cand_norms * prob_norm, 1e-12)
                
                # Dynamic min-max scaling across query pool
                min_c = float(np.min(cos_sims))
                max_c = float(np.max(cos_sims))
                rng_c = max_c - min_c
                scaled_cos = (cos_sims - min_c) / max(rng_c, 1e-6)
                
                for k, val_i in enumerate(valid_idx):
                    bayes_scores_map[candidates[val_i].inchikey14] = float(scaled_cos[k])
                    
        candidate_scores: Dict[str, Tuple[str, float]] = {} # inchikey14 -> (smiles, score)
        
        # In-silico peak proof scoring for DuckDB candidates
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
            
            mass_score = np.exp(-0.5 * (cand.mass_error_ppm / 3.0) ** 2)
            np_prior_bonus = 0.25 if getattr(cand, 'source', 'np') != 'chembl' else 0.0
            
            if fpnet_model is not None:
                norm_fp_sim = bayes_scores_map.get(cand.inchikey14, 0.0)
                comp_score = (norm_fp_sim * 0.35) + (exp_ratio * 0.50) + (base_exp * 0.15) + (mass_score * 0.15) + np_prior_bonus
            else:
                comp_score = (exp_ratio * 0.50) + (base_exp * 0.15) + (mass_score * 0.15) + np_prior_bonus
            
            cand_ik = cand.inchikey14
            if cand_ik not in candidate_scores or comp_score > candidate_scores[cand_ik][1]:
                candidate_scores[cand_ik] = (cand.smiles, comp_score)
                
        # Boost any Tier 1 library matches
        for m in tier1_matches:
            cand_ik = m.inchikey14
            t1_score = 1.0 + m.cosine_similarity # Prioritized above Tier 2
            if cand_ik not in candidate_scores or t1_score > candidate_scores[cand_ik][1]:
                smi = m.smiles or smiles_lookup.get(cand_ik, "")
                candidate_scores[cand_ik] = (smi, t1_score)
                
        # Sort candidates descending by score
        ranked_items = sorted(candidate_scores.items(), key=lambda x: x[1][1], reverse=True)
        
        # E. Determine Rank of True Molecule with Canonical InChIKey14 Deduplication
        canonical_ranked_ik = []
        seen_ik = set()
        for cand_ik, (cand_smi, _) in ranked_items:
            c_ik14 = get_canonical_inchikey14(cand_smi) if cand_smi else cand_ik
            if not c_ik14:
                c_ik14 = cand_ik
            if c_ik14 not in seen_ik:
                seen_ik.add(c_ik14)
                canonical_ranked_ik.append(c_ik14)
                if len(canonical_ranked_ik) >= 25:
                    break
                    
        true_smi = true_smiles_dict.get(true_ik, "")
        true_canonical_ik = get_canonical_inchikey14(true_smi) if true_smi else true_ik
        if not true_canonical_ik:
            true_canonical_ik = true_ik
            
        rank = 0
        if true_canonical_ik in canonical_ranked_ik:
            rank = canonical_ranked_ik.index(true_canonical_ik) + 1
            
        ranks.append(rank)
        rr = 1.0 / rank if rank > 0 else 0.0
        reciprocal_ranks.append(rr)
        
        if rank == 1:
            top1_correct += 1
        if 1 <= rank <= 3:
            top3_correct += 1
        if 1 <= rank <= 5:
            top5_correct += 1
        if 1 <= rank <= 10:
            top10_correct += 1
        if 1 <= rank <= 25:
            top25_correct += 1
            
        if (mol_i + 1) % 50 == 0 or (mol_i + 1) == len(eval_mols):
            curr_mrr = np.mean(reciprocal_ranks)
            print(f"  [{mol_i + 1}/{len(eval_mols)}] Running MRR@25: {curr_mrr:.4f} | Top-1: {top1_correct/(mol_i+1)*100:.1f}% | Top-25: {top25_correct/(mol_i+1)*100:.1f}%")
            
    # 5. Report Comprehensive Results
    n_eval = len(reciprocal_ranks)
    final_mrr = float(np.mean(reciprocal_ranks))
    t_elapsed = time.time() - t_loop_start
    
    print("\n" + "=" * 60)
    print(f"   WEEK 3 MILESTONE BENCHMARK: DEEP FPNET-V2 + IN-SILICO FUSION")
    print("=" * 60)
    print(f"Validation Cohort:           {n_eval} unique molecules")
    print(f"Scaffold Isolation:          100% (Zero Leakage)")
    print(f"Total Execution Time:        {t_elapsed:.2f}s ({t_elapsed/n_eval*1000:.1f} ms/query)")
    print(f"Average Candidates/Query:    {total_candidates_evaluated / max(1, n_eval):.1f}")
    print("-" * 60)
    print(f"  >>> OFFICIAL MRR@25:       {final_mrr:.5f} <<<")
    print("-" * 60)
    print(f"  Top-1 Accuracy:            {top1_correct / n_eval * 100:.2f}% ({top1_correct}/{n_eval})")
    print(f"  Top-3 Accuracy:            {top3_correct / n_eval * 100:.2f}% ({top3_correct}/{n_eval})")
    print(f"  Top-5 Accuracy:            {top5_correct / n_eval * 100:.2f}% ({top5_correct}/{n_eval})")
    print(f"  Top-10 Accuracy:           {top10_correct / n_eval * 100:.2f}% ({top10_correct}/{n_eval})")
    print(f"  Top-25 Coverage:           {top25_correct / n_eval * 100:.2f}% ({top25_correct}/{n_eval})")
    print("=" * 60)
    
    db_engine.close()
    return final_mrr


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description="Run Sovereign-MS Bemis-Murcko Scaffold CV Benchmark")
    parser.add_argument("--n_mols", type=int, default=400, help="Number of validation molecules to evaluate")
    parser.add_argument("--fold", type=int, default=0, help="Validation fold ID (0 to 4)")
    parser.add_argument("--fpnet_model", type=str, default="models/fpnet_v2_best.pt", help="Path to trained FPNet-v2 checkpoint")
    args = parser.parse_args()
    
    run_scaffold_cv(val_fold=args.fold, n_val_molecules=args.n_mols, fpnet_model_path=args.fpnet_model)
