"""Train Sovereign Scorer V2.2 on RTX 4050 (clean spectra + train-only hard negatives).

Fixes the two regressions diagnosed in V2.1:
  1. Uses train_hard_pools_trainonly.npy (every negative is an active training molecule with
     >=1 spectrum, same-formula -> 10 ppm -> nearest-mass; ZERO never-positive external decoys).
  2. Uniform 1.0x molecule and spectrum sampling across libraries (no 2x enveda-180 oversampling
     that starved GNPS/MassBank/RIKEN/Pluskal natural products).
Keeps all genuine V2.1 dataset upgrades:
  - Excludes 341k out-of-distribution [2M... dimer spectra.
  - Fixes adduct IDs 1..15 ([M-H2O+H]+, [M-2H2O+H]+, [M+C2H4O2-H]-, [M]+, [M-H2O-H]-).
"""
import collections
import json
import random
import time
from pathlib import Path

import numpy as np
import pandas as pd
import torch
from torch.nn import functional as F

from scripts.train_sovereign_scorer_v2_1 import SovereignScorerV2

CFG = {
    'seed': 20261209,
    'fp2_bits': 2048,
    'fp3_bits': 1024,
    'maccs_bits': 167,
    'desc_dims': 17,
    'mol_in_dims': 2048 + 1024 + 167 + 17,
    'max_peaks': 96,
    'width': 256,
    'heads': 8,
    'layers': 4,
    'embedding': 256,
    'dropout': 0.1,
    'temperature': 0.08,
    'aux_weight': 0.5,
    'fp_score_weight': 2.0,
    'batch_size': 96,
    'hard_negatives': 24,
    'negative_pool': 128,
    'epochs': 50,
    'steps_per_epoch': 600,
    'patience': 8,
    'lr': 3e-4,
    'weight_decay': 0.01,
    'val_candidates': 256,
    'max_validation_molecules': 1000,
    'work': 'scratch/scorer_v2_1_data',
    'pools_file': 'train_hard_pools_trainonly.npy',
    'out': 'models/sovereign_scorer_v2_2',
}


class MemmapDatasetV22:
    def __init__(self, cfg):
        root = Path(cfg['work'])
        self.cfg = cfg
        self.mol = pd.read_parquet(root / 'molecules.parquet')
        self.spec = pd.read_parquet(root / 'spectra.parquet')
        n = len(self.spec)
        self.x = np.memmap(root / 'peaks.bin', mode='r', dtype='<f2', shape=(n, cfg['max_peaks'], 4))
        self.meta = np.memmap(root / 'metadata.bin', mode='r', dtype='<f4', shape=(n, 4))
        self.fp2 = np.load(root / 'fp2.npy', mmap_mode='r')
        self.fp3 = np.load(root / 'fp3.npy', mmap_mode='r')
        self.maccs = np.load(root / 'maccs.npy', mmap_mode='r')
        self.desc = np.load(root / 'desc.npy', mmap_mode='r')
        self.hard_pools = np.load(root / cfg['pools_file'], mmap_mode='r')
        self.lengths = self.spec.length.values
        self.adduct = self.spec.adduct_id.values

        self.by_mol = {}
        for i, g in self.spec.groupby('mol_idx', sort=False):
            self.by_mol[int(i)] = g.index.to_numpy()

        all_train = np.where(self.mol.split.eq('train'))[0]
        self.train_pool_row = {int(mid): r for r, mid in enumerate(all_train)}
        self.train = np.array([int(i) for i in all_train if int(i) in self.by_mol], dtype=np.int64)
        self.val = np.where(self.mol.split.eq('validation'))[0]
        self.panel = np.where(self.mol.split.eq('panel'))[0]
        assert not (set(self.train) & set(self.val))
        assert not (set(self.train) & set(self.panel))

    def mol_features(self, ids, device):
        f2 = np.asarray(self.fp2[ids], dtype=np.float32)
        f3 = np.asarray(self.fp3[ids], dtype=np.float32)
        mc = np.asarray(self.maccs[ids], dtype=np.float32)
        ds = np.asarray(self.desc[ids], dtype=np.float32)
        arr = np.concatenate([f2, f3, mc, ds], axis=1)
        return torch.tensor(arr, device=device, dtype=torch.float32), torch.tensor(f2, device=device, dtype=torch.float32)

    def spec_batch(self, rows, device, augment=False):
        x = torch.tensor(np.asarray(self.x[rows]), device=device, dtype=torch.float32)
        if augment:
            it = (x[:, :, 1].square() * torch.exp(0.08 * torch.randn_like(x[:, :, 1]))).clamp_min(0)
            it = it / it.max(dim=1, keepdim=True).values.clamp_min(1e-8)
            x[:, :, 1] = it.sqrt()
            x[:, :, 2] = torch.log1p(100.0 * it) / np.log(101.0)
        return (
            x,
            torch.tensor(self.lengths[rows], device=device, dtype=torch.long),
            torch.tensor(np.asarray(self.meta[rows]), device=device, dtype=torch.float32),
            torch.tensor(self.adduct[rows], device=device, dtype=torch.long),
        )


def build_val_pools_clean(mol_df, val_sample, count):
    """Build 255-decoy val pools from clean library splits (train + validation only)."""
    allowed = np.where(mol_df.split.isin(['train', 'validation']))[0]
    groups = collections.defaultdict(list)
    formulas = mol_df.formula.values
    masses_all = mol_df.mass.values
    for i in allowed:
        groups[formulas[i]].append(int(i))
    order = allowed[np.argsort(masses_all[allowed], kind='stable')]
    masses = masses_all[order]
    pools = {}
    for i in val_sample:
        i = int(i)
        same = [j for j in groups[formulas[i]] if j != i]
        if len(same) >= count:
            pools[i] = np.asarray(same[:count], np.int64)
            continue
        pos = int(np.searchsorted(masses, masses_all[i]))
        nearby = order[max(0, pos - count * 2):min(len(order), pos + count * 2 + 1)].tolist()
        nearby.sort(key=lambda j: (abs(masses_all[j] - masses_all[i]), j))
        seen = {i}
        out = []
        for j in same + nearby:
            if j not in seen:
                seen.add(j)
                out.append(j)
            if len(out) >= count:
                break
        pools[i] = np.asarray(out, np.int64)
    return pools


@torch.inference_mode()
def validate(model, data, candidates, device, cfg):
    model.eval()
    mrrs, top1s = [], []
    for i, ids in candidates.items():
        sr = data.by_mol.get(i)
        if sr is None or not len(sr):
            continue
        zsum, psum, n = 0, 0, 0
        for st in range(0, len(sr), cfg['batch_size']):
            b = sr[st:st + cfg['batch_size']]
            z, p = model.encode_spectra(*data.spec_batch(b, device, augment=False))
            zsum = zsum + z.sum(0)
            psum = psum + p.sum(0)
            n += len(b)
        mfeat, fp2 = data.mol_features(ids, device)
        scores = (
            (model.encode_molecules(mfeat) @ (zsum / n)) / cfg['temperature']
            + cfg['fp_score_weight'] * (fp2 @ (psum / n)) / cfg['fp2_bits']
        ).cpu().numpy()
        rank = 1 + int(np.sum(scores[1:] >= scores[0]))
        mrrs.append(1.0 / rank if rank <= 25 else 0.0)
        top1s.append(int(rank == 1))
    return float(np.mean(mrrs)), float(np.mean(top1s))


def main():
    random.seed(CFG['seed'])
    np.random.seed(CFG['seed'])
    torch.manual_seed(CFG['seed'])
    torch.cuda.manual_seed_all(CFG['seed'])

    device = torch.device('cuda' if torch.cuda.is_available() else 'cpu')
    print('Device:', device, torch.cuda.get_device_name(0) if device.type == 'cuda' else '')

    data = MemmapDatasetV22(CFG)
    print(f'Active train mols: {len(data.train):,} | Val: {len(data.val):,} | Panel held out: {len(data.panel):,}')

    out_dir = Path(CFG['out'])
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / 'config.json').write_text(json.dumps(CFG, indent=2))

    rng = np.random.default_rng(CFG['seed'])
    val_sample = rng.choice(data.val, min(CFG['max_validation_molecules'], len(data.val)), replace=False)
    val_pools = build_val_pools_clean(data.mol, val_sample, CFG['val_candidates'] - 1)
    val_cands = {int(i): np.r_[i, val_pools[int(i)]] for i in val_sample if int(i) in data.by_mol}

    counts = np.zeros(CFG['fp2_bits'], np.float64)
    for st in range(0, len(data.train), 4096):
        counts += np.asarray(data.fp2[data.train[st:st + 4096]]).sum(0)
    pos_weight = torch.tensor(np.clip((len(data.train) - counts) / (counts + 1), 1, 20), device=device, dtype=torch.float32)

    model = SovereignScorerV2(CFG).to(device)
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
            mfeat_pos, fp2_pos = data.mol_features(batch_ids, device)
            mfeat_neg, _ = data.mol_features(neg.reshape(-1), device)
            opt.zero_grad(set_to_none=True)
            with torch.autocast(device_type=device.type, dtype=torch.float16, enabled=(device.type == 'cuda')):
                z, pred = model.encode_spectra(*data.spec_batch(sr, device, augment=True))
                m = model.encode_molecules(mfeat_pos)
                nm = model.encode_molecules(mfeat_neg).reshape(len(batch_ids), CFG['hard_negatives'], -1)
                pos_logits = (z @ m.T) / CFG['temperature']
                neg_logits = torch.einsum('bd,bkd->bk', z, nm) / CFG['temperature']
                dup = np.isin(neg, batch_ids)
                neg_logits = neg_logits.masked_fill(torch.tensor(dup, device=device), -1e4)
                logits = torch.cat([pos_logits, neg_logits], dim=1)
                targets = torch.arange(len(batch_ids), device=device)
                loss_nce = F.cross_entropy(logits, targets)
                loss_aux = F.binary_cross_entropy_with_logits(pred, fp2_pos, pos_weight=pos_weight)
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
