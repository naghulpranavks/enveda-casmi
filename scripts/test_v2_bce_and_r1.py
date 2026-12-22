"""Fast local test (~15s on GPU):
1. Compare Sovereign Scorer V2.4+V2.5+V2.6 fingerprint scoring formulas (raw dot vs -BCE vs sigmoid cosine)
   on the 200 zero-leakage val molecules (fixing the .npz z['feats'] memory bug).
2. Test guarded unanimous Rank-1 swaps on top of the winning w_v2=0.50 KEEP1=True config.

Run from repo root:
    python scripts/test_v2_bce_and_r1.py
"""
import importlib.util
import io
import json
import sys
import tarfile
import time
from pathlib import Path

import numpy as np
import pandas as pd
import torch
from torch.nn import functional as F


def _zscore(v, valid):
    v = np.asarray(v, dtype=np.float64)
    ok = np.isfinite(v) & np.asarray(valid, dtype=bool)
    if ok.sum() < 2:
        return np.zeros(len(v), dtype=np.float64)
    sd = float(v[ok].std())
    if sd < 1e-8:
        return np.zeros(len(v), dtype=np.float64)
    out = np.zeros(len(v), dtype=np.float64)
    out[ok] = (v[ok] - float(v[ok].mean())) / sd
    return out


def _zscore_dict(top25, mdict, valid):
    if not mdict:
        return None
    arr = np.full(len(top25), np.nan, dtype=np.float64)
    for i, smi in enumerate(top25):
        val = mdict.get(smi)
        if val is not None:
            fv = float(val)
            if np.isfinite(fv):
                arr[i] = fv
    ok = np.isfinite(arr) & valid
    if ok.sum() < 2 or float(arr[ok].std()) < 1e-8:
        return None
    return _zscore(arr, ok)


def load_v2_modules():
    bdir = Path('dist/sovereign_scorer_v2_dataset')
    for nm in ('features', 'model'):
        spec = importlib.util.spec_from_file_location(f'_t_v2_{nm}', bdir / f'{nm}.py')
        mod = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = mod
        spec.loader.exec_module(mod)
    return sys.modules['_t_v2_features'], sys.modules['_t_v2_model']


def eval_mrr(cand_lists, mids, hit_lookup):
    rrs = np.zeros(len(mids), dtype=np.float64)
    for i, mid in enumerate(mids):
        hm = hit_lookup[mid]
        for r, smi in enumerate(cand_lists[mid][:25], 1):
            if hm.get(smi, False):
                rrs[i] = 1.0 / r
                break
    return rrs


def standalone_mrr(score_by_mid, mids, base_lists, hit_lookup, gt):
    rr, pos, dual, blind = [], [], [], []
    for m in mids:
        o = np.argsort(-np.asarray(score_by_mid[m]), kind='stable')
        hm = hit_lookup[m]
        t = base_lists[m][:25]
        r = 0
        for rk, idx in enumerate(o, 1):
            if hm.get(t[idx]):
                r = rk
                break
        v = 1.0 / r if r else 0.0
        rr.append(v)
        st = gt[m]['mode_stratum']
        if st == 'pos_only':
            pos.append(v)
        elif st == 'dual_mode':
            dual.append(v)
        else:
            blind.append(v)
    return np.mean(rr), np.mean(pos), np.mean(dual), np.mean(blind)


@torch.inference_mode()
def main():
    t0 = time.time()
    from rdkit import Chem, RDLogger
    RDLogger.DisableLog('rdApp.*')

    base_dir = Path('scratch/out_0531_val_harness')
    tf = tarfile.open(base_dir / 'val_bundle.tar.gz', 'r:gz')
    gt = json.loads(tf.extractfile('val_ground_truth.json').read())
    e160 = json.loads(tf.extractfile('val_e160_state.json').read())
    sub_df = pd.read_csv(io.BytesIO(tf.extractfile('submission.csv').read()), dtype=str, keep_default_na=False)
    ev_df = pd.read_parquet(
        io.BytesIO(tf.extractfile('frozen_candidate_evidence.parquet').read()),
        columns=['molecule_id', 'library_max'],
    )
    lib_max = {
        str(m): float(v)
        for m, v in ev_df.groupby('molecule_id')['library_max'].max().items()
        if np.isfinite(v)
    }
    col = 'smiles' if 'smiles' in sub_df.columns else sub_df.columns[1]
    base_lists = {
        str(m): [t.strip() for t in str(s).split(';') if t.strip()][:25]
        for m, s in zip(sub_df['molecule_id'], sub_df[col])
    }
    hit_cache = json.loads((base_dir / 'val_hit_cache.json').read_text())
    mids = sorted(gt.keys())
    weak_set = set(e160.get('_weak_ids', []))
    blind_set = set(e160.get('_blind_ids', []))
    valid_by_mid = {
        m: np.array([Chem.MolFromSmiles(s) is not None for s in base_lists[m][:25]], dtype=bool)
        for m in mids
    }
    hit_lookup = {
        m: {s: bool(h) for s, h in zip(base_lists[m][:25], hit_cache[m]['tau'])}
        for m in mids
    }
    b_rr = eval_mrr(base_lists, mids, hit_lookup)

    # Load cached molecule features cleanly (FIX: materialize arrays ONCE outside loop!)
    z_np = np.load(base_dir / 'val_v2_mfeat.npz', allow_pickle=False)
    smiles_arr = z_np['smiles'].tolist()
    feats_arr = z_np['feats']
    mfeat = {s: feats_arr[i] for i, s in enumerate(smiles_arr)}
    del feats_arr, smiles_arr
    z_np.close()
    print(f'Loaded {len(mfeat)} cached mol features in {time.time()-t0:.1f}s', flush=True)

    feat, v2mod = load_v2_modules()
    q = pd.read_parquet(base_dir / 'val_test.parquet')
    q['molecule_id'] = q['molecule_id'].astype(str)
    spec_by_mid = {}
    for mid, qdf in q.groupby('molecule_id', sort=False):
        recs = []
        for min_pk in (3, 1):
            recs = []
            for row in qdf.itertuples(index=False):
                try:
                    pk, n = feat.peaks(row.ms2_mzs, row.ms2_normalized_intensities, row.precursor_mz, 96, min_peaks=min_pk)
                    if pk is None or n < min_pk:
                        continue
                    mt, ad = feat.metadata(row.precursor_mz, row.adduct, row.ionization_mode, row.collision_energy_ev)
                    recs.append((pk, n, mt, ad))
                except Exception:
                    continue
            if recs:
                break
        spec_by_mid[mid] = recs

    device = 'cuda' if torch.cuda.is_available() else 'cpu'
    ckpts = [
        Path('models/sovereign_scorer_v2_4/best_val_model.pt'),
        Path('models/sovereign_scorer_v2_5/best_val_model.pt'),
        Path('models/sovereign_scorer_v2_6/best_val_model.pt'),
    ]

    # Collect per-formula z-scores averaged across v2_4, v2_5, v2_6
    formulas = ('raw_dot', 'neg_bce', 'sig_cos', 'cos_only')
    ens = {f: {m: np.zeros(len(base_lists[m]), dtype=np.float64) for m in mids} for f in formulas}

    for ck_p in ckpts:
        ck = torch.load(ck_p, map_location=device, weights_only=False)
        cfg = ck['cfg']
        net = v2mod._build_member(cfg).to(device)
        net.load_state_dict(ck['state_dict'])
        net.eval()
        aux_bits = int(cfg.get('aux_bits', cfg['fp2_bits']))
        temp = float(cfg['temperature'])
        fp_w = float(cfg['fp_score_weight'])

        for mid in mids:
            t = base_lists[mid][:25]
            K = len(t)
            recs = spec_by_mid.get(mid, [])
            if not recs:
                continue
            f_full = torch.as_tensor(np.stack([mfeat[s] for s in t]), device=device, dtype=torch.float32)
            f_fp = f_full[:, :aux_bits]  # (K, B)
            mol_emb = net.encode_molecules(f_full)  # (K, D)

            x = torch.as_tensor(np.stack([r[0] for r in recs]), device=device, dtype=torch.float32)
            lengths = torch.as_tensor([r[1] for r in recs], device=device, dtype=torch.long)
            meta = torch.as_tensor(np.stack([r[2] for r in recs]), device=device, dtype=torch.float32)
            adduct = torch.as_tensor([r[3] for r in recs], device=device, dtype=torch.long)
            z, p = net.encode_spectra(x, lengths, meta, adduct)  # (S, D), (S, B)

            cos = (z @ mol_emb.T).mean(0)  # (K,)
            # 1) Current raw dot product
            fp_raw = (p @ f_fp.T / aux_bits).mean(0)
            s_raw = (cos / temp + fp_w * fp_raw).cpu().numpy()

            # 2) Exact negative BCE: mean over spectra & bits of -(y*log(sig(p)) + (1-y)*log(1-sig(p)))
            #    = (p @ f_fp.T - softplus(p).sum(1, keepdim=True)) / aux_bits
            softp = F.softplus(p).sum(dim=1, keepdim=True)  # (S, 1)
            fp_bce = ((p @ f_fp.T - softp) / aux_bits).mean(0)
            s_bce = (cos / temp + fp_w * fp_bce).cpu().numpy()

            # 3) Sigmoid cosine similarity between predicted probabilities and true binary FP
            p_sig = torch.sigmoid(p)
            p_n = F.normalize(p_sig, dim=-1)
            f_n = F.normalize(f_fp, dim=-1)
            fp_scos = (p_n @ f_n.T).mean(0)
            s_scos = (cos / temp + fp_w * fp_scos).cpu().numpy()

            s_cos = cos.cpu().numpy()

            vm = valid_by_mid[mid]
            ens['raw_dot'][mid] += _zscore(s_raw, vm) / len(ckpts)
            ens['neg_bce'][mid] += _zscore(s_bce, vm) / len(ckpts)
            ens['sig_cos'][mid] += _zscore(s_scos, vm) / len(ckpts)
            ens['cos_only'][mid] += _zscore(s_cos, vm) / len(ckpts)

    print(f'\n=== 1. V2.4+V2.5+V2.6 Standalone MRR by FP Formula ({time.time()-t0:.1f}s) ===')
    for f in formulas:
        m_all, m_pos, m_dual, m_blind = standalone_mrr(ens[f], mids, base_lists, hit_lookup, gt)
        print(f'  {f:10s} | all={m_all:.5f} (pos={m_pos:.4f} dual={m_dual:.4f} blind={m_blind:.4f})')

    # Precompute JN4
    jn4_weights = [('v10', 0.48), ('v9', 0.22), ('cp', 0.16), ('v11', 0.14)]
    jn4_src = {k: e160.get(f'_{k}_out') or {} for k, _ in jn4_weights}
    z_jn4 = {}
    for mid in mids:
        top25 = base_lists[mid]
        vm = valid_by_mid[mid]
        jl, jw = np.zeros(len(top25)), 0.0
        for jk, w in jn4_weights:
            zj = _zscore_dict(top25, jn4_src[jk].get(mid), vm)
            if zj is not None:
                jl += w * zj
                jw += w
        z_jn4[mid] = _zscore(jl / jw, vm) if jw > 0 else None

    strata = np.array([gt[m]['mode_stratum'] for m in mids])
    nolib = np.array([not bool(gt[m]['has_public_lib']) for m in mids])
    weak_m = np.array([m in weak_set for m in mids])
    blind_m = np.array([m in blind_set for m in mids])
    dual_nl = (strata == 'dual_mode') & nolib

    def eval_fusion(label, formula='raw_dot', w_v2=0.50, w_log=0.31, r1_margin=None, r1_min_each=0.0):
        out = {}
        flips = []
        for mid in mids:
            top25 = base_lists[mid]
            K = len(top25)
            if K <= 2 or lib_max.get(mid, 0.0) >= 0.80 or (mid in weak_set):
                out[mid] = top25
                continue
            vm = valid_by_mid[mid]
            zj = z_jn4[mid]
            zv = None if (mid in blind_set) else _zscore(ens[formula][mid], vm)
            if zj is not None and zv is not None:
                sig = _zscore((1.0 - w_v2) * zj + w_v2 * zv, vm)
            elif zj is not None:
                sig = zj
            else:
                out[mid] = top25
                continue
            ix = np.arange(K, dtype=np.float64)
            sc = -np.log1p(ix) + w_log * sig
            order = np.concatenate([[0], 1 + np.argsort(-sc[1:], kind='stable')])

            if r1_margin is not None and (mid not in blind_set) and zj is not None and zv is not None:
                c = int(np.argmax(sig))
                if c != 0 and vm[c] and int(np.argmax(zj)) == c and int(np.argmax(zv)) == c:
                    mrg = float(sig[c] - sig[0])
                    dj = float(zj[c] - zj[0])
                    dv = float(zv[c] - zv[0])
                    if mrg >= r1_margin and min(dj, dv) >= r1_min_each:
                        order = np.array([c] + [i for i in order if i != c], dtype=int)
                        flips.append((mid, c, mrg, dj, dv))
            out[mid] = [top25[i] for i in order]

        c_rr = eval_mrr(out, mids, hit_lookup)
        diff = c_rr - b_rr
        rng = np.random.default_rng(42)
        boot = np.array([diff[rng.integers(0, len(diff), len(diff))].mean() for _ in range(2000)])
        ci = [round(float(np.quantile(boot, 0.025)), 5), round(float(np.quantile(boot, 0.975)), 5)]
        w, l = int((diff > 1e-12).sum()), int((diff < -1e-12).sum())
        print(
            f'  {label:36s} | MRR={c_rr.mean():.5f} (d531={diff.mean():+.5f} CI={ci} W/L={w:2d}/{l:2d}) '
            f'| r1={len(flips)} | dual_nl={diff[dual_nl].mean():+.5f} blind={diff[blind_m].mean():+.5f}'
        )
        for mid, c, mrg, dj, dv in flips:
            hm = hit_lookup[mid]
            tag = 'WIN' if (hm.get(base_lists[mid][c]) and not hm.get(base_lists[mid][0])) else (
                'LOSS' if (hm.get(base_lists[mid][0]) and not hm.get(base_lists[mid][c])) else 'NEUTRAL'
            )
            print(f'      -> R1 [{tag:7s}] {mid} ({gt[mid]["mode_stratum"]}) rank {c+1}->1 | mrg={mrg:.2f} dJN4={dj:.2f} dV2={dv:.2f}')

    print('\n=== 2. On Top of 0.531 (w_v2=0.50, KEEP1=True) by FP Formula ===')
    for f in formulas:
        eval_fusion(f'KEEP1=True ({f})', formula=f, w_v2=0.50)

    print('\n=== 3. Guarded Unanimous Rank-1 Swap at w_v2=0.50 (raw_dot vs neg_bce vs sig_cos) ===')
    for f in ('raw_dot', 'neg_bce', 'sig_cos'):
        for mrg, me in [(0.8, 0.25), (1.0, 0.25)]:
            eval_fusion(f'R1 {f} mrg>={mrg} min>={me}', formula=f, w_v2=0.50, r1_margin=mrg, r1_min_each=me)


if __name__ == '__main__':
    main()