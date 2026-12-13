"""Standalone feature extraction for Sovereign Scorer V2.2 (matches training preprocessing)."""
import ast
import json
import numpy as np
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

_GEN2 = None
_GEN3 = None
_TAUT = None


def _rdkit_tools():
    global _GEN2, _GEN3, _TAUT
    if _GEN2 is None:
        _GEN2 = rdFingerprintGenerator.GetMorganGenerator(radius=2, fpSize=2048)
        _GEN3 = rdFingerprintGenerator.GetMorganGenerator(radius=3, fpSize=1024)
        _TAUT = rdMolStandardize.TautomerEnumerator()
    return _GEN2, _GEN3, _TAUT


def array_value(x):
    """Parse array-like or stringified array into a 1D float32 numpy vector."""
    if isinstance(x, (list, tuple, np.ndarray)):
        return np.asarray(x, dtype=np.float32).reshape(-1)
    if isinstance(x, str):
        try:
            return np.asarray(json.loads(x), dtype=np.float32).reshape(-1)
        except (ValueError, TypeError):
            try:
                return np.asarray(ast.literal_eval(x), dtype=np.float32).reshape(-1)
            except (ValueError, SyntaxError):
                return np.asarray(x.replace(',', ' ').split(), dtype=np.float32).reshape(-1)
    return np.asarray([], dtype=np.float32)


def peaks(mzs, intensities, precursor, max_peaks=96, min_peaks=3):
    """Prepare (max_peaks, 4) float32 peak tensor and valid peak count."""
    mz = array_value(mzs)
    it = array_value(intensities)
    if len(mz) != len(it):
        raise ValueError('Peak and intensity lengths differ')
    keep = np.isfinite(mz) & np.isfinite(it) & (mz > 0) & (it > 0)
    mz, it = mz[keep], it[keep]
    if len(mz) < min_peaks:
        return None, 0
    if len(mz) > max_peaks:
        ix = np.argsort(-it, kind='stable')[:max_peaks]
        ix = ix[np.argsort(mz[ix], kind='stable')]
        mz, it = mz[ix], it[ix]
    else:
        ix = np.argsort(mz, kind='stable')
        mz, it = mz[ix], it[ix]
    it = it / it.max()
    out = np.zeros((max_peaks, 4), dtype=np.float32)
    out[:len(mz)] = np.stack([
        mz / 1000.0,
        np.sqrt(it),
        np.log1p(100.0 * it) / np.log(101.0),
        (float(precursor) - mz) / 1000.0,
    ], axis=1)
    return out, int(len(mz))


def metadata(precursor, adduct, mode, ce):
    """Prepare 4-dim acquisition metadata vector and adduct index."""
    ev, known = 0.0, 0.0
    if ce is not None:
        try:
            a = array_value(ce)
            a = a[np.isfinite(a)]
            if len(a):
                ev = float(a.mean())
                known = 1.0
        except (ValueError, TypeError):
            pass
    m = str(mode).lower()
    pol = (
        1.0 if m in ('positive', 'pos', '1', '+')
        else -1.0 if m in ('negative', 'neg', '-1', '-')
        else (1.0 if str(adduct).endswith('+') else -1.0 if str(adduct).endswith('-') else 0.0)
    )
    mt = np.array([float(precursor) / 1000.0, np.clip(ev, 0.0, 500.0) / 100.0, known, pol], dtype=np.float32)
    ai = ADDUCT_MAP.get(str(adduct), 0)
    return mt, int(ai)


def molecule_features(smiles):
    """Compute 3,256-dim molecular feature vector (Morgan r=2, r=3, MACCS, 17 RDKit descriptors)."""
    mol = Chem.MolFromSmiles(str(smiles))
    if mol is None:
        raise ValueError(f'Invalid SMILES: {smiles}')
    gen2, gen3, taut = _rdkit_tools()
    Chem.RemoveStereochemistry(mol)
    try:
        cmol = taut.Canonicalize(mol)
    except Exception:
        cmol = mol
    fp2 = gen2.GetFingerprintAsNumPy(cmol).astype(np.float32)
    fp3 = gen3.GetFingerprintAsNumPy(cmol).astype(np.float32)
    maccs = np.asarray(MACCSkeys.GenMACCSKeys(cmol), dtype=np.float32)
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
    return np.concatenate([fp2, fp3, maccs, desc], axis=0)

