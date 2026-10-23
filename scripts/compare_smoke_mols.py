import pandas as pd

df_pure = pd.read_csv('scratch/out_pure_csv/submission.csv')
df_mono = pd.read_csv('scratch/out_mono_csv/submission.csv')
df_base = pd.read_csv('scratch/output_pure_485/baseline_submission.csv')

print(f"{'MID':<10} | {'Base R1':<25} | {'Pure R1':<25} | {'Mono R1':<25} | {'Pure==Base R1':<13} | {'Mono==Base R1':<13}")
print("-" * 115)

for i in range(12):
    mid = df_pure.iloc[i]['molecule_id']
    b_cands = df_base.iloc[i]['smiles'].split(';')
    p_cands = df_pure.iloc[i]['smiles'].split(';')
    m_cands = df_mono.iloc[i]['smiles'].split(';')
    
    b_r1 = b_cands[0][:23]
    p_r1 = p_cands[0][:23]
    m_r1 = m_cands[0][:23]
    
    pure_r1_match = (b_cands[0] == p_cands[0])
    mono_r1_match = (b_cands[0] == m_cands[0])
    
    print(f"{mid:<10} | {b_r1:<25} | {p_r1:<25} | {m_r1:<25} | {str(pure_r1_match):<13} | {str(mono_r1_match):<13}")

print("\n" + "=" * 115)
print("Now let's check Ranks 2..5 changes for these 12 molecules:")
print("=" * 115)

for i in range(12):
    mid = df_pure.iloc[i]['molecule_id']
    b_cands = df_base.iloc[i]['smiles'].split(';')
    p_cands = df_pure.iloc[i]['smiles'].split(';')
    m_cands = df_mono.iloc[i]['smiles'].split(';')
    
    p_r2_diff = (b_cands[1] != p_cands[1]) if len(b_cands)>1 and len(p_cands)>1 else False
    m_r2_diff = (b_cands[1] != m_cands[1]) if len(b_cands)>1 and len(m_cands)>1 else False
    
    print(f"Row {i:02d} ({mid}):")
    print(f"   Base: {[c[:20] for c in b_cands[:4]]}")
    print(f"   Pure: {[c[:20] for c in p_cands[:4]]} (R2 changed: {p_r2_diff})")
    print(f"   Mono: {[c[:20] for c in m_cands[:4]]} (R2 changed: {m_r2_diff})")
