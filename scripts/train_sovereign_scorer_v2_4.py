"""Train Sovereign Scorer V2.4 on RTX 4050 (6L CLS+Mean + multi-FP aux fp2+fp3+MACCS + peak dropout).

Combines the best empirically verified lessons from V2.2 and V2.3:
  1. Keeps V2.2's uniform 1.0x molecule & spectrum sampling (which preserved Pos MRR=0.5964).
  2. Keeps V2.3's 6L x 320d CLS+Mean spectral transformer + 1024->512->256 molecule tower
     + 48 train-only hard negatives (no never-positive external decoys).
  3. Upgrades fp_head from 2,048 bits (fp2) to 3,239 bits (fp2 + fp3 + MACCS), teaching
     the transformer radius-3 ring neighborhoods and MACCS functional groups directly from MS/MS.
  4. Adds 5% spectral peak dropout during training for cross-instrument robustness.
"""
import collections
import json
import random
import time
from pathlib import Path

import numpy as np
import pandas as pd
import torch
from torch import nn
from torch.nn import functional as F

CFG = {
    'seed': 20261211,
    'arch': 'v2_4_multifp',
    'fp2_bits': 2048,
    'fp3_bits': 1024,
    'maccs_bits': 167,
    'aux_bits': 2048 + 1024 + 167,
    'desc_dims': 17,
    'mol_in_dims': 2048 + 1024 + 167 + 17,
    'max_peaks': 96,
    'width': 320,
    'heads': 8,
    'layers': 6,
    'mol_hidden': [1024, 512],
    'embedding': 256,
    'dropout': 0.1,
    'peak_drop': 0.05,
    'temperature': 0.08,
    'aux_weight': 0.5,
    'fp_score_weight': 2.0,
    'batch_size': 96,
    'hard_negatives': 48,
    'negative_pool': 128,
    'epochs': 65,
    'steps_per_epoch': 600,
    'patience': 10,
    'lr': 3e-4,
    'weight_decay': 0.01,
    'val_candidates': 256,
    'max_validation_molecules': 1000,
    'work': 'scratch/scorer_v2_1_data',
    'pools_file': 'train_hard_pools_trainonly.npy',
    'out': 'models/sovereign_scorer_v2_4',
}


class SovereignScorerV24(nn.Module):
    """6L CLS+Mean spectral transformer with 3,239-bit fp2+fp3+MACCS aux head."""

    def __init__(self, cfg):
        super().__init__()
        d = cfg['width']
        h1, h2 = cfg.get('mol_hidden', [1024, 512])
        aux_bits = int(cfg.get('aux_bits', cfg['fp2_bits']))
        self.cfg = cfg
        self.register_buffer('freq', 2.0 ** torch.arange(10).float())
        self.peak = nn.Linear(44, d)
        self.meta = nn.Sequential(nn.Linear(4, d), nn.GELU(), nn.Linear(d, d))
        self.adduct = nn.Embedding(16, d)
        self.cls = nn.Parameter(torch.zeros(1, 1, d))
        layer = nn.TransformerEncoderLayer(
            d, cfg['heads'], d * 4, cfg['dropout'], batch_first=True, norm_first=True
        )
        self.transformer = nn.TransformerEncoder(layer, cfg['layers'], enable_nested_tensor=False)
        self.norm = nn.LayerNorm(d)
        self.spec_projection = nn.Linear(d * 2, cfg['embedding'])
        self.fp_head = nn.Linear(d * 2, aux_bits)
        self.molecule = nn.Sequential(
            nn.Linear(cfg['mol_in_dims'], h1),
            nn.LayerNorm(h1),
            nn.GELU(),
            nn.Dropout(cfg['dropout']),
            nn.Linear(h1, h2),
            nn.LayerNorm(h2),
            nn.GELU(),
            nn.Dropout(cfg['dropout']),
            nn.Linear(h2, cfg['embedding']),
        )

    def encode_spectra(self, x, lengths, meta, adduct, peak_mask_extra=None):
        a = x[:, :, [0, 3]].unsqueeze(-1) * self.freq * torch.pi
        p = torch.cat([x, a.sin().flatten(2), a.cos().flatten(2)], dim=-1)
        tokens = self.peak(p)
        cls = self.cls.expand(len(x), -1, -1) + self.meta(meta)[:, None] + self.adduct(adduct)[:, None]
        tokens = torch.cat([cls, tokens], dim=1)
        mask = torch.arange(x.shape[1] + 1, device=x.device)[None] > lengths[:, None]
        if peak_mask_extra is not None:
            mask[:, 1:] = mask[:, 1:] | peak_mask_extra
        out = self.norm(self.transformer(tokens, src_key_padding_mask=mask))
        cls_h = out[:, 0]
        peak_valid = (~mask[:, 1:]).unsqueeze(-1).to(out.dtype)
        mean_h = (out[:, 1:] * peak_valid).sum(dim=1) / peak_valid.sum(dim=1).clamp_min(1.0)
        h = torch.cat([cls_h, mean_h], dim=-1)
        return F.normalize(self.spec_projection(h), dim=-1), self.fp_head(h)

    def encode_molecules(self, mol_feat):
        return F.normalize(self.molecule(mol_feat), dim=-1)


class MemmapDatasetV24:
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
        aux_fp = np.concatenate([f2, f3, mc], axis=1)
        arr = np.concatenate([aux_fp, ds], axis=1)
        return torch.tensor(arr, device=device, dtype=torch.float32), torch.tensor(aux_fp, device=device, dtype=torch.float32)

    def spec_batch(self, rows, device, augment=False):
        x = torch.tensor(np.asarray(self.x[rows]), device=device, dtype=torch.float32)
        lengths = torch.tensor(self.lengths[rows], device=device, dtype=torch.long)
        drop_mask = None
        if augment:
            it = (x[:, :, 1].square() * torch.exp(0.08 * torch.randn_like(x[:, :, 1]))).clamp_min(0)
            it = it / it.max(dim=1, keepdim=True).values.clamp_min(1e-8)
            x[:, :, 1] = it.sqrt()
            x[:, :, 2] = torch.log1p(100.0 * it) / np.log(101.0)
            pdrop = float(self.cfg.get('peak_drop', 0.0))
            if pdrop > 0:
                valid = torch.arange(x.shape[1], device=device)[None] < lengths[:, None]
                drop = (torch.rand(x.shape[:2], device=device) < pdrop) & valid
                # Keep at least 2 peaks per spectrum unmasked
                too_few = (valid & ~drop).sum(dim=1) < 2
                drop[too_few] = False
                drop_mask = drop
        return (
            x,
            lengths,
            torch.tensor(np.asarray(self.meta[rows]), device=device, dtype=torch.float32),
            torch.tensor(self.adduct[rows], device=device, dtype=torch.long),
            drop_mask,
        )


def build_val_pools_clean(mol_df, val_sample, count):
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
    aux_bits = float(cfg['aux_bits'])
    for i, ids in candidates.items():
        sr = data.by_mol.get(i)
        if sr is None or not len(sr):
            continue
        zsum, psum, n = 0, 0, 0
        for st in range(0, len(sr), cfg['batch_size']):
            b = sr[st:st + cfg['batch_size']]
            x, l, mt, ad, _ = data.spec_batch(b, device, augment=False)
            z, p = model.encode_spectra(x, l, mt, ad)
            zsum = zsum + z.sum(0)
            psum = psum + p.sum(0)
            n += len(b)
        mfeat, aux_fp = data.mol_features(ids, device)
        scores = (
            (model.encode_molecules(mfeat) @ (zsum / n)) / cfg['temperature']
            + cfg['fp_score_weight'] * (aux_fp @ (psum / n)) / aux_bits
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
