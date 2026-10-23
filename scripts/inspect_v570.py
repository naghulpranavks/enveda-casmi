import json
import sys

sys.stdout.reconfigure(encoding='utf-8', errors='replace')
with open('scratch/inspect_v570/casmi26-apex-v570-dual-gate-optima.ipynb', 'r', encoding='utf-8') as f:
    nb = json.load(f)

print('Total cells:', len(nb['cells']))
for i, c in enumerate(nb['cells']):
    src = ''.join(c.get('source', []))
    lines = [l.strip() for l in src.split('\n') if l.strip()]
    header = lines[0] if lines else ''
    if c['cell_type'] == 'markdown':
        print(f"Cell {i:02d} [MD]: {header[:80]}")
    else:
        # Check if cell has interesting modifications
        keywords = ['gate', 'e2r2', 'rel', 'pop', 'dreams', 'frag', 'v570', 'submission']
        matches = [k for k in keywords if k in src.lower()]
        print(f"Cell {i:02d} [Code, {len(lines)} lines] matches={matches}: {header[:70]}")
