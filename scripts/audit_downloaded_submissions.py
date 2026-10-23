import pandas as pd
import hashlib
import json

def file_hash(p):
    with open(p, 'rb') as f:
        return hashlib.sha256(f.read()).hexdigest()

df_pure = pd.read_csv('scratch/out_pure_csv/submission.csv')
df_mono = pd.read_csv('scratch/out_mono_csv/submission.csv')
df_base = pd.read_csv('scratch/output_pure_485/baseline_submission.csv')

print('Pure SHA256:', file_hash('scratch/out_pure_csv/submission.csv'))
print('Mono SHA256:', file_hash('scratch/out_mono_csv/submission.csv'))
print('Base SHA256:', file_hash('scratch/output_pure_485/baseline_submission.csv'))

print('\nPure Shape:', df_pure.shape)
print('Mono Shape:', df_mono.shape)
print('Base Shape:', df_base.shape)

# Check columns
print('\nPure columns:', df_pure.columns.tolist())
print('Mono columns:', df_mono.columns.tolist())

# Check row counts & nulls
print('Pure nulls:', df_pure.isnull().sum().to_dict())
print('Mono nulls:', df_mono.isnull().sum().to_dict())

# Compare Pure vs Base
pure_diff_rows = (df_pure['smiles'] != df_base['smiles']).sum()
print(f'Pure vs Base rows with different candidates: {pure_diff_rows}')

# Compare Mono vs Base
mono_diff_rows = (df_mono['smiles'] != df_base['smiles']).sum()
print(f'Mono vs Base rows with different candidates: {mono_diff_rows}')

# Compare Pure vs Mono
diff_pure_mono = (df_pure['smiles'] != df_mono['smiles']).sum()
print(f'Pure vs Mono rows with different candidates: {diff_pure_mono}')

# Check first 5 rows of Pure
print('\nFirst 5 rows of Pure:')
for i in range(5):
    row = df_pure.iloc[i]
    cands = row['smiles'].split(';')
    print(f"{row['molecule_id']} ({len(cands)} cands): {cands[0][:35]}... | {cands[1][:35]}...")

# Check rows 12..15 (the un-scored commit smoke rows filled with placeholder CCO)
print('\nRows 12..15 of Pure (Smoke test un-scored rows):')
for i in range(12, 16):
    row = df_pure.iloc[i]
    cands = row['smiles'].split(';')
    print(f"{row['molecule_id']} ({len(cands)} cands): {cands[0]} ... (count {len(cands)})")
