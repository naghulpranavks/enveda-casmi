"""Focused local ablation of JN4 + Sovereign Scorer V2.4+V2.5+V2.6 on top of 0.531.

Uses only cached files from scratch/out_0531_val_harness/ (runs in ~2 seconds):
  - val_bundle.tar.gz
  - val_hit_cache.json
  - val_v2456_scores.json

Fixes the "dual" -> "dual_mode" stratum bug from ablate_neon17_local.py and tests:
  1. Stratum-gated KEEP1=True (weak & lib>=0.80 untouched; JN4 on blind; JN4 + V2456 on notrest non-blind)
  2. Strict unanimous Rank-1 swap guards on notrest non-blind only (with per-flip audit)
  3. 5-fold OOF validation to guard against overfitting to the 200 val molecules
"""
import io
import json
import tarfile
from pathlib import Path

import numpy as np
import pandas as pd


def _zscore(v: np.ndarray, valid: np.ndarray) -> np.ndarray:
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


def load_data():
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
        str(mid): float(val)
        for mid, val in ev_df.groupby('molecule_id')['library_max'].max().items()
        if np.isfinite(val)
    }
    col = 'smiles' if 'smiles' in sub_df.columns else sub_df.columns[1]
    base_lists = {
        str(m): [t.strip() for t in str(s).split(';') if t.strip()][:25]
        for m, s in zip(sub_df['molecule_id'], sub_df[col])
    }
    hit_cache = json.loads((base_dir / 'val_hit_cache.json').read_text())
    v2456 = json.loads((base_dir / 'val_v2456_scores.json').read_text())
    return gt, e160, lib_max, base_lists, hit_cache, v2456


def build_valid_masks(base_lists):
    from rdkit import Chem, RDLogger
    RDLogger.DisableLog('rdApp.*')
    return {
        mid: np.array([Chem.MolFromSmiles(str(s)) is not None for s in cands[:25]], dtype=bool)
        for mid, cands in base_lists.items()
    }


def build_hit_lookup(base_lists, hit_cache, mode='tau'):
    return {
        mid: {s: bool(h) for s, h in zip(cands[:25], hit_cache[mid][mode])}
        for mid, cands in base_lists.items()
    }


def eval_fast(cand_lists, mids, hit_lookup):
    rrs = np.zeros(len(mids), dtype=np.float64)
    t1 = np.zeros(len(mids), dtype=np.float64)
    t5 = np.zeros(len(mids), dtype=np.float64)
    for i, mid in enumerate(mids):
        hm = hit_lookup[mid]
        for r, smi in enumerate(cand_lists[mid][:25], 1):
            if hm.get(smi, False):
                rrs[i] = 1.0 / r
                t1[i] = float(r == 1)
                t5[i] = float(r <= 5)
                break
    return rrs, t1, t5


def precompute_signals(mids, base_lists, e160, v2456, valid_by_mid):
    jn4_weights = [('v10', 0.48), ('v9', 0.22), ('cp', 0.16), ('v11', 0.14)]
    jn4_src = {
        'v10': e160.get('_v10_out') or {},
        'v9': e160.get('_v9_out') or {},
        'cp': e160.get('_cp_out') or {},
        'v11': e160.get('_v11_out') or {},
    }
    ice_src = e160.get('_ice_out') or {}
    gl_src = e160.get('_gl_out') or {}

    sigs = {}
    for mid in mids:
        top25 = base_lists[mid]
        K = len(top25)
        valid = valid_by_mid[mid]

        jn_lin = np.zeros(K, dtype=np.float64)
        jn_wsum = 0.0
        for jk, jw in jn4_weights:
            zj = _zscore_dict(top25, (jn4_src.get(jk) or {}).get(mid), valid)
            if zj is not None:
                jn_lin += jw * zj
                jn_wsum += jw
        z_jn4 = _zscore(jn_lin / jn_wsum, valid) if jn_wsum > 0 else None

        zi = _zscore_dict(top25, ice_src.get(mid), valid)
        zg = _zscore_dict(top25, gl_src.get(mid), valid)
        ig = [z for z in (zi, zg) if z is not None]
        z_ig = _zscore(np.mean(ig, axis=0), valid) if ig else None

        v2_sigs = {}
        for mode in ('comb', 'cos', 'fp'):
            arrs = []
            for ck in ('v2_4', 'v2_5', 'v2_6'):
                if ck in v2456 and mid in v2456[ck][mode]:
                    a = np.asarray(v2456[ck][mode][mid], dtype=np.float64)[:K]
                    if len(a) == K:
                        arrs.append(_zscore(a, valid))
            v2_sigs[mode] = _zscore(np.mean(arrs, axis=0), valid) if arrs else None

        sigs[mid] = {'jn4': z_jn4, 'ig': z_ig, 'v2': v2_sigs}
    return sigs


def run_policy(
    mids,
    base_lists,
    sigs,
    weak_set,
    blind_set,
    lib_max,
    valid_by_mid,
    w_v2=0.35,
    w_ig=0.0,
    w_log=0.31,
    v2_mode='comb',
    lib_shield_tau=0.80,
    touch_weak=False,
    r1_swap_margin=None,
    r1_require_unanimous=True,
):
    out_lists = {}
    r1_flips = []

    for mid in mids:
        top25 = base_lists[mid]
        K = len(top25)
        if K <= 1 or lib_max.get(mid, 0.0) >= lib_shield_tau:
            out_lists[mid] = top25
            continue
        if (not touch_weak) and (mid in weak_set):
            out_lists[mid] = top25
            continue

        valid = valid_by_mid[mid]
        s = sigs[mid]
        z_jn4 = s['jn4']
        z_ig = s['ig']
        z_v2 = None if (mid in blind_set) else s['v2'].get(v2_mode)

        # Build linear z-score signal (V2 gated OFF on blind)
        parts = []
        if z_jn4 is not None:
            parts.append((1.0 - (w_v2 if z_v2 is not None else 0.0), z_jn4))
        if z_v2 is not None and w_v2 > 0.0:
            parts.append((w_v2, z_v2))
        if not parts:
            out_lists[mid] = top25
            continue

        lin = sum(w * arr for w, arr in parts)
        if z_ig is not None and w_ig > 0.0:
            lin = (1.0 - w_ig) * _zscore(lin, valid) + w_ig * z_ig
        sig = _zscore(lin, valid)

        ix = np.arange(K, dtype=np.float64)
        sc = -np.log1p(ix) + w_log * sig

        # Default: KEEP1=True
        order = np.concatenate([[0], 1 + np.argsort(-sc[1:], kind='stable')])

        # Optional: strict guarded Rank-1 swap ONLY on notrest non-blind
        if (r1_swap_margin is not None) and (mid not in blind_set) and (mid not in weak_set):
            if z_jn4 is not None and z_v2 is not None:
                best_jn = int(np.argmax(z_jn4))
                best_v2 = int(np.argmax(z_v2))
                best_comb = int(np.argmax(sig))
                cand = best_comb
                ok_agree = (best_jn == best_v2 == cand) if r1_require_unanimous else (
                    (z_jn4[cand] > z_jn4[0]) and (z_v2[cand] > z_v2[0])
                )
                margin = float(sig[cand] - sig[0])
                if cand != 0 and valid[cand] and ok_agree and margin >= r1_swap_margin:
                    rest = [i for i in order if i != cand]
                    order = np.array([cand] + rest, dtype=int)
                    r1_flips.append((mid, cand, margin, float(z_jn4[cand] - z_jn4[0]), float(z_v2[cand] - z_v2[0])))

        out_lists[mid] = [top25[i] for i in order]
    return out_lists, r1_flips


def main():
    gt, e160, lib_max, base_lists, hit_cache, v2456 = load_data()
    mids = sorted(gt.keys())
    weak_set = set(e160.get('_weak_ids', []))
    blind_set = set(e160.get('_blind_ids', []))
    valid_by_mid = build_valid_masks(base_lists)
    hit_lookup = build_hit_lookup(base_lists, hit_cache, mode='tau')
    sigs = precompute_signals(mids, base_lists, e160, v2456, valid_by_mid)

    b_rr, b_t1, b_t5 = eval_fast(base_lists, mids, hit_lookup)

    strata = np.array([gt[m]['mode_stratum'] for m in mids])
    nolib = np.array([not bool(gt[m]['has_public_lib']) for m in mids])
    weak_m = np.array([m in weak_set for m in mids])
    blind_m = np.array([m in blind_set for m in mids])
    pos_nl = (strata == 'pos_only') & nolib
    dual_nl = (strata == 'dual_mode') & nolib

    print(f'[0.531 base] MRR25={b_rr.mean():.5f} | Top1={b_t1.mean():.4f} ({int(b_t1.sum())}/200) | Top5={b_t5.mean():.4f}')
    print(f'[strata] pos_nl={pos_nl.sum()} dual_nl={dual_nl.sum()} weak={weak_m.sum()} notrest={(~weak_m).sum()} blind={blind_m.sum()}')

    def report(label, clists, flips=None):
        c_rr, c_t1, _ = eval_fast(clists, mids, hit_lookup)
        diff = c_rr - b_rr
        rng = np.random.default_rng(42)
        n = len(diff)
        boot = np.array([diff[rng.integers(0, n, n)].mean() for _ in range(2000)])
        ci = [round(float(np.quantile(boot, 0.025)), 5), round(float(np.quantile(boot, 0.975)), 5)]
        wins = int((diff > 1e-12).sum())
        losses = int((diff < -1e-12).sum())
        r1_ch = sum(clists[m][0] != base_lists[m][0] for m in mids)
        ch = sum(clists[m] != base_lists[m] for m in mids)
        print(
            f'{label:34s} | MRR={c_rr.mean():.5f} (d531={diff.mean():+.5f} CI={ci} W/L={wins:2d}/{losses:2d}) '
            f'| r1={r1_ch:2d} ch={ch:3d} '
            f'| notrest={diff[~weak_m].mean():+.5f} pos_nl={diff[pos_nl].mean():+.5f} '
            f'dual_nl={diff[dual_nl].mean():+.5f} blind={diff[blind_m].mean():+.5f}'
        )
        if flips:
            for mid, cand, mrg, djn, dv2 in flips:
                hm = hit_lookup[mid]
                old_hit = hm.get(base_lists[mid][0], False)
                new_hit = hm.get(base_lists[mid][cand], False)
                tag = 'WIN' if (new_hit and not old_hit) else ('LOSS' if (old_hit and not new_hit) else 'NEUTRAL')
                print(f'    -> R1 flip [{tag:7s}] mid={mid} ({gt[mid]["mode_stratum"]}) rank {cand+1}->1 | margin={mrg:.2f} dJN4={djn:.2f} dV2={dv2:.2f}')
        return c_rr

    print('\n=== 1. Safe KEEP1=True (weak & lib>=0.80 untouched; V2 gated OFF on blind) ===')
    for label, kw in [
        ('JN4_only (notrest+blind)', dict(w_v2=0.0, w_log=0.31)),
        ('JN4 + V2456(0.20) comb', dict(w_v2=0.20, w_log=0.31, v2_mode='comb')),
        ('JN4 + V2456(0.30) comb', dict(w_v2=0.30, w_log=0.31, v2_mode='comb')),
        ('JN4 + V2456(0.40) comb', dict(w_v2=0.40, w_log=0.31, v2_mode='comb')),
        ('JN4 + V2456(0.50) comb', dict(w_v2=0.50, w_log=0.31, v2_mode='comb')),
        ('JN4 + V2456(0.35) cos_only', dict(w_v2=0.35, w_log=0.31, v2_mode='cos')),
        ('JN4 + V2456(0.35) + IG(0.15)', dict(w_v2=0.35, w_ig=0.15, w_log=0.31, v2_mode='comb')),
        ('JN4 + V2456(0.35) w_log=0.40', dict(w_v2=0.35, w_log=0.40, v2_mode='comb')),
        ('JN4 + V2456(0.35) w_log=0.50', dict(w_v2=0.35, w_log=0.50, v2_mode='comb')),
    ]:
        cl, _ = run_policy(mids, base_lists, sigs, weak_set, blind_set, lib_max, valid_by_mid, **kw)
        report(label, cl)

    print('\n=== 2. Guarded Rank-1 Swaps (notrest non-blind ONLY, unanimous JN4+V2456) ===')
    for mrg in (0.6, 0.8, 1.0, 1.2, 1.5):
        cl, flips = run_policy(
            mids, base_lists, sigs, weak_set, blind_set, lib_max, valid_by_mid,
            w_v2=0.35, w_log=0.31, v2_mode='comb', r1_swap_margin=mrg, r1_require_unanimous=True,
        )
        report(f'Unanimous R1 (margin>={mrg:.1f})', cl, flips=flips)

    print('\n=== 3. Relaxed Rank-1 Swaps (both JN4 & V2456 beat Rank 1, not strict argmax) ===')
    for mrg in (1.0, 1.2, 1.5):
        cl, flips = run_policy(
            mids, base_lists, sigs, weak_set, blind_set, lib_max, valid_by_mid,
            w_v2=0.35, w_log=0.31, v2_mode='comb', r1_swap_margin=mrg, r1_require_unanimous=False,
        )
        report(f'Both>R1 swap (margin>={mrg:.1f})', cl, flips=flips)

    # 5-fold OOF check over w_v2 in {0.0, 0.25, 0.35, 0.45} x w_log in {0.31, 0.40}
    print('\n=== 4. 5-Fold OOF Check (KEEP1=True, selecting w_v2 & w_log on 4 folds) ===')
    rng = np.random.default_rng(2026)
    perm = rng.permutation(len(mids))
    folds = np.array_split(perm, 5)
    grid = [(wv, wl) for wv in (0.0, 0.25, 0.35, 0.45) for wl in (0.31, 0.40)]
    rr_cache = {}
    for wv, wl in grid:
        cl, _ = run_policy(mids, base_lists, sigs, weak_set, blind_set, lib_max, valid_by_mid, w_v2=wv, w_log=wl)
        rr_cache[(wv, wl)] = eval_fast(cl, mids, hit_lookup)[0]

    oof_rr = np.zeros(len(mids), dtype=np.float64)
    for fi, te in enumerate(folds):
        tr = np.concatenate([folds[j] for j in range(5) if j != fi])
        best_cfg = max(grid, key=lambda cfg: rr_cache[cfg][tr].mean())
        oof_rr[te] = rr_cache[best_cfg][te]
        print(f'  Fold {fi}: best=(w_v2={best_cfg[0]:.2f}, w_log={best_cfg[1]:.2f}) | test_d531={(oof_rr[te] - b_rr[te]).mean():+.5f}')
    diff_oof = oof_rr - b_rr
    boot = np.array([diff_oof[rng.integers(0, len(diff_oof), len(diff_oof))].mean() for _ in range(2000)])
    ci = [round(float(np.quantile(boot, 0.025)), 5), round(float(np.quantile(boot, 0.975)), 5)]
    print(f'  OOF overall: MRR={oof_rr.mean():.5f} (d531={diff_oof.mean():+.5f} CI={ci} W/L={int((diff_oof>1e-12).sum())}/{int((diff_oof<-1e-12).sum())})')


if __name__ == '__main__':
    main()