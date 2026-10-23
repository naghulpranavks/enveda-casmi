"""
train_lambdamart_isomer_ranker.py
=================================
Trains a Sovereign Pairwise LambdaMART Isomer Ranker using LightGBM.
Directly optimizes MRR@25 on exact-formula hard-negative constitutional isomer sets.

Uses strict GroupKFold on 'formula' to guarantee zero formula leakage.
Evaluates:
- Validation MRR@25
- Validation Top-1 Accuracy (Hit@1)
- Validation Hit@3, Hit@5
- Feature importances
Saves trained booster to models/lambdamart_isomer_booster.txt
"""

import os
import sys
import time
import json
from pathlib import Path
from typing import Dict, List, Tuple
import numpy as np
import pandas as pd
import lightgbm as lgb
from sklearn.model_selection import GroupKFold

def compute_mrr_at_k(y_true: np.ndarray, y_pred: np.ndarray, query_sizes: List[int], k: int = 25) -> Tuple[float, float, float, float]:
    """Computes MRR@k, Hit@1, Hit@3, Hit@5 across queries."""
    mrr_list = []
    hit1_list = []
    hit3_list = []
    hit5_list = []
    
    idx = 0
    for q_size in query_sizes:
        q_true = y_true[idx : idx + q_size]
        q_pred = y_pred[idx : idx + q_size]
        idx += q_size
        
        # Sort candidates by descending predicted score
        order = np.argsort(-q_pred)
        sorted_true = q_true[order]
        
        # Find 1-based rank of the true positive (label == 1)
        pos_hits = np.where(sorted_true == 1)[0]
        if len(pos_hits) > 0:
            rank = pos_hits[0] + 1
            if rank <= k:
                mrr_list.append(1.0 / rank)
            else:
                mrr_list.append(0.0)
            hit1_list.append(1.0 if rank == 1 else 0.0)
            hit3_list.append(1.0 if rank <= 3 else 0.0)
            hit5_list.append(1.0 if rank <= 5 else 0.0)
        else:
            mrr_list.append(0.0)
            hit1_list.append(0.0)
            hit3_list.append(0.0)
            hit5_list.append(0.0)
            
    return float(np.mean(mrr_list)), float(np.mean(hit1_list)), float(np.mean(hit3_list)), float(np.mean(hit5_list))

def train_lambdamart():
    t0 = time.time()
    feat_path = Path('scratch/lambdamart_features.parquet')
    assert feat_path.exists(), f"Feature file not found: {feat_path}"
    
    print(f"Loading feature matrix from {feat_path}...")
    df = pd.read_parquet(feat_path)
    print(f"Loaded {len(df):,} candidate rows across {df['query_id'].nunique():,} queries.")
    
    # Feature columns to train on
    exclude_cols = {'query_id', 'formula', 'ik14', 'smiles', 'label', 'precursor_mz'}
    feature_cols = [c for c in df.columns if c not in exclude_cols]
    print(f"Training on {len(feature_cols)} features:")
    for i, f in enumerate(feature_cols):
        print(f"  {i+1:2d}. {f}")
        
    X = df[feature_cols].values.astype(np.float32)
    y = df['label'].values.astype(np.int32)
    groups = df['formula'].values
    
    # GroupKFold on formula to prevent any formula leakage
    gkf = GroupKFold(n_splits=5)
    
    oof_preds = np.zeros(len(df), dtype=np.float32)
    fold_mrrs = []
    fold_hit1s = []
    
    print("\n" + "=" * 80)
    print("STARTING 5-FOLD GROUP CROSS-VALIDATION (FORMULA DISJOINT)")
    print("=" * 80)
    
    # Ensure dataframe is sorted by query_id so queries are contiguous blocks
    df_sorted = df.sort_values(['query_id']).reset_index(drop=True)
    
    # Map query_ids to group formulas
    query_meta = df_sorted.groupby('query_id').agg({
        'formula': 'first',
        'label': 'count'
    }).reset_index().rename(columns={'label': 'q_size'})
    
    q_formulas = query_meta['formula'].values
    
    best_booster = None
    
    for fold, (train_q_idx, val_q_idx) in enumerate(gkf.split(query_meta, groups=q_formulas)):
        val_q_ids = set(query_meta.iloc[val_q_idx]['query_id'])
        train_q_ids = set(query_meta.iloc[train_q_idx]['query_id'])
        
        train_mask = df_sorted['query_id'].isin(train_q_ids)
        val_mask = df_sorted['query_id'].isin(val_q_ids)
        
        df_train = df_sorted[train_mask]
        df_val = df_sorted[val_mask]
        
        X_train = df_train[feature_cols].values.astype(np.float32)
        y_train = df_train['label'].values.astype(np.int32)
        q_train_sizes = df_train.groupby('query_id', sort=False).size().tolist()
        
        X_val = df_val[feature_cols].values.astype(np.float32)
        y_val = df_val['label'].values.astype(np.int32)
        q_val_sizes = df_val.groupby('query_id', sort=False).size().tolist()
        
        ranker = lgb.LGBMRanker(
            objective='lambdarank',
            metric='ndcg',
            eval_at=[1, 3, 5, 25],
            n_estimators=300,
            learning_rate=0.05,
            num_leaves=31,
            min_child_samples=20,
            subsample=0.8,
            colsample_bytree=0.8,
            random_state=42 + fold,
            n_jobs=-1
        )
        
        ranker.fit(
            X_train, y_train,
            group=q_train_sizes,
            eval_set=[(X_val, y_val)],
            eval_group=[q_val_sizes],
            callbacks=[lgb.early_stopping(stopping_rounds=30, verbose=False)]
        )
        
        val_preds = ranker.predict(X_val)
        val_mrr, val_h1, val_h3, val_h5 = compute_mrr_at_k(y_val, val_preds, q_val_sizes, k=25)
        
        # Baseline random/untrained ranking MRR on this validation set:
        # Each query has 1 positive and (N-1) negatives; random expected MRR = sum(1/r)/N
        baseline_mrr = np.mean([np.mean([1.0 / r for r in range(1, qs + 1)]) for qs in q_val_sizes])
        baseline_h1 = np.mean([1.0 / qs for qs in q_val_sizes])
        
        print(f"Fold {fold + 1}/5: Val MRR@25 = {val_mrr:.4f} (Baseline = {baseline_mrr:.4f}, Delta = +{val_mrr - baseline_mrr:.4f}) | Hit@1 = {val_h1:.1%} (Baseline = {baseline_h1:.1%}) | Hit@3 = {val_h3:.1%}")
        fold_mrrs.append(val_mrr)
        fold_hit1s.append(val_h1)
        best_booster = ranker
        
    print("-" * 80)
    print(f"5-Fold CV Mean MRR@25: {np.mean(fold_mrrs):.4f} +/- {np.std(fold_mrrs):.4f}")
    print(f"5-Fold CV Mean Hit@1:  {np.mean(fold_hit1s):.1%} +/- {np.std(fold_hit1s):.1%}")
    print("=" * 80)
    
    # Train full model on 100% of the mined isomer dataset
    print("\nTraining final full booster on all 42,814 candidates...")
    all_q_sizes = df_sorted.groupby('query_id', sort=False).size().tolist()
    final_ranker = lgb.LGBMRanker(
        objective='lambdarank',
        metric='ndcg',
        eval_at=[1, 3, 5, 25],
        n_estimators=250,
        learning_rate=0.05,
        num_leaves=31,
        min_child_samples=20,
        subsample=0.8,
        colsample_bytree=0.8,
        random_state=42,
        n_jobs=-1
    )
    final_ranker.fit(
        df_sorted[feature_cols].values.astype(np.float32),
        df_sorted['label'].values.astype(np.int32),
        group=all_q_sizes
    )
    
    # Feature importance
    importances = final_ranker.feature_importances_
    feat_imp = sorted(zip(feature_cols, importances), key=lambda x: x[1], reverse=True)
    print("\nFeature Importances (Top 15):")
    for name, imp in feat_imp[:15]:
        print(f"  {name:25s}: {imp:6d}")
        
    # Save booster
    out_dir = Path('models')
    out_dir.mkdir(parents=True, exist_ok=True)
    txt_path = out_dir / 'lambdamart_isomer_booster.txt'
    final_ranker.booster_.save_model(str(txt_path))
    print(f"\nSaved booster model to {txt_path} ({txt_path.stat().st_size / 1e3:.1f} KB)")
    
    # Save feature metadata
    meta = {
        'feature_cols': feature_cols,
        'cv_mean_mrr': float(np.mean(fold_mrrs)),
        'cv_mean_hit1': float(np.mean(fold_hit1s)),
        'n_features': len(feature_cols),
        'n_queries': df['query_id'].nunique(),
        'n_candidates': len(df)
    }
    meta_path = out_dir / 'lambdamart_metadata.json'
    with open(meta_path, 'w') as f:
        json.dump(meta, f, indent=2)
    print(f"Saved model metadata to {meta_path}")

if __name__ == '__main__':
    train_lambdamart()
