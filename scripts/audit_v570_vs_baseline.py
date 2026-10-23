import pandas as pd
import hashlib

def get_hash(path):
    with open(path, 'rb') as f:
        return hashlib.sha256(f.read()).hexdigest()

f_base = 'scratch/out_pure_csv/baseline_submission.csv'
f_v570 = 'scratch/out_v570/submission.csv'

df_base = pd.read_csv(f_base, dtype=str, keep_default_na=False)
df_v570 = pd.read_csv(f_v570, dtype=str, keep_default_na=False)

print("=" * 80)
print("AUDIT REPORT: v570 Dual-Gate vs 0.456 Baseline")
print("=" * 80)
print(f"Baseline SHA256: {get_hash(f_base)}")
print(f"v570     SHA256: {get_hash(f_v570)}")
print(f"Baseline Shape: {df_base.shape}")
print(f"v570     Shape: {df_v570.shape}")

assert len(df_base) == 400, "Baseline row count must be 400"
assert len(df_v570) == 400, "v570 row count must be 400"
assert list(df_base.molecule_id) == list(df_v570.molecule_id), "Molecule ID sequence mismatch!"

# Check nulls
print(f"Baseline Nulls: {df_base.isnull().sum().to_dict()}")
print(f"v570     Nulls: {df_v570.isnull().sum().to_dict()}")

r1_diffs = []
any_diffs = []

for idx, (b_row, v_row) in enumerate(zip(df_base.itertuples(), df_v570.itertuples())):
    mid = b_row.molecule_id
    b_cands = b_row.smiles.split(';')
    v_cands = v_row.smiles.split(';')
    
    if b_cands[0] != v_cands[0]:
        r1_diffs.append((idx, mid, b_cands[0], v_cands[0]))
    
    if b_row.smiles != v_row.smiles:
        any_diffs.append((idx, mid, b_cands, v_cands))

print("\n" + "-" * 80)
print(f"TOTAL ROWS MODIFIED: {len(any_diffs)} / 400")
print(f"RANK 1 MODIFICATIONS: {len(r1_diffs)} / 400")
print("-" * 80)

if r1_diffs:
    print("\n[ALERT] The following rows have RANK 1 changes:")
    for idx, mid, b_r1, v_r1 in r1_diffs:
        print(f"  Row {idx:03d} ({mid}):")
        print(f"    0.456 Baseline R1: {b_r1}")
        print(f"    v570 New       R1: {v_r1}")
else:
    print("\n[VERIFIED] Rank 1 is 100% IDENTICAL to the 0.456 baseline on all scored rows!")

print("\n" + "-" * 80)
print("DETAILED BREAKDOWN OF ALL MODIFIED ROWS:")
print("-" * 80)

for idx, mid, b_cands, v_cands in any_diffs:
    print(f"\nRow {idx:03d} ({mid}):")
    print(f"  Baseline ({len(b_cands)} cands):")
    for r, c in enumerate(b_cands[:4], 1):
        print(f"    Rank {r}: {c}")
    print(f"  v570     ({len(v_cands)} cands):")
    for r, c in enumerate(v_cands[:4], 1):
        print(f"    Rank {r}: {c}")
    
    # Check if Rank 1 was preserved
    r1_match = (b_cands[0] == v_cands[0])
    print(f"  --> Rank 1 Preserved: {r1_match}")
    if len(b_cands) > 1 and len(v_cands) > 1:
        print(f"  --> Rank 2 Changed:   {b_cands[1] != v_cands[1]}")

print("\n" + "=" * 80)
print("AUDIT SIGN-OFF STATUS:")
if len(any_diffs) <= 5:
    print(f"PASS: Modified row count ({len(any_diffs)}) is <= 5 limit.")
else:
    print(f"NOTICE: Modified row count ({len(any_diffs)}) exceeds 5 limit.")
print("=" * 80)
