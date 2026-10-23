"""
Packaging script for Kaggle Offline Dataset.
Copies all required model weights, DuckDB candidate universe, and Tier 1 indexes
into a clean directory `dist/kaggle_dataset/` ready to upload to Kaggle as a private Dataset.
"""
import os
import shutil
import sys
import time

def package_assets(target_dir: str = "dist/kaggle_dataset"):
    print(f"=== Packaging Sovereign-MS Kaggle Offline Dataset ===")
    os.makedirs(target_dir, exist_ok=True)
    
    assets = [
        # Sovereign Multi-Engine Checkpoints
        ("models/kineticspec_best.pt", "kineticspec_best.pt"),
        ("models/reactiontree_best.pt", "reactiontree_best.pt"),
        ("models/neural_cfm_best.pt", "neural_cfm_best.pt"),
        ("models/stage4_reranker_lightgbm.txt", "stage4_reranker_lightgbm.txt"),
        ("models/stage4_reranker_lightgbm.pkl", "stage4_reranker_lightgbm.pkl"),
        ("models/stage4_classifier_binary.txt", "stage4_classifier_binary.txt"),
        ("models/stage4_classifier_binary.pkl", "stage4_classifier_binary.pkl"),
        ("models/stage4_meta.json", "stage4_meta.json"),
        # Sovereign Chemical Universe & Tier 1 Spectral Indexes
        ("data/database/biogenic_universe.duckdb", "biogenic_universe.duckdb"),
        ("data/processed/tier1_positive", "tier1_positive"),
        ("data/processed/tier1_negative", "tier1_negative"),
        # Offline wheels for Python 3.10, 3.11, 3.12, 3.13
        ("wheels", "wheels"),
        # Leaving groups vocabulary
        ("data/processed/leaving_groups_vocab.json", "leaving_groups_vocab.json"),
        # Standalone submission script
        ("scripts/kaggle_submission_standalone.py", "kaggle_submission_standalone.py"),
    ]
    
    total_bytes = 0
    t0 = time.time()
    
    for src, dst_name in assets:
        dst = os.path.join(target_dir, dst_name)
        if not os.path.exists(src):
            print(f"ERROR: Required asset {src} does not exist!")
            sys.exit(1)
            
        if os.path.isdir(src):
            print(f"Copying directory {src} -> {dst}...")
            if os.path.exists(dst):
                shutil.rmtree(dst)
            shutil.copytree(src, dst, ignore=shutil.ignore_patterns('__pycache__', '*.pyc', '*.pyo', '.git*'))
            dir_size = sum(os.path.getsize(os.path.join(dirpath, f)) for dirpath, _, filenames in os.walk(dst) for f in filenames)
            total_bytes += dir_size
            print(f"  Done ({dir_size / (1024*1024):.2f} MB)")
        else:
            print(f"Copying file {src} -> {dst}...")
            shutil.copy2(src, dst)
            file_size = os.path.getsize(dst)
            total_bytes += file_size
            print(f"  Done ({file_size / (1024*1024):.2f} MB)")
            
    print("\n" + "=" * 60)
    print(f"Kaggle Dataset Assets successfully prepared in `{target_dir}/`!")
    print(f"Total Package Size: {total_bytes / (1024*1024):.2f} MB (~{total_bytes / (1024*1024*1024):.2f} GB)")
    print(f"Elapsed Time: {time.time() - t0:.2f}s")
    print("=" * 60)
    print("\nNext Steps:")
    print("1. Go to Kaggle -> Datasets -> 'New Dataset'")
    print("2. Name it: `sovereign-ms-assets`")
    print(f"3. Upload the folder `{target_dir}`")
    print("4. Attach `sovereign-ms-assets` to your Kaggle Submission Notebook!")

if __name__ == '__main__':
    package_assets()
