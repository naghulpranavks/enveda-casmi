"""
Sovereign-MS Model Engine: Train Deep FPNet-v2 Transformer on GPU.
Trains the 8-layer Transformer mapping MS/MS spectra to 8,192 molecular fingerprint logits.

Key Architecture:
- Sinusoidal peak m/z embedder + log-intensity feedforward
- Precursor mass, adduct, mode, and collision-energy context fusion
- 6-layer TransformerEncoder (width 256, 8 heads, feedforward 1024)
- 8,192-logit multi-scale projection head
- Loss: Pos-weighted BCE (handling 97% sparsity of 8,192b fingerprints)
- AMP mixed-precision (FP16) on NVIDIA RTX 4050 GPU
- Strictly trains on Folds 1-4, validating on Fold 0 (100% scaffold isolation)
"""

import os
import sys
import time
import argparse
from typing import Dict, List, Tuple, Optional
import polars as pl
import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F
from torch.utils.data import Dataset, DataLoader

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from src.models.fpnet import FPNetV2
from src.physics import ADDUCT_TABLE, clean_spectrum


# 36 Common Adducts mapping to integer tokens
ADDUCT_VOCAB = sorted(list(ADDUCT_TABLE.keys()))
ADDUCT_TO_IDX = {a: i for i, a in enumerate(ADDUCT_VOCAB)}
UNKNOWN_ADDUCT_IDX = len(ADDUCT_VOCAB) # 32+


class MS2FingerprintDataset(Dataset):
    """
    Ultra-high performance, pre-vectorized PyTorch Dataset for MS/MS spectra -> 8,192-bit fingerprints.
    All spectra are pre-processed into contiguous NumPy arrays at init time.
    Zero Python loop overhead during training epochs.
    """
    def __init__(
        self,
        df_spectra: pl.DataFrame,
        packed_fps: np.ndarray,
        ik_to_idx: Dict[str, int],
        max_peaks: int = 64
    ):
        n = len(df_spectra)
        self.n = n
        self.max_peaks = max_peaks
        
        # Pre-allocate contiguous arrays
        self.mzs = np.zeros((n, max_peaks), dtype=np.float32)
        self.intensities = np.zeros((n, max_peaks), dtype=np.float32)
        self.masks = np.ones((n, max_peaks), dtype=bool) # True = padded
        self.precursor_mzs = df_spectra['precursor_mz'].to_numpy().astype(np.float32)[:, None]
        self.adduct_idx = np.zeros(n, dtype=np.int64)
        self.mode_idx = (df_spectra['ionization_mode'] == 'negative').to_numpy().astype(np.int64)
        self.ce_features = np.zeros((n, 3), dtype=np.float32)
        
        # Pre-index target fingerprint rows
        self.packed_fps = packed_fps
        self.zero_packed_fp = np.zeros(1024, dtype=np.uint8)
        self.target_indices = np.full(n, -1, dtype=np.int32)
        
        mzs_list = df_spectra['ms2_mzs'].to_list()
        ints_list = df_spectra['ms2_normalized_intensities'].to_list()
        adducts = df_spectra['adduct'].to_list()
        ces_list = df_spectra['collision_energy_ev'].to_list()
        inchikeys = df_spectra['inchikey14'].to_list()
        
        for i in range(n):
            # Adduct
            self.adduct_idx[i] = ADDUCT_TO_IDX.get(adducts[i], UNKNOWN_ADDUCT_IDX)
            
            # Collision energy
            ce_l = ces_list[i]
            if ce_l and len(ce_l) > 0:
                ces = [abs(float(x)) for x in ce_l]
                self.ce_features[i] = np.array([np.mean(ces), np.min(ces), np.max(ces)], dtype=np.float32) / 100.0
                
            # Fingerprint index
            ik = inchikeys[i]
            fp_row = ik_to_idx.get(ik, -1)
            self.target_indices[i] = fp_row
            
            # Peaks
            raw_m = mzs_list[i]
            raw_it = ints_list[i]
            if raw_m and len(raw_m) > 0:
                m = np.asarray(raw_m, dtype=np.float32)
                it = np.asarray(raw_it, dtype=np.float32)
                max_i = np.max(it)
                if max_i > 0:
                    it = it / max_i
                if len(m) > max_peaks:
                    top_idx = np.argsort(-it)[:max_peaks]
                    top_idx = np.sort(top_idx)
                    m = m[top_idx]
                    it = it[top_idx]
                    
                n_p = len(m)
                self.mzs[i, :n_p] = m
                self.intensities[i, :n_p] = it
                self.masks[i, :n_p] = False
                
    def __len__(self) -> int:
        return self.n
        
    def __getitem__(self, idx: int):
        t_idx = self.target_indices[idx]
        packed = self.packed_fps[t_idx] if t_idx >= 0 else self.zero_packed_fp
        return (
            self.mzs[idx],
            self.intensities[idx],
            self.masks[idx],
            self.precursor_mzs[idx],
            self.adduct_idx[idx],
            self.mode_idx[idx],
            self.ce_features[idx],
            packed
        )


def fast_collate_fn(batch):
    mzs, ints, masks, p_mzs, adds, modes, ces, packed_fps = zip(*batch)
    target_fps = np.unpackbits(np.stack(packed_fps), axis=1).astype(np.float32)
    return {
        'mzs': torch.from_numpy(np.stack(mzs)),
        'intensities': torch.from_numpy(np.stack(ints)),
        'peak_mask': torch.from_numpy(np.stack(masks)),
        'precursor_mz': torch.from_numpy(np.stack(p_mzs)),
        'adduct_idx': torch.tensor(adds, dtype=torch.long),
        'mode_idx': torch.tensor(modes, dtype=torch.long),
        'ce_features': torch.from_numpy(np.stack(ces)),
        'target_fp': torch.from_numpy(target_fps)
    }


def train_model(
    train_parquet_path: str = "train.parquet",
    folds_parquet_path: str = "data/processed/scaffold_folds.parquet",
    fp_npz_path: str = "data/processed/train_fingerprints_packed.npz",
    output_model_path: str = "models/fpnet_v2_best.pt",
    batch_size: int = 128,
    lr: float = 3e-4,
    epochs: int = 5,
    val_fold: int = 0,
    max_train_samples: Optional[int] = 100000
):
    print("=== Sovereign-MS: Deep FPNet-v2 Training Engine ===")
    t_start = time.time()
    
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    print(f"Execution Device: {device} ({torch.cuda.get_device_name(0) if torch.cuda.is_available() else 'CPU'})")
    
    # 1. Load Fingerprint Archive
    print(f"Loading packed fingerprints from {fp_npz_path}...")
    fp_data = np.load(fp_npz_path)
    raw_iks = fp_data['inchikey14']
    packed_fps = fp_data['packed_fps']
    ik_to_idx = {
        (k.decode('ascii') if isinstance(k, (bytes, np.bytes_)) else str(k)): i
        for i, k in enumerate(raw_iks)
    }
    print(f"Loaded {len(ik_to_idx):,} unique fingerprint targets.")
    
    # 2. Partition spectra by Bemis-Murcko fold
    print(f"Loading scaffold folds from {folds_parquet_path}...")
    df_folds = pl.read_parquet(folds_parquet_path)
    val_iks = set(df_folds.filter(pl.col('fold_id') == val_fold)['inchikey14'].to_list())
    print(f"Validation Fold {val_fold}: {len(val_iks):,} molecules.")
    
    # Scan train.parquet
    print(f"Scanning {train_parquet_path}...")
    cols = ['inchikey14', 'adduct', 'ionization_mode', 'precursor_mz', 'collision_energy_ev', 'ms2_mzs', 'ms2_normalized_intensities']
    
    # Select training spectra (exclude val_fold)
    df_all = pl.scan_parquet(train_parquet_path).select(cols)
    
    # Collect validation sample (2,000 spectra)
    df_val = (
        df_all.filter(pl.col('inchikey14').is_in(list(val_iks)))
        .limit(2000)
        .collect()
    )
    print(f"Validation spectra: {len(df_val):,}")
    
    # Collect training spectra with diverse molecule coverage
    df_train_lazy = df_all.filter(~pl.col('inchikey14').is_in(list(val_iks)))
    if max_train_samples:
        train_iks_sample = set(
            df_folds.filter(pl.col('fold_id') != val_fold)['inchikey14']
            .sample(n=min(max_train_samples, 220000), seed=42)
            .to_list()
        )
        df_train = (
            df_all.filter(pl.col('inchikey14').is_in(list(train_iks_sample)))
            .limit(max_train_samples)
            .collect()
        )
    else:
        df_train = df_train_lazy.collect()
    print(f"Training spectra: {len(df_train):,}")
    
    print("Vectorizing datasets into memory...")
    train_ds = MS2FingerprintDataset(df_train, packed_fps, ik_to_idx)
    val_ds = MS2FingerprintDataset(df_val, packed_fps, ik_to_idx)
    
    train_loader = DataLoader(
        train_ds,
        batch_size=batch_size,
        shuffle=True,
        num_workers=0,
        pin_memory=torch.cuda.is_available(),
        collate_fn=fast_collate_fn
    )
    val_loader = DataLoader(
        val_ds,
        batch_size=batch_size,
        shuffle=False,
        num_workers=0,
        pin_memory=torch.cuda.is_available(),
        collate_fn=fast_collate_fn
    )
    
    # 3. Initialize Model
    os.makedirs(os.path.dirname(output_model_path), exist_ok=True)
    model = FPNetV2(
        d_model=256,
        nhead=8,
        num_layers=6,
        dim_feedforward=1024,
        dropout=0.1,
        num_fingerprint_bits=8192,
        num_adduct_types=len(ADDUCT_VOCAB) + 2
    ).to(device)
    
    n_params = sum(p.numel() for p in model.parameters() if p.requires_grad)
    print(f"Initialized FPNetV2: {n_params:,} trainable parameters.")
    
    # 4. Optimization & Loss
    optimizer = torch.optim.AdamW(model.parameters(), lr=lr, weight_decay=1e-4)
    scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, T_max=epochs * len(train_loader))
    scaler = torch.amp.GradScaler('cuda', enabled=torch.cuda.is_available())
    
    # Positive weight to handle 97% sparsity of 8,192b fingerprints
    pos_weight = torch.tensor([8.0], device=device)
    
    best_val_loss = float('inf')
    
    # 5. Training Loop
    print("\nStarting training loop...")
    for epoch in range(1, epochs + 1):
        model.train()
        train_loss = 0.0
        n_batches = 0
        t_epoch = time.time()
        
        for batch_i, batch in enumerate(train_loader):
            mzs = batch['mzs'].to(device)
            intensities = batch['intensities'].to(device)
            peak_mask = batch['peak_mask'].to(device)
            precursor_mz = batch['precursor_mz'].to(device)
            adduct_idx = batch['adduct_idx'].to(device)
            mode_idx = batch['mode_idx'].to(device)
            ce_features = batch['ce_features'].to(device)
            target_fps = batch['target_fp'].to(device)
            
            optimizer.zero_grad()
            
            with torch.amp.autocast('cuda', enabled=torch.cuda.is_available()):
                logits = model(
                    mzs=mzs,
                    intensities=intensities,
                    peak_mask=peak_mask,
                    precursor_mz=precursor_mz,
                    adduct_idx=adduct_idx,
                    mode_idx=mode_idx,
                    ce_features=ce_features
                )
                loss = F.binary_cross_entropy_with_logits(logits, target_fps, pos_weight=pos_weight)
                
            scaler.scale(loss).backward()
            scaler.unscale_(optimizer)
            torch.nn.utils.clip_grad_norm_(model.parameters(), max_norm=1.0)
            scaler.step(optimizer)
            scaler.update()
            scheduler.step()
            
            train_loss += loss.item()
            n_batches += 1
            
            if (batch_i + 1) % 100 == 0:
                print(f"  Epoch {epoch}/{epochs} | Batch {batch_i + 1}/{len(train_loader)} | Loss: {train_loss / n_batches:.4f} | LR: {scheduler.get_last_lr()[0]:.2e}")
                
        # Validation
        model.eval()
        val_loss = 0.0
        val_batches = 0
        cosine_sims = []
        
        with torch.no_grad():
            for batch in val_loader:
                mzs = batch['mzs'].to(device)
                intensities = batch['intensities'].to(device)
                peak_mask = batch['peak_mask'].to(device)
                precursor_mz = batch['precursor_mz'].to(device)
                adduct_idx = batch['adduct_idx'].to(device)
                mode_idx = batch['mode_idx'].to(device)
                ce_features = batch['ce_features'].to(device)
                target_fps = batch['target_fp'].to(device)
                
                with torch.amp.autocast('cuda', enabled=torch.cuda.is_available()):
                    logits = model(
                        mzs=mzs,
                        intensities=intensities,
                        peak_mask=peak_mask,
                        precursor_mz=precursor_mz,
                        adduct_idx=adduct_idx,
                        mode_idx=mode_idx,
                        ce_features=ce_features
                    )
                    v_loss = F.binary_cross_entropy_with_logits(logits, target_fps, pos_weight=pos_weight)
                    
                val_loss += v_loss.item()
                val_batches += 1
                
                # Fingerprint Cosine Similarity
                preds = torch.sigmoid(logits)
                p_norm = F.normalize(preds, p=2, dim=-1)
                t_norm = F.normalize(target_fps, p=2, dim=-1)
                cos = (p_norm * t_norm).sum(dim=-1)
                cosine_sims.extend(cos.cpu().numpy().tolist())
                
        avg_train = train_loss / max(1, n_batches)
        avg_val = val_loss / max(1, val_batches)
        avg_cos = float(np.mean(cosine_sims))
        elapsed = time.time() - t_epoch
        
        print(f"\n[Epoch {epoch}/{epochs} Summary] Time: {elapsed:.1f}s")
        print(f"  Train Loss: {avg_train:.4f} | Val Loss: {avg_val:.4f} | Val FP Cosine: {avg_cos:.4f}")
        
        if avg_val < best_val_loss:
            best_val_loss = avg_val
            torch.save({
                'epoch': epoch,
                'model_state_dict': model.state_dict(),
                'val_loss': avg_val,
                'val_cosine': avg_cos,
                'd_model': 256,
                'num_layers': 6,
                'num_fingerprint_bits': 8192
            }, output_model_path)
            print(f"  >>> Best model checkpoint saved to {output_model_path}! <<<")
            
    print(f"\n=== Training Complete in {time.time() - t_start:.2f} seconds! ===")


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description="Train Sovereign-MS FPNet-v2 Transformer")
    parser.add_argument("--batch_size", type=int, default=128)
    parser.add_argument("--lr", type=float, default=3e-4)
    parser.add_argument("--epochs", type=int, default=5)
    parser.add_argument("--samples", type=int, default=100000, help="Max train samples (default 100k, None for all)")
    args = parser.parse_args()
    
    train_model(batch_size=args.batch_size, lr=args.lr, epochs=args.epochs, max_train_samples=args.samples)
