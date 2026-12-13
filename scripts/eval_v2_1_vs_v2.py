"""Strict apples-to-apples benchmark: Sovereign Scorer V2.1 vs V2 vs v1 vs v80.

Evaluates two held-out / unseen testbeds:
1. enveda-np-examples timsTOF panel (scratch/np_panel_spectra.parquet, 1,184 spectra):
   - Both V2 universe (273,833 mols) and V2.1 universe (765,769 mols incl. external decoys)
   - Subsets: same-formula (>=10 isomers) and 10-ppm mass window (>=10 candidates)
   - Splits: All, PosOnly, HasNeg; plus z-score ensemble blends matching notebook C2/VT usage.
2. Strictly unseen shared validation molecules (V2.val ∩ v1.val, 400 mols with >=10 same-formula isomers):
   - Identical spectra, exact per-model adduct mapping (v1<=10, V2<=11, V2.1<=15)
   - Tested against both the V2 pool (273,833) and the harder V2.1 pool (765,769).
"""
import importlib.util
import json
import sys
import types
from pathlib import Path

import numpy as np
import pandas as pd
import torch

from scripts.prepare_sovereign_scorer_v2_1 import ADDUCT_MAP as V21_ADDUCT_MAP
from scripts.train_sovereign_scorer_v2_1 import SovereignScorerV2
from scripts.train_sovereign_scorer_v2_3 import SovereignScorerV23
from scripts.train_sovereign_scorer_v2_4 import SovereignScorerV24

ROOT = Path('.')
DATA_V21 = ROOT / 'scratch/scorer_v2_1_data'
PANEL_SPEC = ROOT / 'scratch/np_panel_spectra.parquet'

V1_BUNDLE = ROOT / 'scratch/v1_kit/casmi_spectrum_model_v1'
V80_BUNDLE = ROOT / 'scratch/out_0514_guarded/ours_bundle'
V2_DIR = ROOT / 'models/sovereign_scorer_v2'
V21_DIR = ROOT / 'models/sovereign_scorer_v2_1'
V22_DIR = ROOT / 'models/sovereign_scorer_v2_2'
V23_DIR = ROOT / 'models/sovereign_scorer_v2_3'
V24_DIR = ROOT / 'models/sovereign_scorer_v2_4'
V25_DIR = ROOT / 'models/sovereign_scorer_v2_5'
V26_DIR = ROOT / 'models/sovereign_scorer_v2_6'


def load_legacy_module(pkg_name, bundle_dir):
    """Load SpectrumCandidateModel + features in an isolated module namespace."""
    pkg = types.ModuleType(pkg_name)
    pkg.__path__ = [str(bundle_dir)]
    sys.modules[pkg_name] = pkg
    for name in ('features', 'model'):
        spec = importlib.util.spec_from_file_location(f'{pkg_name}.{name}', bundle_dir / f'{name}.py')
        mod = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = mod
        spec.loader.exec_module(mod)
    return sys.modules[f'{pkg_name}.features'], sys.modules[f'{pkg_name}.model'].SpectrumCandidateModel


def load_legacy_scorer(pkg_name, bundle_dir, ckpt_name, cfg_name, device):
    feat_mod, cls = load_legacy_module(pkg_name, bundle_dir)
    cfg = json.loads((bundle_dir / cfg_name).read_text(encoding='utf-8'))
    net = cls(cfg).to(device)
    ck = torch.load(bundle_dir / ckpt_name, map_location=device, weights_only=False)
    state = ck['state_dict'] if isinstance(ck, dict) and 'state_dict' in ck else ck
    net.load_state_dict(state)
    net.eval()
    return net, feat_mod, cfg


def load_v2_scorer(model_dir, ckpt_name, device):
    cfg = json.loads((model_dir / 'config.json').read_text(encoding='utf-8'))
    arch = cfg.get('arch')
    cls = SovereignScorerV24 if arch == 'v2_4_multifp' else (SovereignScorerV23 if arch == 'v2_3_cls_mean' else SovereignScorerV2)
    net = cls(cfg).to(device)
    ck = torch.load(model_dir / ckpt_name, map_location=device, weights_only=True)
    net.load_state_dict(ck['state_dict'])
    net.eval()
    return net, cfg


def mrr_at_25(scores, truth_idx):
    """Compute MRR@25 (top-25 cutoff) given candidate scores and truth row index."""
    order = np.argsort(-scores, kind='stable')
    pos = int(np.flatnonzero(order == truth_idx)[0])
    return (1.0 / (pos + 1) if pos < 25 else 0.0), (1.0 if pos == 0 else 0.0)


@torch.inference_mode()
def encode_mol_bank(net, is_v2, fp2, fp3, maccs, desc, indices, device, batch=4096):
    """Encode a subset of molecules -> L2-normalized embeddings + fp2 numpy array."""
    embs = []
    for st in range(0, len(indices), batch):
        ix = indices[st:st + batch]
        if is_v2:
            x = np.concatenate([fp2[ix], fp3[ix], maccs[ix], desc[ix]], axis=1).astype(np.float32)
            t = torch.from_numpy(x).to(device)
        else:
            t = torch.from_numpy(fp2[ix].astype(np.float32)).to(device)
        embs.append(net.encode_molecules(t).cpu().numpy())
    return np.concatenate(embs, axis=0)


@torch.inference_mode()
def score_panel(device, mols_df, fp2, fp3, maccs, desc, v2_feat_mod):
    """Run apples-to-apples benchmark on scratch/np_panel_spectra.parquet."""
    print('\n=== BENCHMARK 1: enveda-np-examples timsTOF Panel (1,184 spectra) ===')
    sp_df = pd.read_parquet(PANEL_SPEC)
    panel_df = mols_df[mols_df.split == 'panel'].copy()
    key_to_idx = {k: i for i, k in enumerate(mols_df['key'].values)}

    # Build molecule subsets for same-formula (>=10 in V2 pool) and 10-ppm (>=10 in V2 pool)
    n_v2 = int((mols_df.split != 'decoy').sum())
    v2_df = mols_df.iloc[:n_v2]
    v2_fc = v2_df.groupby('formula').size().to_dict()
    v2_formula_groups = {}
    for i, f in enumerate(v2_df['formula'].values):
        v2_formula_groups.setdefault(f, []).append(i)
    v21_formula_groups = {}
    for i, f in enumerate(mols_df['formula'].values):
        v21_formula_groups.setdefault(f, []).append(i)

    v2_mass_order = np.argsort(v2_df['mass'].values, kind='stable')
    v2_mass_sorted = v2_df['mass'].values[v2_mass_order]
    v21_mass_order = np.argsort(mols_df['mass'].values, kind='stable')
    v21_mass_sorted = mols_df['mass'].values[v21_mass_order]

    # Map spectra per panel key
    spec_by_key = {}
    has_neg_key = set()
    for r in sp_df.itertuples(index=False):
        spec_by_key.setdefault(r.inchikey14, []).append(r)
        if 'neg' in str(r.ionization_mode).lower() or str(r.adduct).endswith('-'):
            has_neg_key.add(r.inchikey14)

    panel_keys = [k for k in panel_df['key'].values if k in spec_by_key]
    sf_keys = [k for k in panel_keys if v2_fc.get(panel_df.loc[key_to_idx[k], 'formula'], 0) >= 10]
    ppm_keys = []
    for k in panel_keys:
        m = float(panel_df.loc[key_to_idx[k], 'mass'])
        lo = np.searchsorted(v2_mass_sorted, m * (1.0 - 1e-5), 'left')
        hi = np.searchsorted(v2_mass_sorted, m * (1.0 + 1e-5), 'right')
        if hi - lo >= 10:
            ppm_keys.append(k)
    print(f'Panel mols w/ spectra={len(panel_keys)} | same-formula>=10={len(sf_keys)} | 10ppm>=10={len(ppm_keys)}')

    # Collect unique candidate indices needed across all panel evaluations in V21 universe
    needed_idx = set()
    sf_cands_v2, sf_cands_v21 = {}, {}
    ppm_cands_v2, ppm_cands_v21 = {}, {}
    for k in sf_keys:
        f = mols_df.loc[key_to_idx[k], 'formula']
        c2 = np.array(v2_formula_groups[f], dtype=np.int32)
        c21 = np.array(v21_formula_groups[f], dtype=np.int32)
        sf_cands_v2[k] = c2
        sf_cands_v21[k] = c21
        needed_idx.update(c21.tolist())
    for k in ppm_keys:
        m = float(panel_df.loc[key_to_idx[k], 'mass'])
        lo2 = np.searchsorted(v2_mass_sorted, m * (1.0 - 1e-5), 'left')
        hi2 = np.searchsorted(v2_mass_sorted, m * (1.0 + 1e-5), 'right')
        c2 = v2_mass_order[lo2:hi2].astype(np.int32)
        lo21 = np.searchsorted(v21_mass_sorted, m * (1.0 - 1e-5), 'left')
        hi21 = np.searchsorted(v21_mass_sorted, m * (1.0 + 1e-5), 'right')
        c21 = v21_mass_order[lo21:hi21].astype(np.int32)
        ppm_cands_v2[k] = c2
        ppm_cands_v21[k] = c21
        needed_idx.update(c21.tolist())

    needed_arr = np.array(sorted(needed_idx), dtype=np.int32)
    global_to_local = {int(g): i for i, g in enumerate(needed_arr)}
    print(f'Unique candidate structures across all panel pools: {len(needed_arr):,}')

    # Load models
    models = {}
    net_v1, feat_v1, cfg_v1 = load_legacy_scorer('_b_v1', V1_BUNDLE, 'final_model.pt', 'config.json', device)
    models['v1_full'] = (net_v1, feat_v1, cfg_v1, False, lambda a: feat_v1.ADDUCTS.index(a) + 1 if str(a) in feat_v1.ADDUCTS else 0)
    net_v80, feat_v80, cfg_v80 = load_legacy_scorer('_b_v80', V80_BUNDLE, 'final_model.pt', 'config_used.json', device)
    models['v80_full'] = (net_v80, feat_v80, cfg_v80, False, lambda a: feat_v80.ADDUCTS.index(a) + 1 if str(a) in feat_v80.ADDUCTS else 0)
    net_v2, cfg_v2 = load_v2_scorer(V2_DIR, 'best_val_model.pt', device)
    models['V2'] = (net_v2, v2_feat_mod, cfg_v2, True, lambda a: v2_feat_mod.ADDUCT_MAP.get(str(a), 0))
    net_v21, cfg_v21 = load_v2_scorer(V21_DIR, 'best_val_model.pt', device)
    models['V2.1'] = (net_v21, v2_feat_mod, cfg_v21, True, lambda a: V21_ADDUCT_MAP.get(str(a), 0))
    if (V22_DIR / 'best_val_model.pt').exists():
        net_v22, cfg_v22 = load_v2_scorer(V22_DIR, 'best_val_model.pt', device)
        models['V2.2'] = (net_v22, v2_feat_mod, cfg_v22, True, lambda a: V21_ADDUCT_MAP.get(str(a), 0))
    if (V23_DIR / 'best_val_model.pt').exists():
        net_v23, cfg_v23 = load_v2_scorer(V23_DIR, 'best_val_model.pt', device)
        models['V2.3'] = (net_v23, v2_feat_mod, cfg_v23, True, lambda a: V21_ADDUCT_MAP.get(str(a), 0))
    if (V24_DIR / 'best_val_model.pt').exists():
        net_v24, cfg_v24 = load_v2_scorer(V24_DIR, 'best_val_model.pt', device)
        models['V2.4'] = (net_v24, v2_feat_mod, cfg_v24, True, lambda a: V21_ADDUCT_MAP.get(str(a), 0))
    if (V25_DIR / 'best_val_model.pt').exists():
        net_v25, cfg_v25 = load_v2_scorer(V25_DIR, 'best_val_model.pt', device)
        models['V2.5'] = (net_v25, v2_feat_mod, cfg_v25, True, lambda a: V21_ADDUCT_MAP.get(str(a), 0))
    if (V26_DIR / 'best_val_model.pt').exists():
        net_v26, cfg_v26 = load_v2_scorer(V26_DIR, 'best_val_model.pt', device)
        models['V2.6'] = (net_v26, v2_feat_mod, cfg_v26, True, lambda a: V21_ADDUCT_MAP.get(str(a), 0))

    mol_embs = {}
    spec_reps = {mname: {} for mname in models}
    for mname, (net, fmod, cfg, is_v2, add_fn) in models.items():
        mol_embs[mname] = encode_mol_bank(net, is_v2, fp2, fp3, maccs, desc, needed_arr, device)
        max_pk = int(cfg['max_peaks'])
        for k in panel_keys:
            xs, ls, ms, ads = [], [], [], []
            for r in spec_by_key[k]:
                try:
                    pk, ln = v2_feat_mod.peaks(r.ms2_mzs, r.ms2_normalized_intensities, r.precursor_mz, max_pk, min_peaks=3)
                    if pk is None:
                        continue
                    mt, _ = v2_feat_mod.metadata(r.precursor_mz, r.adduct, r.ionization_mode, r.collision_energy_ev)
                    ad = add_fn(r.adduct)
                    xs.append(pk); ls.append(ln); ms.append(mt); ads.append(ad)
                except Exception:
                    continue
            if not xs:
                continue
            with torch.no_grad():
                X = torch.tensor(np.stack(xs), device=device, dtype=torch.float32)
                L = torch.tensor(ls, device=device, dtype=torch.long)
                M = torch.tensor(np.stack(ms), device=device, dtype=torch.float32)
                A = torch.tensor(ads, device=device, dtype=torch.long)
                z, p = net.encode_spectra(X, L, M, A)
                spec_reps[mname][k] = (z.mean(0).cpu().numpy(), p.mean(0).cpu().numpy())

    fp2_needed = fp2[needed_arr].astype(np.float32)
    aux_needed = np.concatenate([fp2[needed_arr], fp3[needed_arr], maccs[needed_arr]], axis=1).astype(np.float32)

    def eval_task(title, keys, cand_map):
        print(f'\n--- {title} ({len(keys)} mols) ---')
        per_model_z = {m: {} for m in models}
        for k in keys:
            cands = cand_map[k]
            loc = np.array([global_to_local[int(g)] for g in cands], dtype=np.int32)
            t_loc = int(np.flatnonzero(cands == key_to_idx[k])[0])
            cfp2 = fp2_needed[loc]
            cfp_aux = aux_needed[loc]
            for mname, (_, _, cfg, _, _) in models.items():
                z_m, p_m = spec_reps[mname][k]
                cos = mol_embs[mname][loc] @ z_m
                if len(p_m) == cfp_aux.shape[1]:
                    fps = (cfp_aux @ p_m) / float(len(p_m))
                else:
                    fps = (cfp2 @ p_m) / float(cfg.get('fp2_bits', cfg.get('fp_bits', 2048)))
                sc = cos / float(cfg['temperature']) + float(cfg['fp_score_weight']) * fps
                z_sc = (sc - sc.mean()) / (sc.std() + 1e-9)
                per_model_z[mname][k] = (z_sc, t_loc)

        combos = [
            ('v1_full', {'v1_full': 1.0}),
            ('v80_full', {'v80_full': 1.0}),
            ('V2', {'V2': 1.0}),
            ('V2.1', {'V2.1': 1.0}),
            ('0.5*v1 + 0.5*v80', {'v1_full': 0.5, 'v80_full': 0.5}),
            ('0.25*v1 + 0.25*v80 + 0.50*V2', {'v1_full': 0.25, 'v80_full': 0.25, 'V2': 0.50}),
            ('0.25*v1 + 0.25*v80 + 0.50*V2.1', {'v1_full': 0.25, 'v80_full': 0.25, 'V2.1': 0.50}),
            ('0.25*v1+0.25*v80+0.25*V2+0.25*V2.1', {'v1_full': 0.25, 'v80_full': 0.25, 'V2': 0.25, 'V2.1': 0.25}),
            ('0.5*V2 + 0.5*V2.1', {'V2': 0.5, 'V2.1': 0.5}),
        ]
        if 'V2.2' in models:
            combos.extend([
                ('V2.2', {'V2.2': 1.0}),
                ('0.25*v1 + 0.25*v80 + 0.50*V2.2', {'v1_full': 0.25, 'v80_full': 0.25, 'V2.2': 0.50}),
                ('0.25*v1+0.25*v80+0.25*V2+0.25*V2.2', {'v1_full': 0.25, 'v80_full': 0.25, 'V2': 0.25, 'V2.2': 0.25}),
                ('0.5*V2 + 0.5*V2.2', {'V2': 0.5, 'V2.2': 0.5}),
            ])
        if 'V2.3' in models:
            combos.extend([
                ('V2.3', {'V2.3': 1.0}),
                ('0.25*v1 + 0.25*v80 + 0.50*V2.3', {'v1_full': 0.25, 'v80_full': 0.25, 'V2.3': 0.50}),
                ('0.5*V2.2 + 0.5*V2.3', {'V2.2': 0.5, 'V2.3': 0.5}),
                ('0.25*v1+0.25*v80+0.25*V2.2+0.25*V2.3', {'v1_full': 0.25, 'v80_full': 0.25, 'V2.2': 0.25, 'V2.3': 0.25}),
            ])
        if 'V2.4' in models:
            combos.extend([
                ('V2.4', {'V2.4': 1.0}),
                ('0.25*v1 + 0.25*v80 + 0.50*V2.4', {'v1_full': 0.25, 'v80_full': 0.25, 'V2.4': 0.50}),
                ('0.5*V2.3 + 0.5*V2.4', {'V2.3': 0.5, 'V2.4': 0.5}),
                ('V2.2+V2.3+V2.4 (equal)', {'V2.2': 1/3, 'V2.3': 1/3, 'V2.4': 1/3}),
                ('0.2*v1+0.2*v80+0.2*(V22+V23+V24)', {'v1_full': 0.2, 'v80_full': 0.2, 'V2.2': 0.2, 'V2.3': 0.2, 'V2.4': 0.2}),
            ])
        if 'V2.5' in models:
            combos.extend([
                ('V2.5', {'V2.5': 1.0}),
                ('0.25*v1 + 0.25*v80 + 0.50*V2.5', {'v1_full': 0.25, 'v80_full': 0.25, 'V2.5': 0.50}),
                ('0.5*V2.4 + 0.5*V2.5', {'V2.4': 0.5, 'V2.5': 0.5}),
                ('0.25*v1+0.25*v80+0.25*V2.4+0.25*V2.5', {'v1_full': 0.25, 'v80_full': 0.25, 'V2.4': 0.25, 'V2.5': 0.25}),
                ('0.25*V2.2+0.25*V2.3+0.25*V2.4+0.25*V2.5', {'V2.2': 0.25, 'V2.3': 0.25, 'V2.4': 0.25, 'V2.5': 0.25}),
            ])
        if 'V2.6' in models:
            combos.extend([
                ('V2.6', {'V2.6': 1.0}),
                ('0.5*V2.5 + 0.5*V2.6', {'V2.5': 0.5, 'V2.6': 0.5}),
                ('V2.4+V2.5+V2.6 (equal)', {'V2.4': 1/3, 'V2.5': 1/3, 'V2.6': 1/3}),
                ('0.25*v1+0.25*v80+0.5*(V24+V25+V26)', {'v1_full': 0.25, 'v80_full': 0.25, 'V2.4': 1/6, 'V2.5': 1/6, 'V2.6': 1/6}),
            ])
        for label, weights in combos:
            mrrs_all, top1_all, mrrs_pos, mrrs_neg = [], [], [], []
            for k in keys:
                comb = None
                t_loc = None
                for mname, w in weights.items():
                    z_sc, tl = per_model_z[mname][k]
                    t_loc = tl
                    comb = z_sc * w if comb is None else (comb + z_sc * w)
                mrr, t1 = mrr_at_25(comb, t_loc)
                mrrs_all.append(mrr)
                top1_all.append(t1)
                if k in has_neg_key:
                    mrrs_neg.append(mrr)
                else:
                    mrrs_pos.append(mrr)
            print(
                f'{label:<36s} | MRR@25: {np.mean(mrrs_all):.4f} | Top1: {np.mean(top1_all):.4f} '
                f'| Pos({len(mrrs_pos)}): {np.mean(mrrs_pos):.4f} | HasNeg({len(mrrs_neg)}): {np.mean(mrrs_neg):.4f}'
            )

    eval_task('Same-Formula (>=10 isomers) [V2 pool 273k]', sf_keys, sf_cands_v2)
    eval_task('Same-Formula (>=10 isomers) [V2.1 pool 765k]', sf_keys, sf_cands_v21)
    eval_task('10-ppm Window (>=10 cands)  [V2 pool 273k]', ppm_keys, ppm_cands_v2)
    eval_task('10-ppm Window (>=10 cands)  [V2.1 pool 765k]', ppm_keys, ppm_cands_v21)


@torch.inference_mode()
def score_unseen_validation(device, mols_df, fp2, fp3, maccs, desc):
    """Run strictly unseen validation on 400 mols in V2.val ∩ v1.val."""
    print('\n=== BENCHMARK 2: Strictly Unseen Validation (400 mols in V2.val ∩ v1.val) ===')
    v1_mols = pd.read_parquet(V1_BUNDLE / 'molecules.parquet')
    v1_val_keys = set(v1_mols.loc[v1_mols.split == 'validation', 'key'].values)

    n_v2 = int((mols_df.split != 'decoy').sum())
    v2_df = mols_df.iloc[:n_v2]
    v2_fc = v2_df.groupby('formula').size().to_dict()

    v2_formula_groups = {}
    for i, f in enumerate(v2_df['formula'].values):
        v2_formula_groups.setdefault(f, []).append(i)
    v21_formula_groups = {}
    for i, f in enumerate(mols_df['formula'].values):
        v21_formula_groups.setdefault(f, []).append(i)

    sp_df = pd.read_parquet(DATA_V21 / 'spectra.parquet')
    val_sp = sp_df[sp_df.split == 'validation']
    val_sp_by_mol = {}
    for r in val_sp.itertuples(index=False):
        val_sp_by_mol.setdefault(int(r.mol_idx), []).append(r)

    shared_val = mols_df[
        (mols_df.split == 'validation')
        & (mols_df.key.isin(v1_val_keys))
        & (mols_df.formula.map(lambda f: v2_fc.get(f, 0) >= 10))
    ].copy()
    shared_idx = [int(i) for i in shared_val.index if int(i) in val_sp_by_mol]
    rng = np.random.default_rng(20261202)
    sample_idx = sorted(rng.choice(shared_idx, size=min(400, len(shared_idx)), replace=False).tolist())
    print(f'Eligible shared val mols w/ >=10 same-formula isomers: {len(shared_idx):,}; sampled: {len(sample_idx)}')

    # Filter spectra rows to map to mmapped peaks.bin / metadata.bin
    sp_rows_all = sp_df.index.values  # position 0..len(sp_df)-1 matches binary memmap rows
    val_pos_by_mol = {}
    for pos, r in enumerate(sp_df.itertuples(index=False)):
        if r.mol_idx in set(sample_idx):
            val_pos_by_mol.setdefault(int(r.mol_idx), []).append((pos, int(r.length), int(r.adduct_id)))

    peaks_mm = np.memmap(DATA_V21 / 'peaks.bin', dtype='<f2', mode='r', shape=(len(sp_df), 96, 4))
    meta_mm = np.memmap(DATA_V21 / 'metadata.bin', dtype='<f4', mode='r', shape=(len(sp_df), 4))

    needed_idx = set()
    for mid in sample_idx:
        f = mols_df.loc[mid, 'formula']
        needed_idx.update(v21_formula_groups[f])
    needed_arr = np.array(sorted(needed_idx), dtype=np.int32)
    g2l = {int(g): i for i, g in enumerate(needed_arr)}
    fp2_needed = fp2[needed_arr].astype(np.float32)
    aux_needed = np.concatenate([fp2[needed_arr], fp3[needed_arr], maccs[needed_arr]], axis=1).astype(np.float32)
    print(f'Unique same-formula candidate molecules in V2.1 pool: {len(needed_arr):,}')

    v1_adduct_map = {1: 1, 2: 2, 3: 3, 4: 4, 5: 5, 6: 6, 7: 7, 9: 8, 10: 9, 11: 10}

    net_v1, _, cfg_v1 = load_legacy_scorer('_v_v1', V1_BUNDLE, 'best_validation_model.pt', 'config.json', device)
    net_v2, cfg_v2 = load_v2_scorer(V2_DIR, 'best_val_model.pt', device)
    net_v21, cfg_v21 = load_v2_scorer(V21_DIR, 'best_val_model.pt', device)

    eval_models = [
        ('v1_val', net_v1, cfg_v1, False, lambda a: v1_adduct_map.get(a, 0)),
        ('V2', net_v2, cfg_v2, True, lambda a: a if a <= 11 else 0),
        ('V2.1', net_v21, cfg_v21, True, lambda a: a),
    ]
    if (V22_DIR / 'best_val_model.pt').exists():
        net_v22, cfg_v22 = load_v2_scorer(V22_DIR, 'best_val_model.pt', device)
        eval_models.append(('V2.2', net_v22, cfg_v22, True, lambda a: a))
    if (V23_DIR / 'best_val_model.pt').exists():
        net_v23, cfg_v23 = load_v2_scorer(V23_DIR, 'best_val_model.pt', device)
        eval_models.append(('V2.3', net_v23, cfg_v23, True, lambda a: a))
    if (V24_DIR / 'best_val_model.pt').exists():
        net_v24, cfg_v24 = load_v2_scorer(V24_DIR, 'best_val_model.pt', device)
        eval_models.append(('V2.4', net_v24, cfg_v24, True, lambda a: a))
    if (V25_DIR / 'best_val_model.pt').exists():
        net_v25, cfg_v25 = load_v2_scorer(V25_DIR, 'best_val_model.pt', device)
        eval_models.append(('V2.5', net_v25, cfg_v25, True, lambda a: a))
    if (V26_DIR / 'best_val_model.pt').exists():
        net_v26, cfg_v26 = load_v2_scorer(V26_DIR, 'best_val_model.pt', device)
        eval_models.append(('V2.6', net_v26, cfg_v26, True, lambda a: a))

    emb_bank = {}
    spec_bank = {m[0]: {} for m in eval_models}
    for mname, net, cfg, is_v2, remap in eval_models:
        emb_bank[mname] = encode_mol_bank(net, is_v2, fp2, fp3, maccs, desc, needed_arr, device)
        for mid in sample_idx:
            recs = val_pos_by_mol[mid]
            pos = [r[0] for r in recs]
            lens = [r[1] for r in recs]
            adds = [remap(r[2]) for r in recs]
            xs = np.array(peaks_mm[pos], dtype=np.float32)
            ms = np.array(meta_mm[pos], dtype=np.float32)
            X = torch.from_numpy(xs).to(device)
            L = torch.tensor(lens, device=device, dtype=torch.long)
            M = torch.from_numpy(ms).to(device)
            A = torch.tensor(adds, device=device, dtype=torch.long)
            z, p = net.encode_spectra(X, L, M, A)
            spec_bank[mname][mid] = (z.mean(0).cpu().numpy(), p.mean(0).cpu().numpy())

    for pool_label, grp_map in [('V2 Pool (273k)', v2_formula_groups), ('V2.1 Pool (765k incl. external decoys)', v21_formula_groups)]:
        print(f'\n--- Unseen Validation Same-Formula (>=10) [{pool_label}] ---')
        for mname, _, cfg, _, _ in eval_models:
            mrrs, top1s, mrr_neg = [], [], []
            for mid in sample_idx:
                f = mols_df.loc[mid, 'formula']
                cands = np.array(grp_map[f], dtype=np.int32)
                loc = np.array([g2l[int(g)] for g in cands], dtype=np.int32)
                t_loc = int(np.flatnonzero(cands == mid)[0])
                z_m, p_m = spec_bank[mname][mid]
                cos = emb_bank[mname][loc] @ z_m
                if len(p_m) == aux_needed.shape[1]:
                    fps = (aux_needed[loc] @ p_m) / float(len(p_m))
                else:
                    fps = (fp2_needed[loc] @ p_m) / float(cfg.get('fp2_bits', cfg.get('fp_bits', 2048)))
                sc = cos / float(cfg['temperature']) + float(cfg['fp_score_weight']) * fps
                mrr, t1 = mrr_at_25(sc, t_loc)
                mrrs.append(mrr)
                top1s.append(t1)
                # Negative mode check via metadata pol < 0
                recs = val_pos_by_mol[mid]
                if any(meta_mm[r[0], 3] < 0 for r in recs):
                    mrr_neg.append(mrr)
            print(f'{mname:<12s} | MRR@25: {np.mean(mrrs):.4f} | Top1: {np.mean(top1s):.4f} | HasNeg({len(mrr_neg)}): {np.mean(mrr_neg):.4f}')


def main():
    device = torch.device('cuda' if torch.cuda.is_available() else 'cpu')
    print('Device:', device)
    mols_df = pd.read_parquet(DATA_V21 / 'molecules.parquet')
    fp2 = np.load(DATA_V21 / 'fp2.npy', mmap_mode='r')
    fp3 = np.load(DATA_V21 / 'fp3.npy', mmap_mode='r')
    maccs = np.load(DATA_V21 / 'maccs.npy', mmap_mode='r')
    desc = np.load(DATA_V21 / 'desc.npy', mmap_mode='r')

    spec = importlib.util.spec_from_file_location('v2_dist_features', ROOT / 'dist/sovereign_scorer_v2_dataset/features.py')
    v2_feat_mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(v2_feat_mod)

    score_panel(device, mols_df, fp2, fp3, maccs, desc, v2_feat_mod)
    score_unseen_validation(device, mols_df, fp2, fp3, maccs, desc)


if __name__ == '__main__':
    main()
