"""Build dist/casmi26_0531_jn4_v2456/ from dist/casmi26_0531_anchor/.

Leaves Cells 0..41 of casmi26-0531-anchor.ipynb 100% untouched and inserts one
fail-closed post-Cell-41 Rank 2-25 reranker cell (before Cell 42's final proof):
  - KEEP1 = True (never modifies Rank 1)
  - lib_max >= 0.80 and weak-stratum molecules left 100% untouched
  - blind (ICE-blind) molecules: reranks Ranks 2-25 with JN4 only (V10, V9, CP, V11)
  - notrest non-blind molecules: reranks Ranks 2-25 with linear z-score blend
    0.50 * JN4 + 0.50 * Sovereign Scorer V2.4+V2.5+V2.6 (rrf=0.0, w_log=0.31)

Run from repo root:
    python scripts/build_0531_jn4_v2456.py
Then push to Kaggle:
    kaggle kernels push -p dist/casmi26_0531_jn4_v2456
"""
import ast
import json
import shutil
from pathlib import Path

SRC_DIR = Path('dist/casmi26_0531_anchor')
DST_DIR = Path('dist/casmi26_0531_jn4_v2456')

RERANK_CELL = r'''# ===== Post-Cell-41 Stratum-Gated Rank 2-25 Reranker (JN4 + Sovereign Scorer V2.4+V2.5+V2.6) =====
# KEEP1=True: Rank 1 is NEVER modified.
# lib_max >= 0.80 and weak-stratum molecules are NEVER modified.
# ICE-blind molecules: JN4 only (V10, V9, CP, V11 from _C2_E160_STATE).
# notrest non-blind molecules: linear z-score blend (0.50 * JN4 + 0.50 * V2.4+V2.5+V2.6).
# Fail-closed: any V2 error falls back to JN4-only; any top-level error preserves 0.531 submission.csv.
def _run_jn4_v2456_rank2_rerank(
    work='/kaggle/working',
    w_v2=0.50,
    w_log=0.31,
    lib_shield_tau=0.80,
):
    import glob
    import importlib.util
    import os
    import time
    from pathlib import Path

    import numpy as np
    import pandas as pd
    import torch
    from rdkit import Chem, RDLogger

    RDLogger.DisableLog('rdApp.*')
    t0 = time.time()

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

    sub_path = Path(work) / 'submission.csv'
    sub = pd.read_csv(sub_path, dtype=str, keep_default_na=False)
    col = 'smiles' if 'smiles' in sub.columns else sub.columns[1]

    S = globals().get('_C2_E160_STATE')
    if not isinstance(S, dict):
        print('[jn4+v2456] _C2_E160_STATE missing; keeping 0.531 submission.csv', flush=True)
        return

    ev_path = Path(work) / 'frozen_candidate_evidence.parquet'
    lib_max = {}
    if ev_path.is_file():
        ev_df = pd.read_parquet(ev_path, columns=['molecule_id', 'library_max'])
        lib_max = {
            str(m): float(v)
            for m, v in ev_df.groupby('molecule_id')['library_max'].max().items()
            if np.isfinite(v)
        }

    weak_set = set(globals()['_weak_group'](work)) if callable(globals().get('_weak_group')) else set()
    ice_src = S.get('_ice_out') or {}
    gl_src = S.get('_gl_out') or {}
    jn4_weights = [('_v10_out', 0.48), ('_v9_out', 0.22), ('_cp_out', 0.16), ('_v11_out', 0.14)]

    # Identify target molecules for V2 scoring: notrest, non-blind, lib_max < lib_shield_tau
    base_lists = {
        str(m): [t.strip() for t in str(s).split(';') if t.strip()][:25]
        for m, s in zip(sub['molecule_id'], sub[col])
    }
    blind_set = {
        mid for mid in base_lists
        if not (ice_src.get(mid) or gl_src.get(mid))
    }
    v2_target_mids = [
        mid for mid, cands in base_lists.items()
        if len(cands) > 2
        and lib_max.get(mid, 0.0) < lib_shield_tau
        and (mid not in weak_set)
        and (mid not in blind_set)
    ]

    # Score target molecules with Sovereign Scorer V2.4+V2.5+V2.6 (fail-closed to JN4-only)
    v2_scores = {}
    try:
        matches = glob.glob('/kaggle/input/**/casmi26-sovereign-scorer-v2/v2_score.py', recursive=True)
        if matches and v2_target_mids:
            v2_dir = Path(matches[0]).parent
            sp = importlib.util.spec_from_file_location('_post_v2_score', v2_dir / 'v2_score.py')
            v2_mod = importlib.util.module_from_spec(sp)
            sp.loader.exec_module(v2_mod)
            dev = 'cuda' if torch.cuda.is_available() else 'cpu'
            net, feat, cfg = v2_mod.load_v2_model(v2_dir, 'final_model.pt', dev)
            fp2_bits = int(cfg['fp2_bits'])
            temp = float(cfg['temperature'])
            fp_w = float(cfg['fp_score_weight'])

            q_df = pd.read_parquet(Path(str(COMP)) / 'test.parquet')
            q_df['molecule_id'] = q_df['molecule_id'].astype(str)
            q_map = {m: g for m, g in q_df.groupby('molecule_id', sort=False)}
            mcache = {}

            with torch.inference_mode():
                for mid in v2_target_mids:
                    qdf = q_map.get(mid)
                    if qdf is None:
                        continue
                    recs = []
                    for min_pk in (3, 1):
                        recs = []
                        for row in qdf.itertuples(index=False):
                            try:
                                pk, n = feat.peaks(
                                    row.ms2_mzs, row.ms2_normalized_intensities,
                                    row.precursor_mz, int(cfg['max_peaks']), min_peaks=min_pk,
                                )
                                if pk is None or n < min_pk:
                                    continue
                                mt, ad = feat.metadata(
                                    row.precursor_mz, row.adduct, row.ionization_mode, row.collision_energy_ev
                                )
                                recs.append((pk, n, mt, ad))
                            except Exception:
                                continue
                        if recs:
                            break
                    if not recs:
                        continue
                    recs = recs[:64]
                    top25 = base_lists[mid]
                    mfeats, vix = [], []
                    for i, smi in enumerate(top25):
                        if smi not in mcache:
                            try:
                                mcache[smi] = feat.molecule_features(smi)
                            except Exception:
                                mcache[smi] = None
                        if mcache[smi] is not None:
                            mfeats.append(mcache[smi])
                            vix.append(i)
                    if len(vix) < 2:
                        continue
                    f_full = torch.as_tensor(np.stack(mfeats), device=dev, dtype=torch.float32)
                    f_fp2 = f_full[:, :fp2_bits]
                    mol_emb = net.encode_molecules(f_full)
                    x = torch.as_tensor(np.stack([r[0] for r in recs]), device=dev, dtype=torch.float32)
                    lengths = torch.as_tensor([r[1] for r in recs], device=dev, dtype=torch.long)
                    meta = torch.as_tensor(np.stack([r[2] for r in recs]), device=dev, dtype=torch.float32)
                    adduct = torch.as_tensor([r[3] for r in recs], device=dev, dtype=torch.long)
                    z, p = net.encode_spectra(x, lengths, meta, adduct)
                    cos = (z @ mol_emb.T).cpu().numpy().mean(0)
                    fps = (p @ f_fp2.T / fp2_bits).cpu().numpy().mean(0)
                    comb = cos / temp + fp_w * fps
                    if np.isfinite(comb).all():
                        arr = np.full(len(top25), np.nan, dtype=np.float64)
                        for pi, oi in enumerate(vix):
                            arr[oi] = float(comb[pi])
                        v2_scores[mid] = arr
            print(f'[jn4+v2456] V2 scored {len(v2_scores)}/{len(v2_target_mids)} target mols on {dev} in {time.time()-t0:.1f}s', flush=True)
        else:
            print('[jn4+v2456] V2 dataset not found; using JN4-only fallback', flush=True)
    except Exception as exc:
        print(f'[jn4+v2456] V2 scoring failed ({exc}); falling back to JN4-only', flush=True)
        v2_scores = {}

    # Apply strict KEEP1=True reranking
    new_smiles = []
    n_changed = 0
    n_blind_ch = 0
    n_notrest_ch = 0
    for mid, raw_s in zip(sub['molecule_id'].astype(str), sub[col]):
        top25 = base_lists[mid]
        K = len(top25)
        if K <= 2 or lib_max.get(mid, 0.0) >= lib_shield_tau or (mid in weak_set):
            new_smiles.append(raw_s)
            continue

        valid = np.array([Chem.MolFromSmiles(s) is not None for s in top25], dtype=bool)
        jn_lin = np.zeros(K, dtype=np.float64)
        jn_wsum = 0.0
        for jk, jw in jn4_weights:
            zj = _zscore_dict(top25, (S.get(jk) or {}).get(mid), valid)
            if zj is not None:
                jn_lin += jw * zj
                jn_wsum += jw
        z_jn4 = _zscore(jn_lin / jn_wsum, valid) if jn_wsum > 0.0 else None

        z_v2 = None
        if (mid not in blind_set) and (mid in v2_scores):
            arr = v2_scores[mid]
            ok = np.isfinite(arr) & valid
            if ok.sum() >= 2 and float(arr[ok].std()) >= 1e-8:
                z_v2 = _zscore(arr, ok)

        if z_jn4 is not None and z_v2 is not None:
            sig = _zscore((1.0 - w_v2) * z_jn4 + w_v2 * z_v2, valid)
        elif z_jn4 is not None:
            sig = z_jn4
        elif z_v2 is not None:
            sig = z_v2
        else:
            new_smiles.append(raw_s)
            continue

        ix = np.arange(K, dtype=np.float64)
        sc = -np.log1p(ix) + w_log * sig
        order = np.concatenate([[0], 1 + np.argsort(-sc[1:], kind='stable')])
        reranked = [top25[i] for i in order]
        assert reranked[0] == top25[0], 'KEEP1 invariant violated'
        if reranked != top25:
            n_changed += 1
            if mid in blind_set:
                n_blind_ch += 1
            else:
                n_notrest_ch += 1
        new_smiles.append(';'.join(reranked))

    sub[col] = new_smiles
    sub.to_csv(sub_path, index=False)
    print(
        f'[jn4+v2456] Done in {time.time()-t0:.1f}s | changed={n_changed}/{len(sub)} '
        f'(blind={n_blind_ch}, notrest={n_notrest_ch}) | r1_changed=0',
        flush=True,
    )


try:
    _run_jn4_v2456_rank2_rerank()
except Exception as _exc:
    import traceback
    traceback.print_exc()
    print('[jn4+v2456] Unexpected error; 0.531 submission.csv preserved unchanged', flush=True)
'''


def main():
    if DST_DIR.exists():
        shutil.rmtree(DST_DIR)
    DST_DIR.mkdir(parents=True, exist_ok=True)

    nb = json.loads((SRC_DIR / 'casmi26-0531-anchor.ipynb').read_text(encoding='utf-8'))
    assert len(nb['cells']) == 43, f'Expected 43 cells in anchor notebook, got {len(nb["cells"])}'

    ast.parse(RERANK_CELL)
    new_cell = {
        'cell_type': 'code',
        'execution_count': None,
        'metadata': {},
        'outputs': [],
        'source': [line + '\n' for line in RERANK_CELL.splitlines()],
    }
    # Insert right after Cell 41 (C2 neural swap) and before Cell 42 (final proof)
    nb['cells'].insert(42, new_cell)

    for i, c in enumerate(nb['cells']):
        if c['cell_type'] == 'code':
            ast.parse(''.join(c['source']))

    nb_out = DST_DIR / 'casmi26-0531-jn4-v2456.ipynb'
    nb_out.write_text(json.dumps(nb, indent=1, ensure_ascii=False), encoding='utf-8')

    meta = json.loads((SRC_DIR / 'kernel-metadata.json').read_text(encoding='utf-8'))
    meta['id'] = 'naghulpranavks/casmi26-0531-jn4-v2456'
    meta['title'] = 'CASMI26 0531 JN4 V2456'
    meta['code_file'] = 'casmi26-0531-jn4-v2456.ipynb'
    if 'naghulpranavks/casmi26-sovereign-scorer-v2' not in meta['dataset_sources']:
        meta['dataset_sources'].append('naghulpranavks/casmi26-sovereign-scorer-v2')
    (DST_DIR / 'kernel-metadata.json').write_text(json.dumps(meta, indent=2) + '\n', encoding='utf-8')

    (DST_DIR / 'README.md').write_text(
        "# CASMI26 0.531 + Stratum-Gated JN4 & Sovereign Scorer V2.4+V2.5+V2.6 (`naghulpranavks/casmi26-0531-jn4-v2456`)\n\n"
        "- Base: `casmi26-0531-anchor` (Cells 0-41 untouched)\n"
        "- Post-Cell-41 Rank 2-25 reranker (`KEEP1=True`, `lib_max < 0.80`, `weak` untouched)\n"
        "- `blind` (ICE-blind): `JN4` only (`V10, V9, CP, V11`)\n"
        "- `notrest` non-blind: `0.50 * JN4 + 0.50 * V2.4+V2.5+V2.6` (linear z-score, `w_log=0.31`)\n",
        encoding='utf-8',
    )
    print(f'Staged {DST_DIR} cleanly | cells={len(nb["cells"])} | nb_bytes={nb_out.stat().st_size:,}')


if __name__ == '__main__':
    main()