import json

def main():
    path = "scratch/dmitrii_notebook/casmi-26-from-spectra-to-structures.ipynb"
    with open(path, "r", encoding="utf-8") as f:
        nb = json.load(f)
    print("=" * 80)
    print("DMITRII GLUZDOV NOTEBOOK OUTLINE & HEADINGS")
    print("=" * 80)
    for i, c in enumerate(nb['cells']):
        if c['cell_type'] == 'markdown':
            src = "".join(c.get('source', []))
            lines = [l.strip() for l in src.splitlines() if l.strip().startswith('#')]
            for l in lines:
                print(f"Cell {i:2d}: {l}")

if __name__ == '__main__':
    main()
