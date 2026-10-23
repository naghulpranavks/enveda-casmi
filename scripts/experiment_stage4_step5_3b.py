"""
AlphaMS Stage 4 - Step 5.3B Experiment:
Hyperparameter Optimization of LightGBM LambdaRank:
- Evaluates on the proven, clean 36-feature matrix (single primary optimal spectrum).
- Performs 5-fold GroupKFold cross-validation across hyperparameter grid:
    * colsample_bytree in [0.8, 0.9, 1.0]
    * num_leaves in [15, 25, 31, 45]
    * min_child_samples in [10, 20, 35]
    * learning_rate in [0.03, 0.05]
- Compares directly against baseline MRR = 0.2664.
- Only updates champion checkpoints if Delta MRR > 0.
"""

import os
import sys
import time
import pickle
import itertools
import numpy as np
import polars as pl
import torch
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
    def __init__(self):
        self.m2_gen = rdFingerprintGenerator.GetMorganGenerator(radius=2, fpSize=2048)
        self.m3_gen = rdFingerprintGenerator.GetMorganGenerator(radius=3, fpSize=2048)
        self.rk_gen = rdFingerprintGenerator.GetRDKitFPGenerator(fpSize=2048, maxPath=7)
        self.tt_gen = rdFingerprintGenerator.GetTopologicalTorsionGenerator(fpSize=2048)
        self.cache = {}

    def extract(self, smiles: str) -> dict:
        if smiles in self.cache:
            return self.cache[smiles]

        mol = Chem.MolFromSmiles(smiles) if smiles else None
        if mol is None:
            res = {
                'fp': np.zeros(8192, dtype=np.float32),
                'formula': np.zeros(9, dtype=np.float32),
                'mass': 0.0, 'heavy_atoms': 0, 'rings': 0, 'rot_bonds': 0,
                'hbd': 0, 'hba': 0, 'tpsa': 0.0, 'logp': 0.0,
                'atom_feats': np.zeros((1, 38), dtype=np.float32),
                'bond_feats': np.zeros((0, 12), dtype=np.float32),
                'src_nodes': np.zeros((0,), dtype=np.int64),
                'dst_nodes': np.zeros((0,), dtype=np.int64),
                'n_atoms': 1
            }
            self.cache[smiles] = res
            return res

        fp_m2 = self.m2_gen.GetFingerprintAsNumPy(mol)
        fp_m3 = self.m3_gen.GetFingerprintAsNumPy(mol)
        fp_rk = self.rk_gen.GetFingerprintAsNumPy(mol)
        fp_tt = self.tt_gen.GetFingerprintAsNumPy(mol)
        fp = np.concatenate([fp_m2, fp_m3, fp_rk, fp_tt]).astype(np.float32)

        f_counts = np.zeros(9, dtype=np.float32)
        mol_h = Chem.AddHs(mol)
        for a in mol_h.GetAtoms():
            idx = ELEM_TO_IDX.get(a.GetSymbol())
            if idx is not None:
                f_counts[idx] += 1

        mass = float(Descriptors.ExactMolWt(mol))
        heavy_atoms = int(mol.GetNumHeavyAtoms())
        rings = int(rdMolDescriptors.CalcNumRings(mol))
        rot_bonds = int(rdMolDescriptors.CalcNumRotatableBonds(mol))
        hbd = int(rdMolDescriptors.CalcNumHBD(mol))
        hba = int(rdMolDescriptors.CalcNumHBA(mol))
        tpsa = float(rdMolDescriptors.CalcTPSA(mol))
        logp = float(Descriptors.MolLogP(mol))

        atom_feats = [extract_atom_features(a) for a in mol.GetAtoms()]
        bond_feats = []
        srcs, dsts = [], []
        for b in mol.GetBonds():
            bf = extract_bond_features(b)
            u, v = b.GetBeginAtomIdx(), b.GetEndAtomIdx()
            bond_feats.append(bf); srcs.append(u); dsts.append(v)
            bond_feats.append(bf); srcs.append(v); dsts.append(u)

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


def extract_features(df_pool, mzs_cache, ints_cache, df_meta, m1, m2, m3, extractor, device):
    all_rows = []
    groups = []
    q_labels = []
    n_queries = len(df_pool)
    t_feat0 = time.time()

    for q_i, row in enumerate(df_pool.iter_rows(named=True)):
        spec_indices = row['spectrum_indices']
        cand_smiles = row['candidate_smiles']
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

        with torch.no_grad():
            with torch.amp.autocast('cuda', enabled=(device.type == 'cuda')):
                pred_fp1, pred_f1, _ = m1(s_mzs, s_ints, s_mask, s_pmz, s_add, s_mode, s_ce)
                pred_fp2, pred_f2, _ = m2(s_mzs, s_ints, s_mask, s_pmz, s_add, s_mode, s_ce)

        prob1 = torch.sigmoid(pred_fp1).squeeze(0).cpu().numpy()
        prob2 = torch.sigmoid(pred_fp2).squeeze(0).cpu().numpy()
        pred_f1 = pred_f1.squeeze(0).cpu().numpy()
        pred_f2 = pred_f2.squeeze(0).cpu().numpy()

        norm_p1 = np.linalg.norm(prob1) + 1e-8
        sum_p1 = np.sum(prob1) + 1e-8
        norm_p2 = np.linalg.norm(prob2) + 1e-8
        sum_p2 = np.sum(prob2) + 1e-8

        cand_data_list = [extractor.extract(smi) for smi in cand_smiles]
        total_atoms = sum(cd['n_atoms'] for cd in cand_data_list)
        total_bonds = sum(len(cd['src_nodes']) for cd in cand_data_list)

        batch_af = np.zeros((total_atoms, 38), dtype=np.float32)
        batch_bf = np.zeros((total_bonds, 12), dtype=np.float32)
        batch_src = np.zeros(total_bonds, dtype=np.int64)
        batch_dst = np.zeros(total_bonds, dtype=np.int64)
        mol_ptr = [0]

        a_offset, b_offset = 0, 0
        cand_fps_arr = np.zeros((n_cands, 8192), dtype=np.float32)
        cand_forms_arr = np.zeros((n_cands, 9), dtype=np.float32)

        for c_i, cd in enumerate(cand_data_list):
            n_a = cd['n_atoms']
            n_b = len(cd['src_nodes'])
            batch_af[a_offset:a_offset + n_a] = cd['atom_feats']
            if n_b > 0:
                batch_bf[b_offset:b_offset + n_b] = cd['bond_feats']
                batch_src[b_offset:b_offset + n_b] = cd['src_nodes'] + a_offset
                batch_dst[b_offset:b_offset + n_b] = cd['dst_nodes'] + a_offset
            a_offset += n_a
            b_offset += n_b
            mol_ptr.append(a_offset)
            cand_fps_arr[c_i] = cd['fp']
            cand_forms_arr[c_i] = cd['formula']

        t_af = torch.from_numpy(batch_af).to(device)
        t_bf = torch.from_numpy(batch_bf).to(device)
        t_src = torch.from_numpy(batch_src).to(device)
        t_dst = torch.from_numpy(batch_dst).to(device)
        t_ptr = torch.tensor(mol_ptr, dtype=torch.int64, device=device)
        t_cfps = torch.from_numpy(cand_fps_arr).to(device)
        t_cforms = torch.from_numpy(cand_forms_arr).to(device)
        t_ce_b = s_ce.expand(n_cands, -1)
        t_add_b = s_add.expand(n_cands)
        t_mode_b = s_mode.expand(n_cands)

        with torch.no_grad():
            with torch.amp.autocast('cuda', enabled=(device.type == 'cuda')):
                sim_spectra, _ = m3(
                    t_af, t_bf, t_src, t_dst, t_ptr,
                    t_cfps, t_cforms, t_ce_b, t_add_b, t_mode_b
                )

        sim_spectra_np = sim_spectra.cpu().numpy()

        true_spec_np = np.zeros(2048, dtype=np.float32)
        raw_mzs = mzs_cache[s_idx][:s_meta['num_peaks']]
        raw_ints = ints_cache[s_idx][:s_meta['num_peaks']]
        for mz_val, int_val in zip(raw_mzs, raw_ints):
            bin_idx = int(round(mz_val * 2.0))
            if 0 <= bin_idx < 2048:
                true_spec_np[bin_idx] = max(true_spec_np[bin_idx], float(int_val))
        norm_t = np.linalg.norm(true_spec_np) + 1e-8
        true_spec_np = true_spec_np / norm_t
        true_base_bin = int(np.argmax(true_spec_np))

        prec_mz = float(s_meta['precursor_mz'])

        q_feats = []
        raw_e1_cos, raw_e2_cos, raw_e3_cos, raw_ens_cos = [], [], [], []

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

            sim_spec = sim_spectra_np[c_i]
            sim_cos = float(np.dot(sim_spec, true_spec_np))
            sim_huber = float(np.mean(np.abs(sim_spec - true_spec_np)))
            sim_base = 1.0 if int(np.argmax(sim_spec)) == true_base_bin else 0.0
            sim_exp = float(np.sum(true_spec_np[sim_spec > 0.02]))

            ppm_diff = abs(prec_mz - cdata['mass']) / (prec_mz + 1e-5) * 1e6

            raw_e1_cos.append(cos1)
            raw_e2_cos.append(cos2)
            raw_e3_cos.append(sim_cos)
            raw_ens_cos.append(cos_ens)

            f_diffs = np.abs(pred_f2 - c_form)
            f_chebyshev = float(np.max(f_diffs))
            f_l1 = float(np.sum(f_diffs))
            f_exact = 1.0 if np.all(np.abs(np.round(pred_f2) - c_form) == 0) else 0.0
            
            het_cand = (c_form[2] + c_form[3] + c_form[4] + c_form[5]) / (c_form[0] + c_form[1] + 1e-4)
            het_pred = (pred_f2[2] + pred_f2[3] + pred_f2[4] + pred_f2[5]) / (pred_f2[0] + pred_f2[1] + 1e-4)
            het_diff = float(abs(het_cand - het_pred))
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
            print(f"  Processed {q_i + 1:3d}/{n_queries:3d} queries | Rate: {(q_i + 1)/elapsed:.1f} q/s")

    X = np.array(all_rows, dtype=np.float32)
    y = np.array(q_labels, dtype=np.int32)
    group_arr = np.array(groups, dtype=np.int32)
    return X, y, group_arr


def evaluate_cv(X, y, group_arr, query_ids, gkf, params):
    oof_rank_scores = np.zeros(len(y), dtype=np.float32)
    
    for fold, (train_idx, val_idx) in enumerate(gkf.split(X, y, groups=query_ids), 1):
        X_train, y_train = X[train_idx], y[train_idx]
        X_val, y_val = X[val_idx], y[val_idx]
        
        _, train_group_counts = np.unique(query_ids[train_idx], return_counts=True)
        _, val_group_counts = np.unique(query_ids[val_idx], return_counts=True)

        ranker = lgb.LGBMRanker(
            objective='lambdarank',
            metric='map',
            n_estimators=300,
            learning_rate=params['learning_rate'],
            num_leaves=params['num_leaves'],
            min_child_samples=params['min_child_samples'],
            subsample=0.8,
            colsample_bytree=params['colsample_bytree'],
            random_state=42 + fold,
            importance_type='gain',
            verbose=-1
        )
        ranker.fit(
            X_train, y_train,
            group=train_group_counts,
            eval_set=[(X_val, y_val)],
            eval_group=[val_group_counts],
            callbacks=[lgb.early_stopping(stopping_rounds=30, verbose=False)]
        )
        oof_rank_scores[val_idx] = ranker.predict(X_val)

    # Compute MRR
    reciprocal_ranks = []
    top1, top5, top25 = 0, 0, 0
    curr = 0
    for g_size in group_arr:
        q_r = oof_rank_scores[curr:curr + g_size]
        q_y = y[curr:curr + g_size]
        true_pos = np.where(q_y == 1)[0]
        if len(true_pos) > 0:
            target_idx = true_pos[0]
            ranked = np.argsort(-q_r)
            rank = int(np.where(ranked == target_idx)[0][0]) + 1
            reciprocal_ranks.append(1.0 / rank)
            if rank == 1: top1 += 1
            if rank <= 5: top5 += 1
            if rank <= 25: top25 += 1
        else:
            reciprocal_ranks.append(0.0)
        curr += g_size
        
    n_q = len(group_arr)
    return float(np.mean(reciprocal_ranks)), top1/n_q*100, top5/n_q*100, top25/n_q*100


def run_step5_3b_experiment():
    print("=" * 85)
    print("   ALPHAMS: STEP 5.3B LIGHTGBM LAMBDARANK HYPERPARAMETER OPTIMIZATION")
    print("=" * 85)
    t0 = time.time()
    device = torch.device('cuda' if torch.cuda.is_available() else 'cpu')
    print(f"Device: {device} ({torch.cuda.get_device_name(0) if torch.cuda.is_available() else 'CPU'})")

    pool_path = "data/processed/val_fold0_benchmark_pool.parquet"
    df_pool = pl.read_parquet(pool_path)
    n_queries = len(df_pool)
    print(f"Loaded {n_queries} validation benchmark queries from {pool_path}.")

    mzs_cache = np.load("data/processed/cache_mzs.npy", mmap_mode='r')
    ints_cache = np.load("data/processed/cache_intensities.npy", mmap_mode='r')
    df_meta = pl.read_parquet("data/processed/cache_metadata.parquet")

    # Load Sovereign Engines
    print("\nLoading Sovereign Engines...")
    ckpt1 = torch.load("models/kineticspec_best.pt", map_location=device, weights_only=False)
    m1 = KineticSpec(
        d_model=ckpt1.get('d_model', 512),
        num_layers=ckpt1.get('num_layers', 8),
        dim_feedforward=ckpt1.get('dim_feedforward', 2048),
        num_fingerprint_bits=8192,
        num_adduct_types=128
    ).to(device)
    m1.load_state_dict(ckpt1['model_state_dict'])
    m1.eval()

    ckpt2 = torch.load("models/reactiontree_best.pt", map_location=device, weights_only=False)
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

    ckpt3 = torch.load("models/neural_cfm_best.pt", map_location=device, weights_only=False)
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

    print("Engines successfully loaded into GPU VRAM.")

    # Precompute Candidate Chemical Features
    print("\n--- Precomputing Candidate Features ---")
    extractor = ChemicalFeatureExtractor()
    t_ext0 = time.time()
    for row in df_pool.iter_rows(named=True):
        for smi in row['candidate_smiles']:
            extractor.extract(smi)
    print(f"Extracted features for {len(extractor.cache):,} unique molecules in {time.time()-t_ext0:.1f}s.")

    # Extract 36 clean features
    print("\n--- Extracting 36 Clean Features Matrix ---")
    X, y, group_arr = extract_features(df_pool, mzs_cache, ints_cache, df_meta, m1, m2, m3, extractor, device)
    print(f"Matrix shape: {X.shape[0]:,} rows x {X.shape[1]} features across {len(group_arr):,} queries.")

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

    gkf = GroupKFold(n_splits=5)
    query_ids = []
    for q_idx, g_size in enumerate(group_arr):
        query_ids.extend([q_idx] * g_size)
    query_ids = np.array(query_ids)

    # Systematic Grid Search over LambdaRank Hyperparameters
    print("\n--- Running Systematic 5-Fold Grid Search ---")
    grid = {
        'colsample_bytree': [0.8, 0.9, 1.0],
        'num_leaves': [15, 25, 31, 45],
        'min_child_samples': [10, 20, 35],
        'learning_rate': [0.03, 0.05]
    }

    # Generate parameter combinations
    keys, values = zip(*grid.items())
    combinations = [dict(zip(keys, v)) for v in itertools.product(*values)]
    print(f"Evaluating {len(combinations)} hyperparameter configurations via 5-fold GroupKFold...")

    baseline_mrr = 0.2664
    baseline_t1 = 16.40
    baseline_t5 = 35.00
    baseline_t25 = 66.40

    best_mrr = -1.0
    best_params = None
    best_stats = None
    all_results = []

    print(f"{'#':<3} | {'ColSample':<10} | {'Leaves':<7} | {'MinChild':<9} | {'LR':<5} | {'MRR':<8} | {'Top-1':<7} | {'Top-25':<7}")
    print("-" * 75)

    for idx, params in enumerate(combinations, 1):
        mrr_val, t1_val, t5_val, t25_val = evaluate_cv(X, y, group_arr, query_ids, gkf, params)
        all_results.append((mrr_val, t1_val, t5_val, t25_val, params))
        print(f"{idx:<3d} | {params['colsample_bytree']:<10.1f} | {params['num_leaves']:<7d} | {params['min_child_samples']:<9d} | {params['learning_rate']:<5.2f} | {mrr_val:<8.4f} | {t1_val:<6.2f}% | {t25_val:<6.2f}%")
        
        if mrr_val > best_mrr:
            best_mrr = mrr_val
            best_params = params
            best_stats = (mrr_val, t1_val, t5_val, t25_val)

    opt_mrr, opt_t1, opt_t5, opt_t25 = best_stats
    delta_mrr = opt_mrr - baseline_mrr
    delta_t1 = opt_t1 - baseline_t1
    delta_t5 = opt_t5 - baseline_t5
    delta_t25 = opt_t25 - baseline_t25

    print("\n" + "=" * 85)
    print("   STEP 5.3B HYPERPARAMETER OPTIMIZATION AUDIT RESULTS:")
    print("=" * 85)
    print(f"Optimal Parameters: {best_params}")
    print("-" * 85)
    print(f"{'Metric':<15} | {'Baseline (Default)':<22} | {'Step 5.3B (Tuned)':<25} | {'Delta':<10}")
    print("-" * 78)
    print(f"{'MRR':<15} | {baseline_mrr:<22.4f} | {opt_mrr:<25.4f} | {delta_mrr:+8.4f}")
    print(f"{'Top-1':<15} | {baseline_t1:<21.2f}% | {opt_t1:<24.2f}% | {delta_t1:+7.2f}%")
    print(f"{'Top-5':<15} | {baseline_t5:<21.2f}% | {opt_t5:<24.2f}% | {delta_t5:+7.2f}%")
    print(f"{'Top-25':<15} | {baseline_t25:<21.2f}% | {opt_t25:<24.2f}% | {delta_t25:+7.2f}%")
    print("=" * 85)

    if delta_mrr > 0:
        print(f"\n>>> VERIFICATION SUCCESS: Step 5.3B yielded +{delta_mrr:.4f} MRR improvement! <<<")
        print("Training final champion models on tuned hyperparameters and updating disk checkpoints...")
        
        final_ranker = lgb.LGBMRanker(
            objective='lambdarank',
            metric='map',
            n_estimators=300,
            learning_rate=best_params['learning_rate'],
            num_leaves=best_params['num_leaves'],
            min_child_samples=best_params['min_child_samples'],
            subsample=0.8,
            colsample_bytree=best_params['colsample_bytree'],
            random_state=42,
            importance_type='gain'
        )
        final_ranker.fit(X, y, group=group_arr)

        final_classifier = lgb.LGBMClassifier(
            objective='binary',
            n_estimators=300,
            learning_rate=best_params['learning_rate'],
            num_leaves=best_params['num_leaves'],
            min_child_samples=best_params['min_child_samples'],
            subsample=0.8,
            colsample_bytree=best_params['colsample_bytree'],
            scale_pos_weight=25.0,
            random_state=42,
            importance_type='gain'
        )
        final_classifier.fit(X, y)

        out_ranker_txt = "models/stage4_reranker_lightgbm.txt"
        out_ranker_pkl = "models/stage4_reranker_lightgbm.pkl"
        out_clf_txt = "models/stage4_classifier_binary.txt"
        out_clf_pkl = "models/stage4_classifier_binary.pkl"
        out_meta = "models/stage4_meta.json"

        final_ranker.booster_.save_model(out_ranker_txt)
        with open(out_ranker_pkl, 'wb') as f:
            pickle.dump(final_ranker, f)

        final_classifier.booster_.save_model(out_clf_txt)
        with open(out_clf_pkl, 'wb') as f:
            pickle.dump(final_classifier, f)

        import json
        with open(out_meta, 'w') as f:
            json.dump({
                'best_gamma': 0.0,
                'mrr': opt_mrr,
                'top1': opt_t1,
                'top5': opt_t5,
                'top25': opt_t25,
                'feature_names': feature_names,
                'num_features': len(feature_names),
                'best_params': best_params,
                'step': '5.3b_tuned'
            }, f, indent=2)

        print("Updated champion models in models/ successfully!")

        importances = final_ranker.feature_importances_
        sorted_idx = np.argsort(-importances)
        print("\nTop 15 Feature Importances (Ranker Gain):")
        for i in range(min(15, len(sorted_idx))):
            idx = sorted_idx[i]
            print(f"  {i+1:2d}. {feature_names[idx]:24s}: {importances[idx]:.1f}")
    else:
        print(f"\n>>> VERIFICATION: Step 5.3B delta was {delta_mrr:+.4f}. Not updating champion models. <<<")

    total_time = time.time() - t0
    print(f"\nStep 5.3B Experiment completed in {total_time:.1f}s ({total_time/60:.2f} mins).")


if __name__ == '__main__':
    run_step5_3b_experiment()
