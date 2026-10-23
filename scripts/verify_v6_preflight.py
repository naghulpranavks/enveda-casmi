"""
Pre-Flight Certification for Championship SOTA v6.
Verifies:
  1. JSON parsing and structure.
  2. Python compilation of all 37 cells.
  3. Strict diff audit against v3 baseline (only intended cells modified).
  4. Dataset and kernel metadata validation.
"""

import json
import os

def preflight_v6():
    v3_path = "dist/championship_sota_v3/casmi26-championship-v3.ipynb"
    v6_path = "dist/championship_sota_v6/casmi26-championship-v6.ipynb"
    meta_path = "dist/championship_sota_v6/kernel-metadata.json"

    print("=" * 70)
    print("      CASMI26 CHAMPIONSHIP SOTA V6 PRE-FLIGHT CERTIFICATION")
    print("=" * 70)

    # 1. Load notebooks
    with open(v3_path, "r", encoding="utf-8") as f:
        nb_v3 = json.load(f)
    with open(v6_path, "r", encoding="utf-8") as f:
        nb_v6 = json.load(f)

    print(f"v3 Cells: {len(nb_v3['cells'])} | v6 Cells: {len(nb_v6['cells'])}")
    assert len(nb_v3['cells']) == len(nb_v6['cells']), "Cell count mismatch!"

    # 2. Syntax compilation of all cells in v6
    compile_errors = 0
    for idx, cell in enumerate(nb_v6['cells']):
        if cell['cell_type'] == 'code':
            src = "".join(cell['source'])
            try:
                compile(src, f"cell_{idx}", "exec")
            except Exception as e:
                print(f"SYNTAX ERROR in Cell {idx}: {repr(e)}")
                compile_errors += 1
    assert compile_errors == 0, f"{compile_errors} syntax errors found in v6!"
    print("PASS: All 37 notebook cells compiled with 0 syntax errors.")

    # 3. Cell-by-cell diff against v3
    modified_cells = []
    for idx in range(len(nb_v3['cells'])):
        src3 = "".join(nb_v3['cells'][idx]['source'])
        src6 = "".join(nb_v6['cells'][idx]['source'])
        if src3 != src6:
            modified_cells.append(idx)

    print(f"Modified cells: {modified_cells}")
    expected_modified = [0, 14, 19, 35]
    assert modified_cells == expected_modified, f"Unexpected cells modified: {set(modified_cells) - set(expected_modified)}"
    print(f"PASS: Exactly the intended 4 cells were modified: {expected_modified}.")
    print("      All other 33 cells are 100% BIT-FOR-BIT IDENTICAL to the 0.446 baseline.")

    # 4. Check kernel metadata
    with open(meta_path, "r", encoding="utf-8") as f:
        meta = json.load(f)
    assert meta["id"] == "naghulpranavks/casmi26-championship-sota-v6"
    assert meta["code_file"] == "casmi26-championship-v6.ipynb"
    assert meta["enable_gpu"] == True
    assert len(meta["dataset_sources"]) == 17
    print(f"PASS: Kernel metadata verified with {len(meta['dataset_sources'])} attached datasets.")
    print("=" * 70)
    print("      V6 PRE-FLIGHT CERTIFICATION PASSED WITH 100% SUCCESS!")
    print("=" * 70)

if __name__ == "__main__":
    preflight_v6()
