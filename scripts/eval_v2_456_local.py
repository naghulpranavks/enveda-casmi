"""Evaluate sovereign_scorer_v2_4, v2_5, and v2_6 individually on 200 zero-leakage val molecules."""
import importlib.util
import json
import multiprocessing as mp
import os
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
import torch

sys.path.insert(0, 'scripts')
from ablate_neon17_local import load_all, build_valid_masks, build_hit_lookup, _zscore


def load_v2_helper():
    bdir = Path('dist/sovereign_scorer_v2_dataset')
    for nm in ('features', 'model'):
        spec = importlib.util.spec_from_file_location(f'_v2_{nm}', bdir / f'{nm}.py')
        mod = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = mod
        spec.loader.exec_module(mod)
    return sys.modules['_v2_features'], sys.modules['_v2_model']


def _mp_worker_chunk(smis):
    feat, _ = load_v2_helper()
    # Set bounded tautomer limit only if uncapped hangs; wait - let's check exact features cleanly on 8 workers
    from rdkit.Chem.MolStandardize import rdMolStandardize
    feat._rdkit_tools()
    tp = rdMolStandardize.CleanupParameters()
    tp.maxTautomers = 64
    tp.maxTransforms = 128
    feat._TAUT = rdMolStandardize.TautomerEnumerator(tp)
    out = {}
    for s in smis:
        try:
            out[s] = feat.molecule_features(s)
        except Exception:
            out[s] = np.zeros(3256, dtype=np.float32)
    return out


@torch.inference_mode()
def main():
    t0 = time.time()
    feat, v2mod = load_v2_helper()
    gt, e160, v2_cached, lm, bl, neon, hc = load_all()
    mids = sorted(gt.keys())
    hl = build_hit_lookup(bl, hc, 'tau')
    vm = build_valid_masks(bl)

    uniq = sorted({s for m in mids for s in bl[m][:25]})
    cache_p = Path('scratch/out_0531_val_harness/val_v2_mfeat.npz')
    if cache_p.is_file():
        z = np.load(cache_p, allow_pickle=False)
        mfeat = {s: z['feats'][i] for i, s in enumerate(z['smiles'].tolist())}
        print(f'[v2-456] Loaded cached {len(mfeat)} features from {cache_p}', flush=True)
    else:
        n_w = min(8, max(1, (os.cpu_count() or 4) - 2))
        chunks = [uniq[i::n_w] for i in range(n_w)]
        mfeat = {}
        with mp.Pool(n_w) as pool:
            for d in pool.map(_mp_worker_chunk, chunks):
                mfeat.update(d)
        arr = np.stack([mfeat[s] for s in uniq]).astype(np.float32)
        np.savez_compressed(cache_p, smiles=np.array(uniq), feats=arr)
        print(f'[v2-456] Featurized & cached {len(uniq)} SMILES on {n_w} workers in {time.time()-t0:.1f}s', flush=True)

    q = pd.read_parquet('scratch/out_0531_val_harness/val_test.parquet')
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
    ckpts = {
        'v2_4': Path('models/sovereign_scorer_v2_4/best_val_model.pt'),
        'v2_5': Path('models/sovereign_scorer_v2_5/best_val_model.pt'),
        'v2_6': Path('models/sovereign_scorer_v2_6/best_val_model.pt'),
    }
    results = {}
    for cname, ck_p in ckpts.items():
        ck = torch.load(ck_p, map_location=device, weights_only=False)
        cfg = ck['cfg']
        net = v2mod._build_member(cfg).to(device)
        net.load_state_dict(ck['state_dict'])
        net.eval()
        aux_bits = int(cfg.get('aux_bits', cfg['fp2_bits']))
        temp = float(cfg['temperature'])
        fp_w = float(cfg['fp_score_weight'])

        sc_comb, sc_cos, sc_fp = {}, {}, {}
        for mid in mids:
            t = bl[mid][:25]
            f_full = torch.tensor(np.stack([mfeat[s] for s in t]), device=device, dtype=torch.float32)
            f_fp2 = f_full[:, :aux_bits]
            mol_emb = net.encode_molecules(f_full)
            recs = spec_by_mid.get(mid, [])
            if not recs:
                z = np.zeros(len(t), dtype=np.float64)
                sc_comb[mid] = sc_cos[mid] = sc_fp[mid] = z.tolist()
                continue
            x = torch.tensor(np.stack([v[0] for v in recs]), device=device, dtype=torch.float32)
            lengths = torch.tensor([v[1] for v in recs], device=device, dtype=torch.long)
            meta = torch.tensor(np.stack([v[2] for v in recs]), device=device, dtype=torch.float32)
            adduct = torch.tensor([v[3] for v in recs], device=device, dtype=torch.long)
            z, p = net.encode_spectra(x, lengths, meta, adduct)
            cos = (z @ mol_emb.T).cpu().numpy().mean(0)
            fps = (p @ f_fp2.T / aux_bits).cpu().numpy().mean(0)
            comb = cos / temp + fp_w * fps
            sc_cos[mid] = _zscore(cos, vm[mid]).tolist()
            sc_fp[mid] = _zscore(fps, vm[mid]).tolist()
            sc_comb[mid] = _zscore(comb, vm[mid]).tolist()

        results[cname] = {'comb': sc_comb, 'cos': sc_cos, 'fp': sc_fp}

        def _mrr(d):
            rr = []; pos = []; dual = []; blind = []
            for m in mids:
                o = np.argsort(-np.asarray(d[m]), kind='stable')
                hm = hl[m]; t = bl[m][:25]; r = 0
                for rk, idx in enumerate(o, 1):
                    if hm.get(t[idx]):
                        r = rk; break
                v = 1.0 / r if r else 0.0
                rr.append(v)
                st = gt[m]['mode_stratum']
                if st == 'pos_only': pos.append(v)
                elif st == 'dual_mode': dual.append(v)
                else: blind.append(v)
            return np.mean(rr), np.mean(pos), np.mean(dual), np.mean(blind)

        mc = _mrr(sc_comb)
        print(f'[{cname}] comb={mc[0]:.5f} (pos={mc[1]:.4f} dual={mc[2]:.4f} blind={mc[3]:.4f}) | cos={_mrr(sc_cos)[0]:.5f} | fp={_mrr(sc_fp)[0]:.5f}', flush=True)

    out_p = Path('scratch/out_0531_val_harness/val_v2456_scores.json')
    out_p.write_text(json.dumps(results))
    print(f'[v2-456] Saved {out_p} in {time.time()-t0:.1f}s', flush=True)


if __name__ == '__main__':
    main()
