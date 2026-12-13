"""Standalone Sovereign Scorer V2 runner matching neural_scores.py's output schema."""
import importlib.util
import json
import sys
import types
from pathlib import Path

import numpy as np
import pandas as pd
import torch


def load_v2_model(bundle, checkpoint, device):
    """Load SovereignScorerV2 in an isolated module namespace."""
    package = '_casmi_sovereign_v2'
    pkg = types.ModuleType(package)
    pkg.__path__ = [str(bundle)]
    sys.modules[package] = pkg
    for name in ('features', 'model'):
        spec = importlib.util.spec_from_file_location(f'{package}.{name}', Path(bundle) / f'{name}.py')
        mod = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = mod
        spec.loader.exec_module(mod)
    feat = sys.modules[f'{package}.features']
    cls = sys.modules[f'{package}.model'].SovereignScorerV2
    cfg = json.loads((Path(bundle) / 'config.json').read_text(encoding='utf-8'))
    net = cls(cfg).to(device)
    ck = torch.load(Path(bundle) / checkpoint, map_location=device, weights_only=True)
    net.load_state_dict(ck['state_dict'])
    net.eval()
    return net, feat, cfg


@torch.inference_mode()
def score(bundle, checkpoint, evidence, queries, output, device='cuda'):
    """Score candidate SMILES lists in evidence against effective query spectra."""
    torch.set_num_threads(4)
    if device == 'cuda' and not torch.cuda.is_available():
        device = 'cpu'
    net, feat, cfg = load_v2_model(bundle, checkpoint, device)
    frame = pd.read_parquet(evidence)
    q = pd.read_parquet(queries)
    q['molecule_id'] = q.molecule_id.astype(str)
    query = {mid: g for mid, g in q.groupby('molecule_id', sort=False)}
    cache = {}
    parts = []
    errors = []
    fp2_bits = int(cfg['fp2_bits'])

    for index, (mid, g) in enumerate(frame.groupby('molecule_id', sort=False)):
        g = g.sort_values('baseline_rank', kind='stable').copy()
        g['neural_ok'] = False
        if not bool(g.processed.iloc[0]):
            for c in ('neural_cos', 'neural_fp', 'neural_score', 'neural_std', 'n_spectra', 'n_adducts'):
                g[c] = 0.0
            parts.append(g)
            continue
        try:
            assert mid in query, mid
            qdf = query[mid]
            records = []
            for min_pk in (3, 1):
                records = []
                for row in qdf.itertuples(index=False):
                    try:
                        pk, n = feat.peaks(
                            row.ms2_mzs, row.ms2_normalized_intensities,
                            row.precursor_mz, cfg['max_peaks'], min_peaks=min_pk
                        )
                        if pk is None or n < min_pk:
                            continue
                        m, a = feat.metadata(row.precursor_mz, row.adduct, row.ionization_mode, row.collision_energy_ev)
                        records.append((pk, n, m, a))
                    except (ValueError, TypeError):
                        continue
                if records:
                    break
            if not records:
                raise ValueError('No usable spectra after V2 preprocessing')

            feats = []
            for s in g.smiles:
                if s not in cache:
                    cache[s] = feat.molecule_features(s)
                feats.append(cache[s])
            f_full = torch.tensor(np.stack(feats), device=device, dtype=torch.float32)
            f_fp2 = f_full[:, :fp2_bits]
            mol_emb = net.encode_molecules(f_full)

            cos_all, fp_all = [], []
            for st in range(0, len(records), 64):
                b = records[st:st + 64]
                x = torch.tensor(np.stack([v[0] for v in b]), device=device, dtype=torch.float32)
                lengths = torch.tensor([v[1] for v in b], device=device, dtype=torch.long)
                meta = torch.tensor(np.stack([v[2] for v in b]), device=device, dtype=torch.float32)
                adduct = torch.tensor([v[3] for v in b], device=device, dtype=torch.long)
                z, p = net.encode_spectra(x, lengths, meta, adduct)
                cos_all.append((z @ mol_emb.T).cpu().numpy())
                fp_all.append((p @ f_fp2.T / fp2_bits).cpu().numpy())

            cos = np.concatenate(cos_all, axis=0)
            fps = np.concatenate(fp_all, axis=0)
            combined = cos / cfg['temperature'] + cfg['fp_score_weight'] * fps
            if not np.isfinite(combined).all():
                raise ValueError(f'Non-finite V2 scores for {mid}')
            g['neural_cos'] = cos.mean(0)
            g['neural_fp'] = fps.mean(0)
            g['neural_score'] = combined.mean(0)
            g['neural_std'] = combined.std(0)
            g['n_spectra'] = len(records)
            g['n_adducts'] = int(qdf.adduct.nunique())
            g['neural_ok'] = True
            parts.append(g)
        except Exception as exc:
            errors.append(dict(molecule_id=str(mid), error=str(exc)))
            for col in ('neural_cos', 'neural_fp', 'neural_score', 'neural_std', 'n_spectra', 'n_adducts'):
                g[col] = 0.0
            parts.append(g)
        if (index + 1) % 25 == 0:
            print('V2 NEURAL SCORED', index + 1, 'molecules', flush=True)

    result = pd.concat(parts, ignore_index=True)
    assert len(result) == len(frame)
    result.to_parquet(output, index=False)
    Path(str(output) + '.errors.json').write_text(json.dumps(errors, indent=2), encoding='utf-8')
    print('V2 NEURAL input failures:', len(errors), flush=True)
    print('V2 NEURAL FEATURES', result.shape, checkpoint, flush=True)


if __name__ == '__main__':
    score(*sys.argv[1:])

