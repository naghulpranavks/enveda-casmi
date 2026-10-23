"""
AlphaMS Engine 1 Training Pipeline: Multi-Energy Kinetic Transformer (KineticSpec).
Trains the 8-12 layer Transformer with dual-coordinate peak embedding and multi-task auxiliary heads.

Features:
- Dual-coordinate fragment and neutral loss peak embeddings
- Precursor mass, adduct, mode, and multi-energy collision features
- Clamped bit-frequency focal loss + Huber elemental formula regression
- PyTorch AMP mixed-precision (FP16) on NVIDIA RTX 4050 GPU
- Cosine Annealing with Warm Restarts (SGDR 3-cycle snapshot ensemble)
- Strict Bemis-Murcko Fold 0 validation isolation
"""

import os
import sys
import time
import argparse
from typing import Dict, List, Tuple, Optional
import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F
from torch.utils.data import DataLoader

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from src.models.kineticspec import KineticSpec, MultiTaskClampedFocalLoss
from src.data.championship_dataset import get_championship_dataloaders


def evaluate(
    model: nn.Module,
    val_loader: DataLoader,
    criterion: nn.Module,
    device: torch.device
) -> Tuple[float, float, float, float]:
    """
    Evaluates validation loss, fingerprint cosine similarity, and formula MAE on Fold 0.
    """
    model.eval()
    val_total_loss = 0.0
    val_fp_loss = 0.0
    val_form_loss = 0.0
    val_batches = 0
    cosine_sims = []
    formula_maes = []
    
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
            target_formulas = batch['target_formula'].to(device)
            
            with torch.amp.autocast('cuda', enabled=torch.cuda.is_available()):
                fp_logits, pred_formulas, _ = model(
                    mzs=mzs,
                    intensities=intensities,
                    peak_mask=peak_mask,
                    precursor_mz=precursor_mz,
                    adduct_idx=adduct_idx,
                    mode_idx=mode_idx,
                    ce_features=ce_features
                )
                tot_l, fp_l, form_l = criterion(
                    fp_logits=fp_logits,
                    target_fps=target_fps,
                    pred_formulas=pred_formulas,
                    target_formulas=target_formulas
                )
                
            val_total_loss += tot_l.item()
            val_fp_loss += fp_l.item()
            val_form_loss += form_l.item()
            val_batches += 1
            
            # Fingerprint Cosine Similarity
            preds = torch.sigmoid(fp_logits)
            p_norm = F.normalize(preds, p=2, dim=-1)
            t_norm = F.normalize(target_fps, p=2, dim=-1)
            cos = (p_norm * t_norm).sum(dim=-1)
            cosine_sims.extend(cos.cpu().numpy().tolist())
            
            # Formula MAE
            mae = torch.abs(pred_formulas - target_formulas).mean(dim=-1)
            formula_maes.extend(mae.cpu().numpy().tolist())
            
    avg_tot = val_total_loss / max(1, val_batches)
    avg_fp = val_fp_loss / max(1, val_batches)
    avg_cos = float(np.mean(cosine_sims))
    avg_mae = float(np.mean(formula_maes))
    return avg_tot, avg_fp, avg_cos, avg_mae


def train_kineticspec(
    batch_size: int = 128,
    lr: float = 3e-4,
    epochs: int = 8,
    d_model: int = 512,
    num_layers: int = 8,
    nhead: int = 8,
    dim_feedforward: int = 2048,
    val_fold: int = 0,
    patience: int = 2,
    max_train_samples: Optional[int] = None,
    max_val_samples: Optional[int] = 10000,
    save_dir: str = "models",
    grad_clip: float = 1.0
):
    print("=" * 80)
    print("   ALPHAMS ENGINE 1: MULTI-ENERGY KINETIC TRANSFORMER TRAINING")
    print("=" * 80)
    t_pipeline_start = time.time()
    
    # Hardware acceleration flags for RTX 4050 (Ada Lovelace)
    torch.backends.cuda.matmul.allow_tf32 = True
    torch.backends.cudnn.allow_tf32 = True
    torch.backends.cudnn.benchmark = True
    
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    print(f"Compute Device: {device} ({torch.cuda.get_device_name(0) if torch.cuda.is_available() else 'CPU'})")
    if torch.cuda.is_available():
        gpu_mem_gb = torch.cuda.get_device_properties(0).total_memory / (1024 ** 3)
        print(f"GPU VRAM: {gpu_mem_gb:.2f} GB")
        
    os.makedirs(save_dir, exist_ok=True)
    
    # 1. Initialize High-Throughput DataLoaders
    print(f"\n[1/4] Initializing memory-mapped DataLoaders (Val Fold {val_fold})...")
    train_loader, val_loader, focal_weights = get_championship_dataloaders(
        batch_size=batch_size,
        val_batch_size=batch_size,
        val_fold=val_fold,
        max_train_samples=max_train_samples,
        max_val_samples=max_val_samples
    )
    print(f"  Training Batches:   {len(train_loader):,} ({len(train_loader) * batch_size:,} spectra)")
    print(f"  Validation Batches: {len(val_loader):,} ({len(val_loader) * batch_size:,} spectra)")
    
    # 2. Build KineticSpec Transformer
    print(f"\n[2/4] Building KineticSpec Model (d_model={d_model}, layers={num_layers}, heads={nhead})...")
    model = KineticSpec(
        d_model=d_model,
        nhead=nhead,
        num_layers=num_layers,
        dim_feedforward=dim_feedforward,
        dropout=0.1,
        num_fingerprint_bits=8192,
        num_adduct_types=128,
        num_formula_elements=9
    ).to(device)
    
    total_params = sum(p.numel() for p in model.parameters())
    trainable_params = sum(p.numel() for p in model.parameters() if p.requires_grad)
    print(f"  Total Parameters:     {total_params:,}")
    print(f"  Trainable Parameters: {trainable_params:,} ({total_params * 4 / (1024**2):.1f} MB in FP32)")
    
    # 3. Setup Multi-Task Focal Loss & Optimizer
    print("\n[3/4] Initializing Multi-Task Clamped Focal Loss & SGDR Scheduler...")
    focal_tensor = torch.from_numpy(focal_weights).to(device)
    criterion = MultiTaskClampedFocalLoss(
        focal_weights=focal_tensor,
        formula_loss_weight=0.10,
        gamma=1.5
    )
    
    optimizer = torch.optim.AdamW(
        model.parameters(),
        lr=lr,
        weight_decay=1e-4,
        betas=(0.9, 0.98),
        eps=1e-8
    )
    
    # Cosine Annealing scheduler across the full training budget
    total_steps = epochs * len(train_loader)
    scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(
        optimizer,
        T_max=total_steps,
        eta_min=1e-6
    )
    
    scaler = torch.amp.GradScaler('cuda', enabled=torch.cuda.is_available())
    
    # 4. Training Loop
    print(f"\n[4/4] Starting Training Pipeline ({epochs} epochs, {total_steps:,} optimizer steps)...")
    best_val_cos = 0.0
    best_checkpoint_path = os.path.join(save_dir, "kineticspec_best.pt")
    no_improve_epochs = 0
    
    for epoch in range(1, epochs + 1):
        t_ep_start = time.time()
        model.train()
        train_tot_loss = 0.0
        train_fp_loss = 0.0
        train_form_loss = 0.0
        n_train_batches = 0
        
        for batch_i, batch in enumerate(train_loader):
            mzs = batch['mzs'].to(device)
            intensities = batch['intensities'].to(device)
            peak_mask = batch['peak_mask'].to(device)
            precursor_mz = batch['precursor_mz'].to(device)
            adduct_idx = batch['adduct_idx'].to(device)
            mode_idx = batch['mode_idx'].to(device)
            ce_features = batch['ce_features'].to(device)
            target_fps = batch['target_fp'].to(device)
            target_formulas = batch['target_formula'].to(device)
            
            optimizer.zero_grad(set_to_none=True)
            
            with torch.amp.autocast('cuda', enabled=torch.cuda.is_available()):
                fp_logits, pred_formulas, _ = model(
                    mzs=mzs,
                    intensities=intensities,
                    peak_mask=peak_mask,
                    precursor_mz=precursor_mz,
                    adduct_idx=adduct_idx,
                    mode_idx=mode_idx,
                    ce_features=ce_features
                )
                tot_l, fp_l, form_l = criterion(
                    fp_logits=fp_logits,
                    target_fps=target_fps,
                    pred_formulas=pred_formulas,
                    target_formulas=target_formulas
                )
                
            scaler.scale(tot_l).backward()
            scaler.unscale_(optimizer)
            torch.nn.utils.clip_grad_norm_(model.parameters(), max_norm=grad_clip)
            scaler.step(optimizer)
            scaler.update()
            scheduler.step()
            
            train_tot_loss += tot_l.item()
            train_fp_loss += fp_l.item()
            train_form_loss += form_l.item()
            n_train_batches += 1
            
            if (batch_i + 1) % 250 == 0 or (batch_i + 1) == len(train_loader):
                cur_lr = scheduler.get_last_lr()[0]
                ep_time = time.time() - t_ep_start
                rate = (batch_i + 1) * batch_size / ep_time
                print(f"  Epoch {epoch:2d}/{epochs:2d} | Batch {batch_i + 1:5d}/{len(train_loader):5d} | "
                      f"Tot Loss: {train_tot_loss/n_train_batches:.4f} | FP Loss: {train_fp_loss/n_train_batches:.4f} | "
                      f"LR: {cur_lr:.2e} | Speed: {rate:5.0f} spl/s")
                      
        # Validation at epoch end
        t_val0 = time.time()
        val_tot, val_fp, val_cos, val_mae = evaluate(model, val_loader, criterion, device)
        val_time = time.time() - t_val0
        ep_duration = time.time() - t_ep_start
        
        print(f"\n>>> [Epoch {epoch:2d}/{epochs:2d} Summary] Duration: {ep_duration:.1f}s (Val: {val_time:.1f}s)")
        print(f"    Train Loss: {train_tot_loss/n_train_batches:.4f} (FP: {train_fp_loss/n_train_batches:.4f})")
        print(f"    Val Loss:   {val_tot:.4f} (FP: {val_fp:.4f})")
        print(f"    Val Cosine: {val_cos:.4f} | Val Formula MAE: {val_mae:.3f} atoms")
        
        # Checkpoint: Best validation cosine similarity & Early Stopping Watchdog
        if val_cos > best_val_cos:
            best_val_cos = val_cos
            no_improve_epochs = 0
            torch.save({
                'epoch': epoch,
                'model_state_dict': model.state_dict(),
                'val_cosine': val_cos,
                'val_formula_mae': val_mae,
                'd_model': d_model,
                'num_layers': num_layers,
                'nhead': nhead,
                'dim_feedforward': dim_feedforward
            }, best_checkpoint_path)
            print(f"    *** NEW BEST VAL COSINE: {best_val_cos:.4f}! Saved to {best_checkpoint_path} ***")
        else:
            if epoch >= 4:
                no_improve_epochs += 1
                print(f"    [Patience Watchdog] No improvement for {no_improve_epochs}/{patience} epochs.")
                if no_improve_epochs >= patience:
                    print(f"\n[EARLY STOPPING TRIGGERED] Validation cosine did not improve for {patience} consecutive epochs.")
                    print(f"Stopping training to preserve scaffold generalization. Best model remains with Val Cosine: {best_val_cos:.4f}.")
                    break

        # Checkpoint: Save snapshot for every epoch
        epoch_path = os.path.join(save_dir, f"kineticspec_epoch_{epoch}.pt")
        torch.save({
            'epoch': epoch,
            'model_state_dict': model.state_dict(),
            'val_cosine': val_cos,
            'val_formula_mae': val_mae,
            'd_model': d_model,
            'num_layers': num_layers,
            'nhead': nhead,
            'dim_feedforward': dim_feedforward
        }, epoch_path)
        print(f"    >>> Saved Epoch {epoch} Checkpoint to {epoch_path} <<<")
        print()
        
    total_time = time.time() - t_pipeline_start
    print("=" * 80)
    print(f"   TRAINING COMPLETE: {total_time/3600:.2f} hours ({total_time:.1f}s)")
    print(f"   Peak Validation Cosine Similarity: {best_val_cos:.4f}")
    print(f"   Best Model: {best_checkpoint_path}")
    print("=" * 80)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description="AlphaMS KineticSpec Training Pipeline")
    parser.add_argument("--batch_size", type=int, default=128)
    parser.add_argument("--lr", type=float, default=3e-4)
    parser.add_argument("--epochs", type=int, default=8)
    parser.add_argument("--patience", type=int, default=2)
    parser.add_argument("--d_model", type=int, default=512)
    parser.add_argument("--num_layers", type=int, default=8)
    parser.add_argument("--nhead", type=int, default=8)
    parser.add_argument("--dim_feedforward", type=int, default=2048)
    parser.add_argument("--val_fold", type=int, default=0)
    parser.add_argument("--samples", type=int, default=None, help="Max train samples (default None = all 2.06M)")
    parser.add_argument("--val_samples", type=int, default=10000, help="Max val samples (default 10k)")
    parser.add_argument("--save_dir", type=str, default="models")
    args = parser.parse_args()
    
    train_kineticspec(
        batch_size=args.batch_size,
        lr=args.lr,
        epochs=args.epochs,
        patience=args.patience,
        d_model=args.d_model,
        num_layers=args.num_layers,
        nhead=args.nhead,
        dim_feedforward=args.dim_feedforward,
        val_fold=args.val_fold,
        max_train_samples=args.samples,
        max_val_samples=args.val_samples,
        save_dir=args.save_dir
    )
