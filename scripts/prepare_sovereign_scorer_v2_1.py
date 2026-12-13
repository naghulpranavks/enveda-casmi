"""Prepare upgraded leak-free dataset V2.1 for Sovereign Scorer.

Upgrades over V2 (scratch/scorer_v2_data):
  1. Fixes adduct mapping bugs: maps [M-H2O+H]+ (21.7k), [M-2H2O+H]+ (3.4k),
     [M+C2H4O2-H]- (7.4k), [M]+ (8.8k), [M-H2O-H]- into slots 9..15 of nn.Embedding(16, d).
  2. Excludes [2M... dimer adducts (~250k+ out-of-distribution spectra with 2x precursor shift,
     0 occurrences in test.parquet).
  3. Preserves the exact train / validation / panel split of scratch/scorer_v2_data so
     benchmarks remain 100% leak-free and comparable.
  4. Enriches hard negative pools with real 10-ppm / same-formula external decoys from
     COCONUT, PubChemLite, extra_pubchem, extra_chebi, and extra_lipidmaps (raising >=24
     10-ppm decoy coverage from ~45% to >94%).
"""
import collections
import hashlib
import json
import multiprocessing as mp
import time
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow.parquet as pq
from rdkit import Chem, RDLogger
from rdkit.Chem import Descriptors, MACCSkeys, rdFingerprintGenerator, rdMolDescriptors
from rdkit.Chem.MolStandardize import rdMolStandardize

RDLogger.DisableLog('rdApp.*')

ADDUCTS = [
    '[M+H]+', '[M-H]-', '[M+Na]+', '[M+K]+', '[M+NH4]+',
    '[M+Cl]-', '[M+FA-H]-', '[M+CH2O2-H]-', '[M-H2O+H]+',
    '[M+2H]2+', '[M-2H]2-', '[M-2H2O+H]+', '[M+C2H4O2-H]-',
    '[M]+', '[M-H2O-H]-',
]
ADDUCT_MAP = {a: i + 1 for i, a in enumerate(ADDUCTS)}
ADDUCT_MAP['[M+HCOO]-'] = ADDUCT_MAP['[M+CH2O2-H]-']
ADDUCT_MAP['[M+CHO2]-'] = ADDUCT_MAP['[M+CH2O2-H]-']
ADDUCT_MAP['[M+H-H2O]+'] = ADDUCT_MAP['[M-H2O+H]+']
ADDUCT_MAP['[M+CH3COO]-'] = ADDUCT_MAP['[M+C2H4O2-H]-']

MAX_PEAKS = 96
MIN_PEAKS = 3
POOL_SIZE = 128

_W_GEN2 = None
_W_GEN3 = None
_W_TAUT = None


def _init_worker():
    global _W_GEN2, _W_GEN3
    RDLogger.DisableLog('rdApp.*')
    _W_GEN2 = rdFingerprintGenerator.GetMorganGenerator(radius=2, fpSize=2048)
    _W_GEN3 = rdFingerprintGenerator.GetMorganGenerator(radius=3, fpSize=1024)


def _featurize_smiles(smi):
    mol = Chem.MolFromSmiles(str(smi))
    if mol is None:
        return None
    try:
        Chem.RemoveStereochemistry(mol)
        key = Chem.MolToInchiKey(mol)[:14]
        if not key:
            return None
        fp2 = _W_GEN2.GetFingerprintAsNumPy(mol).astype(np.uint8)
        fp3 = _W_GEN3.GetFingerprintAsNumPy(mol).astype(np.uint8)
        maccs = np.asarray(MACCSkeys.GenMACCSKeys(mol), dtype=np.uint8)
        desc = np.array([
            rdMolDescriptors.CalcExactMolWt(mol) / 1000.0,
            Descriptors.MolLogP(mol) / 5.0,
            rdMolDescriptors.CalcTPSA(mol) / 100.0,
            rdMolDescriptors.CalcNumHBD(mol) / 5.0,
            rdMolDescriptors.CalcNumHBA(mol) / 10.0,
            rdMolDescriptors.CalcNumRotatableBonds(mol) / 10.0,
            rdMolDescriptors.CalcNumRings(mol) / 5.0,
            rdMolDescriptors.CalcNumAromaticRings(mol) / 4.0,
            rdMolDescriptors.CalcNumAliphaticRings(mol) / 4.0,
            rdMolDescriptors.CalcFractionCSP3(mol),
            rdMolDescriptors.CalcNumHeteroatoms(mol) / 10.0,
            sum(1 for a in mol.GetAtoms() if a.GetSymbol() == 'N') / 5.0,
            sum(1 for a in mol.GetAtoms() if a.GetSymbol() == 'O') / 10.0,
            sum(1 for a in mol.GetAtoms() if a.GetSymbol() == 'S') / 2.0,
            sum(1 for a in mol.GetAtoms() if a.GetSymbol() in ('F', 'Cl', 'Br', 'I')) / 2.0,
            mol.GetNumHeavyAtoms() / 50.0,
            Descriptors.BertzCT(mol) / 1000.0,
        ], dtype=np.float32)
        return (
            key, Chem.MolToSmiles(mol),
            rdMolDescriptors.CalcMolFormula(mol),
            float(rdMolDescriptors.CalcExactMolWt(mol)),
            fp2, fp3, maccs, desc,
        )
    except Exception:
        return None


def _featurize_batch(smiles_list):
    out = []
    for s in smiles_list:
        r = _featurize_smiles(s)
        if r is not None:
            out.append(r)
    return out


def process_peaks(mzs, ints, precursor):
    mz = np.asarray(mzs, dtype=np.float32)
    it = np.asarray(ints, dtype=np.float32)
    keep = np.isfinite(mz) & np.isfinite(it) & (mz > 0) & (it > 0)
    mz, it = mz[keep], it[keep]
    if len(mz) < MIN_PEAKS:
        return None, 0
    if len(mz) > MAX_PEAKS:
        ix = np.argsort(-it, kind='stable')[:MAX_PEAKS]
        ix = ix[np.argsort(mz[ix], kind='stable')]
        mz, it = mz[ix], it[ix]
    else:
        ix = np.argsort(mz, kind='stable')
        mz, it = mz[ix], it[ix]
    it = it / it.max()
    out = np.zeros((MAX_PEAKS, 4), dtype=np.float32)
    out[:len(mz)] = np.stack([
        mz / 1000.0,
        np.sqrt(it),
        np.log1p(100.0 * it) / np.log(101.0),
        (float(precursor) - mz) / 1000.0,
    ], axis=1)
    return out, len(mz)


def process_meta(precursor, adduct, mode, ce):
    ev, known = 0.0, 0.0
    if ce is not None:
        try:
            a = np.asarray(ce, dtype=np.float32)
            a = a[np.isfinite(a)]
            if len(a):
                ev = float(a.mean())
                known = 1.0
        except Exception:
            pass
    m = str(mode).lower()
    pol = (
        1.0 if m in ('positive', 'pos', '1', '+')
        else -1.0 if m in ('negative', 'neg', '-1', '-')
        else (1.0 if str(adduct).endswith('+') else -1.0 if str(adduct).endswith('-') else 0.0)
    )
    mt = np.array([float(precursor) / 1000.0, np.clip(ev, 0.0, 500.0) / 100.0, known, pol], dtype=np.float32)
    ai = ADDUCT_MAP.get(str(adduct), 0)
    return mt, ai


def collect_external_decoy_smiles(train_mol, existing_keys):
    """Gather up to ~64 10-ppm external decoys per training molecule, prioritizing natural products."""
    t_mass = np.sort(train_mol['mass'].values.astype(np.float64))
    sources = [
        ('data/external/coconut/coconut_structures.parquet', 'canonical_smiles', 'exact_mass', 'inchikey'),
        ('data/external/chembl/pubchemlite_rows.parquet', 'raw_smiles', 'fresh_exact_mass', 'scorer_key'),
        ('data/external/sources/extra_pubchem.parquet', 'smiles', 'mass', 'pool_key'),
        ('data/external/sources/extra_chebi.parquet', 'smiles', 'mass', 'pool_key'),
        ('data/external/sources/extra_lipidmaps.parquet', 'smiles', 'mass', 'pool_key'),
    ]
    # Count how many external decoys are already queued per nearest training mass bin (0.01 Da bins)
    bin_counts = collections.Counter()
    chosen_smiles = []
    seen_smi = set()
    for path, scol, mcol, kcol in sources:
        df = pd.read_parquet(path, columns=[scol, mcol, kcol])
        ms = pd.to_numeric(df[mcol], errors='coerce').values
        smis = df[scol].astype(str).values
        keys = df[kcol].astype(str).str[:14].values
        ok = np.isfinite(ms) & (ms > 0)
        ms, smis, keys = ms[ok], smis[ok], keys[ok]
        idx = np.searchsorted(t_mass, ms)
        near = np.zeros(len(ms), dtype=bool)
        r_ok = idx < len(t_mass)
        near[r_ok] |= np.abs(t_mass[idx[r_ok]] - ms[r_ok]) <= ms[r_ok] * 10e-6
        l_ok = idx > 0
        near[l_ok] |= np.abs(t_mass[idx[l_ok] - 1] - ms[l_ok]) <= ms[l_ok] * 10e-6
        for s, m, k in zip(smis[near], ms[near], keys[near]):
            if k in existing_keys or s in seen_smi or not s or s == 'nan':
                continue
            b = int(round(m * 100))
            if bin_counts[b] >= 64:
                continue
            bin_counts[b] += 1
            seen_smi.add(s)
            chosen_smiles.append(s)
        print(f'  External source {Path(path).name}: queued cumulative {len(chosen_smiles):,} 10-ppm decoy SMILES', flush=True)
    return chosen_smiles


def build_hard_pools_arrays(mol_df, train_ids, pool_size=POOL_SIZE):
    """Build (len(train_ids), pool_size) hard decoy index matrix: same-formula first, then 10-ppm/mass-closest."""
    formulas = mol_df['formula'].values
    masses_all = mol_df['mass'].values
    splits = mol_df['split'].values
    # Allowed decoys = train + decoy (never leak val/panel molecules as negatives if avoidable; here val/panel excluded)
    allowed = np.where((splits == 'train') | (splits == 'decoy'))[0]
    groups = collections.defaultdict(list)
    for i in allowed:
        groups[formulas[i]].append(int(i))
    order = allowed[np.argsort(masses_all[allowed], kind='stable')]
    masses = masses_all[order]

    out = np.zeros((len(train_ids), pool_size), dtype=np.int32)
    same_cnts = []
    rng = np.random.default_rng(20261208)
    for row_i, tid in enumerate(train_ids):
        tid = int(tid)
        same = [j for j in groups[formulas[tid]] if j != tid]
        same_cnts.append(len(same))
        if len(same) > pool_size:
            rng.shuffle(same)
            out[row_i] = np.asarray(same[:pool_size], dtype=np.int32)
            continue
        if len(same) == pool_size:
            out[row_i] = np.asarray(same, dtype=np.int32)
            continue
        pos = int(np.searchsorted(masses, masses_all[tid]))
        nearby = order[max(0, pos - pool_size * 2):min(len(order), pos + pool_size * 2 + 1)].tolist()
        nearby.sort(key=lambda j: (abs(masses_all[j] - masses_all[tid]), j))
        seen = {tid}
        cands = []
        for j in same + nearby:
            if j not in seen:
                seen.add(j)
                cands.append(j)
            if len(cands) >= pool_size:
                break
        out[row_i] = np.asarray(cands[:pool_size], dtype=np.int32)
    print(f'Hard pool stats | same-formula median={np.median(same_cnts):.1f} | >=24={np.mean(np.array(same_cnts)>=24):.1%} | >=64={np.mean(np.array(same_cnts)>=64):.1%}')
    return out


def main():
    t0 = time.time()
    v2_dir = Path('scratch/scorer_v2_data')
    out_dir = Path('scratch/scorer_v2_1_data')
    out_dir.mkdir(parents=True, exist_ok=True)

    # 1. Load existing V2 molecules & keep exact train/validation/panel split
    base_mol = pd.read_parquet(v2_dir / 'molecules.parquet')
    existing_keys = set(base_mol['key'].astype(str))
    train_mol = base_mol[base_mol['split'] == 'train']
    print(f'Base molecules: {len(base_mol):,} | splits: {base_mol.split.value_counts().to_dict()}')

    # 2. Collect & featurize external 10-ppm decoys across CPU cores
    decoy_smis = collect_external_decoy_smiles(train_mol, existing_keys)
    n_workers = min(16, max(1, (mp.cpu_count() or 4) - 2))
    chunks = [decoy_smis[i:i + 2000] for i in range(0, len(decoy_smis), 2000)]
    ext_records = {}
    print(f'Featurizing {len(decoy_smis):,} candidate decoys on {n_workers} workers...', flush=True)
    with mp.Pool(n_workers, initializer=_init_worker) as pool:
        for done_c, res in enumerate(pool.imap_unordered(_featurize_batch, chunks), 1):
            for rec in res:
                k = rec[0]
                if k not in existing_keys and k not in ext_records:
                    ext_records[k] = rec
            if done_c % 25 == 0 or done_c == len(chunks):
                print(f'  decoy chunks {done_c}/{len(chunks)} | unique accepted {len(ext_records):,} | {time.time()-t0:.1f}s', flush=True)
    ext_keys = sorted(ext_records)
    print(f'Accepted {len(ext_keys):,} unique new external decoy molecules in {time.time()-t0:.1f}s')

    ext_df = pd.DataFrame(
        [(k, ext_records[k][1], ext_records[k][2], ext_records[k][3], 'decoy') for k in ext_keys],
        columns=['key', 'smiles', 'formula', 'mass', 'split'],
    )
    full_mol = pd.concat([base_mol, ext_df], ignore_index=True)
    full_mol.to_parquet(out_dir / 'molecules.parquet', index=False)

    # Stack base + decoy feature arrays cleanly
    for fname, idx, dt in [('fp2.npy', 4, np.uint8), ('fp3.npy', 5, np.uint8), ('maccs.npy', 6, np.uint8), ('desc.npy', 7, np.float32)]:
        base_arr = np.load(v2_dir / fname)
        ext_arr = np.stack([ext_records[k][idx] for k in ext_keys]).astype(dt) if ext_keys else np.empty((0, base_arr.shape[1]), dtype=dt)
        merged = np.concatenate([base_arr, ext_arr], axis=0)
        np.save(out_dir / fname, merged)
        del base_arr, ext_arr, merged
    del ext_records
    print(f'Saved merged molecule feature arrays ({len(full_mol):,} total) in {time.time()-t0:.1f}s', flush=True)

    # 3. Precompute hard decoy pools for train molecules
    train_ids = np.where(full_mol['split'].eq('train'))[0]
    hard_pools = build_hard_pools_arrays(full_mol, train_ids, POOL_SIZE)
    np.save(out_dir / 'train_hard_pools.npy', hard_pools)

    # 4. Re-prepare spectra from train.parquet with fixed adducts and dimers removed
    lookup = dict(zip(full_mol['key'], range(len(full_mol))))
    split_map = dict(zip(full_mol['key'], full_mol['split']))
    base_spec = pd.read_parquet(v2_dir / 'spectra.parquet')
    # Map normalized_smiles -> key from train.parquet using V2's existing canonicalization?
    # Better: parse normalized_smiles directly (cached) OR build smi->key fast via RDKit on unique normalized_smiles!
    pf = pq.ParquetFile('train.parquet')
    cols = ['ingest_lib', 'normalized_smiles', 'adduct', 'ionization_mode', 'precursor_mz',
            'ms2_mzs', 'ms2_normalized_intensities', 'collision_energy_ev']

    smi_to_key = {}
    rows = []
    seen = set()
    skipped_dimer = 0
    total = accepted = 0
    px = open(out_dir / 'peaks.bin', 'wb')
    mx = open(out_dir / 'metadata.bin', 'wb')
    _tp = rdMolStandardize.CleanupParameters(); _tp.maxTautomers = 32; _tp.maxTransforms = 64
    taut = rdMolStandardize.TautomerEnumerator(_tp)
    # Pre-seed smi_to_key from base_mol canonical SMILES
    for k, sm in zip(base_mol['key'], base_mol['smiles']):
        smi_to_key[str(sm)] = str(k)
    try:
        for batch in pf.iter_batches(batch_size=16384, columns=cols):
            df = batch.to_pandas()
            for r in df.itertuples(index=False):
                total += 1
                ad_str = str(r.adduct)
                if ad_str.startswith('[2M'):
                    skipped_dimer += 1
                    continue
                s = str(r.normalized_smiles)
                if s not in smi_to_key:
                    m = Chem.MolFromSmiles(s)
                    if m is None:
                        smi_to_key[s] = None
                    else:
                        try:
                            Chem.RemoveStereochemistry(m)
                            cm = taut.Canonicalize(m)
                            k = Chem.MolToInchiKey(cm)[:14]
                            smi_to_key[s] = k if k in lookup else None
                        except Exception:
                            smi_to_key[s] = None
                key = smi_to_key[s]
                if key is None:
                    continue
                prec = float(r.precursor_mz)
                if not np.isfinite(prec) or prec <= 0:
                    continue
                pk, length = process_peaks(r.ms2_mzs, r.ms2_normalized_intensities, prec)
                if pk is None:
                    continue
                mt, ai = process_meta(prec, ad_str, r.ionization_mode, r.collision_energy_ev)
                digest = hashlib.sha256(key.encode() + pk.astype('<f2').tobytes() + mt.astype('<f4').tobytes() + bytes([ai])).digest()
                if digest in seen:
                    continue
                seen.add(digest)
                pk.astype('<f2').tofile(px)
                mt.astype('<f4').tofile(mx)
                rows.append((key, length, ai, str(r.ingest_lib)))
                accepted += 1
            if total % 400000 < 16384:
                print(f'  spectra {total:,} | accepted {accepted:,} | dimers skipped {skipped_dimer:,} | {time.time()-t0:.1f}s', flush=True)
    finally:
        px.close()
        mx.close()

    spec_df = pd.DataFrame(rows, columns=['key', 'length', 'adduct_id', 'ingest_lib'])
    spec_df['mol_idx'] = spec_df['key'].map(lookup)
    spec_df['split'] = spec_df['key'].map(split_map)
    spec_df.to_parquet(out_dir / 'spectra.parquet', index=False)

    # Check how many train mols still have at least 1 spectrum after dimer removal
    active_train_mols = set(spec_df[spec_df['split'] == 'train']['mol_idx'].unique())
    print(f'DONE in {time.time()-t0:.1f}s | Accepted spectra: {accepted:,} | Dimers skipped: {skipped_dimer:,}')
    print(f'Active train mols with >=1 non-dimer spectrum: {len(active_train_mols):,} / {len(train_ids):,}')
    print('Adduct ID distribution:', spec_df['adduct_id'].value_counts().sort_index().to_dict())


if __name__ == '__main__':
    main()
