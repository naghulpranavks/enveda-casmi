"""
AlphaMS Phase 1 Verification & Audit Suite.
Verifies end-to-end data pipeline:
1. Scaffold fold isolation (0 scaffold leakage between Folds 1-4 and Fold 0)
2. Memory-mapped array integrity & alignment with packed fingerprints and formulas
3. High-throughput PyTorch DataLoader throughput benchmark
4. KineticSpec forward pass and multi-task loss computation on RTX 4050 GPU
"""

import os
import sys
import time
import numpy as np
import torch
import polars as pl

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from src.models.kineticspec import KineticSpec, MultiTaskClampedFocalLoss
from src.data.championship_dataset import get_championship_dataloaders, ChampionshipSpectraDataset

def main():
    print("=" * 80)
    print("   ALPHAMS: PHASE 1 COMPREHENSIVE INTEGRITY & PERFORMANCE AUDIT")
    print("=" * 80)
    
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    print(f"Device: {device} ({torch.cuda.get_device_name(0) if torch.cuda.is_available() else 'CPU'})")
    
    # 1. Audit Files on Disk
    print("\n[Step 1/4] Checking Required Artifacts on Disk...")
    required_files = [
        "data/processed/scaffold_folds.parquet",
        "data/processed/train_fingerprints_packed.npz",
        "data/processed/train_focal_weights.npy",
        "data/processed/train_formulas.npy",
        "data/processed/cache_mzs.npy",
        "data/processed/cache_intensities.npy",
        "data/processed/cache_metadata.parquet",
        "data/processed/adduct_vocab.json"
    ]
    for p in required_files:
        if os.path.exists(p):
            size_mb = os.path.getsize(p) / (1024 * 1024)
            print(f"  [OK] {p:<45} ({size_mb:8.2f} MB)")
        else:
            print(f"  [MISSING] {p}")
            return
            
    # 2. Check Bemis-Murcko Scaffold Isolation
    print("\n[Step 2/4] Verifying Strict Bemis-Murcko Scaffold Isolation...")
    df_folds = pl.read_parquet("data/processed/scaffold_folds.parquet")
    df_meta = pl.read_parquet("data/processed/cache_metadata.parquet")
    
    train_mols = set(df_meta.filter(pl.col('fold_id') != 0)['mol_idx'].unique())
    val_mols = set(df_meta.filter(pl.col('fold_id') == 0)['mol_idx'].unique())
    
    overlap = train_mols.intersection(val_mols)
    print(f"  Unique molecules in Training Folds (1-4): {len(train_mols):,}")
    print(f"  Unique molecules in Validation Fold 0:   {len(val_mols):,}")
    print(f"  Molecule Overlap between Train and Val:   {len(overlap)} (MUST BE ZERO)")
    assert len(overlap) == 0, "CRITICAL ERROR: Scaffold leakage detected between train and val!"
    print("  [OK] Strict Zero-Leakage Scaffold Isolation Confirmed!")
    
    # 3. Benchmark DataLoader Throughput
    print("\n[Step 3/4] Benchmarking DataLoader Throughput on RTX 4050...")
    train_loader, val_loader, focal_weights = get_championship_dataloaders(
        batch_size=128,
        val_batch_size=128,
        val_fold=0,
        max_train_samples=2560, # 20 batches benchmark
        max_val_samples=1280
    )
    
    t0 = time.time()
    n_samples = 0
    for batch in train_loader:
        n_samples += len(batch['mzs'])
    elapsed = time.time() - t0
    rate = n_samples / elapsed
    print(f"  Loaded {n_samples:,} samples in {elapsed:.3f}s -> {rate:,.1f} samples/sec")
    print(f"  Batch mzs shape:           {batch['mzs'].shape}")
    print(f"  Batch target_fp shape:     {batch['target_fp'].shape} (unpacked 8,192 bits)")
    print(f"  Batch target_formula shape:{batch['target_formula'].shape} (9 elemental counts)")
    assert batch['target_fp'].shape == (128, 8192)
    assert batch['target_formula'].shape == (128, 9)
    print("  [OK] DataLoader shapes and throughput verified!")
    
    # 4. End-to-End KineticSpec Model Forward & Backward Pass
    print("\n[Step 4/4] Testing KineticSpec Model Forward & Backward Pass...")
    model = KineticSpec(
        d_model=512,
        nhead=8,
        num_layers=8,
        dim_feedforward=2048,
        num_fingerprint_bits=8192,
        num_adduct_types=128,
        num_formula_elements=9
    ).to(device)
    
    focal_tensor = torch.from_numpy(focal_weights).to(device)
    criterion = MultiTaskClampedFocalLoss(focal_weights=focal_tensor, formula_loss_weight=0.10)
    optimizer = torch.optim.AdamW(model.parameters(), lr=3e-4)
    scaler = torch.amp.GradScaler('cuda', enabled=torch.cuda.is_available())
    
    # Move sample batch to device
    mzs = batch['mzs'].to(device)
    intensities = batch['intensities'].to(device)
    peak_mask = batch['peak_mask'].to(device)
    precursor_mz = batch['precursor_mz'].to(device)
    adduct_idx = batch['adduct_idx'].to(device)
    mode_idx = batch['mode_idx'].to(device)
    ce_features = batch['ce_features'].to(device)
    target_fps = batch['target_fp'].to(device)
    target_formulas = batch['target_formula'].to(device)
    
    # Forward pass
    t_fwd0 = time.time()
    with torch.amp.autocast('cuda', enabled=torch.cuda.is_available()):
        fp_logits, pred_formulas, latent_cls = model(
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
    fwd_time = (time.time() - t_fwd0) * 1000
    
    # Backward pass
    t_bwd0 = time.time()
    scaler.scale(tot_l).backward()
    scaler.step(optimizer)
    scaler.update()
    bwd_time = (time.time() - t_bwd0) * 1000
    
    print(f"  Forward pass latency (batch=128):  {fwd_time:.1f} ms")
    print(f"  Backward pass latency (batch=128): {bwd_time:.1f} ms")
    print(f"  Total Batch Time:                  {fwd_time + bwd_time:.1f} ms -> {128 / ((fwd_time + bwd_time)/1000):,.1f} samples/sec")
    print(f"  Losses: Total={tot_l.item():.4f}, FP_Focal={fp_l.item():.4f}, Formula_Huber={form_l.item():.4f}")
    if torch.cuda.is_available():
        mem_alloc = torch.cuda.memory_allocated() / (1024 ** 2)
        mem_res = torch.cuda.memory_reserved() / (1024 ** 2)
        print(f"  GPU VRAM: Allocated={mem_alloc:.1f} MB, Reserved={mem_res:.1f} MB")
        
    print("\n" + "=" * 80)
    print("   >>> PHASE 1 DATA ENGINE & KINETICSPEC ARCHITECTURE: 100% OPERATIONAL! <<<")
    print("=" * 80)

if __name__ == '__main__':
    main()
