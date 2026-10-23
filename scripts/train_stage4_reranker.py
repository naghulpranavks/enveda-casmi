"""
AlphaMS Stage 4: LightGBM Championship LambdaRank Multi-Engine Re-Ranker.
Fuses orthogonal representations from all 3 sovereign engines:
  1. Engine 1: KineticSpec Multi-Energy Transformer (broad continuous 8,192-bit retrieval)
  2. Engine 2: ReactionTree-Net Relational Graph Transformer (188 chemical leaving groups DAG)
  3. Engine 3: Neural-CFM In-Silico Forward Simulator (2,048-bin continuous mirror match)
  + Multi-scale chemical & physical priors (exact mass error, formula Chebyshev, Lipinski descriptors)

Trained with group-aware LambdaRank cross-validation on the 500-query frozen Fold 0 benchmark pool.
"""

import os
import sys
import time
import pickle
import random
from typing import Dict, List, Tuple, Optional
import numpy as np
import polars as pl
import torch
import torch.nn.functional as F
import lightgbm as lgb
from sklearn.model_selection import GroupKFold
from rdkit import Chem, RDLogger
from rdkit.Chem import Descriptors, rdMolDescriptors, rdFingerprintGenerator

RDLogger.DisableLog('rdApp.*')

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from src.models.kineticspec import KineticSpec
from src.models.reactiontree import ReactionTreeNet
from src.models.neural_cfm import NeuralCFM, extract_atom_features, extract_bond_features

ELEMENTS = ['C', 'H', 'N', 'O', 'S', 'P', 'Cl', 'Br', 'F']
ELEM_TO_IDX = {e: i for i, e in enumerate(ELEMENTS)}


class ChemicalFeatureExtractor:
    """Precomputes and caches candidate fingerprints, elemental formulas, and 2D graphs."""
    def __init__(self):
        self.m2_gen = rdFingerprintGenerator.GetMorganGenerator(radius=2, fpSize=2048)
        self.m3_gen = rdFingerprintGenerator.GetMorganGenerator(radius=3, fpSize=2048)
        self.rk_gen = rdFingerprintGenerator.GetRDKitFPGenerator(fpSize=2048, maxPath=7)
        self.tt_gen = rdFingerprintGenerator.GetTopologicalTorsionGenerator(fpSize=2048)
        self.cache = {}

    def extract(self, smiles: str) -> Dict:
        if smiles in self.cache:
            return self.cache[smiles]
            
        mol = Chem.MolFromSmiles(smiles) if smiles else None
        if mol is None:
            res = {
                'fp': np.zeros(8192, dtype=np.float32),
                'formula': np.zeros(9, dtype=np.float32),
                'mass': 0.0,
                'heavy_atoms': 0,
                'rings': 0,
                'rot_bonds': 0,
                'hbd': 0,
                'hba': 0,
                'tpsa': 0.0,
                'logp': 0.0,
                'atom_feats': np.zeros((1, 38), dtype=np.float32),
                'bond_feats': np.zeros((0, 12), dtype=np.float32),
                'src_nodes': np.zeros((0,), dtype=np.int64),
                'dst_nodes': np.zeros((0,), dtype=np.int64),
                'n_atoms': 1
            }
            self.cache[smiles] = res
            return res

        # 1. Fingerprint (8,192 bits)
        fp_m2 = self.m2_gen.GetFingerprintAsNumPy(mol)
        fp_m3 = self.m3_gen.GetFingerprintAsNumPy(mol)
        fp_rk = self.rk_gen.GetFingerprintAsNumPy(mol)
        fp_tt = self.tt_gen.GetFingerprintAsNumPy(mol)
        fp = np.concatenate([fp_m2, fp_m3, fp_rk, fp_tt]).astype(np.float32)

        # 2. Formula (9 elements)
        f_counts = np.zeros(9, dtype=np.float32)
        mol_h = Chem.AddHs(mol)
        for a in mol_h.GetAtoms():
            idx = ELEM_TO_IDX.get(a.GetSymbol())
            if idx is not None:
                f_counts[idx] += 1

        # 3. Descriptors
        mass = float(Descriptors.ExactMolWt(mol))
        heavy_atoms = int(mol.GetNumHeavyAtoms())
        rings = int(rdMolDescriptors.CalcNumRings(mol))
        rot_bonds = int(rdMolDescriptors.CalcNumRotatableBonds(mol))
        hbd = int(rdMolDescriptors.CalcNumHBD(mol))
        hba = int(rdMolDescriptors.CalcNumHBA(mol))
        tpsa = float(rdMolDescriptors.CalcTPSA(mol))
        logp = float(Descriptors.MolLogP(mol))

        # 4. 2D Graph Features for NeuralCFM
        atom_feats = [extract_atom_features(a) for a in mol.GetAtoms()]
        bond_feats = []
        srcs = []
        dsts = []
        for b in mol.GetBonds():
            bf = extract_bond_features(b)
            u = b.GetBeginAtomIdx()
            v = b.GetEndAtomIdx()
            bond_feats.append(bf)
            srcs.append(u)
            dsts.append(v)
            bond_feats.append(bf)
            srcs.append(v)
            dsts.append(u)

        af_arr = np.array(atom_feats, dtype=np.float32) if len(atom_feats) > 0 else np.zeros((1, 38), dtype=np.float32)
        bf_arr = np.array(bond_feats, dtype=np.float32) if len(bond_feats) > 0 else np.zeros((0, 12), dtype=np.float32)
        src_arr = np.array(srcs, dtype=np.int64) if len(srcs) > 0 else np.zeros((0,), dtype=np.int64)
        dst_arr = np.array(dsts, dtype=np.int64) if len(dsts) > 0 else np.zeros((0,), dtype=np.int64)

        res = {
            'fp': fp,
            'formula': f_counts,
            'mass': mass,
            'heavy_atoms': heavy_atoms,
            'rings': rings,
            'rot_bonds': rot_bonds,
            'hbd': hbd,
            'hba': hba,
            'tpsa': tpsa,
            'logp': logp,
            'atom_feats': af_arr,
            'bond_feats': bf_arr,
            'src_nodes': src_arr,
            'dst_nodes': dst_arr,
            'n_atoms': len(af_arr)
        }
        self.cache[smiles] = res
        return res


def build_stage4_reranker(
    pool_path: str = "data/processed/val_fold0_benchmark_pool.parquet",
    mzs_path: str = "data/processed/cache_mzs.npy",
    ints_path: str = "data/processed/cache_intensities.npy",
    meta_path: str = "data/processed/cache_metadata.parquet",
    eng1_ckpt: str = "models/kineticspec_best.pt",
    eng2_ckpt: str = "models/reactiontree_best.pt",
    eng3_ckpt: str = "models/neural_cfm_best.pt",
    output_model_path: str = "models/stage4_reranker_lightgbm.pkl",
    max_queries: Optional[int] = None
):
    print("=" * 85)
    print("   ALPHAMS: STAGE 4 MULTI-ENGINE LIGHTGBM RE-RANKER PIPELINE")
    print("=" * 85)
    t0 = time.time()
    device = torch.device('cuda' if torch.cuda.is_available() else 'cpu')
    print(f"Device: {device} ({torch.cuda.get_device_name(0) if torch.cuda.is_available() else 'CPU'})")

    # 1. Load Validation Benchmark Pool
    print(f"\n--- 1. Loading Benchmark Pool ---")
    df_pool = pl.read_parquet(pool_path)
    if max_queries and max_queries < len(df_pool):
        df_pool = df_pool.head(max_queries)
    n_queries = len(df_pool)
    print(f"Loaded {n_queries} validation benchmark queries from {pool_path}.")

    mzs_cache = np.load(mzs_path, mmap_mode='r')
    ints_cache = np.load(ints_path, mmap_mode='r')
    df_meta = pl.read_parquet(meta_path)

    # 2. Load All 3 Sovereign Engines
    print(f"\n--- 2. Loading Sovereign Models ---")
    # Engine 1: KineticSpec
    print(f"Loading Engine 1 (KineticSpec) from {eng1_ckpt}...")
    ckpt1 = torch.load(eng1_ckpt, map_location=device, weights_only=False)
    m1 = KineticSpec(
        d_model=ckpt1.get('d_model', 512),
        num_layers=ckpt1.get('num_layers', 8),
        dim_feedforward=ckpt1.get('dim_feedforward', 2048),
        num_fingerprint_bits=8192,
        num_adduct_types=128
    ).to(device)
    m1.load_state_dict(ckpt1['model_state_dict'])
    m1.eval()

    # Engine 2: ReactionTree-Net
    print(f"Loading Engine 2 (ReactionTree-Net) from {eng2_ckpt}...")
    ckpt2 = torch.load(eng2_ckpt, map_location=device, weights_only=False)
    m2 = ReactionTreeNet(
        d_model=ckpt2.get('d_model', 384),
        num_layers=ckpt2.get('num_layers', 6),
        nhead=ckpt2.get('nhead', 6),
        d_edge=ckpt2.get('d_edge', 64),
        num_fingerprint_bits=8192,
        num_formula_elements=9
    ).to(device)
    m2.load_state_dict(ckpt2['model_state_dict'])
    m2.eval()

    # Engine 3: Neural-CFM
    print(f"Loading Engine 3 (Neural-CFM) from {eng3_ckpt}...")
    ckpt3 = torch.load(eng3_ckpt, map_location=device, weights_only=False)
    m3 = NeuralCFM(
        d_atom_in=38,
        d_bond_in=12,
        d_hidden=128,
        num_gnn_layers=4,
        num_fingerprint_bits=8192,
        num_formula_elements=9,
        num_spectrum_bins=2048
    ).to(device)
    m3.load_state_dict(ckpt3['model_state_dict'])
    m3.eval()

    print("All 3 Sovereign Engines loaded into GPU VRAM successfully!")

    # 3. Precompute Candidate Chemical Features
    print(f"\n--- 3. Extracting Candidate Chemical Features ---")
    extractor = ChemicalFeatureExtractor()
    cand_count = 0
    t_ext0 = time.time()
    for row in df_pool.iter_rows(named=True):
        for smi in row['candidate_smiles']:
            extractor.extract(smi)
            cand_count += 1
    print(f"Cached chemical features for {len(extractor.cache):,} unique molecules ({cand_count:,} total instances) in {time.time()-t_ext0:.1f}s.")

    # 4. Extract Multi-Engine Features Across All Queries
    print(f"\n--- 4. Extracting Multi-Engine Cross-Channel Features ---")
    all_rows = []
    groups = []
    q_labels = []

    t_feat0 = time.time()
    for q_i, row in enumerate(df_pool.iter_rows(named=True)):
        q_id = row['query_id']
        spec_indices = row['spectrum_indices']
        cand_smiles = row['candidate_smiles']
        cand_iks = row['candidate_inchikey14']
        true_cand_idx = row['true_cand_idx']
        n_cands = len(cand_smiles)

        if len(spec_indices) == 0:
            continue

        s_idx = spec_indices[0]
        s_meta = df_meta.row(s_idx, named=True)

        s_mzs = torch.from_numpy(mzs_cache[s_idx]).unsqueeze(0).to(device)
        s_ints = torch.from_numpy(ints_cache[s_idx]).unsqueeze(0).to(device)
        s_mask = torch.from_numpy(np.arange(128) >= s_meta['num_peaks']).unsqueeze(0).to(device)
        s_pmz = torch.tensor([[s_meta['precursor_mz']]], dtype=torch.float32).to(device)
        s_add = torch.tensor([min(int(s_meta['adduct_idx']), 127)], dtype=torch.long).to(device)
        s_mode = torch.tensor([s_meta['mode_idx']], dtype=torch.long).to(device)
        ce_arr = np.array([s_meta['ce_mean'], s_meta['ce_min'], s_meta['ce_max']], dtype=np.float32) / 100.0
        s_ce = torch.from_numpy(ce_arr).unsqueeze(0).to(device)

        # 4A. Run Reverse Predictors (Engine 1 & Engine 2)
        with torch.no_grad():
            with torch.amp.autocast('cuda', enabled=(device.type == 'cuda')):
                fp_l1, form1, _ = m1(s_mzs, s_ints, s_mask, s_pmz, s_add, s_mode, s_ce)
                fp_l2, form2, _ = m2(s_mzs, s_ints, s_mask, s_pmz, s_add, s_mode, s_ce)

            prob1 = torch.sigmoid(fp_l1).squeeze(0).cpu().numpy()
            pred_f1 = form1.squeeze(0).cpu().numpy()

            prob2 = torch.sigmoid(fp_l2).squeeze(0).cpu().numpy()
            pred_f2 = form2.squeeze(0).cpu().numpy()

        norm_p1 = np.linalg.norm(prob1) + 1e-8
        sum_p1 = np.sum(prob1) + 1e-8
        norm_p2 = np.linalg.norm(prob2) + 1e-8
        sum_p2 = np.sum(prob2) + 1e-8

        # 4B. True Observed Spectrum binned to 2,048 bins
        bin_idx = torch.clamp(((s_mzs - 10.0) / 0.5).long(), 0, 2047)
        true_spec_2048 = torch.zeros((1, 2048), dtype=torch.float32, device=device)
        true_spec_2048.scatter_add_(1, bin_idx, s_ints)
        true_spec_2048 = F.normalize(true_spec_2048, p=2, dim=-1)
        true_spec_np = true_spec_2048.squeeze(0).cpu().numpy()
        true_base_bin = int(np.argmax(true_spec_np))

        # 4C. Batch Engine 3 (Neural-CFM) Forward Simulations for All Candidates
        cand_atom_feats = []
        cand_bond_feats = []
        cand_src = []
        cand_dst = []
        mol_ptr = [0]
        curr_offset = 0

        c_fps_list = []
        c_formulas_list = []
        cand_data_list = []

        for smi in cand_smiles:
            cdata = extractor.extract(smi)
            cand_data_list.append(cdata)
            c_fps_list.append(cdata['fp'])
            c_formulas_list.append(cdata['formula'])

            n_a = cdata['n_atoms']
            cand_atom_feats.append(cdata['atom_feats'])
            if len(cdata['bond_feats']) > 0:
                cand_bond_feats.append(cdata['bond_feats'])
                cand_src.append(cdata['src_nodes'] + curr_offset)
                cand_dst.append(cdata['dst_nodes'] + curr_offset)
            curr_offset += n_a
            mol_ptr.append(curr_offset)

        batch_af = torch.from_numpy(np.concatenate(cand_atom_feats, axis=0)).to(device)
        if len(cand_bond_feats) > 0:
            batch_bf = torch.from_numpy(np.concatenate(cand_bond_feats, axis=0)).to(device)
            batch_src = torch.from_numpy(np.concatenate(cand_src, axis=0)).to(device)
            batch_dst = torch.from_numpy(np.concatenate(cand_dst, axis=0)).to(device)
        else:
            batch_bf = torch.zeros((0, 12), dtype=torch.float32, device=device)
            batch_src = torch.zeros((0,), dtype=torch.long, device=device)
            batch_dst = torch.zeros((0,), dtype=torch.long, device=device)

        batch_ptr = torch.tensor(mol_ptr, dtype=torch.long, device=device)
        batch_fps = torch.from_numpy(np.array(c_fps_list, dtype=np.float32)).to(device)
        batch_forms = torch.from_numpy(np.array(c_formulas_list, dtype=np.float32)).to(device)
        batch_ce = s_ce.repeat(n_cands, 1)
        batch_add = s_add.repeat(n_cands)
        batch_mode = s_mode.repeat(n_cands)

        with torch.no_grad():
            with torch.amp.autocast('cuda', enabled=(device.type == 'cuda')):
                sim_spectra, _ = m3(
                    atom_feats=batch_af,
                    bond_feats=batch_bf,
                    src_nodes=batch_src,
                    dst_nodes=batch_dst,
                    mol_ptr=batch_ptr,
                    target_fps=batch_fps,
                    target_formulas=batch_forms,
                    ce_features=batch_ce,
                    adduct_idx=batch_add,
                    mode_idx=batch_mode
                ) # (n_cands, 2048)

        sim_spectra_np = sim_spectra.cpu().numpy()

        # 4D. Compute Raw Candidate Scores
        q_feats = []
        raw_e1_cos = []
        raw_e2_cos = []
        raw_e3_cos = []
        raw_ens_cos = []

        for c_i, cdata in enumerate(cand_data_list):
            c_fp = cdata['fp']
            c_form = cdata['formula']
            norm_c = np.linalg.norm(c_fp) + 1e-8
            sum_c = np.sum(c_fp) + 1e-8

            dot1 = np.dot(prob1, c_fp)
            cos1 = dot1 / (norm_p1 * norm_c)
            dice1 = (2.0 * dot1) / (sum_p1 + sum_c)
            tan1 = dot1 / (sum_p1 + sum_c - dot1 + 1e-8)
            f_mae1 = float(np.mean(np.abs(pred_f1 - c_form)))
            f_max1 = float(np.max(np.abs(pred_f1 - c_form)))

            dot2 = np.dot(prob2, c_fp)
            cos2 = dot2 / (norm_p2 * norm_c)
            dice2 = (2.0 * dot2) / (sum_p2 + sum_c)
            tan2 = dot2 / (sum_p2 + sum_c - dot2 + 1e-8)
            f_mae2 = float(np.mean(np.abs(pred_f2 - c_form)))
            f_max2 = float(np.max(np.abs(pred_f2 - c_form)))

            cos_ens = 0.5 * cos1 + 0.5 * cos2
            dice_ens = 0.5 * dice1 + 0.5 * dice2
            f_mae_ens = 0.5 * f_mae1 + 0.5 * f_mae2

            # Engine 3 simulated spectrum mirror match
            sim_spec = sim_spectra_np[c_i]
            sim_cos = float(np.dot(sim_spec, true_spec_np))
            sim_huber = float(np.mean(np.abs(sim_spec - true_spec_np)))
            sim_base = 1.0 if int(np.argmax(sim_spec)) == true_base_bin else 0.0
            sim_exp = float(np.sum(true_spec_np[sim_spec > 0.02]))

            # Mass error
            prec_mz = float(s_meta['precursor_mz'])
            ppm_diff = abs(prec_mz - cdata['mass']) / (prec_mz + 1e-5) * 1e6

            raw_e1_cos.append(cos1)
            raw_e2_cos.append(cos2)
            raw_e3_cos.append(sim_cos)
            raw_ens_cos.append(cos_ens)

            # Soft Formula Consistency Features
            f_diffs = np.abs(pred_f2 - c_form)
            f_chebyshev = float(np.max(f_diffs))
            f_l1 = float(np.sum(f_diffs))
            f_exact = 1.0 if np.all(np.abs(np.round(pred_f2) - c_form) == 0) else 0.0
            
            # Heteroatom ratio difference: (N+O+S+P)/(C+H)
            het_cand = (c_form[2] + c_form[3] + c_form[4] + c_form[5]) / (c_form[0] + c_form[1] + 1e-4)
            het_pred = (pred_f2[2] + pred_f2[3] + pred_f2[4] + pred_f2[5]) / (pred_f2[0] + pred_f2[1] + 1e-4)
            het_diff = float(abs(het_cand - het_pred))
            
            # Continuous Soft Gating Penalty
            f_soft_gate = float(np.exp(-0.5 * f_chebyshev))

            feat_vec = [
                cos1, dice1, tan1, f_mae1, f_max1,
                cos2, dice2, tan2, f_mae2, f_max2,
                cos_ens, dice_ens, f_mae_ens,
                sim_cos, sim_huber, sim_base, sim_exp,
                cos1 - sim_cos,
                ppm_diff,
                cdata['mass'], cdata['heavy_atoms'], cdata['rings'],
                cdata['rot_bonds'], cdata['hbd'], cdata['hba'],
                cdata['tpsa'], cdata['logp'],
                f_chebyshev, f_l1, f_exact, het_diff, f_soft_gate
            ]
            q_feats.append(feat_vec)

        # 4E. Add Intra-Query Relative Ranks
        order1 = np.argsort(-np.array(raw_e1_cos)).argsort()
        order2 = np.argsort(-np.array(raw_e2_cos)).argsort()
        order3 = np.argsort(-np.array(raw_e3_cos)).argsort()
        order_ens = np.argsort(-np.array(raw_ens_cos)).argsort()

        for c_i in range(n_cands):
            row_feat = q_feats[c_i] + [
                float(order1[c_i]),
                float(order2[c_i]),
                float(order3[c_i]),
                float(order_ens[c_i])
            ]
            all_rows.append(row_feat)
            q_labels.append(1 if c_i == true_cand_idx else 0)

        groups.append(n_cands)

        if (q_i + 1) % 100 == 0 or (q_i + 1) == n_queries:
            elapsed = time.time() - t_feat0
            print(f"  Processed {q_i + 1:3d}/{n_queries:3d} queries | Elapsed: {elapsed:.1f}s | Rate: {(q_i + 1)/elapsed:.1f} q/s")

    X = np.array(all_rows, dtype=np.float32)
    y = np.array(q_labels, dtype=np.int32)
    group_arr = np.array(groups, dtype=np.int32)

    print(f"\nFeature matrix constructed: {X.shape[0]:,} candidate rows x {X.shape[1]} features across {len(group_arr):,} queries.")
    print(f"Positive ground-truth instances: {int(y.sum()):,} / {len(y):,} ({y.mean()*100:.2f}%)")

    # 5. Dual-Objective Group 5-Fold Cross Validation Evaluation
    print(f"\n--- 5. Training Dual-Objective Meta-Ranker (LambdaRank + Calibrated Classifier) ---")
    gkf = GroupKFold(n_splits=5)
    
    query_ids = []
    for q_idx, g_size in enumerate(group_arr):
        query_ids.extend([q_idx] * g_size)
    query_ids = np.array(query_ids)

    oof_rank_scores = np.zeros(len(y), dtype=np.float32)
    oof_clf_probs = np.zeros(len(y), dtype=np.float32)

    feature_names = [
        "eng1_cos", "eng1_dice", "eng1_tan", "eng1_f_mae", "eng1_f_max",
        "eng2_cos", "eng2_dice", "eng2_tan", "eng2_f_mae", "eng2_f_max",
        "ens_cos", "ens_dice", "ens_f_mae",
        "eng3_sim_cos", "eng3_sim_huber", "eng3_sim_base", "eng3_sim_exp",
        "cos_diff_1_3",
        "ppm_diff", "cand_mass", "heavy_atoms", "rings", "rot_bonds", "hbd", "hba", "tpsa", "logp",
        "f_chebyshev", "f_l1", "f_exact", "het_diff", "f_soft_gate",
        "rank_eng1", "rank_eng2", "rank_eng3", "rank_ens"
    ]

    for fold, (train_idx, val_idx) in enumerate(gkf.split(X, y, groups=query_ids), 1):
        X_train, y_train = X[train_idx], y[train_idx]
        X_val, y_val = X[val_idx], y[val_idx]
        
        _, train_group_counts = np.unique(query_ids[train_idx], return_counts=True)
        _, val_group_counts = np.unique(query_ids[val_idx], return_counts=True)

        # Model A: Listwise LambdaRank
        ranker = lgb.LGBMRanker(
            objective='lambdarank',
            metric='map',
            n_estimators=300,
            learning_rate=0.05,
            num_leaves=31,
            min_child_samples=20,
            subsample=0.8,
            colsample_bytree=0.8,
            random_state=42 + fold,
            importance_type='gain'
        )
        ranker.fit(
            X_train, y_train,
            group=train_group_counts,
            eval_set=[(X_val, y_val)],
            eval_group=[val_group_counts],
            callbacks=[lgb.early_stopping(stopping_rounds=30, verbose=False)]
        )
        oof_rank_scores[val_idx] = ranker.predict(X_val)

        # Model B: Binary Calibrated Classifier with Class Imbalance Weighting
        classifier = lgb.LGBMClassifier(
            objective='binary',
            n_estimators=300,
            learning_rate=0.05,
            num_leaves=31,
            min_child_samples=20,
            subsample=0.8,
            colsample_bytree=0.8,
            scale_pos_weight=25.0,
            random_state=42 + fold,
            importance_type='gain'
        )
        classifier.fit(
            X_train, y_train,
            eval_set=[(X_val, y_val)],
            callbacks=[lgb.early_stopping(stopping_rounds=30, verbose=False)]
        )
        oof_clf_probs[val_idx] = classifier.predict_proba(X_val)[:, 1]

    # 6. Out-of-Fold Grid Search for Optimal Blending Exponent (Gamma)
    print(f"\n--- 6. Tuning Dual-Objective Blending Exponent (Gamma) ---")
    def score_oof(gamma_val):
        reciprocal_ranks = []
        top1, top5, top10, top20, top25 = 0, 0, 0, 0, 0
        curr = 0
        for g_size in group_arr:
            q_r = oof_rank_scores[curr:curr + g_size]
            q_p = oof_clf_probs[curr:curr + g_size]
            q_y = y[curr:curr + g_size]
            
            # Min-Max normalize ranker scores per query
            r_span = q_r.max() - q_r.min()
            q_r_norm = (q_r - q_r.min()) / (r_span + 1e-6) + 0.1
            q_blend = q_r_norm * ((q_p + 1e-5) ** gamma_val)
            
            true_pos = np.where(q_y == 1)[0]
            if len(true_pos) > 0:
                target_idx = true_pos[0]
                ranked = np.argsort(-q_blend)
                rank = int(np.where(ranked == target_idx)[0][0]) + 1
                reciprocal_ranks.append(1.0 / rank)
                if rank == 1: top1 += 1
                if rank <= 5: top5 += 1
                if rank <= 10: top10 += 1
                if rank <= 20: top20 += 1
                if rank <= 25: top25 += 1
            else:
                reciprocal_ranks.append(0.0)
            curr += g_size
            
        n_q = len(group_arr)
        return float(np.mean(reciprocal_ranks)), top1/n_q*100, top5/n_q*100, top10/n_q*100, top20/n_q*100, top25/n_q*100

    gamma_candidates = [0.0, 0.1, 0.25, 0.5, 0.75, 1.0]
    best_gamma = 0.0
    best_mrr = -1.0
    best_stats = None

    print(f"{'Gamma':<8} | {'MRR':<8} | {'Top-1':<8} | {'Top-5':<8} | {'Top-25':<8}")
    print("-" * 50)
    for g in gamma_candidates:
        mrr_g, t1, t5, t10, t20, t25 = score_oof(g)
        print(f"{g:<8.2f} | {mrr_g:<8.4f} | {t1:<7.2f}% | {t5:<7.2f}% | {t25:<7.2f}%")
        if mrr_g > best_mrr:
            best_mrr = mrr_g
            best_gamma = g
            best_stats = (mrr_g, t1, t5, t10, t20, t25)

    opt_mrr, opt_t1, opt_t5, opt_t10, opt_t20, opt_t25 = best_stats
    n_q = len(group_arr)
    print("=" * 85)
    print(f"   DUAL-OBJECTIVE META-RANKER CHAMPION RESULTS ({n_q} VALIDATION QUERIES):")
    print(f"   Optimal Blending Exponent (Gamma): {best_gamma:.2f}")
    print("=" * 85)
    print(f"   Top-1  Accuracy: {opt_t1:6.2f}% ({int(opt_t1/100*n_q)}/{n_q})")
    print(f"   Top-5  Recall:   {opt_t5:6.2f}% ({int(opt_t5/100*n_q)}/{n_q})")
    print(f"   Top-10 Recall:   {opt_t10:6.2f}% ({int(opt_t10/100*n_q)}/{n_q})")
    print(f"   Top-20 Recall:   {opt_t20:6.2f}% ({int(opt_t20/100*n_q)}/{n_q})")
    print(f"   Top-25 Recall:   {opt_t25:6.2f}% ({int(opt_t25/100*n_q)}/{n_q})")
    print(f"   --------------------------------------------------")
    print(f"   MEAN RECIPROCAL RANK (MRR): {opt_mrr:.4f}")
    print("=" * 85)

    # 7. Train Final Full Models on All Data & Export
    print(f"\n--- 7. Training Final Full Champion Dual-Objective Models ---")
    final_ranker = lgb.LGBMRanker(
        objective='lambdarank',
        metric='map',
        n_estimators=250,
        learning_rate=0.05,
        num_leaves=31,
        min_child_samples=20,
        subsample=0.8,
        colsample_bytree=0.8,
        random_state=42,
        importance_type='gain'
    )
    final_ranker.fit(X, y, group=group_arr)

    final_classifier = lgb.LGBMClassifier(
        objective='binary',
        n_estimators=250,
        learning_rate=0.05,
        num_leaves=31,
        min_child_samples=20,
        subsample=0.8,
        colsample_bytree=0.8,
        scale_pos_weight=25.0,
        random_state=42,
        importance_type='gain'
    )
    final_classifier.fit(X, y)

    os.makedirs(os.path.dirname(output_model_path), exist_ok=True)
    
    # Save Model A (Ranker)
    ranker_txt = output_model_path.replace('.pkl', '.txt')
    final_ranker.booster_.save_model(ranker_txt)
    with open(output_model_path, 'wb') as f:
        pickle.dump(final_ranker, f)
        
    # Save Model B (Classifier)
    clf_txt = os.path.join(os.path.dirname(output_model_path), "stage4_classifier_binary.txt")
    final_classifier.booster_.save_model(clf_txt)
    clf_pkl = os.path.join(os.path.dirname(output_model_path), "stage4_classifier_binary.pkl")
    with open(clf_pkl, 'wb') as f:
        pickle.dump(final_classifier, f)
    
    # Save Metadata with optimal gamma
    import json
    meta_path = os.path.join(os.path.dirname(output_model_path), "stage4_meta.json")
    with open(meta_path, 'w') as f:
        json.dump({
            'best_gamma': best_gamma,
            'mrr': opt_mrr,
            'top1': opt_t1,
            'top5': opt_t5,
            'top25': opt_t25,
            'feature_names': feature_names
        }, f, indent=2)

    print(f"Saved Stage 4 Champion Ranker to {ranker_txt}")
    print(f"Saved Stage 4 Calibrated Classifier to {clf_txt}")
    print(f"Saved Stage 4 Metadata to {meta_path}")

    # Top Feature Importances
    importances = final_ranker.feature_importances_
    sorted_idx = np.argsort(-importances)
    print("\nTop Feature Importances (Ranker Gain):")
    for i in range(min(15, len(sorted_idx))):
        idx = sorted_idx[i]
        print(f"  {i+1:2d}. {feature_names[idx]:22s}: {importances[idx]:.1f}")

    total_time = time.time() - t0
    print(f"\nStage 4 Dual-Objective Meta-Ranker completed in {total_time:.1f}s ({total_time/60:.2f} mins)!")


if __name__ == '__main__':
    build_stage4_reranker()
