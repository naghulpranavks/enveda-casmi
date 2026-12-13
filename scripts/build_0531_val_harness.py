"""Stage dist/casmi26_0531_val_harness/ locally from casmi26-0531-anchor.

Builds a non-submitted Kaggle commit validation benchmark that replays the full 0.531 pipeline
on 200 labeled Enveda timsTOF molecules (102 pos-only, 80 dual-mode, 18 neg-only from enveda-np-examples),
with 150 stripped completely from train.parquet + ExtLib Source A/B (true novel/no-reference regime)
and 50 retaining public GNPS/MassBank/RIKEN references (with enveda-np-examples removed).

Also logs per-stage and per-stratum MRR@25, caches _C2_E160_STATE (V10/V9/CP/V11/ICE/GL) + passive
V2.4+V2.5 scores into /kaggle/working/val_bundle.tar.gz for instant local offline replay, and deletes
temporary /kaggle/working/val_comp/train.parquet at the end so Kaggle output stays small.

NEVER submitted to competition scoring.
"""
import ast
import base64
import hashlib
import json
import lzma
import shutil
from pathlib import Path

SRC_DIR = Path('dist/casmi26_0531_anchor')
DST_DIR = Path('dist/casmi26_0531_val_harness')


def decode_cell(cell_src: str):
    if "b85decode('" in cell_src and "lzma" in cell_src:
        b85 = cell_src.split("b85decode('")[1].split("')")[0]
        return lzma.decompress(base64.b85decode(b85)).decode('utf-8'), True
    return cell_src, False


def wrap_b85(body: str, orig_src: str) -> str:
    ast.parse(body)
    body_bytes = body.encode('utf-8')
    new_sha = hashlib.sha256(body_bytes).hexdigest()
    new_b85 = base64.b85encode(lzma.compress(body_bytes)).decode('ascii')
    prefix = ''
    for line in orig_src.splitlines():
        if line.startswith('#'):
            prefix = line + '\n'
            break
    label = 'v66ag_val_cell'
    if "'" in orig_src.split('exec(compile(')[-1]:
        try:
            label = orig_src.split("exec(compile(_v66ag_body, '")[1].split("'")[0]
        except Exception:
            pass
    wrapped = (
        f"{prefix}"
        "import base64 as _v66ag_b64, lzma as _v66ag_lz, hashlib as _v66ag_hash\n"
        f"_v66ag_body = _v66ag_lz.decompress(_v66ag_b64.b85decode('{new_b85}'))\n"
        f"assert _v66ag_hash.sha256(_v66ag_body).hexdigest() == '{new_sha}'\n"
        f"exec(compile(_v66ag_body, '{label}', 'exec'), globals())\n"
    )
    ast.parse(wrapped)
    return wrapped


def patch_cell3(src: str) -> str:
    body, was_wrapped = decode_cell(src)
    assert was_wrapped

    target = "assert COMP is not None, 'Attach the competition data (enveda-CASMI26-molecule-id-mass-spectra)'"
    val_builder = '''assert COMP is not None, 'Attach the competition data (enveda-CASMI26-molecule-id-mass-spectra)'

def _build_val_comp(raw_comp: Path, val_dir: Path):
    import pyarrow as _pa
    import pyarrow.parquet as _pq
    val_dir.mkdir(parents=True, exist_ok=True)
    raw_train = raw_comp / 'train.parquet'
    cols_meta = ['ingest_lib', 'inchikey14', 'normalized_smiles', 'ionization_mode', 'adduct']
    tr_meta = pd.read_parquet(raw_train, columns=cols_meta)
    npe = tr_meta[tr_meta['ingest_lib'] == 'enveda-np-examples'].copy()
    mol_modes = npe.groupby('inchikey14')['ionization_mode'].agg(lambda s: ','.join(sorted(set(s.astype(str)))))
    pos_only = sorted(mol_modes[mol_modes == 'positive'].index.tolist())
    dual_only = sorted(mol_modes[mol_modes == 'negative,positive'].index.tolist())
    neg_only = sorted(mol_modes[mol_modes == 'negative'].index.tolist())
    assert len(pos_only) == 102 and len(neg_only) == 18 and len(dual_only) >= 80, (len(pos_only), len(neg_only), len(dual_only))

    rng = np.random.default_rng(20261210)
    pick_dual = sorted(rng.choice(dual_only, size=80, replace=False).tolist())
    # Split 200 molecules: 50 retain non-Enveda public spectra (lib-present); 150 stripped completely (novel/no-lib)
    pub_pos = set(rng.choice(pos_only, size=40, replace=False).tolist())
    pub_dual = set(rng.choice(pick_dual, size=10, replace=False).tolist())
    pub_keys = pub_pos | pub_dual
    selected = [(k, 'pos_only') for k in pos_only] + [(k, 'dual_mode') for k in pick_dual] + [(k, 'neg_only') for k in neg_only]
    assert len(selected) == 200

    # Strip all spectra for 150 held-out keys + enveda-np-examples for all 200 keys
    strip_keys = set(k for k, _ in selected if k not in pub_keys)
    # Also compute tautomer-canonical scorer keys if RDKit is available
    scorer_key_of = {}
    try:
        from rdkit import Chem, RDLogger
        from rdkit.Chem.MolStandardize import rdMolStandardize
        RDLogger.DisableLog('rdApp.*')
        te_canon = rdMolStandardize.TautomerEnumerator()
        k2smi = npe.drop_duplicates('inchikey14').set_index('inchikey14')['normalized_smiles'].to_dict()
        for k, _ in selected:
            try:
                m = Chem.MolFromSmiles(str(k2smi[k]))
                sk = Chem.MolToInchiKey(te_canon.Canonicalize(m))[:14] if m is not None else k
            except Exception:
                sk = k
            scorer_key_of[k] = sk
    except Exception:
        for k, _ in selected:
            scorer_key_of[k] = k

    # Expand strip_keys via normalized_smiles / inchikey14 synonyms in train.parquet + tautomer scorer keys
    strip_smiles = set(tr_meta.loc[tr_meta['inchikey14'].isin(strip_keys), 'normalized_smiles'].dropna().unique())
    strip_keys_full = strip_keys | set(tr_meta.loc[tr_meta['normalized_smiles'].isin(strip_smiles), 'inchikey14'].unique())
    strip_keys_full |= {scorer_key_of[k] for k in strip_keys if k in scorer_key_of}
    del tr_meta

    k2mid = {k: f'v_{i:03d}' for i, (k, _) in enumerate(selected)}
    k2strat = dict(selected)
    k2smi = npe.drop_duplicates('inchikey14').set_index('inchikey14')['normalized_smiles'].to_dict()
    npe_full = pd.read_parquet(raw_train, filters=[('ingest_lib', '==', 'enveda-np-examples')])
    npe_full = npe_full[npe_full['inchikey14'].isin(set(k2mid))].copy().reset_index(drop=True)
    npe_full['molecule_id'] = npe_full['inchikey14'].map(k2mid)
    npe_full['spectrum_id'] = [f's_val_{i:05d}' for i in range(len(npe_full))]
    test_cols = [
        'molecule_id', 'spectrum_id', 'ms2_mzs', 'ms2_normalized_intensities',
        'base_peak_intensity', 'adduct', 'ionization_mode', 'instrument_type',
        'precursor_mz', 'collision_energy_orig', 'collision_energy_ev', 'collision_energy_orig_units'
    ]
    npe_full = npe_full.sort_values(['molecule_id', 'spectrum_id']).reset_index(drop=True)
    npe_full[test_cols].to_parquet(val_dir / 'test.parquet', index=False)

    sample_df = pd.DataFrame({'molecule_id': [f'v_{i:03d}' for i in range(len(selected))], 'smiles': ['C'] * len(selected)})
    sample_df.to_csv(val_dir / 'sample_submission.csv', index=False)

    gt = {}
    for k, strat in selected:
        sub_q = npe_full[npe_full['inchikey14'] == k]
        gt[k2mid[k]] = {
            'true_inchikey14': k,
            'true_scorer_key': scorer_key_of.get(k, k),
            'true_smiles': str(k2smi[k]),
            'mode_stratum': strat,
            'has_public_lib': bool(k in pub_keys),
            'n_spectra': int(len(sub_q)),
            'adducts': sorted(sub_q['adduct'].astype(str).unique().tolist()),
        }
    (ROOT / 'val_ground_truth.json').write_text(json.dumps(gt, indent=2))
    (ROOT / 'val_stripped_keys.json').write_text(json.dumps(sorted(strip_keys_full)))

    # Stream-filter train.parquet directly in PyArrow to preserve nested array schemas with minimal RAM
    import pyarrow.compute as _pc
    pf = _pq.ParquetFile(raw_train)
    strip_arr = set(strip_keys_full)
    strip_pa = _pa.array(sorted(strip_arr), type=_pa.string())
    writer = None
    kept_rows = 0
    dropped_rows = 0
    try:
        for batch in pf.iter_batches(batch_size=100000):
            m_npe = _pc.equal(batch['ingest_lib'], 'enveda-np-examples')
            m_str = _pc.is_in(batch['inchikey14'], value_set=strip_pa)
            drop_mask = _pc.or_(m_npe, m_str)
            keep_batch = batch.filter(_pc.invert(drop_mask))
            dropped_rows += batch.num_rows - keep_batch.num_rows
            kept_rows += keep_batch.num_rows
            if writer is None:
                writer = _pq.ParquetWriter(val_dir / 'train.parquet', pf.schema_arrow, compression='snappy')
            if keep_batch.num_rows > 0:
                writer.write_batch(keep_batch)
    finally:
        if writer is not None:
            writer.close()
    print(f'[val-harness] Built val_comp: test_mols={len(selected)}, test_spec={len(npe_full)}, '
          f'train_kept={kept_rows:,}, train_dropped={dropped_rows:,} (stripped_keys={len(strip_arr)})', flush=True)

_val_dir = Path('/tmp/val_comp')
_build_val_comp(COMP, _val_dir)
COMP = _val_dir
os.environ['CASMI_TEST_PATH'] = str(COMP / 'test.parquet')
'''
    assert target in body, 'Missing COMP assert in Cell 3'
    body = body.replace(target, val_builder, 1)
    return wrap_b85(body, src)


def patch_cell7(src: str) -> str:
    body, was_wrapped = decode_cell(src)
    assert was_wrapped
    ns = {'MODULES': {}, 'MODULE_SHA256': {}}
    head, tail = body.split('\nFROZEN_SHA256 = ', 1)
    b64_line, rest = tail.split('\nprint(', 1)
    old_sha_line, b64_assign = b64_line.split('\n', 1)
    ns_b64 = {}
    exec(b64_assign, ns_b64)
    fnb = json.loads(base64.b64decode(ns_b64['FROZEN_B64']).decode('utf-8'))

    # 1. Override Frozen cell 4 locate_data_dir()
    c4 = ''.join(fnb['cells'][4]['source'])
    c4_t = '        Path("/kaggle/input/competitions/enveda-CASMI26-molecule-id-mass-spectra"),'
    c4_r = '        Path("/tmp/val_comp"),\n        Path("/kaggle/input/competitions/enveda-CASMI26-molecule-id-mass-spectra"),'
    assert c4_t in c4
    fnb['cells'][4]['source'] = [c4.replace(c4_t, c4_r, 1)]

    # 2. Override Frozen cell 26 COMP lookup & allow /tmp/val_comp in Frozen cell 28 preflight
    c26 = ''.join(fnb['cells'][26]['source'])
    c26_t = "COMP = os.path.dirname(find('test.parquet'))"
    c26_r = "COMP = '/tmp/val_comp'"
    assert c26_t in c26
    fnb['cells'][26]['source'] = [c26.replace(c26_t, c26_r, 1)]

    c28 = ''.join(fnb['cells'][28]['source'])
    c28_t = "assert comp in {f'/kaggle/input/{slug}', f'/kaggle/input/competitions/{slug}'}"
    c28_r = "assert comp in {os.path.realpath('/tmp/val_comp'), f'/kaggle/input/{slug}', f'/kaggle/input/competitions/{slug}'}"
    assert c28_t in c28
    fnb['cells'][28]['source'] = [c28.replace(c28_t, c28_r, 1)]

    new_frozen_bytes = json.dumps(fnb, separators=(',', ':')).encode('utf-8')
    new_frozen_sha = hashlib.sha256(new_frozen_bytes).hexdigest()
    new_frozen_b64 = base64.b64encode(new_frozen_bytes).decode('ascii')

    new_body = (
        head
        + f"\nFROZEN_SHA256 = '{new_frozen_sha}'\n"
        + f"FROZEN_B64 = '{new_frozen_b64}'\n"
        + "print(" + rest
    )
    return wrap_b85(new_body, src)


def patch_cell15(src: str) -> str:
    body, w = decode_cell(src)
    t = "    tp = sorted((p for p in glob.glob(inp + '/**/test.parquet', recursive=True)\n                 if 'sample_submission' not in p.replace('\\\\', '/').split('/')),\n                key=lambda p: ('mass-spectra' not in p.lower(), len(p)))"
    r = "    tp = [os.path.join(str(globals()['COMP']), 'test.parquet')] if 'COMP' in globals() else []"
    assert t in body
    body = body.replace(t, r, 1)
    return wrap_b85(body, src) if w else body


def patch_cell16(src: str) -> str:
    body, w = decode_cell(src)
    t = '''        test_files = sorted(
            (p for p in inp.rglob("test.parquet") if "sample_submission" not in p.as_posix().split("/")),
            key=lambda p: ("mass-spectra" not in str(p).lower(), len(str(p))),
        )
        train_files = sorted(
            (p for p in inp.rglob("train.parquet") if "sample_submission" not in p.as_posix().split("/")),
            key=lambda p: ("mass-spectra" not in str(p).lower(), len(str(p))),
        )'''
    r = '''        test_files = [Path(globals()['COMP']) / 'test.parquet']
        train_files = [Path(globals()['COMP']) / 'train.parquet']'''
    assert t in body
    body = body.replace(t, r, 1)
    return wrap_b85(body, src) if w else body


def patch_cell17(src: str) -> str:
    body, w = decode_cell(src)
    t = "    tp = sorted((p for p in glob.glob(inp_dir + '/**/test.parquet', recursive=True) if 'sample_submission' not in p.replace('\\\\', '/').split('/')), key=lambda p: ('mass-spectra' not in p.lower(), len(p)))"
    r = "    tp = [os.path.join(str(globals()['COMP']), 'test.parquet')] if 'COMP' in globals() else []"
    assert t in body
    body = body.replace(t, r, 1)
    return wrap_b85(body, src) if w else body


def patch_cell18(src: str) -> str:
    body, w = decode_cell(src)
    t1 = '''  test_paths = sorted(
      (p for p in glob.glob(inp + '/**/test.parquet', recursive=True) if _valid_inp(p)),
      key=lambda p: ('mass-spectra' not in p.lower(), len(p)),
  )'''
    r1 = "  test_paths = [os.path.join(str(globals()['COMP']), 'test.parquet')] if 'COMP' in globals() else []"
    assert t1 in body

    # Filter Source A and Source B against val_stripped_keys.json to prevent library leakage
    t2 = "      print(f'[apex-extlib] Loaded {len(refs)} reference spectra from Source A.')"
    r2 = '''      _strip_p = os.environ.get('VAL_STRIPPED_JSON', os.path.join(work, 'val_stripped_keys.json'))
      _strip_set = set(json.load(open(_strip_p))) if os.path.exists(_strip_p) else set()
      if _strip_set:
        _before_a = len(refs)
        refs = [r for r in refs if r[6] not in _strip_set]
        print(f'[apex-extlib] Val strip Source A: {_before_a} -> {len(refs)}')
      print(f'[apex-extlib] Loaded {len(refs)} reference spectra from Source A.')'''
    assert t2 in body

    t3 = "          adduct = '[M+H]+' if mode == 1 else '[M-H]-'"
    r3 = '''          adduct = '[M+H]+' if mode == 1 else '[M-H]-'
          _strip_b = globals().get('_VAL_STRIP_SET')
          if _strip_b is None:
            _sp_b = os.environ.get('VAL_STRIPPED_JSON', os.path.join(work, 'val_stripped_keys.json'))
            _strip_b = set(json.load(open(_sp_b))) if os.path.exists(_sp_b) else set()
            globals()['_VAL_STRIP_SET'] = _strip_b
          if _strip_b:
            _m_b = Chem.MolFromSmiles(str(row.smiles))
            _k_b = Chem.MolToInchiKey(_m_b)[:14] if _m_b is not None else ''
            if _k_b in _strip_b:
              continue'''
    assert t3 in body

    body = body.replace(t1, r1, 1).replace(t2, r2, 1).replace(t3, r3, 1)
    return wrap_b85(body, src) if w else body


def patch_cell24(src: str) -> str:
    body, w = decode_cell(src)
    t1 = '            train = sorted(Path(inp).rglob("train.parquet"), key=lambda p: ("mass-spectra" not in str(p).lower(), len(str(p))))[0]'
    r1 = "            train = Path(globals()['COMP']) / 'train.parquet'"
    t2 = '            _tr = sorted(INPUT.rglob("train.parquet"), key=lambda p: ("mass-spectra" not in str(p).lower(), len(str(p))))[0]'
    r2 = "            _tr = Path(globals()['COMP']) / 'train.parquet'"
    assert t1 in body and t2 in body
    body = body.replace(t1, r1, 1).replace(t2, r2, 1)
    return wrap_b85(body, src) if w else body


EVAL_CELL_SRC = r'''# ===== Validation Evaluation, Export & Cleanup (NEVER SUBMITTED) =====
import glob as _ev_glob
import importlib.util as _ev_ilu
import json as _ev_json
import os as _ev_os
import shutil as _ev_shutil
import tarfile as _ev_tar
import numpy as _ev_np
import pandas as _ev_pd
import torch as _ev_torch
from rdkit import Chem as _ev_Chem, RDLogger as _ev_RDLogger
from rdkit.Chem.MolStandardize import rdMolStandardize as _ev_MolStd

_ev_RDLogger.DisableLog('rdApp.*')
_ev_te = _ev_MolStd.TautomerEnumerator()
_ev_kcache = {}


def _ev_score_key(s):
    if s not in _ev_kcache:
        try:
            m = _ev_Chem.MolFromSmiles(str(s)) if s else None
            _ev_kcache[s] = _ev_Chem.MolToInchiKey(_ev_te.Canonicalize(m))[:14] if m is not None else None
        except Exception:
            _ev_kcache[s] = None
    return _ev_kcache[s]


def _ev_eval_csv(csv_path, gt, weak_set, blind_set):
    if not _ev_os.path.isfile(csv_path):
        return None
    df = _ev_pd.read_csv(csv_path, dtype=str, keep_default_na=False)
    rows = []
    for mid, sstr in zip(df['molecule_id'], df['smiles']):
        g = gt.get(str(mid))
        if not g:
            continue
        tkeys = {g['true_scorer_key'], g['true_inchikey14']}
        cands = [t.strip() for t in str(sstr).split(';') if t.strip()][:25]
        rr, top1, top5, hit25 = 0.0, 0.0, 0.0, 0.0
        for r_idx, smi in enumerate(cands, 1):
            if _ev_score_key(smi) in tkeys:
                rr = 1.0 / r_idx
                top1 = float(r_idx == 1)
                top5 = float(r_idx <= 5)
                hit25 = 1.0
                break
        rows.append({
            'mid': str(mid), 'rr': rr, 'top1': top1, 'top5': top5, 'hit25': hit25,
            'stratum': g['mode_stratum'], 'pub': bool(g['has_public_lib']),
            'weak': bool(str(mid) in weak_set), 'blind': bool(str(mid) in blind_set),
        })
    rdf = _ev_pd.DataFrame(rows)
    def _agg(sub):
        if len(sub) == 0:
            return {'n': 0, 'mrr25': None, 'top1': None, 'hit25': None}
        return {
            'n': int(len(sub)),
            'mrr25': round(float(sub['rr'].mean()), 5),
            'top1': round(float(sub['top1'].mean()), 5),
            'top5': round(float(sub['top5'].mean()), 5),
            'hit25': round(float(sub['hit25'].mean()), 5),
        }
    return {
        'all': _agg(rdf),
        'weak': _agg(rdf[rdf['weak']]),
        'notrestpos': _agg(rdf[~rdf['weak']]),
        'has_pub_lib': _agg(rdf[rdf['pub']]),
        'no_lib_all': _agg(rdf[~rdf['pub']]),
        'no_lib_pos': _agg(rdf[(~rdf['pub']) & (rdf['stratum'] == 'pos_only')]),
        'no_lib_dual': _agg(rdf[(~rdf['pub']) & (rdf['stratum'] == 'dual_mode')]),
        'no_lib_neg': _agg(rdf[(~rdf['pub']) & (rdf['stratum'] == 'neg_only')]),
        'ice_blind': _agg(rdf[rdf['blind']]),
        'ice_covered': _agg(rdf[~rdf['blind']]),
    }


_gt = _ev_json.loads((ROOT / 'val_ground_truth.json').read_text())
_weak_set = _weak_group(str(ROOT)) if '_weak_group' in globals() else set()
_S = globals().get('_C2_E160_STATE') or {}
_ice_out = _S.get('_ice_out') or {}
_gl_out = _S.get('_gl_out') or {}
_blind_set = {
    str(mid) for mid in _gt
    if not any(v is not None for v in (_ice_out.get(mid) or {}).values())
    and not any(v is not None for v in (_gl_out.get(mid) or {}).values())
}

_stage_files = [
    ('baseline0465', 'submission_baseline0465.csv'),
    ('pre_n1c', 'submission_pre_n1c.csv'),
    ('pre_dualsync', 'submission_pre_dualsync.csv'),
    ('pre_apex_extlib', 'submission_pre_apex_extlib.csv'),
    ('before_vt', 'submission_before_vt.csv'),
    ('before_agree', 'submission_before_agree.csv'),
    ('pre_overlay', 'submission_pre_overlay.csv'),
    ('pre_an2', 'submission_pre_an2.csv'),
    ('pre_strat', 'submission_pre_strat.csv'),
    ('final_0531', 'submission.csv'),
]
_report = {'weak_count': len(_weak_set), 'blind_count': len(_blind_set), 'stages': {}}
for _sname, _fname in _stage_files:
    _res = _ev_eval_csv(str(ROOT / _fname), _gt, _weak_set, _blind_set)
    if _res is not None:
        _report['stages'][_sname] = _res
        print(f"[val-eval] {_sname:16s} | ALL={_res['all']} | weak={_res['weak']['mrr25']} | "
              f"notrest={_res['notrestpos']['mrr25']} | blind={_res['ice_blind']['mrr25']}", flush=True)

(ROOT / 'val_report.json').write_text(_ev_json.dumps(_report, indent=2))

# Save serialized _C2_E160_STATE (V10, V9, CP, V11, ICE, GL) for offline replay
_e160_dump = {}
for _k in ('_v10_out', '_v9_out', '_cp_out', '_v11_out', '_ice_out', '_gl_out'):
    _d = _S.get(_k) or {}
    _e160_dump[_k] = {str(m): {str(s): (None if v is None or not _ev_np.isfinite(float(v)) else float(v))
                               for s, v in inner.items()} for m, inner in _d.items()}
_e160_dump['_weak_ids'] = sorted(_weak_set)
_e160_dump['_blind_ids'] = sorted(_blind_set)
(ROOT / 'val_e160_state.json').write_text(_ev_json.dumps(_e160_dump))

# Passive READ-ONLY Sovereign Scorer V2.4+V2.5 scoring on final top-25 + VT lists
_v2_hits = sorted(_ev_glob.glob('/kaggle/input/**/casmi26-sovereign-scorer-v2/**/v2_score.py', recursive=True), key=len)
_v2_scores_dump = {}
if _v2_hits:
    try:
        _v2_dir = _ev_os.path.dirname(_v2_hits[0])
        _sp_f = _ev_ilu.spec_from_file_location('_val_v2_feat', _ev_os.path.join(_v2_dir, 'features.py'))
        _v2f = _ev_ilu.module_from_spec(_sp_f); _sp_f.loader.exec_module(_v2f)
        _sp_s = _ev_ilu.spec_from_file_location('_val_v2_score', _v2_hits[0])
        _v2s = _ev_ilu.module_from_spec(_sp_s); _sp_s.loader.exec_module(_v2s)
        _dev = 'cuda' if _ev_torch.cuda.is_available() else 'cpu'
        _v2_net, _, _v2_cfg = _v2s.load_v2_model(_v2_dir, 'final_model.pt', _dev)
        _te_df = _ev_pd.read_parquet(str(COMP / 'test.parquet'))
        _sub_df = _ev_pd.read_csv(str(ROOT / 'submission.csv'), dtype=str, keep_default_na=False)
        _vt_lists = _ev_json.loads((ROOT / 'vt_lists.json').read_text()) if (ROOT / 'vt_lists.json').is_file() else {}
        _mcache = {}
        with _ev_torch.no_grad():
            for _mid, _sstr in zip(_sub_df['molecule_id'], _sub_df['smiles']):
                _mid = str(_mid)
                _cand_set = [t.strip() for t in str(_sstr).split(';') if t.strip()][:25]
                if _mid in _vt_lists and (_vt_lists[_mid].get('smiles') or []):
                    for _vs in _vt_lists[_mid]['smiles'][:40]:
                        if _vs and _vs not in _cand_set:
                            _cand_set.append(_vs)
                _sub_q = _te_df[_te_df['molecule_id'].astype(str) == _mid]
                _recs = []
                for _mp in (3, 1):
                    _recs = []
                    for _r in _sub_q.itertuples():
                        try:
                            _pk, _npk = _v2f.peaks(_r.ms2_mzs, _r.ms2_normalized_intensities, _r.precursor_mz, 96, min_peaks=_mp)
                            if _pk is None or _npk < _mp:
                                continue
                            _mt, _ai = _v2f.metadata(_r.precursor_mz, _r.adduct, _r.ionization_mode, _r.collision_energy_ev)
                            _recs.append((_pk, _npk, _mt, _ai))
                        except Exception:
                            continue
                    if _recs:
                        break
                if not _recs or not _cand_set:
                    continue
                _recs = _recs[:64]
                _mf, _ok_smi = [], []
                for _smi in _cand_set:
                    if _smi not in _mcache:
                        try:
                            _mcache[_smi] = _v2f.molecule_features(_smi)
                        except Exception:
                            _mcache[_smi] = None
                    if _mcache[_smi] is not None:
                        _mf.append(_mcache[_smi]); _ok_smi.append(_smi)
                if not _mf:
                    continue
                _F = _ev_torch.as_tensor(_ev_np.stack(_mf), device=_dev, dtype=_ev_torch.float32)
                _T = [_ev_torch.as_tensor(_ev_np.array([r[j] for r in _recs]), device=_dev) for j in range(4)]
                _z, _p = _v2_net.encode_spectra(_T[0].float(), _T[1].long(), _T[2].float(), _T[3].long())
                _z, _p = _z.mean(0), _p.mean(0)
                _sc = ((_v2_net.encode_molecules(_F) @ _z) / _v2_cfg['temperature'] +
                       _v2_cfg['fp_score_weight'] * (_F[:, :_v2_cfg['fp2_bits']] @ _p) / _v2_cfg['fp2_bits']).cpu().numpy()
                _v2_scores_dump[_mid] = {_smi: float(_val) for _smi, _val in zip(_ok_smi, _sc)}
        (ROOT / 'val_v2_scores.json').write_text(_ev_json.dumps(_v2_scores_dump))
        print(f'[val-eval] Cached passive V2.4+V2.5 scores for {len(_v2_scores_dump)}/{len(_sub_df)} mols', flush=True)
    except Exception as _exc:
        print('[val-eval] V2 cache failed:', repr(_exc), flush=True)

# Clean large temporary validation train.parquet BEFORE archiving/exiting
_val_tr = COMP / 'train.parquet'
if _val_tr.is_file():
    _val_tr.unlink()
    print('[val-eval] Removed temporary /tmp/val_comp/train.parquet', flush=True)

_keep_files = [
    'val_ground_truth.json', 'val_stripped_keys.json', 'val_report.json',
    'val_e160_state.json', 'val_v2_scores.json', 'vt_lists.json',
    'analog_cands.json', 'c2a_real_audit.json', 'frozen_candidate_evidence.parquet',
    'submission.csv', 'submission_baseline0465.csv', 'submission_pre_n1c.csv',
    'submission_pre_dualsync.csv', 'submission_pre_apex_extlib.csv',
    'submission_before_vt.csv', 'submission_before_agree.csv',
    'submission_pre_overlay.csv', 'submission_pre_an2.csv', 'submission_pre_strat.csv',
]
with _ev_tar.open(ROOT / 'val_bundle.tar.gz', 'w:gz') as _tf:
    for _fn in _keep_files:
        _fp = ROOT / _fn
        if _fp.is_file():
            _tf.add(_fp, arcname=_fn)
print(f"[val-eval] Packed val_bundle.tar.gz ({(ROOT / 'val_bundle.tar.gz').stat().st_size / 1e6:.2f} MB)", flush=True)
'''


def main():
    if DST_DIR.exists():
        shutil.rmtree(DST_DIR)
    DST_DIR.mkdir(parents=True, exist_ok=True)

    nb = json.loads((SRC_DIR / 'casmi26-0531-anchor.ipynb').read_text(encoding='utf-8'))

    nb['cells'][3]['source'] = [patch_cell3(''.join(nb['cells'][3]['source']))]
    nb['cells'][7]['source'] = [patch_cell7(''.join(nb['cells'][7]['source']))]
    nb['cells'][15]['source'] = [patch_cell15(''.join(nb['cells'][15]['source']))]
    nb['cells'][16]['source'] = [patch_cell16(''.join(nb['cells'][16]['source']))]
    nb['cells'][17]['source'] = [patch_cell17(''.join(nb['cells'][17]['source']))]
    nb['cells'][18]['source'] = [patch_cell18(''.join(nb['cells'][18]['source']))]
    nb['cells'][24]['source'] = [patch_cell24(''.join(nb['cells'][24]['source']))]

    # Append Cell 43: offline evaluation + archive export (never submitted)
    nb['cells'].append({
        'cell_type': 'code',
        'execution_count': None,
        'id': 'val_eval_export',
        'metadata': {},
        'outputs': [],
        'source': [EVAL_CELL_SRC],
    })

    for i, c in enumerate(nb['cells']):
        if c['cell_type'] == 'code':
            ast.parse(''.join(c['source']))

    (DST_DIR / 'casmi26-0531-val-harness.ipynb').write_text(json.dumps(nb, indent=1, ensure_ascii=False), encoding='utf-8')

    meta = json.loads((SRC_DIR / 'kernel-metadata.json').read_text(encoding='utf-8'))
    meta['id'] = 'naghulpranavks/casmi26-0531-val-harness'
    meta['title'] = 'CASMI26 0531 Val Harness'
    meta['code_file'] = 'casmi26-0531-val-harness.ipynb'
    if 'naghulpranavks/casmi26-sovereign-scorer-v2' not in meta['dataset_sources']:
        meta['dataset_sources'].append('naghulpranavks/casmi26-sovereign-scorer-v2')
    (DST_DIR / 'kernel-metadata.json').write_text(json.dumps(meta, indent=2), encoding='utf-8')

    (DST_DIR / 'README.md').write_text(
        "# CASMI26 0.531 End-to-End Labeled Validation Harness (`naghulpranavks/casmi26-0531-val-harness`)\n\n"
        "Commit-only validation benchmark (NEVER submitted to competition scoring). Replays the full 0.531 pipeline "
        "on 200 labeled `enveda-np-examples` molecules (`102` pos-only, `80` dual-mode, `18` neg-only; `150` stripped "
        "from `train.parquet` & ExtLib, `50` retaining public non-Enveda spectra), evaluates every stage against ground "
        "truth (`val_report.json`), and exports `val_bundle.tar.gz` for local offline ablation replay.\n",
        encoding='utf-8',
    )
    print(f"Staged {DST_DIR} cleanly | cells={len(nb['cells'])} | nb_bytes={(DST_DIR / 'casmi26-0531-val-harness.ipynb').stat().st_size:,}")


if __name__ == '__main__':
    main()
