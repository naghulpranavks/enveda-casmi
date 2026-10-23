import json

def main():
    path = "scratch/dmitrii_notebook/casmi-26-from-spectra-to-structures.ipynb"
    with open(path, "r", encoding="utf-8") as f:
        nb = json.load(f)
    print(f"Total cells: {len(nb['cells'])}")
    for i, c in enumerate(nb['cells']):
        ctype = c['cell_type']
        src = c.get('source', [])
        first_line = src[0].strip() if src else "empty"
        # truncate
        if len(first_line) > 80:
            first_line = first_line[:80] + "..."
        # print ascii-safe
        clean_line = first_line.encode('ascii', 'ignore').decode()
        print(f"Cell {i:2d} ({ctype:8s}): {clean_line}")

if __name__ == '__main__':
    main()
