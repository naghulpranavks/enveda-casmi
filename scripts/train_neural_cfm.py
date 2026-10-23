"""
AlphaMS Engine 3: Neural-CFM In-Silico Forward Fragmentation Simulator Training.
Trains the 4-layer Edge-Conditioned D-MPNN to predict 2,048-bin continuous tandem mass
spectra directly from 2D molecular graphs, 8,192-bit structural fingerprints, formulas,
and experimental collision energies.

Guarded by Bemis-Murcko Fold 0 scaffold isolation, automatic mixed precision (AMP),
and strict all-time record checkpointing.
"""

import os
import sys
import time
import math
import random
import numpy as np
import polars as pl
import torch
import torch.nn as nn
from torch.utils.data import DataLoader
from torch.cuda.amp import autocast, GradScaler

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from src.models.neural_cfm import NeuralCFM, SpectralMirrorLoss
from src.data.mol_cleavage_dataset import MolForwardSpectrumDataset, MolForwardCollate


def set_seed(seed: int = 42):
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    if torch.cuda.is_available():
        torch.cuda.manual_seed_all(seed)


def train_neural_cfm(
    epochs: int = 20,
    batch_size: int = 256,
    lr: float = 1e-3,
    min_lr: float = 1e-5,
    weight_decay: float = 1e-4,
    train_samples_per_epoch: int = 250000,
    val_samples: int = 25000,
    val_fold: int = 0,
    models_dir: str = "models",
    save_prefix: str = "neural_cfm"
):
    set_seed(42)
    device = torch.device('cuda' if torch.cuda.is_available() else 'cpu')
    print("=" * 85)
    print("   ALPHAMS ENGINE 3: NEURAL-CFM FORWARD FRAGMENTATION SIMULATOR TRAINING")
    print("=" * 85)
    print(f"Device: {device} ({torch.cuda.get_device_name(0) if torch.cuda.is_available() else 'CPU'})")
    print(f"Epochs: {epochs} | Batch Size: {batch_size} | Base LR: {lr:.1e} | Min LR: {min_lr:.1e}")
    print(f"Samples per Epoch: {train_samples_per_epoch:,} | Val Samples: {val_samples:,} (Fold {val_fold})")
    print("=" * 85)

    os.makedirs(models_dir, exist_ok=True)

    # 1. Initialize Datasets & Collate
    print("\n--- 1. Initializing Datasets ---")
    train_dataset = MolForwardSpectrumDataset(
        split="train",
        val_fold=val_fold,
        max_samples_per_epoch=train_samples_per_epoch,
        seed=42
    )
    val_dataset = MolForwardSpectrumDataset(
        split="val",
        val_fold=val_fold,
        max_samples_per_epoch=val_samples,
        seed=42
    )

    train_collate = MolForwardCollate(train_dataset)
    val_collate = MolForwardCollate(val_dataset)

    train_loader = DataLoader(
        train_dataset,
        batch_size=batch_size,
        shuffle=True,
        collate_fn=train_collate,
        num_workers=0,
        pin_memory=True if torch.cuda.is_available() else False
    )

    val_loader = DataLoader(
        val_dataset,
        batch_size=batch_size,
        shuffle=False,
        collate_fn=val_collate,
        num_workers=0,
        pin_memory=True if torch.cuda.is_available() else False
    )

    steps_per_epoch = len(train_loader)
    total_steps = epochs * steps_per_epoch
    print(f"Steps per epoch: {steps_per_epoch:,} | Total Training Steps: {total_steps:,}")

    # 2. Instantiate NeuralCFM-V2 Model & Loss (Path A: Scaled Clean D-MPNN)
    print("\n--- 2. Instantiating Scaled Clean D-MPNN Architecture ---")
    model = NeuralCFM(
        d_atom_in=38,
        d_bond_in=12,
        d_hidden=256,
        num_gnn_layers=6,
        num_fingerprint_bits=8192,
        num_formula_elements=9,
        num_spectrum_bins=2048,
        dropout=0.1
    ).to(device)

    total_params = sum(p.numel() for p in model.parameters() if p.requires_grad)
    print(f"Trainable Parameters: {total_params:,} ({total_params * 4 / (1024**2):.2f} MB)")

    loss_fn = SpectralMirrorLoss(cosine_weight=1.0, huber_weight=0.5).to(device)

    optimizer = torch.optim.AdamW(model.parameters(), lr=lr, weight_decay=weight_decay)
    scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, T_max=total_steps, eta_min=min_lr)
    scaler = torch.amp.GradScaler('cuda', enabled=(device.type == 'cuda'))

    # Guarded baseline: must beat all-time record 0.3392 to overwrite best checkpoint
    best_val_cosine = 0.3392
    best_epoch = 14
    patience = 4
    no_improve_epochs = 0

    best_ckpt_path = os.path.join(models_dir, f"{save_prefix}_best.pt")

    print("\n--- 3. Starting Championship Training Loop (Path A) ---")
    print(f"Benchmark Floor Target: Val Cosine > {best_val_cosine:.4f} (All-Time Peak)")
    start_time = time.time()

    for epoch in range(1, epochs + 1):
        epoch_t0 = time.time()
        model.train()
        train_loss_accum = 0.0
        train_cos_accum = 0.0
        train_samples_seen = 0

        print(f"\n>>> Epoch {epoch:02d}/{epochs:02d} | LR: {scheduler.get_last_lr()[0]:.2e}")

        for step, batch in enumerate(train_loader, 1):
            atom_feats = batch['atom_feats'].to(device, non_blocking=True)
            bond_feats = batch['bond_feats'].to(device, non_blocking=True)
            src_nodes = batch['src_nodes'].to(device, non_blocking=True)
            dst_nodes = batch['dst_nodes'].to(device, non_blocking=True)
            mol_ptr = batch['mol_ptr'].to(device, non_blocking=True)
            target_fps = batch['target_fps'].to(device, non_blocking=True)
            target_formulas = batch['target_formulas'].to(device, non_blocking=True)
            ce_features = batch['ce_features'].to(device, non_blocking=True)
            adduct_idx = batch['adduct_idx'].to(device, non_blocking=True)
            mode_idx = batch['mode_idx'].to(device, non_blocking=True)
            true_spectrum = batch['true_spectrum'].to(device, non_blocking=True)

            B = ce_features.shape[0]

            optimizer.zero_grad(set_to_none=True)

            with torch.amp.autocast('cuda', enabled=(device.type == 'cuda')):
                pred_spectrum, _ = model(
                    atom_feats=atom_feats,
                    bond_feats=bond_feats,
                    src_nodes=src_nodes,
                    dst_nodes=dst_nodes,
                    mol_ptr=mol_ptr,
                    target_fps=target_fps,
                    target_formulas=target_formulas,
                    ce_features=ce_features,
                    adduct_idx=adduct_idx,
                    mode_idx=mode_idx
                )
                loss, loss_cos, batch_cos = loss_fn(pred_spectrum, true_spectrum)

            scaler.scale(loss).backward()
            scaler.unscale_(optimizer)
            torch.nn.utils.clip_grad_norm_(model.parameters(), max_norm=5.0)
            scaler.step(optimizer)
            scaler.update()
            scheduler.step()

            train_loss_accum += loss.item() * B
            train_cos_accum += batch_cos * B
            train_samples_seen += B

            if step % 200 == 0 or step == steps_per_epoch:
                cur_loss = train_loss_accum / train_samples_seen
                cur_cos = train_cos_accum / train_samples_seen
                elapsed = time.time() - epoch_t0
                throughput = train_samples_seen / elapsed
                print(f"  Step {step:4d}/{steps_per_epoch:4d} | Loss: {cur_loss:.4f} | Cosine: {cur_cos:.4f} | Throughput: {throughput:5.0f} spl/s")

        epoch_train_loss = train_loss_accum / train_samples_seen
        epoch_train_cos = train_cos_accum / train_samples_seen
        epoch_train_time = time.time() - epoch_t0

        # --- Validation Evaluation ---
        model.eval()
        val_loss_accum = 0.0
        val_cos_accum = 0.0
        val_samples_seen = 0

        val_t0 = time.time()
        with torch.no_grad():
            for batch in val_loader:
                atom_feats = batch['atom_feats'].to(device, non_blocking=True)
                bond_feats = batch['bond_feats'].to(device, non_blocking=True)
                src_nodes = batch['src_nodes'].to(device, non_blocking=True)
                dst_nodes = batch['dst_nodes'].to(device, non_blocking=True)
                mol_ptr = batch['mol_ptr'].to(device, non_blocking=True)
                target_fps = batch['target_fps'].to(device, non_blocking=True)
                target_formulas = batch['target_formulas'].to(device, non_blocking=True)
                ce_features = batch['ce_features'].to(device, non_blocking=True)
                adduct_idx = batch['adduct_idx'].to(device, non_blocking=True)
                mode_idx = batch['mode_idx'].to(device, non_blocking=True)
                true_spectrum = batch['true_spectrum'].to(device, non_blocking=True)

                B = ce_features.shape[0]

                with torch.amp.autocast('cuda', enabled=(device.type == 'cuda')):
                    pred_spectrum, _ = model(
                        atom_feats=atom_feats,
                        bond_feats=bond_feats,
                        src_nodes=src_nodes,
                        dst_nodes=dst_nodes,
                        mol_ptr=mol_ptr,
                        target_fps=target_fps,
                        target_formulas=target_formulas,
                        ce_features=ce_features,
                        adduct_idx=adduct_idx,
                        mode_idx=mode_idx
                    )
                    loss, _, batch_cos = loss_fn(pred_spectrum, true_spectrum)

                val_loss_accum += loss.item() * B
                val_cos_accum += batch_cos * B
                val_samples_seen += B

        val_loss = val_loss_accum / val_samples_seen
        val_cos = val_cos_accum / val_samples_seen
        val_time = time.time() - val_t0

        print(f"\n--- Epoch {epoch:02d} Summary ({epoch_train_time:.1f}s train, {val_time:.1f}s val) ---")
        print(f"  Train Loss: {epoch_train_loss:.4f} | Train Cosine: {epoch_train_cos:.4f}")
        print(f"  Val Loss:   {val_loss:.4f} | Val Cosine:   {val_cos:.4f}")

        # Save scaled epoch checkpoint
        epoch_ckpt_path = os.path.join(models_dir, f"{save_prefix}_scaled_epoch_{epoch}.pt")
        torch.save({
            'epoch': epoch,
            'd_hidden': 256,
            'num_gnn_layers': 6,
            'model_state_dict': model.state_dict(),
            'val_loss': val_loss,
            'val_cosine': val_cos,
        }, epoch_ckpt_path)

        # Check for all-time record validation score (must beat 0.3392)
        if val_cos > best_val_cosine:
            diff = val_cos - best_val_cosine
            best_val_cosine = val_cos
            best_epoch = epoch
            no_improve_epochs = 0
            torch.save({
                'epoch': epoch,
                'd_hidden': 256,
                'num_gnn_layers': 6,
                'model_state_dict': model.state_dict(),
                'val_loss': val_loss,
                'val_cosine': val_cos,
            }, best_ckpt_path)
            print(f"  >>> [NEW ALL-TIME RECORD] Val Cosine improved to {best_val_cosine:.4f} (+{diff:.4f})! Saved {best_ckpt_path}")
        else:
            no_improve_epochs += 1
            print(f"  [Watchdog] Val Cosine ({val_cos:.4f}) did not beat all-time record ({best_val_cosine:.4f}). Streak: {no_improve_epochs}/{patience}")

        if no_improve_epochs >= patience and epoch >= 8:
            print(f"\n[Early Stopping Triggered] No improvement for {patience} epochs. Stopping to prevent overfitting.")
            break

    total_training_time = time.time() - start_time
    print("=" * 85)
    print(f"   NEURAL-CFM PATH A TRAINING COMPLETE in {total_training_time/60:.2f} minutes!")
    print(f"   Best Epoch: {best_epoch:02d} | All-Time Peak Val Cosine: {best_val_cosine:.4f}")
    print(f"   Best Model Checkpoint: {best_ckpt_path}")
    print("=" * 85)


if __name__ == '__main__':
    train_neural_cfm()
