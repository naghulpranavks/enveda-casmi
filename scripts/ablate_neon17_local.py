"""Fast offline ablation & stratum diagnostics on cached 200-molecule NEON17 scores.

Uses precomputed scratch/out_0531_val_harness/val_hit_cache.json (tau + raw truth)
so all evaluations & 2000-rep paired bootstraps complete in ~2 seconds.
"""
import io
import json
import tarfile
from pathlib import Path
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, 'scripts')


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


def _rrf_of_cols(mat: np.ndarray, valid: np.ndarray, k_rrf: float = 4.0) -> np.ndarray:
    K, M = mat.shape
    out = np.zeros(K, dtype=np.float64)
    for j in range(M):
        o = np.argsort(-mat[:, j], kind='stable')
        rk = np.empty(K, dtype=np.float64)
        rk[o] = np.arange(K, dtype=np.float64)
        out += 1.0 / (k_rrf + rk)
    ok = np.asarray(valid, dtype=bool) & np.isfinite(out)
    if ok.sum() < 2:
        return np.zeros(K, dtype=np.float64)
    sd = float(out[ok].std())
    if sd < 1e-8:
        return np.zeros(K, dtype=np.float64)
    res = np.zeros(K, dtype=np.float64)
    res[ok] = (out[ok] - float(out[ok].mean())) / sd
    return res


def _zscore_dict_for_cands(top25, mdict):
    if not mdict:
        return None
    arr = np.full(len(top25), np.nan, dtype=np.float64)
    for idx, smi in enumerate(top25):
        val = mdict.get(smi)
        if val is not None:
            fv = float(val)
            if np.isfinite(fv):
                arr[idx] = fv
    ok = np.isfinite(arr)
    if ok.sum() < 2 or float(arr[ok].std()) < 1e-8:
        return None
    return _zscore(arr, ok)


def load_all():
    bundle = Path('scratch/out_0531_val_harness/val_bundle.tar.gz')
    tf = tarfile.open(bundle, 'r:gz')

    gt = json.loads(tf.extractfile('val_ground_truth.json').read())
    e160 = json.loads(tf.extractfile('val_e160_state.json').read())
    v2_map = json.loads(tf.extractfile('val_v2_scores.json').read())
    sub_df = pd.read_csv(io.BytesIO(tf.extractfile('submission.csv').read()), dtype=str, keep_default_na=False)
    ev_df = pd.read_parquet(io.BytesIO(tf.extractfile('frozen_candidate_evidence.parquet').read()),
                            columns=['molecule_id', 'library_max'])

    lib_max = {}
    for mid, val in ev_df.groupby('molecule_id')['library_max'].max().items():
        if np.isfinite(val):
            lib_max[str(mid)] = float(val)

    col = 'smiles' if 'smiles' in sub_df.columns else sub_df.columns[1]
    base_lists = {
        str(m): [t.strip() for t in str(s).split(';') if t.strip()][:25]
        for m, s in zip(sub_df['molecule_id'], sub_df[col])
    }

    neon = json.loads(Path('scratch/out_0531_val_harness/val_neon17_scores.json').read_text())
    hit_cache = json.loads(Path('scratch/out_0531_val_harness/val_hit_cache.json').read_text())
    return gt, e160, v2_map, lib_max, base_lists, neon, hit_cache


def build_valid_masks(base_lists):
    from rdkit import Chem, RDLogger
    RDLogger.DisableLog('rdApp.*')
    valid_by_mid = {}
    for mid, cands in base_lists.items():
        valid_by_mid[mid] = np.array([Chem.MolFromSmiles(str(s)) is not None for s in cands[:25]], dtype=bool)
    return valid_by_mid


def build_hit_lookup(base_lists, hit_cache, mode='tau'):
    # Map (mid, smi) -> bool hit using cached per-position truth on base_lists[:25]
    lookup = {}
    for mid, cands in base_lists.items():
        mask = hit_cache[mid][mode]
        lookup[mid] = {s: bool(h) for s, h in zip(cands[:25], mask)}
    return lookup


def eval_fast(cand_lists, mids, hit_lookup):
    rrs = np.zeros(len(mids), dtype=np.float64)
    t1 = np.zeros(len(mids), dtype=np.float64)
    t5 = np.zeros(len(mids), dtype=np.float64)
    h25 = np.zeros(len(mids), dtype=np.float64)
    for i, mid in enumerate(mids):
        hm = hit_lookup[mid]
        for r, smi in enumerate(cand_lists[mid][:25], 1):
            if hm.get(smi, False):
                rrs[i] = 1.0 / r
                t1[i] = float(r == 1)
                t5[i] = float(r <= 5)
                h25[i] = 1.0
                break
    return rrs, t1, t5, h25


def apply_fusion(
    base_lists,
    gt,
    e160,
    v2_map,
    lib_max,
    valid_by_mid,
    raw_scores,
    model_weights,
    alpha_jn=0.45,
    w_log=0.31,
    rrf_alpha=0.25,
    lib_shield_tau=0.80,
    add_v2_w=0.0,
    add_ice_gl_w=0.0,
    stratum_filter=None,
    keep1=True,
):
    jn4_weights = [('v10', 0.48), ('v9', 0.22), ('cp', 0.16), ('v11', 0.14)]
    jn4_src = {
        'v10': e160.get('_v10_out') or {},
        'v9': e160.get('_v9_out') or {},
        'cp': e160.get('_cp_out') or {},
        'v11': e160.get('_v11_out') or {},
    }
    ice_src = e160.get('_ice_out') or {}
    gl_src = e160.get('_gl_out') or {}

    w_sum = sum(model_weights.values())
    norm_w = {k: v / w_sum for k, v in model_weights.items()} if w_sum > 0 else {}
    mnames = list(norm_w.keys())

    out_lists = {}
    for mid, top25 in base_lists.items():
        lm = lib_max.get(mid, 0.0)
        if lm >= lib_shield_tau:
            out_lists[mid] = top25
            continue
        if stratum_filter is not None and not stratum_filter(mid, gt[mid], lm):
            out_lists[mid] = top25
            continue

        K = len(top25)
        valid = valid_by_mid[mid]

        cols_self = []
        if mnames:
            comb_self = np.zeros(K, dtype=np.float64)
            for nm in mnames:
                arr = np.asarray(raw_scores[nm][mid], dtype=np.float64)
                cols_self.append(arr)
                comb_self += norm_w[nm] * arr
            sig_self = _zscore(comb_self, valid)
        else:
            sig_self = None

        jn_cols = []
        jn_lin = np.zeros(K, dtype=np.float64)
        jn_wsum = 0.0
        for jk, jw in jn4_weights:
            z_j = _zscore_dict_for_cands(top25, (jn4_src.get(jk) or {}).get(mid))
            if z_j is not None:
                jn_cols.append(z_j)
                jn_lin += jw * z_j
                jn_wsum += jw

        if sig_self is not None and jn_wsum > 0.0 and alpha_jn > 0.0:
            jn4_z = _zscore(jn_lin / jn_wsum, valid)
            lin = (1.0 - alpha_jn) * sig_self + alpha_jn * jn4_z
            mat = np.stack(cols_self + jn_cols, axis=1)
        elif sig_self is not None:
            lin = sig_self
            mat = np.stack(cols_self, axis=1)
        elif jn_wsum > 0.0:
            lin = _zscore(jn_lin / jn_wsum, valid)
            mat = np.stack(jn_cols, axis=1)
        else:
            out_lists[mid] = top25
            continue

        extra_cols = []
        if add_v2_w > 0.0:
            zv2 = _zscore_dict_for_cands(top25, v2_map.get(mid))
            if zv2 is not None:
                lin = (1.0 - add_v2_w) * _zscore(lin, valid) + add_v2_w * zv2
                extra_cols.append(zv2)

        if add_ice_gl_w > 0.0:
            zi = _zscore_dict_for_cands(top25, ice_src.get(mid))
            zg = _zscore_dict_for_cands(top25, gl_src.get(mid))
            ig = [z for z in (zi, zg) if z is not None]
            if ig:
                zig = _zscore(np.mean(ig, axis=0), valid)
                lin = (1.0 - add_ice_gl_w) * _zscore(lin, valid) + add_ice_gl_w * zig
                extra_cols.extend(ig)

        if extra_cols:
            mat = np.column_stack([mat] + extra_cols)

        z_lin = _zscore(lin, valid)
        if rrf_alpha > 0.0:
            z_rrf = _rrf_of_cols(mat, valid, k_rrf=4.0)
            sig = _zscore((1.0 - rrf_alpha) * z_lin + rrf_alpha * z_rrf, valid)
        else:
            sig = z_lin

        ix = np.arange(K, dtype=np.float64)
        wl = w_log(mid, gt[mid]) if callable(w_log) else float(w_log)
        sc = -np.log1p(ix) + wl * sig
        if keep1:
            order = np.concatenate([[0], 1 + np.argsort(-sc[1:], kind='stable')])
        else:
            order = np.argsort(-sc, kind='stable')
        out_lists[mid] = [top25[i] for i in order]
    return out_lists


def main():
    gt, e160, v2_map, lib_max, base_lists, neon, hit_cache = load_all()
    mids = sorted(gt.keys())
    weak_set = set(e160.get('_weak_ids', []))
    blind_set = set(e160.get('_blind_ids', []))
    valid_by_mid = build_valid_masks(base_lists)
    hit_lookup = build_hit_lookup(base_lists, hit_cache, mode='tau')

    b_rr, b_t1, b_t5, b_h25 = eval_fast(base_lists, mids, hit_lookup)
    raw_scores = neon['scores']
    weights_0532 = dict(neon['audit_0532']['models_used'])

    strata = np.array([gt[m]['mode_stratum'] for m in mids])
    nolib = np.array([not bool(gt[m]['has_public_lib']) for m in mids])
    weak_m = np.array([m in weak_set for m in mids])
    blind_m = np.array([m in blind_set for m in mids])
    shield_m = np.array([lib_max.get(m, 0.0) >= 0.80 for m in mids])

    print(f'[ablate-tau] 0.531 base: MRR25={b_rr.mean():.5f} Top1={b_t1.mean():.4f} ({int(b_t1.sum())}) Top5={b_t5.mean():.4f} Hit25={b_h25.mean():.4f} ({int(b_h25.sum())})')
    print(f'[ablate-tau] Stratum counts: pos_nl={(strata=="pos_only").__and__(nolib).sum()}, dual_nl={(strata=="dual").__and__(nolib).sum()}, weak={weak_m.sum()}, notrest={(~weak_m).sum()}, blind={blind_m.sum()}, lib_shield={shield_m.sum()}')
    print(f'[ablate-tau] 0.532 weights: {weights_0532}')

    def summarize(label, clists, ref_rr=b_rr):
        c_rr, c_t1, c_t5, c_h25 = eval_fast(clists, mids, hit_lookup)
        diff = c_rr - b_rr
        rng = np.random.default_rng(42)
        n = len(diff)
        boot = np.array([diff[rng.integers(0, n, n)].mean() for _ in range(2000)])
        ci = [round(float(np.quantile(boot, 0.025)), 5), round(float(np.quantile(boot, 0.975)), 5)]
        r1_ch = sum(clists[m][0] != base_lists[m][0] for m in mids)
        ch = sum(clists[m] != base_lists[m] for m in mids)
        d_ref = (c_rr - ref_rr).mean()
        print(
            f'{label:28s} | MRR={c_rr.mean():.5f} (d531={diff.mean():+.5f} CI={ci}, d532={d_ref:+.5f}) '
            f'| r1={r1_ch} ch={ch:3d} '
            f'| weak={diff[weak_m].mean():+.5f} notrest={diff[~weak_m].mean():+.5f} '
            f'| pos_nl={diff[(strata=="pos_only")&nolib].mean():+.5f} dual_nl={diff[(strata=="dual")&nolib].mean():+.5f} '
            f'| blind={diff[blind_m].mean():+.5f}'
        )
        return c_rr

    print('\n=== 1. Exact 0.532 vs Components ===')
    c0532 = apply_fusion(base_lists, gt, e160, v2_map, lib_max, valid_by_mid, raw_scores,
                         weights_0532, alpha_jn=0.45, w_log=0.31, rrf_alpha=0.25, lib_shield_tau=0.80)
    rr_0532 = summarize('NEON17_0532_exact', c0532)
    summarize('NEON17_no_shield', apply_fusion(
        base_lists, gt, e160, v2_map, lib_max, valid_by_mid, raw_scores,
        weights_0532, alpha_jn=0.45, w_log=0.31, rrf_alpha=0.25, lib_shield_tau=1.01), rr_0532)
    summarize('Self8_only (alpha_jn=0)', apply_fusion(
        base_lists, gt, e160, v2_map, lib_max, valid_by_mid, raw_scores,
        weights_0532, alpha_jn=0.0, w_log=0.31, rrf_alpha=0.25, lib_shield_tau=0.80), rr_0532)
    summarize('JN4_only (alpha_jn=1)', apply_fusion(
        base_lists, gt, e160, v2_map, lib_max, valid_by_mid, raw_scores,
        {}, alpha_jn=1.0, w_log=0.31, rrf_alpha=0.25, lib_shield_tau=0.80), rr_0532)
    summarize('V2_only (w_log=0.31)', apply_fusion(
        base_lists, gt, e160, v2_map, lib_max, valid_by_mid, raw_scores,
        {}, alpha_jn=0.0, w_log=0.31, rrf_alpha=0.0, lib_shield_tau=0.80, add_v2_w=1.0), rr_0532)

    print('\n=== 2. Single-Model Strength (Each of 8 models alone, alpha_jn=0, w_log=0.31) ===')
    for nm in weights_0532:
        cl = apply_fusion(base_lists, gt, e160, v2_map, lib_max, valid_by_mid, raw_scores,
                          {nm: 1.0}, alpha_jn=0.0, w_log=0.31, rrf_alpha=0.0, lib_shield_tau=0.80)
        summarize(f'Single:{nm}', cl, rr_0532)

    print('\n=== 3. Leave-One-Out from 0.532 (Self8 + JN4) ===')
    for nm in list(weights_0532.keys()):
        sub_w = {k: v for k, v in weights_0532.items() if k != nm}
        cl = apply_fusion(base_lists, gt, e160, v2_map, lib_max, valid_by_mid, raw_scores,
                          sub_w, alpha_jn=0.45, w_log=0.31, rrf_alpha=0.25, lib_shield_tau=0.80)
        summarize(f'LOO drop {nm}', cl, rr_0532)

    print('\n=== 4. Parameter Sensitivity (tau / alpha_jn / w_log / rrf) ===')
    for tau in [0.72, 0.78, 0.80, 0.85, 1.01]:
        cl = apply_fusion(base_lists, gt, e160, v2_map, lib_max, valid_by_mid, raw_scores,
                          weights_0532, alpha_jn=0.45, w_log=0.31, rrf_alpha=0.25, lib_shield_tau=tau)
        summarize(f'tau={tau:.2f}', cl, rr_0532)

    for aj in [0.0, 0.25, 0.35, 0.45, 0.55, 0.65]:
        for wl in [0.24, 0.31, 0.38, 0.45]:
            cl = apply_fusion(base_lists, gt, e160, v2_map, lib_max, valid_by_mid, raw_scores,
                              weights_0532, alpha_jn=aj, w_log=wl, rrf_alpha=0.25, lib_shield_tau=0.80)
            c_rr, _, _, _ = eval_fast(cl, mids, hit_lookup)
            diff = c_rr - b_rr
            print(f'aj={aj:.2f} wl={wl:.2f} -> MRR={c_rr.mean():.5f} (d531={diff.mean():+.5f}, d532={(c_rr-rr_0532).mean():+.5f}, weak={diff[weak_m].mean():+.5f}, notrest={diff[~weak_m].mean():+.5f})')

    print('\n=== 5. Orthogonal Signals & Gated Experiments ===')
    for label, kw in [
        ('0532 + add_v2(0.15)', dict(add_v2_w=0.15, rrf_alpha=0.25)),
        ('0532 + add_v2(0.25)', dict(add_v2_w=0.25, rrf_alpha=0.25)),
        ('0532 + add_icegl(0.15)', dict(add_ice_gl_w=0.15, rrf_alpha=0.25)),
        ('0532 + add_icegl(0.25)', dict(add_ice_gl_w=0.25, rrf_alpha=0.25)),
        ('0532 rrf=0.0', dict(rrf_alpha=0.0)),
        ('0532 rrf=0.40', dict(rrf_alpha=0.40)),
        ('0532 only notrest', dict(rrf_alpha=0.25, stratum_filter=lambda m, g, lm: m not in weak_set)),
        ('0532 only weak', dict(rrf_alpha=0.25, stratum_filter=lambda m, g, lm: m in weak_set)),
        ('0532 KEEP1=False (danger)', dict(keep1=False, rrf_alpha=0.25)),
    ]:
        cl = apply_fusion(base_lists, gt, e160, v2_map, lib_max, valid_by_mid, raw_scores,
                          weights_0532, alpha_jn=0.45, w_log=0.31, lib_shield_tau=0.80, **kw)
        summarize(label, cl, rr_0532)

    print('\n=== 6. Per-Molecule Moves on Exact Misses (0532 vs 0531) ===')
    for i, m in enumerate(mids):
        if abs(rr_0532[i] - b_rr[i]) > 1e-6:
            r_old = int(round(1.0 / b_rr[i])) if b_rr[i] > 0 else 0
            r_new = int(round(1.0 / rr_0532[i])) if rr_0532[i] > 0 else 0
            print(f'  {m} ({gt[m]["mode_stratum"]}, weak={m in weak_set}, blind={m in blind_set}, lib={lib_max.get(m,0):.3f}): rank {r_old} -> {r_new} (dRR={rr_0532[i]-b_rr[i]:+.5f})')


if __name__ == '__main__':
    main()
