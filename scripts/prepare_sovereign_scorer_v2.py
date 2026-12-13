"""Prepare leak-free memmap dataset for Sovereign Scorer V2 on RTX 4050.
Fixes [M+CH2O2-H]- adduct mapping, excludes enveda-np-examples from train split
so benchmark_np_panel is 100% leak-free, and extracts rich molecular features:
  - Morgan r=2 (2048 bits)
  - Morgan r=3 (1024 bits)
  - MACCS keys (167 bits)
  - 17 RDKit structural/physicochemical descriptors (float32, standardized later)
"""
import os, json, time, hashlib, collections
from pathlib import Path
import numpy as np
import pandas as pd
import pyarrow.parquet as pq
from rdkit import Chem, RDLogger
from rdkit.Chem import rdFingerprintGenerator, MACCSkeys, rdMolDescriptors, Descriptors
from rdkit.Chem.MolStandardize import rdMolStandardize

RDLogger.DisableLog('rdApp.*')

ADDUCTS = [
    '[M+H]+', '[M-H]-', '[M+Na]+', '[M+K]+', '[M+NH4]+',
    '[M+Cl]-', '[M+FA-H]-', '[M+CH2O2-H]-', '[M+H-H2O]+',
    '[M+2H]2+', '[M-2H]2-'
]
ADDUCT_MAP = {a: i + 1 for i, a in enumerate(ADDUCTS)}
ADDUCT_MAP['[M+HCOO]-'] = ADDUCT_MAP['[M+CH2O2-H]-']

MAX_PEAKS = 96
MIN_PEAKS = 3

def array_value(x):
    if isinstance(x, (list, tuple, np.ndarray)):
        return np.asarray(x, dtype=np.float32).reshape(-1)
    if isinstance(x, str):
        try:
            return np.asarray(json.loads(x), dtype=np.float32).reshape(-1)
        except Exception:
            return np.asarray(x.replace(',', ' ').split(), dtype=np.float32).reshape(-1)
    return np.asarray([], dtype=np.float32)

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
        (float(precursor) - mz) / 1000.0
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
    pol = 1.0 if m in ('positive', 'pos', '1', '+') else -1.0 if m in ('negative', 'neg', '-1', '-') else (
        1.0 if str(adduct).endswith('+') else -1.0 if str(adduct).endswith('-') else 0.0
    )
    mt = np.array([float(precursor) / 1000.0, np.clip(ev, 0.0, 500.0) / 100.0, known, pol], dtype=np.float32)
    ai = ADDUCT_MAP.get(str(adduct), 0)
    return mt, ai

def main():
    t0 = time.time()
    work = Path('scratch/scorer_v2_data')
    work.mkdir(parents=True, exist_ok=True)

    # Load benchmark_np_panel molecules to guarantee 0% leakage
    panel = pd.read_parquet('data/benchmark_np_panel/panel.parquet')
    panel_keys = set(panel['molecule'].astype(str))
    print(f'Benchmark NP panel molecules to hold out: {len(panel_keys)}')

    gen2 = rdFingerprintGenerator.GetMorganGenerator(radius=2, fpSize=2048)
    gen3 = rdFingerprintGenerator.GetMorganGenerator(radius=3, fpSize=1024)
    taut = rdMolStandardize.TautomerEnumerator()

    smi_cache = {}
    molecules = {}  # key -> (smiles, formula, mass, fp2, fp3, maccs, desc)
    rows = []
    seen = set()

    px = open(work / 'peaks.bin', 'wb')
    mx = open(work / 'metadata.bin', 'wb')

    pf = pq.ParquetFile('train.parquet')
    cols = ['ingest_lib', 'normalized_smiles', 'adduct', 'ionization_mode', 'precursor_mz',
            'ms2_mzs', 'ms2_normalized_intensities', 'collision_energy_ev']

    total = 0
    accepted = 0
    try:
        for batch in pf.iter_batches(batch_size=16384, columns=cols):
            df = batch.to_pandas()
            for r in df.itertuples(index=False):
                total += 1
                s = str(r.normalized_smiles)
                if s not in smi_cache:
                    mol = Chem.MolFromSmiles(s)
                    if mol is None:
                        smi_cache[s] = None
                    else:
                        try:
                            Chem.RemoveStereochemistry(mol)
                            cmol = taut.Canonicalize(mol)
                            key = Chem.MolToInchiKey(cmol)[:14]
                            if not key:
                                smi_cache[s] = None
                            else:
                                fp2 = gen2.GetFingerprintAsNumPy(cmol).astype(np.uint8)
                                fp3 = gen3.GetFingerprintAsNumPy(cmol).astype(np.uint8)
                                maccs = np.asarray(MACCSkeys.GenMACCSKeys(cmol), dtype=np.uint8)
                                desc = np.array([
                                    rdMolDescriptors.CalcExactMolWt(cmol) / 1000.0,
                                    Descriptors.MolLogP(cmol) / 5.0,
                                    rdMolDescriptors.CalcTPSA(cmol) / 100.0,
                                    rdMolDescriptors.CalcNumHBD(cmol) / 5.0,
                                    rdMolDescriptors.CalcNumHBA(cmol) / 10.0,
                                    rdMolDescriptors.CalcNumRotatableBonds(cmol) / 10.0,
                                    rdMolDescriptors.CalcNumRings(cmol) / 5.0,
                                    rdMolDescriptors.CalcNumAromaticRings(cmol) / 4.0,
                                    rdMolDescriptors.CalcNumAliphaticRings(cmol) / 4.0,
                                    rdMolDescriptors.CalcFractionCSP3(cmol),
                                    rdMolDescriptors.CalcNumHeteroatoms(cmol) / 10.0,
                                    sum(1 for a in cmol.GetAtoms() if a.GetSymbol() == 'N') / 5.0,
                                    sum(1 for a in cmol.GetAtoms() if a.GetSymbol() == 'O') / 10.0,
                                    sum(1 for a in cmol.GetAtoms() if a.GetSymbol() == 'S') / 2.0,
                                    sum(1 for a in cmol.GetAtoms() if a.GetSymbol() in ('F', 'Cl', 'Br', 'I')) / 2.0,
                                    cmol.GetNumHeavyAtoms() / 50.0,
                                    Descriptors.BertzCT(cmol) / 1000.0,
                                ], dtype=np.float32)
                                smi_cache[s] = (
                                    key, Chem.MolToSmiles(cmol),
                                    rdMolDescriptors.CalcMolFormula(cmol),
                                    rdMolDescriptors.CalcExactMolWt(cmol),
                                    fp2, fp3, maccs, desc
                                )
                        except Exception:
                            smi_cache[s] = None
                st = smi_cache[s]
                if st is None:
                    continue
                key, c_smi, formula, mass, fp2, fp3, maccs, desc = st
                prec = float(r.precursor_mz)
                if not np.isfinite(prec) or prec <= 0:
                    continue
                pk, length = process_peaks(r.ms2_mzs, r.ms2_normalized_intensities, prec)
                if pk is None:
                    continue
                mt, ai = process_meta(prec, r.adduct, r.ionization_mode, r.collision_energy_ev)
                digest = hashlib.sha256(key.encode() + pk.astype('<f2').tobytes() + mt.astype('<f4').tobytes() + bytes([ai])).digest()
                if digest in seen:
                    continue
                seen.add(digest)
                if key not in molecules:
                    molecules[key] = (c_smi, formula, mass, fp2, fp3, maccs, desc)
                pk.astype('<f2').tofile(px)
                mt.astype('<f4').tofile(mx)
                rows.append((key, length, ai, str(r.ingest_lib)))
                accepted += 1
            if total % 300000 < 16384:
                print(f'  processed {total:,} rows | accepted {accepted:,} | uniq mols {len(molecules):,} | {time.time()-t0:.1f}s', flush=True)
    finally:
        px.close()
        mx.close()

    keys = sorted(molecules)
    lookup = {k: i for i, k in enumerate(keys)}
    mol_df = pd.DataFrame([(k, *molecules[k][:3]) for k in keys], columns=['key', 'smiles', 'formula', 'mass'])

    # Holdout: panel_keys (250 NPs) + 5% random identity-disjoint validation set
    non_panel = [k for k in keys if k not in panel_keys]
    order = sorted(non_panel, key=lambda k: hashlib.sha256(('v2_' + k).encode()).hexdigest())
    val_set = set(order[:int(0.05 * len(non_panel))])
    mol_df['split'] = ['panel' if k in panel_keys else ('validation' if k in val_set else 'train') for k in keys]
    mol_df.to_parquet(work / 'molecules.parquet', index=False)

    np.save(work / 'fp2.npy', np.stack([molecules[k][3] for k in keys]).astype(np.uint8))
    np.save(work / 'fp3.npy', np.stack([molecules[k][4] for k in keys]).astype(np.uint8))
    np.save(work / 'maccs.npy', np.stack([molecules[k][5] for k in keys]).astype(np.uint8))
    np.save(work / 'desc.npy', np.stack([molecules[k][6] for k in keys]).astype(np.float32))

    spec_df = pd.DataFrame(rows, columns=['key', 'length', 'adduct_id', 'ingest_lib'])
    spec_df['mol_idx'] = spec_df['key'].map(lookup)
    spec_df['split'] = spec_df['key'].map(dict(zip(mol_df.key, mol_df.split)))
    spec_df.to_parquet(work / 'spectra.parquet', index=False)

    print(f'DONE in {time.time()-t0:.1f}s | Total accepted: {accepted:,} | Molecules: {len(keys):,}')
    print('Split counts:', mol_df.split.value_counts().to_dict())

if __name__ == '__main__':
    main()
