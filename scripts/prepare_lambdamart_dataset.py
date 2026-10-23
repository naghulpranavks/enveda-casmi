"""
prepare_lambdamart_dataset.py
=============================
Mines hard-negative same-formula constitutional isomer sets from train.parquet.
Prepares query groups for LightGBM pairwise LambdaMART training optimizing MRR@25.
"""

import pandas as pd
import numpy as np
import time
from pathlib import Path

def mine_hard_negatives(sample_queries=5000, max_decoys_per_query=20):
    t0 = time.time()
    print("Loading train.parquet metadata...")
    cols = ['inchikey14', 'normalized_smiles', 'molecular_formula', 'precursor_mz', 'adduct', 'ionization_mode']
    df = pd.read_parquet('train.parquet', columns=cols)
    print(f"Loaded {len(df):,} rows in {time.time()-t0:.1f}s")

    # Keep unique molecules per formula
    mols = df.drop_duplicates(subset=['inchikey14']).copy()
    print(f"Unique molecules: {len(mols):,}")

    # Count isomers per formula
    formula_counts = mols['molecular_formula'].value_counts()
    eligible_formulas = formula_counts[formula_counts >= 3].index
    print(f"Formulas with >= 3 isomers: {len(eligible_formulas):,}")

    # Filter to eligible formulas
    mols_eligible = mols[mols['molecular_formula'].isin(eligible_formulas)].copy()
    print(f"Eligible molecules for isomer ranking: {len(mols_eligible):,}")

    # Group by formula
    formula_groups = mols_eligible.groupby('molecular_formula')

    queries = []
    sampled_formulas = np.random.choice(eligible_formulas, size=min(sample_queries, len(eligible_formulas)), replace=False)
    
    total_candidates = 0
    for f in sampled_formulas:
        group = formula_groups.get_group(f)
        if len(group) < 3: continue
        
        # Pick 1 as positive target, rest as negative decoys
        target = group.iloc[0]
        decoys = group.iloc[1:max_decoys_per_query+1]
        
        queries.append({
            'formula': f,
            'target_ik14': target['inchikey14'],
            'target_smiles': target['normalized_smiles'],
            'decoy_ik14s': decoys['inchikey14'].tolist(),
            'decoy_smiles': decoys['normalized_smiles'].tolist(),
            'precursor_mz': float(target['precursor_mz']),
            'adduct': target['adduct']
        })
        total_candidates += 1 + len(decoys)

    print(f"Mined {len(queries):,} training query groups ({total_candidates:,} total candidate rows) in {time.time()-t0:.1f}s")
    
    out_path = Path('scratch/lambdamart_queries.parquet')
    out_path.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(queries).to_parquet(out_path)
    print(f"Saved queries to {out_path}")

if __name__ == '__main__':
    mine_hard_negatives(sample_queries=5000)
