import json
import sys

sys.stdout.reconfigure(encoding='utf-8', errors='replace')
with open('scratch/inspect_evidence_gap/casmi26-closing-the-evidence-gap.ipynb', 'r', encoding='utf-8') as f:
    nb = json.load(f)

print('Total cells:', len(nb['cells']))
for i, c in enumerate(nb['cells']):
    src = ''.join(c.get('source', []))
    lines = [l.strip() for l in src.split('\n') if l.strip()]
    header = lines[0] if lines else ''
    if c['cell_type'] == 'markdown':
        print(f"Cell {i:02d} [MD]: {header[:100]}")
    else:
        print(f"Cell {i:02d} [Code, {len(lines)} lines]: {header[:80]}")
