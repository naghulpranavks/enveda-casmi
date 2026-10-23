import json
import difflib
import sys

sys.stdout.reconfigure(encoding='utf-8', errors='replace')

with open('scratch/inspect_v570/casmi26-apex-v570-dual-gate-optima.ipynb', 'r', encoding='utf-8') as f:
    nb_v570 = json.load(f)

with open('dist/alphams_apex_v2/casmi26-alphams-apex-v2.ipynb', 'r', encoding='utf-8') as f:
    nb_apex = json.load(f)

print(f"v570 cells: {len(nb_v570['cells'])}, apex_v2 cells: {len(nb_apex['cells'])}")

differing_cells = []
for i in range(min(len(nb_v570['cells']), len(nb_apex['cells']))):
    c_v = nb_v570['cells'][i]
    c_a = nb_apex['cells'][i]
    s_v = ''.join(c_v.get('source', []))
    s_a = ''.join(c_a.get('source', []))
    if s_v != s_a:
        differing_cells.append(i)
        print(f"\n=================== Cell {i} ({c_v['cell_type']}) DIFF ===================")
        diff = list(difflib.unified_diff(s_a.splitlines(), s_v.splitlines(), lineterm=''))
        for l in diff[:25]:
            print(l)
        if len(diff) > 25:
            print(f"... and {len(diff)-25} more diff lines")

print('\nSummary of differing cells:', differing_cells)
