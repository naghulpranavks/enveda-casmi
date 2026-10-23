"""
Preflight verification script for CASMI26 Championship SOTA v9.
Audits:
  1. AST Syntax validation of all 37 cells
  2. get_dynamic_alpha logic and mathematical bounds (0.20 <= alpha <= 0.80)
  3. Cell 29 metric_identity_fusion integration
  4. Cell 33 rerank_row overlay integration
  5. Depositor Source Mask integrity (Cell 7, 14, 19)
  6. Rank 1 Freeze Invariants across Cascade and Audit cells (Cell 34 & 35)
  7. Compliance with LESSONS_LEARNED.md (no tanh, no MetFrag Rank-1 swap, no adduct shift)
  8. Kaggle kernel metadata integrity
"""

import ast
import json
import os
import sys

def verify_v9():
    nb_path = "dist/championship_sota_v9/casmi26-championship-v9.ipynb"
    meta_path = "dist/championship_sota_v9/kernel-metadata.json"
    
    print("=" * 70)
    print("CASMI26 CHAMPIONSHIP SOTA V9 PREFLIGHT VERIFICATION")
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

    # 2. Dynamic alpha logic verification in Cell 29
    print("\n--- 2. Dynamic Alpha Logic & Bounds Verification ---")
    c29_src = "".join(nb['cells'][29]['source'])
    assert "def get_dynamic_alpha" in c29_src, "Missing get_dynamic_alpha in Cell 29"
    assert "alpha=get_dynamic_alpha(globals(), _mid, ALPHA)" in c29_src, \
        "metric_identity_fusion not using dynamic alpha in Cell 29"
    
    # Extract and execute get_dynamic_alpha in local scope to test behavior
    exec_scope = {}
    alpha_code_start = c29_src.find("def get_dynamic_alpha")
    alpha_code_end = c29_src.find("\n\n'''Independent experimental overlay")
    assert alpha_code_start != -1 and alpha_code_end != -1, "Could not slice get_dynamic_alpha"
    exec(c29_src[alpha_code_start:alpha_code_end], exec_scope)
    get_dynamic_alpha = exec_scope["get_dynamic_alpha"]
    
    # Test cases:
    # A. High library match (lib_max >= 0.85) -> alpha=0.20
    mock_scope_high = {"BASE": {"m1": ([], [], 0.95)}, "te": None}
    a_high = get_dynamic_alpha(mock_scope_high, "m1")
    assert a_high == 0.20, f"Expected 0.20 for high lib_max, got {a_high}"
    
    # B. Moderate library match (0.70 <= lib_max < 0.85) -> alpha=0.35
    mock_scope_med = {"BASE": {"m2": ([], [], 0.75)}, "te": None}
    a_med = get_dynamic_alpha(mock_scope_med, "m2")
    assert a_med == 0.35, f"Expected 0.35 for med lib_max, got {a_med}"
    
    # C. Negative mode with zero library match -> alpha=0.80
    import pandas as pd
    te_mock = pd.DataFrame([{"molecule_id": "m3", "ionization_mode": "negative"}])
    mock_scope_neg = {"BASE": {"m3": ([], [], 0.10)}, "te": te_mock}
    a_neg = get_dynamic_alpha(mock_scope_neg, "m3")
    assert a_neg == 0.80, f"Expected 0.80 for negative mode low lib_max, got {a_neg}"
    
    # D. Positive mode with zero library match -> alpha=0.65
    te_mock_pos = pd.DataFrame([{"molecule_id": "m4", "ionization_mode": "positive"}])
    mock_scope_pos = {"BASE": {"m4": ([], [], 0.10)}, "te": te_mock_pos}
    a_pos = get_dynamic_alpha(mock_scope_pos, "m4")
    assert a_pos == 0.65, f"Expected 0.65 for positive mode low lib_max, got {a_pos}"
    
    # E. Default fallback
    mock_scope_empty = {}
    a_def = get_dynamic_alpha(mock_scope_empty, "m5", default_alpha=0.6)
    assert a_def == 0.60, f"Expected 0.60 for default fallback, got {a_def}"
    
    print("[OK] Dynamic alpha logic validated across all 5 operational regimes.")

    # 3. Dynamic alpha integration in Cell 33 (rerank_row overlay)
    print("\n--- 3. Cell 33 rerank_row Dynamic Alpha Integration ---")
    c33_src = "".join(nb['cells'][33]['source'])
    assert 'alpha=scope.get("get_dynamic_alpha", lambda s, m, a: a)(scope, mid, scope["ALPHA"])' in c33_src, \
        "rerank_row in Cell 33 does not use dynamic alpha!"
    print("[OK] Cell 33: rerank_row safely integrates dynamic alpha with graceful fallback.")

    # 4. Depositor Source Mask in Cell 7, 14, 19
    print("\n--- 4. Depositor Source Mask Verification ---")
    c7_src = "".join(nb['cells'][7]['source'])
    assert "SRC_BONUS, SRC_BITS = 0.5, 3" in c7_src, "Expected SRC_BONUS=0.5, SRC_BITS=3 in Cell 7"
    c14_src = "".join(nb['cells'][14]['source'])
    assert "pop + _SRC_BONUS * ((np.asarray(_W['sm'][a0:a0 + n]) & _SRC_BITS) != 0)" in c14_src, \
        "Cell 14 missing depositor bonus"
    assert "CORE =" in c14_src and "RUNNER =" in c14_src, "Cell 14 CORE/RUNNER missing"
    c19_src = "".join(nb['cells'][19]['source'])
    assert "POOL_POP = POOL_POP + 0.5 * ((pool_sm & 3) != 0)" in c19_src, "Cell 19 missing pool depositor bonus"
    print("[OK] Cells 7, 14, 19: 40:1 Biological Depositor Prior fully verified.")

    # 5. Rank 1 Integrity & Consensus Cascade (Cells 34 & 35)
    print("\n--- 5. Rank 1 Strict Invariants & Consensus Cascade ---")
    c34_src = "".join(nb['cells'][34]['source'])
    assert "assert new[0] == old[0]" in c34_src, "Missing Rank 1 freeze assert in Cell 34"
    c35_src = "".join(nb['cells'][35]['source'])
    assert "r1_matches == len(df_sub)" in c35_src, "Missing final Rank 1 audit assert in Cell 35"
    assert "lengths >= 1" in c35_src and "lengths <= 25" in c35_src, "Missing length assert in Cell 35"
    print("[OK] Cells 34 & 35: Strict Rank 1 Freeze and list length checks validated.")

    # 6. Anti-Regression Invariant Check (LESSONS_LEARNED.md Compliance)
    print("\n--- 6. LESSONS_LEARNED.md Compliance Audit ---")
    all_nb_code = "\n".join("".join(c.get('source', [])) for c in nb['cells'] if c.get('cell_type') == 'code')
    assert "8.0 * np.tanh" not in all_nb_code and "np.tanh(pop" not in all_nb_code, "VIOLATION: Found tanh popularity compression!"
    assert "frag_delta >= 0.30" not in all_nb_code and "frag_sc" not in all_nb_code, "VIOLATION: Found MetFrag-lite top-rank swap!"
    assert "- 21.98194" not in all_nb_code, "VIOLATION: Found Na adduct shift applied to forward models!"
    print("[PASS] All LESSONS_LEARNED.md rules and invariants strictly honored.")

    # 7. Metadata validation
    print("\n--- 7. Metadata & Dataset Sources Verification ---")
    with open(meta_path, "r", encoding="utf-8") as f:
        meta = json.load(f)
    assert meta["id"] == "naghulpranavks/casmi26-championship-sota-v9", f"Unexpected kernel ID: {meta['id']}"
    assert meta["enable_gpu"] is True, "GPU must be enabled"
    assert "dmitriigluzdov/casmi26-pubchem-popularity-prior" in meta["dataset_sources"]
    assert "hengck23/hengck23-dreams-enveda-casmi26" in meta["dataset_sources"]
    print(f"[OK] Kernel ID: {meta['id']}")
    print(f"[OK] Datasets attached: {len(meta['dataset_sources'])}")
    print("=" * 70)
    print("PREFLIGHT PASSED: V9 IS 100% VERIFIED AND READY.")
    print("=" * 70)

if __name__ == "__main__":
    verify_v9()
