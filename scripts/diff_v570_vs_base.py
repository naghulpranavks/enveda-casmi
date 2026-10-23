import json
import difflib
import sys

sys.stdout.reconfigure(encoding='utf-8', errors='replace')

with open('scratch/inspect_v570/casmi26-apex-v570-dual-gate-optima.ipynb', 'r', encoding='utf-8') as f:
    nb_v570 = json.load(f)

with open('dist/alphams_pure/casmi26-alphams-pure.ipynb', 'r', encoding='utf-8') as f:
    nb_base = json.load(f)

print(f"v570 cells: {len(nb_v570['cells'])}, base cells: {len(nb_base['cells'])}")

for i in range(min(len(nb_v570['cells']), len(nb_base['cells']))):
    c_v = nb_v570['cells'][i]
    c_b = nb_base['cells'][i]
    s_v = ''.join(c_v.get('source', []))
    s_b = ''.join(c_b.get('source', []))
    if s_v != s_b:
        print(f"\n=================== Cell {i} DIFF ===================")
        diff = list(difflib.unified_diff(s_b.splitlines(), s_v.splitlines(), lineterm=''))
        for l in diff[:30]:
            print(l)
        if len(diff) > 30:
            print(f"... and {len(diff)-30} more diff lines")
