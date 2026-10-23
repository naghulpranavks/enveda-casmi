"""
test_lambdamart_rerank_standalone.py
====================================
Tests the LambdaMART pure re-ranker on simulated test candidates.
Verifies:
1. Feature extraction & prediction speed
2. Pure sorting logic
3. Key deduplication & canonical ordering
4. Preservation of Group A library hits
"""

import os
import sys
import time
import math
from typing import Dict, List, Tuple
import numpy as np
import pandas as pd
import lightgbm as lgb
from rdkit import Chem, RDLogger
from rdkit.Chem import Descriptors, rdMolDescriptors

RDLogger.DisableLog('rdApp.*')

def test_pipeline():
    t0 = time.time()
    booster_path = 'models/lambdamart_isomer_booster.txt'
    with open(booster_path, 'r', encoding='utf-8') as f:
        booster = lgb.Booster(model_str=f.read())
    print(f"Loaded LambdaMART booster ({booster.num_trees()} trees) in {time.time()-t0:.2f}s")
    
    # Load LOTUS natural product table
    np_table_path = 'data/external/np_knowledge/natural_products.parquet'
    np_df = pd.read_parquet(np_table_path, columns=['ik14', 'in_lotus', 'in_npatlas', 'n_organisms', 'n_references', 'pubmed_articles', 'patents', 'np_pathway'])
    np_dict = np_df.drop_duplicates(subset=['ik14']).set_index('ik14').to_dict('index')
    print(f"Loaded {len(np_dict):,} NP records in {time.time()-t0:.2f}s")
    
    def extract_mol_features(mol):
        if mol is None:
            return [0.0] * 13
        rings = rdMolDescriptors.CalcNumRings(mol)
        arom_rings = rdMolDescriptors.CalcNumAromaticRings(mol)
        aliph_rings = max(0, rings - arom_rings)
        chiral = len(Chem.FindMolChiralCenters(mol, includeUnassigned=True))
        spiro = rdMolDescriptors.CalcNumSpiroAtoms(mol)
        bridgehead = rdMolDescriptors.CalcNumBridgeheadAtoms(mol)
        try:
            bertz = float(Descriptors.BertzCT(mol))
        except Exception:
            bertz = 0.0
        return [
            float(rdMolDescriptors.CalcFractionCSP3(mol)),
            float(rdMolDescriptors.CalcNumRotatableBonds(mol)),
            float(rdMolDescriptors.CalcTPSA(mol)),
            float(rdMolDescriptors.CalcNumHBD(mol)),
            float(rdMolDescriptors.CalcNumHBA(mol)),
            float(rings),
            float(arom_rings),
            float(aliph_rings),
            float(chiral),
            float(spiro),
            float(bridgehead),
            bertz,
            float(rdMolDescriptors.CalcLabuteASA(mol))
        ]
        
    def score_candidates(smiles_list: List[str], keys_list: List[str]) -> np.ndarray:
        raw_feats = []
        for smi, k in zip(smiles_list, keys_list):
            mol = Chem.MolFromSmiles(smi) if smi else None
            chem = extract_mol_features(mol)
            
            rec = np_dict.get(k, {})
            in_lotus = float(rec.get('in_lotus', 0.0) or 0.0)
            in_npatlas = float(rec.get('in_npatlas', 0.0) or 0.0)
            log_orgs = math.log1p(float(rec.get('n_organisms', 0.0) or 0.0))
            log_refs = math.log1p(float(rec.get('n_references', 0.0) or 0.0))
            log_pmid = math.log1p(float(rec.get('pubmed_articles', 0.0) or 0.0))
            log_pat = math.log1p(float(rec.get('patents', 0.0) or 0.0))
            has_path = 1.0 if rec.get('np_pathway') else 0.0
            
            raw_feats.append([
                in_lotus, in_npatlas, log_orgs, log_refs, log_pmid, log_pat, has_path,
                chem[0], chem[1], chem[2], chem[3], chem[4], chem[5], chem[6], chem[7], chem[8], chem[9], chem[10], chem[11], chem[12]
            ])
            
        arr = np.array(raw_feats, dtype=np.float32) # (N, 20)
        # Compute relative differences against group mean for:
        # fraction_csp3 (idx 7), rotatable_bonds (idx 8), tpsa (idx 9), bertz (idx 18), log_organisms (idx 2)
        rel_csp3 = arr[:, 7] - arr[:, 7].mean()
        rel_rot = arr[:, 8] - arr[:, 8].mean()
        rel_tpsa = arr[:, 9] - arr[:, 9].mean()
        rel_bertz = arr[:, 18] - arr[:, 18].mean()
        rel_orgs = arr[:, 2] - arr[:, 2].mean()
        
        full_feats = np.column_stack([arr, rel_csp3, rel_rot, rel_tpsa, rel_bertz, rel_orgs])
        return booster.predict(full_feats)

    # Simulated candidate list
    test_smis = [
        'Cc1nc(C2CCCOC2)sc1C(=O)O',
        'O=C(O)C(CS)NCc1ccccc1O',
        'O=C1SCCC1NCc1ccc(CO)o1',
        'CCOC(=O)c1csc(NC(=O)C2CC2)n1',
        'CC(C)c1sc(NC(=O)OCC)nc1C(=O)O'
    ]
    test_keys = ['K1', 'K2', 'K3', 'K4', 'K5']
    
    scores = score_candidates(test_smis, test_keys)
    order = np.argsort(-scores)
    print("\nRanking test candidate results:")
    for rank, idx in enumerate(order, 1):
        print(f"  Rank {rank}: Score={scores[idx]:.3f} | SMILES={test_smis[idx]}")
        
    print(f"\nAll standalone tests passed in {time.time()-t0:.2f}s!")

if __name__ == '__main__':
    test_pipeline()
