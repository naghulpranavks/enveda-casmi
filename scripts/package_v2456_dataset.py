"""Package Sovereign Scorer V2.4 + V2.5 + V2.6 into dist/sovereign_scorer_v2_dataset/.

Run from repo root:
    python scripts/package_v2456_dataset.py
Then upload the new dataset version to Kaggle:
    kaggle datasets version -p dist/sovereign_scorer_v2_dataset -m "Package V2.4+V2.5+V2.6 3-model ensemble"
"""
import importlib.util
import json
import sys
import types
from pathlib import Path

import torch

MEMBERS = [
    Path('models/sovereign_scorer_v2_4/best_val_model.pt'),
    Path('models/sovereign_scorer_v2_5/best_val_model.pt'),
    Path('models/sovereign_scorer_v2_6/best_val_model.pt'),
]
OUT_DIR = Path('dist/sovereign_scorer_v2_dataset')


def main():
    member_cfgs = []
    merged_sd = {}

    for idx, ck_path in enumerate(MEMBERS):
        assert ck_path.is_file(), f'Missing checkpoint: {ck_path}'
        ck = torch.load(ck_path, map_location='cpu', weights_only=False)
        cfg = dict(ck['cfg'])
        member_cfgs.append(cfg)
        for k, v in ck['state_dict'].items():
            merged_sd[f'sub_models.{idx}.{k}'] = v.detach().cpu()
        print(f'Loaded member {idx}: {ck_path} (epoch={ck.get("epoch")}, val_mrr={ck.get("val_mrr")})')

    n = len(member_cfgs)
    ens_cfg = {
        'arch': 'ensemble_v2',
        'fp2_bits': 3239,
        'aux_bits': 3239,
        'max_peaks': 96,
        'mol_in_dims': 3256,
        'temperature': 0.08,
        'fp_score_weight': 2.0,
        'weights': [1.0 / n] * n,
        'members': member_cfgs,
    }

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    cfg_path = OUT_DIR / 'config.json'
    pt_path = OUT_DIR / 'final_model.pt'
    cfg_path.write_text(json.dumps(ens_cfg, indent=2) + '\n', encoding='utf-8')
    torch.save({'state_dict': merged_sd, 'cfg': ens_cfg}, pt_path)

    # Verify strict load via v2_score.load_v2_model
    pkg = types.ModuleType('_verify_v2')
    pkg.__path__ = [str(OUT_DIR)]
    sys.modules['_verify_v2'] = pkg
    spec = importlib.util.spec_from_file_location('_verify_v2.v2_score', OUT_DIR / 'v2_score.py')
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    net, _, loaded_cfg = mod.load_v2_model(OUT_DIR, 'final_model.pt', 'cpu')
    n_params = sum(p.numel() for p in net.parameters())
    print(f'Verified strict load: {pt_path} ({pt_path.stat().st_size / 1e6:.1f} MB) | members={len(loaded_cfg["members"])} | params={n_params:,}')


if __name__ == '__main__':
    main()