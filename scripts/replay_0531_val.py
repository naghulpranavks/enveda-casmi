"""Offline local replay and bootstrap ablation harness for val_bundle.tar.gz.

Replays Cell 39 (STRAT), Cell 41 (C2 Arm A/B), Cell 34 (VT neural weights), and Rank 2-25
consensus/V2.4+V2.5 injections locally in seconds against 200 labeled Enveda molecules.

Usage:
  python scripts/replay_0531_val.py --bundle scratch/out_0531_val_harness/val_bundle.tar.gz
  python scripts/replay_0531_val.py --self-test
"""
import argparse
import json
import math
import shutil
import tarfile
import tempfile
from pathlib import Path

import numpy as np
import pandas as pd


def make_key_fn():
    from rdkit import Chem, RDLogger
    from rdkit.Chem.MolStandardize import rdMolStandardize
    RDLogger.DisableLog('rdApp.*')
    te = rdMolStandardize.TautomerEnumerator()
    kcache, fcache = {}, {}

    def score_key(smi):
        if smi not in kcache:
            try:
                m = Chem.MolFromSmiles(str(smi)) if smi else None
                kcache[smi] = Chem.MolToInchiKey(te.Canonicalize(m))[:14] if m is not None else None
            except Exception:
                kcache[smi] = None
        return kcache[smi]

    def formula(smi):
        if smi not in fcache:
            try:
                from rdkit.Chem import rdMolDescriptors
                m = Chem.MolFromSmiles(str(smi)) if smi else None
                fcache[smi] = rdMolDescriptors.CalcMolFormula(m) if m is not None else None
            except Exception:
                fcache[smi] = None
        return fcache[smi]

    return score_key, formula


def load_lists(csv_path: Path):
    if not csv_path.is_file():
        return {}
    df = pd.read_csv(csv_path, dtype=str, keep_default_na=False)
    col = 'smiles' if 'smiles' in df.columns else df.columns[1]
    return {str(m): [t.strip() for t in str(s).split(';') if t.strip()][:25]
            for m, s in zip(df['molecule_id'], df[col])}


def zscore_dict(cands, score_map):
    arr = np.array([
        float(score_map[s]) if (score_map and s in score_map and score_map[s] is not None and np.isfinite(float(score_map[s])))
        else np.nan
        for s in cands
    ], dtype=np.float64)
    ok = np.isfinite(arr)
    if ok.sum() < 2:
        return {s: np.nan for s in cands}
    sd = float(np.std(arr[ok]))
    if sd < 1e-9:
        return {s: (0.0 if o else np.nan) for s, o in zip(cands, ok)}
    mu = float(np.mean(arr[ok]))
    return {s: ((float(v) - mu) / sd if o else np.nan) for s, v, o in zip(cands, arr, ok)}


def evaluate_lists(lists, gt, weak_set, blind_set, score_key):
    mids = sorted(gt.keys())
    rrs = np.zeros(len(mids), dtype=np.float64)
    top1 = np.zeros(len(mids), dtype=np.float64)
    top5 = np.zeros(len(mids), dtype=np.float64)
    hit25 = np.zeros(len(mids), dtype=np.float64)
    ranks = np.zeros(len(mids), dtype=np.int32)
    meta = []

    for i, mid in enumerate(mids):
        g = gt[mid]
        tkeys = {g['true_scorer_key'], g['true_inchikey14']}
        cands = lists.get(mid, [])[:25]
        for r_idx, smi in enumerate(cands, 1):
            if score_key(smi) in tkeys:
                rrs[i] = 1.0 / r_idx
                top1[i] = float(r_idx == 1)
                top5[i] = float(r_idx <= 5)
                hit25[i] = 1.0
                ranks[i] = r_idx
                break
        meta.append({
            'mid': mid,
            'stratum': g['mode_stratum'],
            'pub': bool(g['has_public_lib']),
            'weak': mid in weak_set,
            'blind': mid in blind_set,
        })
    return mids, rrs, top1, top5, hit25, ranks, pd.DataFrame(meta)


def paired_summary(name, cand_lists, base_lists, base_eval, gt, weak_set, blind_set, score_key, seed=42):
    mids, b_rr, b_t1, _, _, _, mdf = base_eval
    _, c_rr, c_t1, c_t5, c_h25, _, _ = evaluate_lists(cand_lists, gt, weak_set, blind_set, score_key)
    diff = c_rr - b_rr
    rng = np.random.default_rng(seed)
    n = len(diff)
    boot = np.array([diff[rng.integers(0, n, n)].mean() for _ in range(2000)])
    ci_lo, ci_hi = float(np.quantile(boot, 0.025)), float(np.quantile(boot, 0.975))

    rows_changed = sum(cand_lists.get(m, [])[:25] != base_lists.get(m, [])[:25] for m in mids)
    r1_changed = sum((cand_lists.get(m, [''])[0] if cand_lists.get(m) else '') !=
                     (base_lists.get(m, [''])[0] if base_lists.get(m) else '') for m in mids)

    def _sub(mask):
        idx = np.where(mask)[0]
        if len(idx) == 0:
            return None, 0
        return float(diff[idx].mean()), int(len(idx))

    w_d, w_n = _sub(mdf['weak'].values)
    nr_d, nr_n = _sub(~mdf['weak'].values)
    bl_d, bl_n = _sub(mdf['blind'].values)
    nl_d, nl_n = _sub(~mdf['pub'].values)

    return {
        'name': name,
        'mrr25': round(float(c_rr.mean()), 5),
        'delta': round(float(diff.mean()), 5),
        'ci95': [round(ci_lo, 5), round(ci_hi, 5)],
        'top1': round(float(c_t1.mean()), 5),
        'top5': round(float(c_t5.mean()), 5),
        'hit25': round(float(c_h25.mean()), 5),
        'rows_changed': int(rows_changed),
        'r1_changed': int(r1_changed),
        'd_weak': (round(w_d, 5), w_n),
        'd_notrest': (round(nr_d, 5), nr_n),
        'd_blind': (round(bl_d, 5), bl_n),
        'd_nolib': (round(nl_d, 5), nl_n),
    }


def e160_formula_score(cands, mid, e160_state, formula_fn):
    """Compute e160 fusion score per candidate (pos 6-model / neg 4-model)."""
    v10 = e160_state.get('_v10_out', {}).get(mid) or {}
    v9 = e160_state.get('_v9_out', {}).get(mid) or {}
    cp = e160_state.get('_cp_out', {}).get(mid) or {}
    v11 = e160_state.get('_v11_out', {}).get(mid) or {}
    ice = e160_state.get('_ice_out', {}).get(mid) or {}
    gl = e160_state.get('_gl_out', {}).get(mid) or {}

    has_i = any(v is not None for v in ice.values())
    has_g = any(v is not None for v in gl.values())
    if has_i and has_g:
        mods = [ice, gl, v10, v9, cp, v11]
        lams = [0.25, 0.25, 0.22, 0.10, 0.10, 0.08]
    elif has_i or has_g:
        mods = [ice if has_i else gl, v10, v9, cp, v11]
        lams = [0.34, 0.26, 0.14, 0.14, 0.12]
    else:
        mods = [v10, v9, cp, v11]
        lams = [0.48, 0.22, 0.16, 0.14]

    zs = [zscore_dict(cands, m) for m in mods]
    out = {}
    for s in cands:
        val = sum(l * (z[s] if np.isfinite(z[s]) else 0.0) for l, z in zip(lams, zs))
        out[s] = float(val)
    return out


def rerank_r2_25_keep1(base_lists, score_fn, mask_mids=None):
    """Strictly keep Rank 1 locked; re-order Ranks 2..25 by score_fn(mid, cands)."""
    out = {}
    for mid, cands in base_lists.items():
        L = list(cands[:25])
        if len(L) <= 2 or (mask_mids is not None and mid not in mask_mids):
            out[mid] = L
            continue
        sc = score_fn(mid, L)
        tail = L[1:]
        tail_sorted = sorted(tail, key=lambda s: (-sc.get(s, -1e9), L.index(s)))
        out[mid] = [L[0]] + tail_sorted
    return out


def replay_c2_arm(base_lists, e160_state, formula_fn, score_key, lib_max, arm='a', cap=15, lib_guard=0.825,
                  v2_scores=None, v2_mode='none'):
    """Replay Cell 41 Arm A / B with optional V2.4+V2.5 check (v2_mode: 'none'|'5of5'|'tie')."""
    N_keys = ('_v10_out', '_v9_out', '_cp_out', '_v11_out')
    ice_all = e160_state.get('_ice_out') or {}
    gl_all = e160_state.get('_gl_out') or {}
    eligible = []
    for mid, L in base_lists.items():
        L = list(dict.fromkeys(L[:25]))
        if len(L) < 2:
            continue
        di, dg = ice_all.get(mid) or {}, gl_all.get(mid) or {}
        has_i = any(v is not None for v in di.values())
        has_g = any(v is not None for v in dg.values())
        if (arm == 'a') == (has_i or has_g):
            continue
        if lib_guard is not None and lib_max.get(mid, 0.0) >= lib_guard:
            continue
        N4 = [e160_state.get(k, {}).get(mid) or {} for k in N_keys]
        if not all(N4):
            continue
        lead = L[0]
        fl = formula_fn(lead)
        same = [s for s in L[1:] if fl and formula_fn(s) == fl]
        if not same:
            continue
        if arm == 'a':
            M, lams = N4, (0.48, 0.22, 0.16, 0.14)
        elif has_i and has_g:
            M, lams = [di, dg] + N4, (0.25, 0.25, 0.22, 0.10, 0.10, 0.08)
        else:
            M, lams = [di if has_i else dg] + N4, (0.34, 0.26, 0.14, 0.14, 0.12)
        Z = [zscore_dict(L, d) for d in M]
        Zn = Z[len(M) - 4:]
        rl = [d.get(lead) for d in N4]
        if any(x is None or not np.isfinite(float(x)) for x in rl):
            continue
        v2m = (v2_scores or {}).get(mid) or {}
        zv2 = zscore_dict(L, v2m) if (v2_mode != 'none' and v2m) else {}
        cands = []
        for c in same:
            rc = [d.get(c) for d in N4]
            if any(x is None or not np.isfinite(float(x)) for x in rc):
                continue
            if not all(float(x) > float(y) for x, y in zip(rc, rl)):
                continue
            if v2_mode == '5of5' and v2m:
                if c not in v2m or lead not in v2m or float(v2m[c]) <= float(v2m[lead]):
                    continue
            agreed = min(z[c] - z[lead] for z in Zn)
            if v2_mode == '5of5' and zv2 and np.isfinite(zv2.get(c, np.nan)) and np.isfinite(zv2.get(lead, np.nan)):
                agreed = min(agreed, zv2[c] - zv2[lead])
            fused = sum(l * ((z[c] if np.isfinite(z[c]) else 0.0) - (z[lead] if np.isfinite(z[lead]) else 0.0))
                        for l, z in zip(lams, Z))
            if not (np.isfinite(agreed) and np.isfinite(fused)):
                continue
            if arm == 'b' and fused <= 0:
                continue
            metric1 = agreed if arm == 'a' else fused
            metric2 = fused if arm == 'a' else agreed
            if v2_mode == 'tie' and zv2 and np.isfinite(zv2.get(c, np.nan)) and np.isfinite(zv2.get(lead, np.nan)):
                metric2 = metric2 + 0.25 * (zv2[c] - zv2[lead])
            cands.append(((metric1, metric2), c))
        if not cands:
            continue
        kl = score_key(lead)
        cands.sort(key=lambda t: (-t[0][0], -t[0][1], L.index(t[1])))
        pick = next((c for _, c in cands if score_key(c) and score_key(c) != kl), None)
        if pick is not None:
            eligible.append((cands[0][0], mid, pick))

    eligible.sort(key=lambda t: (-t[0][0], -t[0][1], t[1]))
    chosen = {mid: pick for _, mid, pick in eligible[:cap]}
    out = {}
    for mid, L in base_lists.items():
        L = list(L[:25])
        c = chosen.get(mid)
        if c and c in L[1:]:
            idx = L.index(c)
            out[mid] = [c] + L[:idx] + L[idx + 1:]
        else:
            out[mid] = L
    return out


def run_analysis(data_dir: Path):
    score_key, formula_fn = make_key_fn()
    gt = json.loads((data_dir / 'val_ground_truth.json').read_text())
    e160 = json.loads((data_dir / 'val_e160_state.json').read_text())
    v2_scores = json.loads((data_dir / 'val_v2_scores.json').read_text()) if (data_dir / 'val_v2_scores.json').is_file() else {}
    weak_set = set(e160.get('_weak_ids', []))
    blind_set = set(e160.get('_blind_ids', []))

    lib_max = {}
    ev_p = data_dir / 'frozen_candidate_evidence.parquet'
    if ev_p.is_file():
        ev = pd.read_parquet(ev_p, columns=['molecule_id', 'library_max'])
        lib_max = {str(k): float(v) for k, v in ev.groupby('molecule_id')['library_max'].max().items()}

    sub_0531 = load_lists(data_dir / 'submission.csv')
    sub_pre_strat = load_lists(data_dir / 'submission_pre_strat.csv')
    sub_pre_overlay = load_lists(data_dir / 'submission_pre_overlay.csv')

    print('=== 1. Stage-by-Stage Progression (200 Labeled Molecules) ===')
    stage_files = [
        ('baseline0465', 'submission_baseline0465.csv'),
        ('pre_n1c', 'submission_pre_n1c.csv'),
        ('pre_apex_extlib', 'submission_pre_apex_extlib.csv'),
        ('before_vt', 'submission_before_vt.csv'),
        ('pre_overlay', 'submission_pre_overlay.csv'),
        ('pre_strat', 'submission_pre_strat.csv'),
        ('final_0531', 'submission.csv'),
    ]
    for sname, fname in stage_files:
        lst = load_lists(data_dir / fname)
        if not lst:
            continue
        _, rrs, t1, t5, h25, _, mdf = evaluate_lists(lst, gt, weak_set, blind_set, score_key)
        w_mrr = float(rrs[mdf['weak'].values].mean()) if mdf['weak'].any() else float('nan')
        nr_mrr = float(rrs[~mdf['weak'].values].mean()) if (~mdf['weak']).any() else float('nan')
        bl_mrr = float(rrs[mdf['blind'].values].mean()) if mdf['blind'].any() else float('nan')
        print(f"  {sname:16s} | MRR25={rrs.mean():.5f} Top1={t1.mean():.4f} Hit25={h25.mean():.4f} | "
              f"weak={w_mrr:.4f}({int(mdf['weak'].sum())}) notrest={nr_mrr:.4f} blind={bl_mrr:.4f}({int(mdf['blind'].sum())})")

    base_eval = evaluate_lists(sub_0531, gt, weak_set, blind_set, score_key)
    _, b_rr, b_t1, b_t5, b_h25, b_ranks, b_mdf = base_eval
    r2_25_cnt = int(((b_ranks >= 2) & (b_ranks <= 25)).sum())
    miss_cnt = int((b_ranks == 0).sum())
    print(f"\n=== 2. Headroom Diagnosis on 0.531 ===")
    print(f"  Rank 1 hits: {int((b_ranks == 1).sum())}/{len(b_ranks)} | Ranks 2-25 hits: {r2_25_cnt} | Missing from top-25: {miss_cnt}")
    for grp_name, mask in [('weak', b_mdf['weak'].values), ('notrestpos', ~b_mdf['weak'].values),
                           ('no_lib', ~b_mdf['pub'].values), ('ice_blind', b_mdf['blind'].values)]:
        if mask.any():
            gr = b_ranks[mask]
            print(f"  {grp_name:12s} (n={int(mask.sum()):3d}): MRR={b_rr[mask].mean():.4f} | R1={int((gr==1).sum())} | R2-25={int(((gr>=2)&(gr<=25)).sum())} | Miss={int((gr==0).sum())}")

    # 3. Run clean ablations strictly relative to sub_0531
    ablations = []

    # A1: STRAT KEEP1 on weak (Rank 1 kept from pre_overlay/0531; Ranks 2-25 from pre_strat if truth differs)
    if sub_pre_strat:
        a1 = {}
        for mid, L0 in sub_0531.items():
            if mid in weak_set and mid in sub_pre_strat:
                tail_src = [s for s in sub_pre_strat[mid] if s != L0[0]]
                a1[mid] = ([L0[0]] + tail_src)[:25]
            else:
                a1[mid] = L0[:25]
        ablations.append(paired_summary('A1_STRAT_KEEP1_WEAK', a1, sub_0531, base_eval, gt, weak_set, blind_set, score_key))

    # A2: Weak Ranks 2-25 ordered by E160 + w * z(V2.4+V2.5)
    if v2_scores:
        for w in (0.15, 0.30, 0.50):
            def _sc_weak(mid, L, ww=w):
                e_sc = e160_formula_score(L, mid, e160, formula_fn)
                zv2 = zscore_dict(L, v2_scores.get(mid) or {})
                return {s: e_sc[s] + ww * (zv2[s] if np.isfinite(zv2[s]) else 0.0) for s in L}
            a2 = rerank_r2_25_keep1(sub_0531, _sc_weak, mask_mids=weak_set)
            ablations.append(paired_summary(f'A2_WEAK_V2_w{w:.2f}', a2, sub_0531, base_eval, gt, weak_set, blind_set, score_key))

    # A3: ICE-blind Ranks 2-25 with V2.4+V2.5 (Rank 1 strictly frozen)
    if v2_scores:
        for w in (0.15, 0.25, 0.40):
            def _sc_blind(mid, L, ww=w):
                e_sc = e160_formula_score(L, mid, e160, formula_fn)
                zv2 = zscore_dict(L, v2_scores.get(mid) or {})
                return {s: (-0.15 * L.index(s)) + e_sc[s] + ww * (zv2[s] if np.isfinite(zv2[s]) else 0.0) for s in L}
            a3 = rerank_r2_25_keep1(sub_0531, _sc_blind, mask_mids=blind_set)
            ablations.append(paired_summary(f'A3_BLIND_R2_25_w{w:.2f}', a3, sub_0531, base_eval, gt, weak_set, blind_set, score_key))

    # A4: All molecules Ranks 2-25 RRF anchor order (1/(3+rank)) + w * z(V2.4+V2.5)
    if v2_scores:
        for w in (0.02, 0.05, 0.10, 0.20):
            def _sc_all(mid, L, ww=w):
                zv2 = zscore_dict(L, v2_scores.get(mid) or {})
                base_r = {s: 1.0 / (3.0 + idx) for idx, s in enumerate(L)}
                return {s: base_r[s] + ww * (zv2[s] if np.isfinite(zv2[s]) else 0.0) for s in L}
            a4 = rerank_r2_25_keep1(sub_0531, _sc_all, mask_mids=None)
            ablations.append(paired_summary(f'A4_ALL_R2_25_V2_w{w:.2f}', a4, sub_0531, base_eval, gt, weak_set, blind_set, score_key))

    # A5: C2 Arm B and C2 + V2 check
    if sub_pre_strat:
        b_cap5 = replay_c2_arm(sub_0531, e160, formula_fn, score_key, lib_max, arm='b', cap=5)
        ablations.append(paired_summary('A5_C2_ARM_B_cap5', b_cap5, sub_0531, base_eval, gt, weak_set, blind_set, score_key))
        b_cap15 = replay_c2_arm(sub_0531, e160, formula_fn, score_key, lib_max, arm='b', cap=15)
        ablations.append(paired_summary('A5_C2_ARM_B_cap15', b_cap15, sub_0531, base_eval, gt, weak_set, blind_set, score_key))
        if v2_scores and sub_pre_overlay:
            # Test C2 Arm A from pre-C2 (reconstruct pre-C2 approximately by checking Arm A variants from sub_pre_strat w/ STRAT)
            strat_base = {}
            for mid, L in sub_pre_strat.items():
                strat_base[mid] = sub_pre_overlay[mid][:25] if (mid in weak_set and mid in sub_pre_overlay) else L[:25]
            c2_5of5 = replay_c2_arm(strat_base, e160, formula_fn, score_key, lib_max, arm='a', cap=15, v2_scores=v2_scores, v2_mode='5of5')
            ablations.append(paired_summary('A5_C2_A_5of5_V2', c2_5of5, sub_0531, base_eval, gt, weak_set, blind_set, score_key))
            c2_tie = replay_c2_arm(strat_base, e160, formula_fn, score_key, lib_max, arm='a', cap=15, v2_scores=v2_scores, v2_mode='tie')
            ablations.append(paired_summary('A5_C2_A_V2_tie', c2_tie, sub_0531, base_eval, gt, weak_set, blind_set, score_key))

    print('\n=== 3. Offline Ablation Results vs 0.531 (Paired Bootstrap 95% CI) ===')
    for r in ablations:
        print(f"  {r['name']:22s} | MRR={r['mrr25']:.5f} ({r['delta']:+.5f} [{r['ci95'][0]:+.5f}, {r['ci95'][1]:+.5f}]) | "
              f"rows={r['rows_changed']:3d} r1={r['r1_changed']:2d} | w={r['d_weak'][0]} nr={r['d_notrest'][0]} bl={r['d_blind'][0]}")
    return ablations


def self_test():
    """Verify schema parsing, MRR calculation, and Rank-1 lock invariants on a deterministic synthetic bundle."""
    tmp = Path(tempfile.mkdtemp(prefix='val_replay_selftest_'))
    try:
        smis = ['CCO', 'CCN', 'CCC', 'CCCC', 'c1ccccc1', 'CC(=O)O']
        gt, sub, pre_strat, pre_ov = {}, [], [], []
        e160 = {'_v10_out': {}, '_v9_out': {}, '_cp_out': {}, '_v11_out': {}, '_ice_out': {}, '_gl_out': {},
                '_weak_ids': ['v_000', 'v_001', 'v_002'], '_blind_ids': ['v_003', 'v_004']}
        v2 = {}
        sk, _ = make_key_fn()
        for i in range(6):
            mid = f'v_{i:03d}'
            truth = smis[2]  # ranked #3 in baseline -> RR=0.3333
            gt[mid] = {
                'true_inchikey14': sk(truth), 'true_scorer_key': sk(truth),
                'true_smiles': truth, 'mode_stratum': 'neg_only' if i in (3, 4) else 'pos_only',
                'has_public_lib': bool(i == 5), 'n_spectra': 2, 'adducts': ['[M+H]+'],
            }
            cands = [smis[0], smis[1], smis[2], smis[3], smis[4]]
            sub.append((mid, ';'.join(cands)))
            pre_ov.append((mid, ';'.join(cands)))
            pre_strat.append((mid, ';'.join([smis[0], smis[2], smis[1], smis[3], smis[4]])))
            for k in ('_v10_out', '_v9_out', '_cp_out', '_v11_out'):
                e160[k][mid] = {s: float(idx) for idx, s in enumerate([smis[0], smis[3], smis[4], smis[1], smis[2]])}
            if i not in (3, 4):
                e160['_ice_out'][mid] = {s: 1.0 for s in cands}
                e160['_gl_out'][mid] = {s: 1.0 for s in cands}
            v2[mid] = {s: (5.0 if s == truth else float(j)) for j, s in enumerate(cands)}
        pd.DataFrame(sub, columns=['molecule_id', 'smiles']).to_csv(tmp / 'submission.csv', index=False)
        pd.DataFrame(sub, columns=['molecule_id', 'smiles']).to_csv(tmp / 'submission_baseline0465.csv', index=False)
        pd.DataFrame(pre_strat, columns=['molecule_id', 'smiles']).to_csv(tmp / 'submission_pre_strat.csv', index=False)
        pd.DataFrame(pre_ov, columns=['molecule_id', 'smiles']).to_csv(tmp / 'submission_pre_overlay.csv', index=False)
        (tmp / 'val_ground_truth.json').write_text(json.dumps(gt))
        (tmp / 'val_e160_state.json').write_text(json.dumps(e160))
        (tmp / 'val_v2_scores.json').write_text(json.dumps(v2))
        res = run_analysis(tmp)
        assert any(r['name'] == 'A1_STRAT_KEEP1_WEAK' and r['r1_changed'] == 0 and r['delta'] > 0 for r in res)
        assert any(r['name'].startswith('A4_ALL_R2_25_V2') and r['r1_changed'] == 0 and r['delta'] > 0 for r in res)
        print('SELF-TEST PASSED cleanly.')
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--bundle', default='scratch/out_0531_val_harness/val_bundle.tar.gz')
    ap.add_argument('--self-test', action='store_true')
    args = ap.parse_args()

    if args.self_test:
        self_test()
        return

    bp = Path(args.bundle)
    if bp.is_dir():
        run_analysis(bp)
        return
    assert bp.is_file(), f'Bundle not found: {bp}'
    tmp = Path(tempfile.mkdtemp(prefix='val_replay_'))
    try:
        with tarfile.open(bp, 'r:gz') as tf:
            tf.extractall(tmp)
        run_analysis(tmp)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == '__main__':
    main()
