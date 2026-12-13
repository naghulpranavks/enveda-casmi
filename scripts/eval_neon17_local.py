"""Run all 8 cosmorin/neon17 architectures locally on RTX 4050 against val_bundle.tar.gz.

Evaluates the exact 0.532 Keep-1 Ranks 2-25 fusion recipe against our 0.531 baseline on the
200 labeled Enveda timsTOF molecules, and caches all 8 per-model score vectors into
scratch/out_0531_val_harness/val_neon17_scores.json for instant offline ablations.
"""
import json
import shutil
import sys
import tarfile
import tempfile
import time
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, 'scripts')
from replay_0531_val import make_key_fn, load_lists, evaluate_lists, paired_summary


def ensure_val_test_parquet(gt: dict, out_path: Path) -> Path:
    if out_path.is_file():
        return out_path
    k2mid = {v['true_inchikey14']: k for k, v in gt.items()}
    df = pd.read_parquet('train.parquet', filters=[('ingest_lib', '==', 'enveda-np-examples')])
    df = df[df['inchikey14'].isin(set(k2mid))].copy().reset_index(drop=True)
    df['molecule_id'] = df['inchikey14'].map(k2mid)
    df['spectrum_id'] = [f's_val_{i:05d}' for i in range(len(df))]
    cols = [
        'molecule_id', 'spectrum_id', 'ms2_mzs', 'ms2_normalized_intensities',
        'base_peak_intensity', 'adduct', 'ionization_mode', 'instrument_type',
        'precursor_mz', 'collision_energy_orig', 'collision_energy_ev', 'collision_energy_orig_units',
    ]
    df = df.sort_values(['molecule_id', 'spectrum_id']).reset_index(drop=True)
    df[cols].to_parquet(out_path, index=False)
    print(f'[eval-neon17] Built {out_path} ({len(df)} spectra for {df.molecule_id.nunique()} mols)', flush=True)
    return out_path


def main():
    t0 = time.time()
    bundle = Path('scratch/out_0531_val_harness/val_bundle.tar.gz')
    assert bundle.is_file(), f'Missing {bundle}'
    val_test_p = ensure_val_test_parquet(
        json.loads(tarfile.open(bundle, 'r:gz').extractfile('val_ground_truth.json').read()),
        Path('scratch/out_0531_val_harness/val_test.parquet'),
    )

    tmp = Path(tempfile.mkdtemp(prefix='eval_neon17_'))
    try:
        work = tmp / 'work'
        work.mkdir(parents=True, exist_ok=True)
        with tarfile.open(bundle, 'r:gz') as tf:
            tf.extractall(work, filter='data')

        # Build clean casmi package dir containing both chem.py and fpnet6.py
        casmi_root = tmp / 'casmi_pkg'
        shutil.copytree('scratch/casmi_code/v1fe_code_casmi', casmi_root / 'casmi')

        gt = json.loads((work / 'val_ground_truth.json').read_text())
        e160 = json.loads((work / 'val_e160_state.json').read_text())
        weak_set = set(e160.get('_weak_ids', []))
        blind_set = set(e160.get('_blind_ids', []))
        jn4_cache = {
            'v10': e160.get('_v10_out') or {},
            'v9': e160.get('_v9_out') or {},
            'cp': e160.get('_cp_out') or {},
            'v11': e160.get('_v11_out') or {},
        }

        # Load neon17 code and instrument strictly to capture raw model_scores for all 200 mols
        neon_src = Path('scratch/neon_scorers/neon17_e160_12arch_fdb_fusion.py').read_text(encoding='utf-8')
        anchor = '    tmp_path = sub_path.with_name("submission.neon17.tmp.csv")'
        capture = (
            '    audit["_model_scores"] = {nm: {m: v.tolist() for m, v in d.items()} for nm, d in model_scores.items()}\n'
            + anchor
        )
        assert anchor in neon_src
        ns = {}
        exec(compile(neon_src.replace(anchor, capture, 1), 'neon17_local', 'exec'), ns)
        run_fn = ns['run_neon17_e160_12arch_fdb_fusion']

        sub_base_p = work / 'submission.csv'
        sub_base = load_lists(sub_base_p)
        shutil.copyfile(sub_base_p, work / 'submission_orig0531.csv')

        # Run 1: Exact 0.532 public recipe (lib_shield_tau=0.80, w_log=0.31, alpha_jn=0.45, rrf_alpha=0.25)
        aud_0532 = run_fn(
            work_dir=work,
            sub_path=sub_base_p,
            jn4_cache=jn4_cache,
            test_parquet=val_test_p,
            assets_root=Path('scratch/neon_scorers'),
            alpha_jn=0.45,
            w_log=0.31,
            rrf_alpha=0.25,
            lib_shield_tau=0.80,
            models_dir_override=Path('scratch/neon_scorers'),
            fp_bits_override=Path('scratch/neon_scorers/fp_bits.npy'),
            casmi_code_override=casmi_root,
        )
        raw_scores_active = aud_0532.pop('_model_scores', {})
        print('\n[eval-neon17] 0.532 recipe audit:', json.dumps({k: v for k, v in aud_0532.items() if k != 'jn4_cache_keys'}))

        sub_0532 = load_lists(sub_base_p)
        sk, _ = make_key_fn()
        base_eval = evaluate_lists(sub_base, gt, weak_set, blind_set, sk)
        res_0532 = paired_summary('NEON17_0532_exact', sub_0532, sub_base, base_eval, gt, weak_set, blind_set, sk)
        print('[eval-neon17] vs 0.531 baseline:', res_0532)

        # Also score the remaining lib-shielded molecules (lib_shield_override={}) cleanly for full 200-mol ablation table
        shutil.copyfile(work / 'submission_orig0531.csv', work / 'submission_full.csv')
        aud_all = run_fn(
            work_dir=work,
            sub_path=work / 'submission_full.csv',
            jn4_cache=jn4_cache,
            test_parquet=val_test_p,
            assets_root=Path('scratch/neon_scorers'),
            alpha_jn=0.45,
            w_log=0.31,
            rrf_alpha=0.25,
            lib_shield_tau=0.80,
            lib_shield_override={},
            models_dir_override=Path('scratch/neon_scorers'),
            fp_bits_override=Path('scratch/neon_scorers/fp_bits.npy'),
            casmi_code_override=casmi_root,
        )
        raw_scores_all = aud_all.pop('_model_scores', {})
        sub_noshield = load_lists(work / 'submission_full.csv')
        res_noshield = paired_summary('NEON17_no_shield', sub_noshield, sub_base, base_eval, gt, weak_set, blind_set, sk)
        print('[eval-neon17] no-shield vs 0.531:', res_noshield)

        cache_out = Path('scratch/out_0531_val_harness/val_neon17_scores.json')
        cache_out.write_text(json.dumps({
            'audit_0532': aud_0532,
            'audit_all': aud_all,
            'scores': raw_scores_all,
        }))
        print(f'[eval-neon17] Cached full 200-mol scores to {cache_out} ({cache_out.stat().st_size / 1e6:.2f} MB) in {time.time() - t0:.1f}s')
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == '__main__':
    main()
