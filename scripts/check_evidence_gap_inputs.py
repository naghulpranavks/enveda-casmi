import json
import re

with open('scratch/inspect_evidence_gap/casmi26-closing-the-evidence-gap.ipynb', 'r', encoding='utf-8') as f:
    nb = json.load(f)

print("Total cells in Closing the Evidence Gap:", len(nb['cells']))

# Find all datasets
inputs = set()
for c in nb['cells']:
    src = ''.join(c.get('source', []))
    matches = re.findall(r'/kaggle/input/([^/\'\"\s]+)', src)
    inputs.update(matches)

print("\nDatasets referenced:")
for inp in sorted(inputs):
    print("  -", inp)

# Check cell 2: inputs checklist
src_c2 = ''.join(nb['cells'][2].get('source', []))
print("\nCell 2 Checklist:")
print(src_c2[:1000])
