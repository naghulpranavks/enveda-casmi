import json

def main():
    path = "scratch/dmitrii_notebook/casmi-26-from-spectra-to-structures.ipynb"
    with open(path, "r", encoding="utf-8") as f:
        nb = json.load(f)
    print("=" * 80)
    print("DMITRII NOTEBOOK EXECUTION CELLS (87 to 122)")
    print("=" * 80)
    for i in range(87, min(123, len(nb['cells']))):
        c = nb['cells'][i]
        src = "".join(c.get('source', []))
        first_few = "\n".join(src.splitlines()[:5])
        clean_text = first_few.encode('ascii', 'ignore').decode()
        print(f"--- CELL {i} ({c['cell_type']}) ---")
        print(clean_text)
        print()

if __name__ == '__main__':
    main()
