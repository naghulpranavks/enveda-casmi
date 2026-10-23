import os
import json
import shutil
from pathlib import Path

def setup_v2():
    src_dir = Path('dist/alphams_apex')
    v2_dir = Path('dist/alphams_apex_v2')
    v2_dir.mkdir(parents=True, exist_ok=True)

    # 1. Copy notebook
    src_nb = src_dir / 'casmi26-alphams-apex.ipynb'
    v2_nb = v2_dir / 'casmi26-alphams-apex-v2.ipynb'
    shutil.copyfile(src_nb, v2_nb)
    print(f"Copied notebook to {v2_nb} ({os.path.getsize(v2_nb):,} bytes)")

    # 2. Create kernel-metadata.json for v2
    with open(src_dir / 'kernel-metadata.json', 'r', encoding='utf-8') as f:
        meta = json.load(f)

    meta['id'] = 'naghulpranavks/casmi26-alphams-apex-v2'
    meta['title'] = 'CASMI26 AlphaMS Apex v2 Tri-Consensus'
    meta['code_file'] = 'casmi26-alphams-apex-v2.ipynb'

    v2_meta = v2_dir / 'kernel-metadata.json'
    with open(v2_meta, 'w', encoding='utf-8') as f:
        json.dump(meta, f, indent=2)
    print(f"Created metadata at {v2_meta}")

if __name__ == '__main__':
    setup_v2()
