"""
build_lambdamart_features.py
============================
Extracts multi-modal topological, biological, and chemical features for the
42,814 hard-negative same-formula isomer candidate rows in scratch/lambdamart_queries.parquet.

Features extracted per candidate:
1. Biological / Natural Product Knowledge (from natural_products.parquet):
   - in_lotus (binary)
   - in_npatlas (binary)
   - log_organisms (log1p of biological organism count)
   - log_references (log1p of literature references)
   - log_pubmed (log1p of PubMed articles)
   - log_patents (log1p of patent citations)
   - has_pathway (binary: classified natural product pathway)
2. Topological & 3D Stereochemical Complexity (RDKit):
   - fraction_csp3 (sp3 saturation vs flat aromatic decoys)
   - rotatable_bonds (conformational flexibility vs rigidity)
   - tpsa (topological polar surface area)
   - hbd, hba (H-bond donors and acceptors)
   - ring_count, aromatic_rings, aliphatic_rings
   - chiral_centers (number of stereocenters)
   - spiro_atoms, bridgehead_atoms
   - bertz_complexity (topological molecular complexity)
   - labute_asa (approximate surface area)
3. Relative Group Centering (Normalized against group mean for pairwise trees)
"""

import os
import sys
import time
import math
from pathlib import Path
from typing import Dict, List, Any
import numpy as np
import pandas as pd
from rdkit import Chem, RDLogger
from rdkit.Chem import Descriptors, rdMolDescriptors

RDLogger.DisableLog('rdApp.*')

def load_np_knowledge() -> pd.DataFrame:
    np_path = Path('data/external/np_knowledge/natural_products.parquet')
    if not np_path.exists():
        np_path = Path('scratch/inspect_new/np_table/natural_products.parquet')
    assert np_path.exists(), f"Missing natural products knowledge table: {np_path}"
    
    print(f"Loading natural products table from {np_path}...")
    cols = ['ik14', 'in_lotus', 'in_npatlas', 'n_organisms', 'n_references', 'pubmed_articles', 'patents', 'np_pathway']
    df = pd.read_parquet(np_path, columns=cols)
    df = df.drop_duplicates(subset=['ik14']).set_index('ik14')
    print(f"Loaded {len(df):,} unique natural product knowledge records.")
    return df

def extract_mol_features(mol) -> Dict[str, float]:
    if mol is None:
        return {
            'fraction_csp3': 0.0,
            'rotatable_bonds': 0.0,
            'tpsa': 0.0,
            'hbd': 0.0,
            'hba': 0.0,
            'ring_count': 0.0,
            'aromatic_rings': 0.0,
            'aliphatic_rings': 0.0,
            'chiral_centers': 0.0,
            'spiro_atoms': 0.0,
            'bridgehead_atoms': 0.0,
            'bertz_complexity': 0.0,
            'labute_asa': 0.0
        }
    
    rings = rdMolDescriptors.CalcNumRings(mol)
    arom_rings = rdMolDescriptors.CalcNumAromaticRings(mol)
    aliph_rings = max(0, rings - arom_rings)
    chiral = len(Chem.FindMolChiralCenters(mol, includeUnassigned=True))
    spiro = rdMolDescriptors.CalcNumSpiroAtoms(mol)
    bridgehead = rdMolDescriptors.CalcNumBridgeheadAtoms(mol)
    
    try:
        bertz = Descriptors.BertzCT(mol)
    except Exception:
        bertz = 0.0
        
    return {
        'fraction_csp3': float(rdMolDescriptors.CalcFractionCSP3(mol)),
        'rotatable_bonds': float(rdMolDescriptors.CalcNumRotatableBonds(mol)),
        'tpsa': float(rdMolDescriptors.CalcTPSA(mol)),
        'hbd': float(rdMolDescriptors.CalcNumHBD(mol)),
        'hba': float(rdMolDescriptors.CalcNumHBA(mol)),
        'ring_count': float(rings),
        'aromatic_rings': float(arom_rings),
        'aliphatic_rings': float(aliph_rings),
        'chiral_centers': float(chiral),
        'spiro_atoms': float(spiro),
        'bridgehead_atoms': float(bridgehead),
        'bertz_complexity': float(bertz),
        'labute_asa': float(rdMolDescriptors.CalcLabuteASA(mol))
    }

def build_feature_matrix(query_file: str = 'scratch/lambdamart_queries.parquet',
                         out_file: str = 'scratch/lambdamart_features.parquet'):
    t0 = time.time()
    print(f"Reading query definitions from {query_file}...")
    queries_df = pd.read_parquet(query_file)
    print(f"Loaded {len(queries_df):,} queries.")
    
    np_table = load_np_knowledge()
    
    mol_cache: Dict[str, Dict[str, float]] = {}
    
    rows = []
    
    for q_idx, q in enumerate(queries_df.itertuples(index=False)):
        q_id = q_idx
        formula = q.formula
        prec_mz = float(q.precursor_mz)
        adduct = str(q.adduct)
        
        # Candidate 0: True Target (Label = 1)
        cands = [(q.target_ik14, q.target_smiles, 1)]
        # Candidates 1..N: Same-Formula Decoys (Label = 0)
        for d_ik, d_smi in zip(q.decoy_ik14s, q.decoy_smiles):
            cands.append((d_ik, d_smi, 0))
            
        group_rows = []
        for ik14, smi, label in cands:
            # 1. Chemical descriptors (cached by SMILES)
            if smi not in mol_cache:
                mol = Chem.MolFromSmiles(smi) if smi else None
                mol_cache[smi] = extract_mol_features(mol)
            chem_feats = mol_cache[smi]
            
            # 2. Biological Knowledge features
            if ik14 in np_table.index:
                rec = np_table.loc[ik14]
                in_lotus = float(rec['in_lotus']) if pd.notna(rec['in_lotus']) else 0.0
                in_npatlas = float(rec['in_npatlas']) if pd.notna(rec['in_npatlas']) else 0.0
                log_orgs = math.log1p(float(rec['n_organisms'])) if pd.notna(rec['n_organisms']) else 0.0
                log_refs = math.log1p(float(rec['n_references'])) if pd.notna(rec['n_references']) else 0.0
                log_pmid = math.log1p(float(rec['pubmed_articles'])) if pd.notna(rec['pubmed_articles']) else 0.0
                log_pat = math.log1p(float(rec['patents'])) if pd.notna(rec['patents']) else 0.0
                has_path = 1.0 if pd.notna(rec['np_pathway']) and str(rec['np_pathway']).strip() else 0.0
            else:
                in_lotus = 0.0
                in_npatlas = 0.0
                log_orgs = 0.0
                log_refs = 0.0
                log_pmid = 0.0
                log_pat = 0.0
                has_path = 0.0
                
            row = {
                'query_id': q_id,
                'formula': formula,
                'ik14': ik14,
                'smiles': smi,
                'label': label,
                'precursor_mz': prec_mz,
                # Biological features
                'in_lotus': in_lotus,
                'in_npatlas': in_npatlas,
                'log_organisms': log_orgs,
                'log_references': log_refs,
                'log_pubmed': log_pmid,
                'log_patents': log_pat,
                'has_pathway': has_path,
                # Topological / Chemical features
                'fraction_csp3': chem_feats['fraction_csp3'],
                'rotatable_bonds': chem_feats['rotatable_bonds'],
                'tpsa': chem_feats['tpsa'],
                'hbd': chem_feats['hbd'],
                'hba': chem_feats['hba'],
                'ring_count': chem_feats['ring_count'],
                'aromatic_rings': chem_feats['aromatic_rings'],
                'aliphatic_rings': chem_feats['aliphatic_rings'],
                'chiral_centers': chem_feats['chiral_centers'],
                'spiro_atoms': chem_feats['spiro_atoms'],
                'bridgehead_atoms': chem_feats['bridgehead_atoms'],
                'bertz_complexity': chem_feats['bertz_complexity'],
                'labute_asa': chem_feats['labute_asa']
            }
            group_rows.append(row)
            
        # Compute relative differences against group mean
        df_group = pd.DataFrame(group_rows)
        for col in ['fraction_csp3', 'rotatable_bonds', 'tpsa', 'bertz_complexity', 'log_organisms']:
            df_group[f'rel_{col}'] = df_group[col] - df_group[col].mean()
            
        rows.extend(df_group.to_dict('records'))
        
        if (q_idx + 1) % 1000 == 0 or q_idx == len(queries_df) - 1:
            print(f"Processed {q_idx + 1:,}/{len(queries_df):,} queries ({len(rows):,} total candidate rows) in {time.time()-t0:.1f}s...")
            
    feat_df = pd.DataFrame(rows)
    print(f"Generated feature matrix with shape {feat_df.shape} in {time.time()-t0:.1f}s.")
    
    out_path = Path(out_file)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    feat_df.to_parquet(out_path)
    print(f"Saved feature matrix to {out_path} ({out_path.stat().st_size / 1e6:.1f} MB)")

if __name__ == '__main__':
    build_feature_matrix()
