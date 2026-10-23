import json

def main():
    path = "scratch/dmitrii_notebook/casmi-26-from-spectra-to-structures.ipynb"
    with open(path, "r", encoding="utf-8") as f:
        nb = json.load(f)
    print("=" * 80)
    print("DMITRII CELLS 80 to 87: BENCHMARK & FINGERPRINT TRAINING")
    print("=" * 80)
    for i in range(80, 88):
        c = nb['cells'][i]
        src = "".join(c.get('source', []))
        print(f"=== CELL {i} ({c['cell_type']}) ===")
        print(src[:1000].encode('ascii', 'ignore').decode())
        print()

if __name__ == '__main__':
    main()
