"""Build train-only (no never-positive decoy) hard negative pools for Sovereign Scorer V2.2.

Reuses scratch/scorer_v2_1_data/{molecules.parquet, spectra.parquet, peaks.bin, metadata.bin,
fp2.npy, fp3.npy, maccs.npy, desc.npy} — zero slow SMILES/fingerprint recomputation.
Every negative is strictly an active training molecule (has >=1 non-dimer spectrum in V2.1),
eliminating the never-positive decoy shortcut while improving near-mass isomer hardness over V2
(same-formula first, then <=10 ppm, <=25 ppm, <=50 ppm, and nearest-mass train neighbors).
"""
import collections
import time
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path('scratch/scorer_v2_1_data')
POOL_SIZE = 128


def main():
    t0 = time.time()
    mols = pd.read_parquet(ROOT / 'molecules.parquet')
    sp = pd.read_parquet(ROOT / 'spectra.parquet', columns=['mol_idx', 'split'])
    active_set = set(int(x) for x in sp.loc[sp.split == 'train', 'mol_idx'].unique())

    all_train = np.where(mols.split.eq('train'))[0]
    active_train = np.array([int(i) for i in all_train if int(i) in active_set], dtype=np.int64)
    print(f'all_train={len(all_train):,} | active_train={len(active_train):,}')

    formulas = mols.formula.values
    masses_all = mols.mass.values

    sf_groups = collections.defaultdict(list)
    for i in active_train:
        sf_groups[formulas[i]].append(int(i))

    order = active_train[np.argsort(masses_all[active_train], kind='stable')]
    masses = masses_all[order]

    rng = np.random.default_rng(20261209)
    pools = np.zeros((len(all_train), POOL_SIZE), dtype=np.int32)
    same_cnts = []
    ppm10_cnts = []

    for r, mid in enumerate(all_train):
        mid = int(mid)
        m = float(masses_all[mid])
        same = [j for j in sf_groups[formulas[mid]] if j != mid]
        same_cnts.append(len(same))
        if len(same) >= POOL_SIZE:
            pools[r] = rng.choice(same, size=POOL_SIZE, replace=False)
            ppm10_cnts.append(len(same))
            continue

        chosen = list(same)
        used = {mid} | set(chosen)

        # Fill progressively with 10 ppm -> 25 ppm -> 50 ppm -> nearest-mass active train neighbors
        lo10 = int(np.searchsorted(masses, m * (1.0 - 1e-5), 'left'))
        hi10 = int(np.searchsorted(masses, m * (1.0 + 1e-5), 'right'))
        cand10 = [int(j) for j in order[lo10:hi10] if int(j) not in used]
        ppm10_cnts.append(len(same) + len(cand10))
        if len(chosen) + len(cand10) >= POOL_SIZE:
            chosen.extend(rng.choice(cand10, size=POOL_SIZE - len(chosen), replace=False).tolist())
            pools[r] = np.asarray(chosen, dtype=np.int32)
            continue

        chosen.extend(cand10)
        used.update(cand10)

        pos = int(np.searchsorted(masses, m))
        # Expand window symmetrically around pos until we collect POOL_SIZE unique active train mols
        span = 128
        while len(chosen) < POOL_SIZE:
            lo = max(0, pos - span)
            hi = min(len(order), pos + span + 1)
            extra = [int(j) for j in order[lo:hi] if int(j) not in used]
            if len(chosen) + len(extra) >= POOL_SIZE or (lo == 0 and hi == len(order)):
                extra.sort(key=lambda j: (abs(masses_all[j] - m), j))
                need = POOL_SIZE - len(chosen)
                chosen.extend(extra[:need])
                break
            span *= 2
        pools[r] = np.asarray(chosen[:POOL_SIZE], dtype=np.int32)

    out_path = ROOT / 'train_hard_pools_trainonly.npy'
    np.save(out_path, pools)
    print(
        f'Saved {out_path} shape={pools.shape} in {time.time() - t0:.1f}s | '
        f'same-formula median={np.median(same_cnts):.1f} | '
        f'10ppm median={np.median(ppm10_cnts):.1f}, >=24={np.mean(np.array(ppm10_cnts) >= 24):.3f}'
    )


if __name__ == '__main__':
    main()
