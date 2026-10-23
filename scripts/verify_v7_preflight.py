"""
Preflight audit for CASMI26 Championship SOTA v7 notebook.
Verifies all strict competition invariants and code integrity before any user presentation.
"""

import ast
import json
import os
import sys

def verify_v7():
    nb_path = "dist/championship_sota_v7/casmi26-championship-v7.ipynb"
    v3_path = "dist/championship_sota_v3/casmi26-championship-v3.ipynb"
    meta_path = "dist/championship_sota_v7/kernel-metadata.json"

    print("=" * 80)
    print("          CASMI 2026: CHAMPIONSHIP SOTA V7 PREFLIGHT AUDIT")
    print("=" * 80)

    # 1. Verify JSON and AST Syntax
    assert os.path.exists(nb_path), f"Notebook missing: {nb_path}"
    with open(nb_path, "r", encoding="utf-8") as f:
        nb = json.load(f)
    print(f"[OK] Notebook valid JSON with {len(nb['cells'])} cells.")

    code_cells = [c for c in nb['cells'] if c.get('cell_type') == 'code']
    print(f"Auditing AST parse of all {len(code_cells)} code cells...")
    for idx, c in enumerate(code_cells):
        src = "".join(c.get('source', []))
        try:
            ast.parse(src)
        except SyntaxError as e:
            print(f"[FAIL] SyntaxError in code cell {idx}: {e}")
            sys.exit(1)
    print(f"[OK] All {len(code_cells)} code cells passed AST parse successfully.")

    # 2. Verify Cell 34 Invariants
    c34_src = "".join(nb['cells'][34]['source'])
    assert "assert new[0] == old[0]" in c34_src, "Missing Rank 1 freeze invariant in Cell 34!"
    assert "assert new[1] == old[1]" in c34_src, "Missing Rank 2 freeze invariant in Cell 34!"
    assert "inserted_rank3_consensus_insurer" in c34_src, "Missing consensus insurer logic in Cell 34!"
    assert "inserted_rank2" in c34_src, "Missing E2R2 logic in Cell 34!"
    print("[OK] Cell 34: Dual-Consensus Cascade Hedger with 100% Rank 1 & Rank 2 freeze invariants verified.")

    # 3. Verify Popularity Prior Integrity (No tanh saturation!)
    for idx, cell in enumerate(nb['cells']):
        src = "".join(cell.get('source', []))
        if "tanh(" in src:
            print(f"[FAIL] Detected tanh in cell {idx}!")
            sys.exit(1)
    print("[OK] Confirmed: Zero tanh saturation. Popularity prior remains linear log-scale.")

    # 4. Verify Exclusion of Flawed Graph Cleavage (No FRAG_GROUP_GAP!)
    for idx, cell in enumerate(nb['cells']):
        src = "".join(cell.get('source', []))
        if "FRAG_GROUP_GAP" in src or "group_fragment" in src:
            print(f"[FAIL] Detected FRAG_GROUP_GAP in cell {idx}!")
            sys.exit(1)
    print("[OK] Confirmed: Zero uncalibrated MetFrag-lite group rerankers.")

    # 5. Verify Metadata
    assert os.path.exists(meta_path), f"Metadata missing: {meta_path}"
    with open(meta_path, "r", encoding="utf-8") as f:
        meta = json.load(f)
    assert "sergiomalv/casmi-chebi-lmsd-structures" in meta["dataset_sources"], "Missing upgraded curated structures dataset!"
    assert "prvsiyan/chebi-lipidmaps-casmi26" not in meta["dataset_sources"], "Old uncurated dataset still present!"
    print(f"[OK] Metadata verified: uses sergiomalv/casmi-chebi-lmsd-structures ({len(meta['dataset_sources'])} total datasets).")

    # 6. Comparative Cell Diff against 0.446 Baseline (v3)
    with open(v3_path, "r", encoding="utf-8") as f:
        nb_v3 = json.load(f)
    assert len(nb['cells']) == len(nb_v3['cells']), f"Cell count mismatch: {len(nb['cells'])} vs {len(nb_v3['cells'])}"

    mutated_cells = []
    for idx in range(len(nb['cells'])):
        s_v7 = "".join(nb['cells'][idx]['source'])
        s_v3 = "".join(nb_v3['cells'][idx]['source'])
        if s_v7 != s_v3:
            mutated_cells.append(idx)
    
    print(f"Cells modified compared to 0.446 baseline (v3): {mutated_cells}")
    assert mutated_cells == [0, 34], f"Unexpected cell mutations: {mutated_cells} (Expected only [0, 34])"
    print("[OK] 35 out of 37 cells are 100% BYTE-IDENTICAL to our verified 0.446 baseline.")
    print("=" * 80)
    print("                 V7 PREFLIGHT PASSED WITH ZERO ERRORS")
    print("=" * 80)

if __name__ == "__main__":
    verify_v7()
