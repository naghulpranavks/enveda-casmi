import json
import re

with open('scratch/inspect_v570/casmi26-apex-v570-dual-gate-optima.ipynb', 'r', encoding='utf-8') as f:
    nb = json.load(f)

inputs = set()
for c in nb['cells']:
    src = ''.join(c.get('source', []))
    matches = re.findall(r'/kaggle/input/([^/\'\"\s]+)', src)
    inputs.update(matches)

print('Input datasets used in v570 notebook:')
for inp in sorted(inputs):
    print('  -', inp)

# Check our 0.456 baseline inputs as well
with open('dist/alphams_apex_v2/casmi26-alphams-apex-v2.ipynb', 'r', encoding='utf-8') as f:
    nb_base = json.load(f)

inputs_base = set()
for c in nb_base['cells']:
    src = ''.join(c.get('source', []))
    matches = re.findall(r'/kaggle/input/([^/\'\"\s]+)', src)
    inputs_base.update(matches)

print('\nInput datasets used in baseline notebook:')
for inp in sorted(inputs_base):
    print('  -', inp)

print('\nDifference (v570 - baseline):', inputs - inputs_base)
print('Difference (baseline - v570):', inputs_base - inputs)
