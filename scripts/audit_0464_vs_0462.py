import pandas as pd
import hashlib

def audit():
    b_path = 'scratch/out_evidence_gap/submission.csv'
    c_path = 'scratch/out_0464/submission.csv'
    
    b_sha = hashlib.sha256(open(b_path, 'rb').read()).hexdigest()
    c_sha = hashlib.sha256(open(c_path, 'rb').read()).hexdigest()
    
    df_b = pd.read_csv(b_path)
    df_c = pd.read_csv(c_path)
    
    print("=" * 80)
    print("CANDIDATE DIFF AUDIT: 0.464 Notebook vs 0.462 Baseline Anchor")
    print("=" * 80)
    print(f"0.462 Baseline SHA256: {b_sha}")
    print(f"0.464 Output   SHA256: {c_sha}")
    print(f"0.462 Shape: {df_b.shape}")
    print(f"0.464 Shape: {df_c.shape}")
    print(f"0.462 Nulls: {df_b.isna().sum().to_dict()}")
    print(f"0.464 Nulls: {df_c.isna().sum().to_dict()}")
    print("-" * 80)
    
    total_diff_rows = 0
    rank1_diff_rows = 0
    rank2_diff_rows = 0
    rank3_diff_rows = 0
    rank4_diff_rows = 0
    rank5_diff_rows = 0
    
    modified_rows = []
    
    for i in range(len(df_b)):
        b_row = df_b.loc[i]
        c_row = df_c.loc[i]
        mid = b_row['molecule_id']
        
        b_cands = [s.strip() for s in str(b_row['smiles']).split(';') if s.strip()]
        c_cands = [s.strip() for s in str(c_row['smiles']).split(';') if s.strip()]
        
        if b_cands != c_cands:
            total_diff_rows += 1
            r1_diff = (b_cands[0] != c_cands[0]) if (b_cands and c_cands) else True
            r2_diff = (b_cands[1] != c_cands[1]) if (len(b_cands) > 1 and len(c_cands) > 1) else False
            r3_diff = (b_cands[2] != c_cands[2]) if (len(b_cands) > 2 and len(c_cands) > 2) else False
            r4_diff = (b_cands[3] != c_cands[3]) if (len(b_cands) > 3 and len(c_cands) > 3) else False
            
            if r1_diff: rank1_diff_rows += 1
            if r2_diff: rank2_diff_rows += 1
            if r3_diff: rank3_diff_rows += 1
            if r4_diff: rank4_diff_rows += 1
            
            modified_rows.append({
                'idx': i,
                'mid': mid,
                'r1_diff': r1_diff,
                'r2_diff': r2_diff,
                'b_r1': b_cands[0] if b_cands else '',
                'c_r1': c_cands[0] if c_cands else '',
                'b_r2': b_cands[1] if len(b_cands) > 1 else '',
                'c_r2': c_cands[1] if len(c_cands) > 1 else '',
                'b_len': len(b_cands),
                'c_len': len(c_cands)
            })
            
    print(f"TOTAL ROWS MODIFIED: {total_diff_rows} / {len(df_b)}")
    print(f"RANK 1 MODIFICATIONS: {rank1_diff_rows} / {len(df_b)}")
    print(f"RANK 2 MODIFICATIONS: {rank2_diff_rows} / {len(df_b)}")
    print(f"RANK 3 MODIFICATIONS: {rank3_diff_rows} / {len(df_b)}")
    print(f"RANK 4 MODIFICATIONS: {rank4_diff_rows} / {len(df_b)}")
    print("-" * 80)
    
    if rank1_diff_rows == 0:
        print("[VERIFIED] Rank 1 is 100% IDENTICAL to the 0.462 baseline!")
    else:
        print(f"[ALERT] Rank 1 differs on {rank1_diff_rows} rows!")
        
    print("\nDETAILED BREAKDOWN OF ALL MODIFIED ROWS:")
    print("-" * 80)
    for r in modified_rows:
        print(f"Row {r['idx']:03d} ({r['mid']}):")
        print(f"  R1 Changed: {r['r1_diff']} | R2 Changed: {r['r2_diff']}")
        print(f"  Baseline R1: {r['b_r1']}")
        print(f"  0.464    R1: {r['c_r1']}")
        print(f"  Baseline R2: {r['b_r2']}")
        print(f"  0.464    R2: {r['c_r2']}")
        print()

if __name__ == '__main__':
    audit()
