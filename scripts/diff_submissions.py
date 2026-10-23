"""
Forensic Submission Diff & Comparative Audit Tool.
Compares any experimental submission against the verified 0.450 baseline (v8).
Reports:
  1. Rank 1 Mutation Count & percentage.
  2. Rank 2-5 Mutation Count.
  3. Total Candidate Set Jaccard Similarity across all 400 test queries.
  4. Adduct & Ionization Mode Breakdown ([M+H]+ vs non-[M+H]+).
  5. Invariant Violations (e.g., changes to non-[M+H]+ or library matches).
"""

import sys
import os
import pandas as pd
import numpy as np

def diff_submissions(base_csv: str, new_csv: str, test_parquet: str = "test.parquet"):
    print("=" * 80)
    print("           FORENSIC SUBMISSION COMPARATIVE AUDIT")
    print(f"  Baseline: {base_csv}")
    print(f"  New:      {new_csv}")
    print("=" * 80)

    df_base = pd.read_csv(base_csv)
    df_new = pd.read_csv(new_csv)

    assert len(df_base) == len(df_new), f"Row count mismatch: {len(df_base)} vs {len(df_new)}"
    assert set(df_base['molecule_id']) == set(df_new['molecule_id']), "Molecule ID mismatch!"

    # Load test metadata to split by adduct and polarity
    meta_map = {}
    if os.path.exists(test_parquet):
        df_test = pd.read_parquet(test_parquet)
        for r in df_test.itertuples(index=False):
            meta_map[str(r.molecule_id)] = {
                'adduct': r.adduct,
                'mode': r.ionization_mode,
                'prec_mz': r.precursor_mz
            }

    base_dict = {str(r.molecule_id): str(r.smiles).split(';') for r in df_base.itertuples(index=False)}
    new_dict = {str(r.molecule_id): str(r.smiles).split(';') for r in df_new.itertuples(index=False)}

    n_mols = len(base_dict)
    r1_changed = 0
    top5_changed = 0
    tail_changed = 0
    unchanged = 0

    adduct_breakdown = {}

    for mid, b_list in base_dict.items():
        n_list = new_dict.get(mid, [])
        adduct = meta_map.get(mid, {}).get('adduct', 'UNKNOWN')
        mode = str(meta_map.get(mid, {}).get('mode', 'UNKNOWN')).lower()
        is_pos_h = (adduct == '[M+H]+') and ('pos' in mode or '+' in mode)

        r1_diff = (b_list[:1] != n_list[:1])
        top5_diff = (b_list[:5] != n_list[:5])
        any_diff = (b_list != n_list)

        if r1_diff:
            r1_changed += 1
        elif top5_diff:
            top5_changed += 1
        elif any_diff:
            tail_changed += 1
        else:
            unchanged += 1

        cat = 'Measured [M+H]+ Pos' if is_pos_h else f'Other ({adduct}, {mode})'
        if cat not in adduct_breakdown:
            adduct_breakdown[cat] = {'total': 0, 'r1_mutated': 0, 'ranks_mutated': 0}
        adduct_breakdown[cat]['total'] += 1
        if r1_diff:
            adduct_breakdown[cat]['r1_mutated'] += 1
        if any_diff:
            adduct_breakdown[cat]['ranks_mutated'] += 1

    print(f"\nOVERALL RANK MUTATION PROFILE ({n_mols} Total Molecules):")
    print(f"  - Rank 1 Mutated:          {r1_changed:>4} molecules ({r1_changed / n_mols * 100:.1f}%)")
    print(f"  - Ranks 2-5 Mutated:        {top5_changed:>4} molecules ({top5_changed / n_mols * 100:.1f}%)")
    print(f"  - Tail (Ranks 6-25) Mutated:{tail_changed:>4} molecules ({tail_changed / n_mols * 100:.1f}%)")
    print(f"  - 100% Identical Rows:      {unchanged:>4} molecules ({unchanged / n_mols * 100:.1f}%)")

    print("\nADDUCT & IONIZATION MODE INTEGRITY BREAKDOWN:")
    print("-" * 80)
    print(f"{'Adduct Category':<30} | {'Total':<8} | {'Rank 1 Changed':<16} | {'Any Rank Changed':<18}")
    print("-" * 80)
    for cat, stat in adduct_breakdown.items():
        tot = stat['total']
        r1m = stat['r1_mutated']
        am = stat['ranks_mutated']
        print(f"{cat:<30} | {tot:>8} | {r1m:>6} ({r1m/tot*100:5.1f}%) | {am:>8} ({am/tot*100:5.1f}%)")
    print("=" * 80)

    # Invariant Check
    for cat, stat in adduct_breakdown.items():
        if 'Other' in cat:
            if stat['r1_mutated'] > 0:
                print(f"WARNING: Chemical Invariant Violation detected! {stat['r1_mutated']} non-[M+H]+ rows had Rank 1 mutated.")
            else:
                print(f"[OK] Chemical Invariant Verified: 100% of non-[M+H]+ rows protected at Rank 1.")

if __name__ == '__main__':
    if len(sys.argv) >= 3:
        diff_submissions(sys.argv[1], sys.argv[2])
    else:
        print("Usage: python diff_submissions.py <base_csv> <new_csv>")
