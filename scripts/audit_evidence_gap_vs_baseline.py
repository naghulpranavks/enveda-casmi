import pandas as pd
import hashlib

def get_hash(path):
    with open(path, 'rb') as f:
        return hashlib.sha256(f.read()).hexdigest()

f_base = 'scratch/out_pure_csv/baseline_submission.csv'
f_egap = 'scratch/out_evidence_gap/submission.csv'

df_base = pd.read_csv(f_base, dtype=str, keep_default_na=False)
df_egap = pd.read_csv(f_egap, dtype=str, keep_default_na=False)

print("=" * 80)
print("AUDIT REPORT: Closing the Evidence Gap (0.462) vs 0.456 Baseline")
print("=" * 80)
print(f"Baseline SHA256: {get_hash(f_base)}")
print(f"Evidence SHA256: {get_hash(f_egap)}")
print(f"Baseline Shape: {df_base.shape}")
print(f"Evidence Shape: {df_egap.shape}")

assert len(df_base) == 400, "Baseline row count must be 400"
assert len(df_egap) == 400, "Evidence gap row count must be 400"
assert list(df_base.molecule_id) == list(df_egap.molecule_id), "Molecule ID sequence mismatch!"

# Check nulls
print(f"Baseline Nulls: {df_base.isnull().sum().to_dict()}")
print(f"Evidence Nulls: {df_egap.isnull().sum().to_dict()}")

r1_diffs = []
any_diffs = []

for idx, (b_row, e_row) in enumerate(zip(df_base.itertuples(), df_egap.itertuples())):
    mid = b_row.molecule_id
    b_cands = b_row.smiles.split(';')
    e_cands = e_row.smiles.split(';')
    
    if b_cands[0] != e_cands[0]:
        r1_diffs.append((idx, mid, b_cands[0], e_cands[0]))
    
    if b_row.smiles != e_row.smiles:
        any_diffs.append((idx, mid, b_cands, e_cands))

print("\n" + "-" * 80)
print(f"TOTAL ROWS MODIFIED: {len(any_diffs)} / 400")
print(f"RANK 1 MODIFICATIONS: {len(r1_diffs)} / 400")
print("-" * 80)

if r1_diffs:
    print("\nThe following rows have RANK 1 changes:")
    for idx, mid, b_r1, e_r1 in r1_diffs:
        print(f"  Row {idx:03d} ({mid}):")
        print(f"    0.456 Baseline R1: {b_r1}")
        print(f"    0.462 Evidence R1: {e_r1}")
else:
    print("\n[VERIFIED] Rank 1 is 100% IDENTICAL to the 0.456 baseline on all scored rows!")

print("\n" + "-" * 80)
print("DETAILED BREAKDOWN OF ALL MODIFIED ROWS:")
print("-" * 80)

for idx, mid, b_cands, e_cands in any_diffs:
    print(f"\nRow {idx:03d} ({mid}):")
    print(f"  Baseline ({len(b_cands)} cands):")
    for r, c in enumerate(b_cands[:4], 1):
        print(f"    Rank {r}: {c}")
    print(f"  Evidence ({len(e_cands)} cands):")
    for r, c in enumerate(e_cands[:4], 1):
        print(f"    Rank {r}: {c}")
    
    r1_match = (b_cands[0] == e_cands[0])
    print(f"  --> Rank 1 Preserved: {r1_match}")
    if len(b_cands) > 1 and len(e_cands) > 1:
        print(f"  --> Rank 2 Changed:   {b_cands[1] != e_cands[1]}")

print("\n" + "=" * 80)
