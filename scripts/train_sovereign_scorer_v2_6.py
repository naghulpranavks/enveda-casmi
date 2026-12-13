"""Train Sovereign Scorer V2.6 on RTX 4050 (384d 6L + 3239-bit multi-FP + 64 hard negs + 1.0x uniform).

Tests a clean hypothesis from comparing V2.4 (Pos=0.6888, Neg=0.5029) vs V2.5 (Pos=0.5738, Neg=0.5839):
  - Keeps V2.5's 384d x 6L CLS+Mean capacity (18.67M params) and 64 train-only hard negatives.
  - Restores V2.4's 1.0x uniform molecule & spectrum sampling (so rich positive spectra aren't
    halved by dual-mode 50/50 capping) with sharper contrastive temperature=0.07.
  - Strictly gated against both V2.4 alone and 0.5*V2.4 + 0.5*V2.5 before any promotion.
"""
import json
import random
import time
from pathlib import Path

import numpy as np
import torch
from torch.nn import functional as F

from scripts.train_sovereign_scorer_v2_4 import (
    MemmapDatasetV24,
    SovereignScorerV24,
    build_val_pools_clean,
    validate,
)

CFG = {
    'seed': 20261213,
    'arch': 'v2_4_multifp',
    'fp2_bits': 2048,
    'fp3_bits': 1024,
    'maccs_bits': 167,
    'aux_bits': 2048 + 1024 + 167,
    'desc_dims': 17,
    'mol_in_dims': 2048 + 1024 + 167 + 17,
    'max_peaks': 96,
    'width': 384,
    'heads': 8,
    'layers': 6,
    'mol_hidden': [1280, 640],
    'embedding': 256,
    'dropout': 0.1,
    'peak_drop': 0.05,
    'temperature': 0.07,
    'aux_weight': 0.5,
    'fp_score_weight': 2.0,
    'batch_size': 96,
    'hard_negatives': 64,
    'negative_pool': 128,
    'epochs': 60,
    'steps_per_epoch': 600,
    'patience': 10,
    'lr': 2.5e-4,
    'weight_decay': 0.01,
    'val_candidates': 256,
    'max_validation_molecules': 1000,
    'work': 'scratch/scorer_v2_1_data',
    'pools_file': 'train_hard_pools_trainonly.npy',
    'out': 'models/sovereign_scorer_v2_6',
}


def main():
    random.seed(CFG['seed'])
    np.random.seed(CFG['seed'])
    torch.manual_seed(CFG['seed'])
    torch.cuda.manual_seed_all(CFG['seed'])

    device = torch.device('cuda' if torch.cuda.is_available() else 'cpu')
    print('Device:', device, torch.cuda.get_device_name(0) if device.type == 'cuda' else '')

    data = MemmapDatasetV24(CFG)
    print(f'Active train mols: {len(data.train):,} | Val: {len(data.val):,} | Aux bits: {CFG["aux_bits"]}')

    out_dir = Path(CFG['out'])
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / 'config.json').write_text(json.dumps(CFG, indent=2))

    rng = np.random.default_rng(CFG['seed'])
    val_sample = rng.choice(data.val, min(CFG['max_validation_molecules'], len(data.val)), replace=False)
    val_pools = build_val_pools_clean(data.mol, val_sample, CFG['val_candidates'] - 1)
    val_cands = {int(i): np.r_[i, val_pools[int(i)]] for i in val_sample if int(i) in data.by_mol}

    counts = np.zeros(CFG['aux_bits'], np.float64)
    for st in range(0, len(data.train), 4096):
        ix = data.train[st:st + 4096]
        aux_b = np.concatenate([data.fp2[ix], data.fp3[ix], data.maccs[ix]], axis=1)
        counts += aux_b.sum(0)
    pos_weight = torch.tensor(np.clip((len(data.train) - counts) / (counts + 1), 1, 20), device=device, dtype=torch.float32)

    model = SovereignScorerV24(CFG).to(device)
    print(f'Model params: {sum(p.numel() for p in model.parameters()):,}')
    opt = torch.optim.AdamW(model.parameters(), lr=CFG['lr'], weight_decay=CFG['weight_decay'])
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=CFG['epochs'] * CFG['steps_per_epoch'], eta_min=1e-5)
    scaler = torch.amp.GradScaler('cuda', enabled=(device.type == 'cuda'))

    best_mrr = -1.0
    bad = 0
    for ep in range(1, CFG['epochs'] + 1):
        t0 = time.time()
        model.train()
        losses = []
        for _ in range(CFG['steps_per_epoch']):
            batch_ids = rng.choice(data.train, min(CFG['batch_size'], len(data.train)), replace=False)
            sr = np.array([rng.choice(data.by_mol[int(i)]) for i in batch_ids])
            neg = np.stack([
                rng.choice(data.hard_pools[data.train_pool_row[int(i)]], CFG['hard_negatives'], replace=False)
                for i in batch_ids
            ])
            mfeat_pos, aux_pos = data.mol_features(batch_ids, device)
            mfeat_neg, _ = data.mol_features(neg.reshape(-1), device)
            x, l, mt, ad, drop_mask = data.spec_batch(sr, device, augment=True)
            opt.zero_grad(set_to_none=True)
            with torch.autocast(device_type=device.type, dtype=torch.float16, enabled=(device.type == 'cuda')):
                z, pred = model.encode_spectra(x, l, mt, ad, peak_mask_extra=drop_mask)
                m = model.encode_molecules(mfeat_pos)
                nm = model.encode_molecules(mfeat_neg).reshape(len(batch_ids), CFG['hard_negatives'], -1)
                pos_logits = (z @ m.T) / CFG['temperature']
                neg_logits = torch.einsum('bd,bkd->bk', z, nm) / CFG['temperature']
                dup = np.isin(neg, batch_ids)
                neg_logits = neg_logits.masked_fill(torch.tensor(dup, device=device), -1e4)
                logits = torch.cat([pos_logits, neg_logits], dim=1)
                targets = torch.arange(len(batch_ids), device=device)
                loss_nce = F.cross_entropy(logits, targets)
                loss_aux = F.binary_cross_entropy_with_logits(pred, aux_pos, pos_weight=pos_weight)
                loss = loss_nce + CFG['aux_weight'] * loss_aux
            scaler.scale(loss).backward()
            scaler.step(opt)
            scaler.update()
            sched.step()
            losses.append(float(loss.detach()))

        if ep % 2 == 0 or ep == 1:
            val_mrr, val_t1 = validate(model, data, val_cands, device, CFG)
            dt = time.time() - t0
            print(f'Epoch {ep:2d}/{CFG["epochs"]} | loss={np.mean(losses):.4f} | val_MRR@25={val_mrr:.4f} | top1={val_t1:.4f} | {dt:.1f}s', flush=True)
            if val_mrr > best_mrr:
                best_mrr = val_mrr
                bad = 0
                torch.save({'state_dict': model.state_dict(), 'epoch': ep, 'val_mrr': val_mrr, 'cfg': CFG}, out_dir / 'best_val_model.pt')
            else:
                bad += 1
                if bad >= CFG['patience']:
                    print(f'Early stopping at epoch {ep}. Best val_MRR@25={best_mrr:.4f}')
                    break
        else:
            print(f'Epoch {ep:2d}/{CFG["epochs"]} | loss={np.mean(losses):.4f} | {time.time()-t0:.1f}s', flush=True)


if __name__ == '__main__':
    main()
