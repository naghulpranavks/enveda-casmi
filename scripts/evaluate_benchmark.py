"""
AlphaMS Evaluation Suite: Benchmark Any Model / Re-Ranker on Frozen Fold 0 Pool.
Calculates unbiased Top-1, Top-5, Top-10, Top-20 Accuracy and Mean Reciprocal Rank (MRR).
"""

import os
import sys
import time
import argparse
from typing import Dict, List, Tuple, Optional
import numpy as np
import polars as pl
import torch
import torch.nn.functional as F
from rdkit import Chem, RDLogger
from rdkit.Chem import rdFingerprintGenerator
RDLogger.DisableLog('rdApp.*')

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from src.models.kineticspec import KineticSpec
from src.models.reactiontree import ReactionTreeNet
from src.models.fpnet import FPNetV2


class FastFingerprinter:
    def __init__(self):
        self.m2_gen = rdFingerprintGenerator.GetMorganGenerator(radius=2, fpSize=2048)
        self.m3_gen = rdFingerprintGenerator.GetMorganGenerator(radius=3, fpSize=2048)
        self.rk_gen = rdFingerprintGenerator.GetRDKitFPGenerator(fpSize=2048, maxPath=7)
        self.tt_gen = rdFingerprintGenerator.GetTopologicalTorsionGenerator(fpSize=2048)

    def smiles_to_8192b(self, smiles: str) -> np.ndarray:
        if not smiles:
            return np.zeros(8192, dtype=np.float32)
        try:
            mol = Chem.MolFromSmiles(smiles)
            if mol is None:
                return np.zeros(8192, dtype=np.float32)
            fp_m2 = self.m2_gen.GetFingerprintAsNumPy(mol)
            fp_m3 = self.m3_gen.GetFingerprintAsNumPy(mol)
            fp_rk = self.rk_gen.GetFingerprintAsNumPy(mol)
            fp_tt = self.tt_gen.GetFingerprintAsNumPy(mol)
            return np.concatenate([fp_m2, fp_m3, fp_rk, fp_tt]).astype(np.float32)
        except Exception:
            return np.zeros(8192, dtype=np.float32)


def evaluate_benchmark(
    checkpoint_path: Optional[str] = None,
    pool_path: str = "data/processed/val_fold0_benchmark_pool.parquet",
    mzs_path: str = "data/processed/cache_mzs.npy",
    ints_path: str = "data/processed/cache_intensities.npy",
    meta_path: str = "data/processed/cache_metadata.parquet",
    max_queries: Optional[int] = None
):
    print("=" * 80)
    print("   ALPHAMS: OFFICIAL VALIDATION BENCHMARK EVALUATION (FOLD 0)")
    print("=" * 80)
    t0 = time.time()
    
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    print(f"Device: {device} ({torch.cuda.get_device_name(0) if torch.cuda.is_available() else 'CPU'})")
    
    # 1. Load Frozen Benchmark Dataset
    print(f"Loading benchmark pool from {pool_path}...")
    df_pool = pl.read_parquet(pool_path)
    if max_queries and max_queries < len(df_pool):
        df_pool = df_pool.head(max_queries)
    n_queries = len(df_pool)
    print(f"Loaded {n_queries:,} validation benchmark queries.")
    
    # Load spectral cache
    mzs_cache = np.load(mzs_path, mmap_mode='r')
    ints_cache = np.load(ints_path, mmap_mode='r')
    df_meta = pl.read_parquet(meta_path)
    
    # 2. Load Model Checkpoint(s) (if provided)
    models = []
    fingerprinter = FastFingerprinter()
    n_adduct = 128
    
    if checkpoint_path:
        paths = [p.strip() for p in checkpoint_path.split(',') if os.path.exists(p.strip())]
        for p in paths:
            print(f"Loading model checkpoint from {p}...")
            ckpt = torch.load(p, map_location=device, weights_only=False)
            state_dict = ckpt['model_state_dict']
            d_model = ckpt.get('d_model', 512)
            num_layers = ckpt.get('num_layers', 8)
            n_adduct = state_dict['adduct_embed.weight'].shape[0] if 'adduct_embed.weight' in state_dict else 128
            
            if 'edge_embedder.vocab_masses' in state_dict or 'd_edge' in ckpt:
                m = ReactionTreeNet(
                    d_model=ckpt.get('d_model', 384),
                    num_layers=ckpt.get('num_layers', 6),
                    nhead=ckpt.get('nhead', 6),
                    d_edge=ckpt.get('d_edge', 64),
                    num_fingerprint_bits=8192,
                    num_formula_elements=9
                ).to(device)
            elif 'head.4.weight' in state_dict:
                m = FPNetV2(
                    d_model=d_model,
                    num_layers=num_layers,
                    num_fingerprint_bits=8192,
                    num_adduct_types=n_adduct
                ).to(device)
            else:
                m = KineticSpec(
                    d_model=d_model,
                    num_layers=num_layers,
                    dim_feedforward=ckpt.get('dim_feedforward', 2048),
                    num_fingerprint_bits=8192,
                    num_adduct_types=n_adduct
                ).to(device)
                
            m.load_state_dict(state_dict)
            m.eval()
            models.append(m)
            print(f"  Loaded {m.__class__.__name__} successfully.")
            
        if len(models) == 0:
            print("No valid checkpoints found. Running baseline ranking (mass error only)...")
        elif len(models) > 1:
            print(f">>> Active Ensemble: {len(models)} models ({[m.__class__.__name__ for m in models]}) <<<")
    else:
        print("No model checkpoint provided. Running baseline ranking (mass error only)...")
        
    # 3. Evaluate Queries
    ranks = []
    reciprocal_ranks = []
    top1 = 0
    top5 = 0
    top10 = 0
    top20 = 0
    
    print(f"\nEvaluating {n_queries} queries...")
    for q_i, row in enumerate(df_pool.iter_rows(named=True)):
        q_id = row['query_id']
        true_ik = row['true_inchikey14']
        exact_mass = row['neutral_mass']
        spec_indices = row['spectrum_indices']
        cand_smiles = row['candidate_smiles']
        cand_iks = row['candidate_inchikey14']
        n_cands = len(cand_iks)
        
        # Predict fingerprint if models are loaded
        pred_fp = None
        if len(models) > 0 and len(spec_indices) > 0:
            # Load first spectrum
            s_idx = spec_indices[0]
            s_mzs = torch.from_numpy(mzs_cache[s_idx]).unsqueeze(0).to(device)
            s_ints = torch.from_numpy(ints_cache[s_idx]).unsqueeze(0).to(device)
            
            s_meta = df_meta.row(s_idx, named=True)
            s_mask = torch.from_numpy(np.arange(128) >= s_meta['num_peaks']).unsqueeze(0).to(device)
            s_pmz = torch.tensor([[s_meta['precursor_mz']]], dtype=torch.float32).to(device)
            s_add = torch.tensor([min(int(s_meta['adduct_idx']), n_adduct - 1)], dtype=torch.long).to(device)
            s_mode = torch.tensor([s_meta['mode_idx']], dtype=torch.long).to(device)
            ce_arr = np.array([s_meta['ce_mean'], s_meta['ce_min'], s_meta['ce_max']], dtype=np.float32) / 100.0
            s_ce = torch.from_numpy(ce_arr).unsqueeze(0).to(device)
            
            fp_preds = []
            for m in models:
                with torch.no_grad():
                    with torch.amp.autocast('cuda', enabled=torch.cuda.is_available()):
                        if isinstance(m, (KineticSpec, ReactionTreeNet)):
                            fp_logits, _, _ = m(s_mzs, s_ints, s_mask, s_pmz, s_add, s_mode, s_ce)
                        else:
                            fp_logits = m(s_mzs, s_ints, s_mask, s_pmz, s_add, s_mode, s_ce)
                    prob = torch.sigmoid(fp_logits).squeeze(0).cpu().numpy()
                    fp_preds.append(prob)
            pred_fp = np.mean(fp_preds, axis=0)
                
        # Score each candidate
        cand_scores = []
        for c_i, smi in enumerate(cand_smiles):
            score = 0.0
            if pred_fp is not None:
                # Compute Morgan fingerprint for candidate
                cand_fp = fingerprinter.smiles_to_8192b(smi)
                p_norm = np.linalg.norm(pred_fp)
                c_norm = np.linalg.norm(cand_fp)
                if p_norm > 0 and c_norm > 0:
                    cos_sim = float(np.dot(pred_fp, cand_fp) / (p_norm * c_norm))
                    score += cos_sim
            else:
                # Baseline: random / mass order
                score = -c_i
            cand_scores.append(score)
            
        # Rank candidates descending by score
        ranked_indices = np.argsort(-np.array(cand_scores))
        ranked_iks = [cand_iks[i] for i in ranked_indices]
        
        # Find 1-based rank of true candidate
        rank = (ranked_iks.index(true_ik) + 1) if true_ik in ranked_iks else n_cands
        ranks.append(rank)
        rr = 1.0 / rank
        reciprocal_ranks.append(rr)
        
        if rank == 1:
            top1 += 1
        if rank <= 5:
            top5 += 1
        if rank <= 10:
            top10 += 1
        if rank <= 20:
            top20 += 1
            
        if (q_i + 1) % 100 == 0:
            cur_mrr = np.mean(reciprocal_ranks)
            print(f"  Processed {q_i + 1:3d}/{n_queries} | Interim MRR: {cur_mrr:.4f} | Top-1: {top1/(q_i+1)*100:.1f}%")
            
    # Final Metrics
    mrr = float(np.mean(reciprocal_ranks))
    t1_pct = (top1 / n_queries) * 100.0
    t5_pct = (top5 / n_queries) * 100.0
    t10_pct = (top10 / n_queries) * 100.0
    t20_pct = (top20 / n_queries) * 100.0
    
    elapsed = time.time() - t0
    print("\n" + "=" * 80)
    print("   OFFICIAL BENCHMARK RESULTS (FOLD 0 SCAFFOLD ISOLATION)")
    print("=" * 80)
    print(f"Queries Evaluated: {n_queries}")
    print(f"Evaluation Time:   {elapsed:.2f}s ({n_queries/elapsed:.1f} queries/sec)")
    print(f"--------------------------------------------------------------------------------")
    print(f"  Mean Reciprocal Rank (MRR):  {mrr:.4f}")
    print(f"  Top-1  Accuracy:              {t1_pct:5.2f}% ({top1}/{n_queries})")
    print(f"  Top-5  Accuracy:              {t5_pct:5.2f}% ({top5}/{n_queries})")
    print(f"  Top-10 Accuracy:              {t10_pct:5.2f}% ({top10}/{n_queries})")
    print(f"  Top-20 Accuracy:              {t20_pct:5.2f}% ({top20}/{n_queries})")
    print("=" * 80)
    return mrr, t1_pct, t5_pct, t20_pct


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description="AlphaMS Benchmark Evaluation Suite")
    parser.add_argument("--checkpoint", type=str, default=None, help="Path to model checkpoint (.pt)")
    parser.add_argument("--queries", type=int, default=None, help="Max queries to evaluate (default all 500)")
    args = parser.parse_args()
    
    evaluate_benchmark(checkpoint_path=args.checkpoint, max_queries=args.queries)
