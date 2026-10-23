import json
import sys

sys.stdout.reconfigure(encoding='utf-8', errors='replace')
with open('scratch/inspect_evidence_gap/casmi26-closing-the-evidence-gap.ipynb', 'r', encoding='utf-8') as f:
    nb = json.load(f)

for i, c in enumerate(nb['cells']):
    src = ''.join(c.get('source', []))
    print(f"\n=================== CELL {i} ===================")
    for line in src.split('\n')[:40]:
        print(line)
    if len(src.split('\n')) > 40:
        print(f"... and {len(src.split('\n')) - 40} more lines")
