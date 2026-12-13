"""Apples-to-apples comparison of Sovereign Scorer V2 vs v80 (ours_bundle)
on the 250 held-out timsTOF Natural Products (panel split, 0% training overlap)
and on the 1,000 identity-disjoint validation molecules (256 hard decoys each).
"""
import sys, json, collections
from pathlib import Path
import numpy as np
import pandas as pd
import torch
from rdkit import Chem
from rdkit.Chem import rdFingerprintGenerator

sys.path.insert(0, 'scripts')
from train_sovereign_scorer_v2 import SovereignScorerV2, MemmapDataset, build_hard_pools

sys.path.insert(0, 'scratch/out_0514_guarded/ours_bundle')
import model as v80_model
import features as v80_feat

device = torch.device('cuda' if torch.cuda.is_available() else 'cpu')

# Load dataset
cfg_v2 = json.load(open('models/sovereign_scorer_v2/config.json'))
data = MemmapDataset(cfg_v2)

# Load Sovereign Scorer V2
net_v2 = SovereignScorerV2(cfg_v2).to(device)
ckpt_v2 = torch.load('models/sovereign_scorer_v2/best_val_model.pt', map_location=device, weights_only=False)
net_v2.load_state_dict(ckpt_v2['state_dict'])
net_v2.eval()
print(f'Loaded Sovereign Scorer V2 (epoch {ckpt_v2["epoch"]}, val_MRR@25={ckpt_v2["val_mrr"]:.4f})')

# Load v80 (ours_bundle)
cfg_v80 = json.load(open('scratch/out_0514_guarded/ours_bundle/config_used.json'))
net_v80 = v80_model.SpectrumCandidateModel(cfg_v80).to(device)
ckpt_v80 = torch.load('scratch/out_0514_guarded/ours_bundle/final_model.pt', map_location=device, weights_only=False)
net_v80.load_state_dict(ckpt_v80['state_dict'])
net_v80.eval()
print('Loaded v80 (ours_bundle)')

# Build 256-candidate hard isomer pools for the 250 panel molecules
all_ids = np.arange(len(data.mol))
panel_pools = build_hard_pools(data.mol, all_ids, 255)
panel_cands = {int(i): np.r_[i, panel_pools[int(i)]] for i in data.panel}

# Also load panel.parquet to split Positive-only vs Has-Negative
panel_meta = pd.read_parquet('data/benchmark_np_panel/panel.parquet')
mode_map = dict(zip(panel_meta.molecule, panel_meta.modes))

# Re-encode raw spectra for v80 from scratch/np_panel_spectra.parquet so adduct_id matches v80
sp_df = pd.read_parquet('scratch/np_panel_spectra.parquet')
v80_spec_by_key = collections.defaultdict(list)
for r in sp_df.itertuples(index=False):
    try:
        x, l = v80_feat.peaks(r.ms2_mzs, r.ms2_normalized_intensities, r.precursor_mz, cfg_v80['max_peaks'])
        mt, ai = v80_feat.metadata(r.precursor_mz, r.adduct, r.ionization_mode, r.collision_energy_ev)
        v80_spec_by_key[r.inchikey14].append((x, l, mt, ai))
    except Exception:
        pass

@torch.inference_mode()
def evaluate_panel():
    res_v80, res_v2, res_blend = [], [], []
    modes_list = []
    for i, ids in panel_cands.items():
        key = data.mol.key.iloc[i]
        sr = data.by_mol.get(i)
        if sr is None or not len(sr):
            continue
        # V2 scores
        zsum2, psum2, n2 = 0, 0, 0
        for st in range(0, len(sr), 64):
            b = sr[st:st + 64]
            z, p = net_v2.encode_spectra(*data.spec_batch(b, device, augment=False))
            zsum2 = zsum2 + z.sum(0)
            psum2 = psum2 + p.sum(0)
            n2 += len(b)
        mfeat, fp2 = data.mol_features(ids, device)
        s_v2 = (
            (net_v2.encode_molecules(mfeat) @ (zsum2 / n2)) / cfg_v2['temperature']
            + cfg_v2['fp_score_weight'] * (fp2 @ (psum2 / n2)) / cfg_v2['fp2_bits']
        ).cpu().numpy()

        # v80 scores
        sp_list = v80_spec_by_key.get(key, [])
        if not sp_list:
            continue
        X = torch.tensor(np.array([t[0] for t in sp_list]), device=device, dtype=torch.float32)
        L = torch.tensor(np.array([t[1] for t in sp_list]), device=device, dtype=torch.long)
        M = torch.tensor(np.array([t[2] for t in sp_list]), device=device, dtype=torch.float32)
        A = torch.tensor(np.array([t[3] for t in sp_list]), device=device, dtype=torch.long)
        z80, p80 = net_v80.encode_spectra(X, L, M, A)
        s_v80 = (
            (net_v80.encode_molecules(fp2) @ z80.mean(0)) / cfg_v80['temperature']
            + cfg_v80['fp_score_weight'] * (fp2 @ p80.mean(0)) / cfg_v80['fp_bits']
        ).cpu().numpy()

        # Z-score blend
        zv2 = (s_v2 - s_v2.mean()) / (s_v2.std() + 1e-9)
        zv80 = (s_v80 - s_v80.mean()) / (s_v80.std() + 1e-9)
        s_bl = 0.5 * zv80 + 0.5 * zv2

        for arr, out in [(s_v80, res_v80), (s_v2, res_v2), (s_bl, res_blend)]:
            rank = 1 + int(np.sum(arr[1:] >= arr[0]))
            out.append((1.0 / rank if rank <= 25 else 0.0, int(rank == 1)))
        modes_list.append(str(mode_map.get(key, '')).lower())

    for name, res in [('v80 (ours_bundle)', res_v80), ('Sovereign Scorer V2', res_v2), ('50/50 Blend (v80 + V2)', res_blend)]:
        mrr_all = np.mean([r[0] for r in res])
        t1_all = np.mean([r[1] for r in res])
        pos_idx = [k for k, m in enumerate(modes_list) if 'neg' not in m]
        neg_idx = [k for k, m in enumerate(modes_list) if 'neg' in m]
        mrr_pos = np.mean([res[k][0] for k in pos_idx])
        mrr_neg = np.mean([res[k][0] for k in neg_idx])
        print(f'{name:<24s} | All({len(res)}): MRR={mrr_all:.4f} Top1={t1_all:.4f} | PosOnly({len(pos_idx)}): {mrr_pos:.4f} | HasNeg({len(neg_idx)}): {mrr_neg:.4f}')

evaluate_panel()
