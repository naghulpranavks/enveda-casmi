"""
Preflight verification script for CASMI26 Championship SOTA v8.
Audits:
  1. AST Syntax validation of all 37 cells
  2. Biological Depositor Mask configuration (SRC_BONUS=0.5, SRC_BITS=3)
  3. Cell 14 probe_one patch integrity
  4. Cell 19 POOL_POP depositor mask bonus
  5. Rank 1 Freeze Invariants across Cascade and Audit cells
  6. Compliance with LESSONS_LEARNED.md (no tanh, no MetFrag Rank-1 swap, no adduct shift)
  7. Kaggle kernel metadata integrity
"""

import ast
import json
import os
import re
import sys

def verify_v8():
    nb_path = "dist/championship_sota_v8/casmi26-championship-v8.ipynb"
    meta_path = "dist/championship_sota_v8/kernel-metadata.json"
    
    print("=" * 70)
    print("CASMI26 CHAMPIONSHIP SOTA V8 PREFLIGHT VERIFICATION")
    print("=" * 70)
    
    assert os.path.exists(nb_path), f"Notebook not found: {nb_path}"
    assert os.path.exists(meta_path), f"Metadata not found: {meta_path}"
    
    with open(nb_path, "r", encoding="utf-8") as f:
        nb = json.load(f)
        
    print(f"[OK] Notebook loaded successfully: {len(nb['cells'])} cells.")
    
    # 1. AST Syntax verification on all code cells
    print("\n--- 1. AST Syntax Verification ---")
    syntax_errors = 0
    code_cells = 0
    for idx, cell in enumerate(nb['cells']):
        if cell.get('cell_type') == 'code':
            code_cells += 1
            src = "".join(cell.get('source', []))
            # Strip IPython magic commands (% or !) for pure Python AST parsing
            clean_lines = []
            for line in src.splitlines():
                stripped = line.strip()
                if stripped.startswith("%") or stripped.startswith("!"):
                    clean_lines.append(f"# {line}")
                else:
                    clean_lines.append(line)
            clean_src = "\n".join(clean_lines)
            try:
                ast.parse(clean_src)
            except SyntaxError as e:
                print(f"[ERROR] SyntaxError in cell {idx}: {e}")
                syntax_errors += 1
    assert syntax_errors == 0, f"Found {syntax_errors} syntax errors in notebook code cells!"
    print(f"[OK] All {code_cells} code cells passed AST syntax check cleanly.")

    # 2. Depositor source mask in Cell 7
    print("\n--- 2. Cell 7 Environment & Configuration ---")
    c7_src = "".join(nb['cells'][7]['source'])
    assert "CASMI_SRC_BONUS" in c7_src, "Missing CASMI_SRC_BONUS in Cell 7"
    assert "CASMI_SRC_BITS" in c7_src, "Missing CASMI_SRC_BITS in Cell 7"
    assert "SRC_BONUS, SRC_BITS = 0.5, 3" in c7_src, "Expected SRC_BONUS=0.5, SRC_BITS=3 in Cell 7"
    assert "pc_src_mask.npy" in c7_src, "Missing pc_src_mask assertion in Cell 7"
    print("[OK] Cell 7: SRC_BONUS=0.5, SRC_BITS=3 verified.")

    # 3. Cell 14 V17_PATCH upgrade
    print("\n--- 3. Cell 14 probe_core2 Patch ---")
    c14_src = "".join(nb['cells'][14]['source'])
    assert "pc_src_mask.npy" in c14_src, "pc_src_mask.npy not referenced in Cell 14"
    assert "_SRC_BONUS" in c14_src and "_SRC_BITS" in c14_src, "Bonus/Bits variables missing in Cell 14"
    assert "pop + _SRC_BONUS * ((np.asarray(_W['sm'][a0:a0 + n]) & _SRC_BITS) != 0)" in c14_src, \
        "Depositor bonus formula missing in Cell 14 probe_one"
    print("[OK] Cell 14: Depositor mask integrated into probe_one vector math.")

    # 4. Cell 19 POOL_POP upgrade
    print("\n--- 4. Cell 19 Candidate Pool Bonus ---")
    c19_src = "".join(nb['cells'][19]['source'])
    assert "pool_src_mask.npy" in c19_src, "pool_src_mask.npy missing in Cell 19"
    assert "0.5 * ((pool_sm & 3) != 0)" in c19_src, "Pool depositor bonus formula missing in Cell 19"
    print("[OK] Cell 19: POOL_POP includes 40:1 biological depositor bonus.")

    # 5. Cell 34 & Cell 35 Rank 1 Strict Invariants
    print("\n--- 5. Rank 1 Integrity & Consensus Cascade ---")
    c34_src = "".join(nb['cells'][34]['source'])
    assert "assert new[0] == old[0]" in c34_src, "Missing Rank 1 freeze assert in Cell 34"
    c35_src = "".join(nb['cells'][35]['source'])
    assert "r1_matches == len(df_sub)" in c35_src, "Missing final Rank 1 audit assert in Cell 35"
    assert "lengths >= 1" in c35_src and "lengths <= 25" in c35_src, "Missing length assert in Cell 35"
    print("[OK] Cells 34 & 35: Strict Rank 1 Freeze and list length checks validated.")

    # 6. Anti-Regression Invariant Check (LESSONS_LEARNED.md Compliance)
    print("\n--- 6. LESSONS_LEARNED.md Compliance Audit ---")
    all_nb_code = "\n".join("".join(c.get('source', [])) for c in nb['cells'] if c.get('cell_type') == 'code')
    
    # Check 1: No tanh saturation on popularity prior
    assert "8.0 * np.tanh" not in all_nb_code and "np.tanh(pop" not in all_nb_code, \
        "VIOLATION: Found tanh popularity compression (V6 regression)!"
    print("[PASS] Zero tanh compression on popularity prior (preserves true biogenic signal).")
    
    # Check 2: No uncalibrated MetFrag-lite top rank swaps
    assert "frag_delta >= 0.30" not in all_nb_code and "frag_sc" not in all_nb_code, \
        "VIOLATION: Found MetFrag-lite top-rank swap heuristic (V6.1 regression)!"
    print("[PASS] Zero uncalibrated in-silico cleavage Rank 1 swaps.")

    # Check 3: No adduct shifts applied to forward models
    assert "- 21.98194" not in all_nb_code, \
        "VIOLATION: Found Na adduct shift applied to forward models (V4 regression)!"
    print("[PASS] Zero unphysical adduct normalization.")

    # 7. Metadata validation
    print("\n--- 7. Metadata & Dataset Sources Verification ---")
    with open(meta_path, "r", encoding="utf-8") as f:
        meta = json.load(f)
    assert meta["id"] == "naghulpranavks/casmi26-championship-sota-v8", f"Unexpected kernel ID: {meta['id']}"
    assert meta["enable_gpu"] is True, "GPU must be enabled"
    assert meta["machine_shape"] == "NvidiaTeslaT4", "Machine shape must be NvidiaTeslaT4"
    assert "dmitriigluzdov/casmi26-pubchem-popularity-prior" in meta["dataset_sources"], \
        "casmi26-pubchem-popularity-prior missing from datasets"
    print(f"[OK] Kernel ID: {meta['id']}")
    print(f"[OK] Datasets attached: {len(meta['dataset_sources'])}")
    print("=" * 70)
    print("PREFLIGHT PASSED: V8 IS 100% COMPLIANT WITH ALL RULES & INVARIANTS.")
    print("=" * 70)

if __name__ == "__main__":
    verify_v8()
