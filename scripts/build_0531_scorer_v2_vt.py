"""Stage dist/casmi26_0531_scorer_v2_vt/ locally from casmi26-0531-anchor.

Isolated variable: appends Sovereign Scorer V2.2 (naghulpranavks/casmi26-sovereign-scorer-v2)
as a 4th neural reranker in Cell 34 (VT virtual natural-product tier, w=0.25) with
per-molecule and run-level fail-closed fallback to the 3 original VT scorers.
Does NOT push or upload anything to Kaggle.
"""
import ast
import base64
import hashlib
import json
import lzma
import shutil
from pathlib import Path

SRC_DIR = Path('dist/casmi26_0531_anchor')
DST_DIR = Path('dist/casmi26_0531_scorer_v2_vt')


def patch_vt_runner(vr: str) -> str:
    # 1. Pop V2_SCORER from CFG
    t1 = "    NEURAL = CFG.pop('NEURAL', None) or []; NEURAL_K = int(CFG.pop('NEURAL_K', 40))"
    r1 = (
        "    NEURAL = CFG.pop('NEURAL', None) or []; NEURAL_K = int(CFG.pop('NEURAL_K', 40))\n"
        "    V2_SCORER = CFG.pop('V2_SCORER', None)"
    )
    assert t1 in vr, 'Missing NEURAL pop in vt_runner.py'
    vr = vr.replace(t1, r1, 1)

    # 2. Load V2 features module before grouping test molecules
    t2 = "    tasks, extra, KREC = [], {}, {}"
    r2 = (
        "    tasks, extra, KREC, V2REC = [], {}, {}, {}\n"
        "    v2_feat_mod = None\n"
        "    if NEURAL and V2_SCORER:\n"
        "        try:\n"
        "            import importlib.util as _ilu\n"
        "            _v2_dir = os.path.dirname(V2_SCORER[0])\n"
        "            _sp = _ilu.spec_from_file_location('_vt_v2_feat', os.path.join(_v2_dir, 'features.py'))\n"
        "            v2_feat_mod = _ilu.module_from_spec(_sp); _sp.loader.exec_module(v2_feat_mod)\n"
        "        except Exception:\n"
        "            import traceback; traceback.print_exc()\n"
        "            if MAXM:\n"
        "                raise\n"
        "            v2_feat_mod = None; V2_SCORER = None"
    )
    assert t2 in vr, 'Missing KREC init in vt_runner.py'
    vr = vr.replace(t2, r2, 1)

    # 3. Collect V2REC spectra per molecule (min_peaks 3 -> 1 fallback, matching v2_score.py)
    t3 = "            KREC[str(mid)] = recs[:64]"
    r3 = (
        "            KREC[str(mid)] = recs[:64]\n"
        "            if v2_feat_mod is not None:\n"
        "                v2_recs = []\n"
        "                for _mp in (3, 1):\n"
        "                    v2_recs = []\n"
        "                    for r in sub.itertuples():\n"
        "                        try:\n"
        "                            _pk, _npk = v2_feat_mod.peaks(r.ms2_mzs, r.ms2_normalized_intensities, r.precursor_mz, 96, min_peaks=_mp)\n"
        "                            if _pk is None or _npk < _mp:\n"
        "                                continue\n"
        "                            _mt, _ai = v2_feat_mod.metadata(r.precursor_mz, r.adduct, r.ionization_mode, r.collision_energy_ev)\n"
        "                            v2_recs.append((_pk, _npk, _mt, _ai))\n"
        "                        except Exception:\n"
        "                            continue\n"
        "                    if v2_recs:\n"
        "                        break\n"
        "                V2REC[str(mid)] = v2_recs[:64]"
    )
    assert t3 in vr, 'Missing KREC fill in vt_runner.py'
    vr = vr.replace(t3, r3, 1)

    # 4. Load V2.2 model checkpoint
    t4 = "                nets.append((net, kc, float(w)))"
    r4 = (
        "                nets.append((net, kc, float(w)))\n"
        "            v2_net = v2_cfg = v2_dev = None\n"
        "            v2_mcache = {}\n"
        "            v2_used_mols = 0\n"
        "            if V2_SCORER and v2_feat_mod is not None:\n"
        "                try:\n"
        "                    import importlib.util as _ilu\n"
        "                    _v2_dir = os.path.dirname(V2_SCORER[0])\n"
        "                    _sp2 = _ilu.spec_from_file_location('_vt_v2_score', V2_SCORER[0])\n"
        "                    _v2_mod = _ilu.module_from_spec(_sp2); _sp2.loader.exec_module(_v2_mod)\n"
        "                    v2_dev = 'cuda' if torch.cuda.is_available() else 'cpu'\n"
        "                    try:\n"
        "                        v2_net, _, v2_cfg = _v2_mod.load_v2_model(_v2_dir, 'final_model.pt', v2_dev)\n"
        "                    except Exception:\n"
        "                        v2_dev = 'cpu'\n"
        "                        v2_net, _, v2_cfg = _v2_mod.load_v2_model(_v2_dir, 'final_model.pt', v2_dev)\n"
        "                except Exception:\n"
        "                    import traceback; traceback.print_exc()\n"
        "                    if MAXM:\n"
        "                        raise\n"
        "                    v2_net = None; print('VT V2 SCORER LOAD FAILED: keeping 3 original VT scorers', flush=True)"
    )
    assert t4 in vr, 'Missing nets append in vt_runner.py'
    vr = vr.replace(t4, r4, 1)

    # 5. Score candidates with V2.2 inside NEURAL rerank loop
    t5 = "                    first = d['smiles'][0]; wts = [w for _, _, w in nets]"
    r5 = (
        "                    first = d['smiles'][0]; wts = [w for _, _, w in nets]\n"
        "                    if v2_net is not None:\n"
        "                        _v2r = V2REC.get(m) or []\n"
        "                        if _v2r:\n"
        "                            try:\n"
        "                                _kn = min(NEURAL_K, len(d['smiles']), len(okm))\n"
        "                                _mf_list, _valid_ix = [], []\n"
        "                                for _idx, _smi in enumerate(d['smiles'][:_kn]):\n"
        "                                    if not okm[_idx]:\n"
        "                                        continue\n"
        "                                    if _smi not in v2_mcache:\n"
        "                                        try:\n"
        "                                            v2_mcache[_smi] = v2_feat_mod.molecule_features(_smi)\n"
        "                                        except Exception:\n"
        "                                            v2_mcache[_smi] = None\n"
        "                                    if v2_mcache[_smi] is not None:\n"
        "                                        _mf_list.append(v2_mcache[_smi]); _valid_ix.append(_idx)\n"
        "                                if len(_valid_ix) >= 2:\n"
        "                                    _F2 = torch.as_tensor(np.stack(_mf_list), device=v2_dev, dtype=torch.float32)\n"
        "                                    _T2 = [torch.as_tensor(np.array([r[j] for r in _v2r]), device=v2_dev) for j in range(4)]\n"
        "                                    _z2, _p2 = v2_net.encode_spectra(_T2[0].float(), _T2[1].long(), _T2[2].float(), _T2[3].long())\n"
        "                                    _z2, _p2 = _z2.mean(0), _p2.mean(0)\n"
        "                                    _sc_v = ((v2_net.encode_molecules(_F2) @ _z2) / v2_cfg['temperature'] + v2_cfg['fp_score_weight'] * (_F2[:, :v2_cfg['fp2_bits']] @ _p2) / v2_cfg['fp2_bits']).cpu().numpy().astype(np.float64)\n"
        "                                    _sc2 = np.full(len(okm), np.nan, dtype=np.float64)\n"
        "                                    for _p_i, _orig_i in enumerate(_valid_ix):\n"
        "                                        _sc2[_orig_i] = _sc_v[_p_i]\n"
        "                                    if np.isfinite(_sc2[_valid_ix]).all():\n"
        "                                        scores.append(_sc2); wts.append(float(V2_SCORER[1]))\n"
        "                                        v2_used_mols += 1\n"
        "                            except Exception:\n"
        "                                import traceback; traceback.print_exc()\n"
        "                                if MAXM:\n"
        "                                    raise"
    )
    assert t5 in vr, 'Missing wts line in vt_runner.py'
    vr = vr.replace(t5, r5, 1)

    t6 = "print(f'neural rerank {nre}/{len(res)} molecules, top-1 changed {top_moved}, {len(nets)} scorers, {time.time()-tn:.0f}s on {dev}', flush=True)"
    r6 = "print(f'neural rerank {nre}/{len(res)} molecules, top-1 changed {top_moved}, {len(nets)} scorers (V2 on {v2_used_mols}), {time.time()-tn:.0f}s on {dev}', flush=True)"
    assert t6 in vr, 'Missing neural rerank print in vt_runner.py'
    vr = vr.replace(t6, r6, 1)

    ast.parse(vr)
    return vr


def patch_cell34(cell_src: str) -> str:
    q = "'"
    b85 = cell_src.split(f"b85decode({q}")[1].split(q)[0]
    body = lzma.decompress(base64.b85decode(b85)).decode('utf-8')

    # Add V2_SCORER to VT_CFG
    cfg_t = "'W_TF': 0, 'W_NP': 0, 'W_LP': 0.25"
    cfg_r = "'V2_SCORER': ['casmi26-sovereign-scorer-v2/**/v2_score.py', 0.25], 'W_TF': 0, 'W_NP': 0, 'W_LP': 0.25"
    assert cfg_t in body, 'Missing W_TF in VT_CFG'
    body = body.replace(cfg_t, cfg_r, 1)

    # Resolve V2_SCORER path in _vt_overlay
    res_t = "        print('[vt] scorers', cfg['NEURAL'], flush=True)"
    res_r = (
        "        print('[vt] scorers', cfg['NEURAL'], flush=True)\n"
        "    if cfg.get('V2_SCORER'):\n"
        "        _v2p, _v2w = cfg['V2_SCORER']\n"
        "        try:\n"
        "            cfg['V2_SCORER'] = [_v2p if os.path.isabs(_v2p) else _vt_find(_v2p), float(_v2w)]\n"
        "            print('[vt] v2 scorer', cfg['V2_SCORER'], flush=True)\n"
        "        except FileNotFoundError:\n"
        "            if not is_rerun:\n"
        "                raise\n"
        "            cfg.pop('V2_SCORER', None)"
    )
    assert res_t in body, 'Missing NEURAL resolver in Cell 34'
    body = body.replace(res_t, res_r, 1)

    # Decode and patch vt_runner.py inside _VT_FILES
    ns = {}
    exec(body.split('def _vt_find')[0], ns)
    orig_b64 = ns['_VT_FILES']['vt_runner.py']
    vr_orig = base64.b64decode(orig_b64).decode('utf-8')
    vr_new = patch_vt_runner(vr_orig)
    new_b64 = base64.b64encode(vr_new.encode('utf-8')).decode('ascii')
    assert orig_b64 in body
    body = body.replace(orig_b64, new_b64, 1)

    ast.parse(body)
    body_bytes = body.encode('utf-8')
    new_sha = hashlib.sha256(body_bytes).hexdigest()
    new_b85 = base64.b85encode(lzma.compress(body_bytes)).decode('ascii')

    wrapped = (
        "# Upstream V66AG code cell 31 (with Sovereign Scorer V2.2 in VT_CFG['V2_SCORER']).\n"
        "import base64 as _v66ag_b64, lzma as _v66ag_lz, hashlib as _v66ag_hash\n"
        f"_v66ag_body = _v66ag_lz.decompress(_v66ag_b64.b85decode('{new_b85}'))\n"
        f"assert _v66ag_hash.sha256(_v66ag_body).hexdigest() == '{new_sha}'\n"
        "exec(compile(_v66ag_body, 'v66ag_source_cell_31', 'exec'), globals())\n"
    )
    ast.parse(wrapped)
    return wrapped


def main():
    if DST_DIR.exists():
        shutil.rmtree(DST_DIR)
    DST_DIR.mkdir(parents=True, exist_ok=True)

    nb = json.loads((SRC_DIR / 'casmi26-0531-anchor.ipynb').read_text(encoding='utf-8'))
    nb_orig = json.loads((SRC_DIR / 'casmi26-0531-anchor.ipynb').read_text(encoding='utf-8'))

    nb['cells'][34]['source'] = [patch_cell34(''.join(nb['cells'][34]['source']))]
    for i, c in enumerate(nb['cells']):
        if c['cell_type'] == 'code':
            ast.parse(''.join(c['source']))

    changed = [i for i, (a, b) in enumerate(zip(nb_orig['cells'], nb['cells'])) if a['source'] != b['source']]
    assert changed == [34], f'Expected only cell 34 changed, got {changed}'

    (DST_DIR / 'casmi26-0531-scorer-v2-vt.ipynb').write_text(json.dumps(nb, indent=1, ensure_ascii=False), encoding='utf-8')

    meta = json.loads((SRC_DIR / 'kernel-metadata.json').read_text(encoding='utf-8'))
    meta['id'] = 'naghulpranavks/casmi26-0531-scorer-v2-vt'
    meta['title'] = 'CASMI26 0531 Scorer V2 VT'
    meta['code_file'] = 'casmi26-0531-scorer-v2-vt.ipynb'
    if 'naghulpranavks/casmi26-sovereign-scorer-v2' not in meta['dataset_sources']:
        meta['dataset_sources'].append('naghulpranavks/casmi26-sovereign-scorer-v2')
    (DST_DIR / 'kernel-metadata.json').write_text(json.dumps(meta, indent=2), encoding='utf-8')

    (DST_DIR / 'README.md').write_text(
        "# CASMI26 0.531 + Sovereign Scorer V2.2 in Cell 34 (`naghulpranavks/casmi26-0531-scorer-v2-vt`)\n\n"
        "**Base:** `casmi26-0531-anchor` (`0.531` public stack)\n"
        "**Isolated Variable:** Appends `Sovereign Scorer V2.2` (`naghulpranavks/casmi26-sovereign-scorer-v2`, `w=0.25`) "
        "to Cell 34 (`VT` virtual natural-product tier `neural_rerank` over the top `40` novel derivatives per molecule), "
        "with per-molecule and run-level fail-closed fallback to the 3 original VT scorers.\n",
        encoding='utf-8',
    )
    print(f'Staged {DST_DIR} cleanly | changed_cells={changed} | nb_bytes={(DST_DIR / "casmi26-0531-scorer-v2-vt.ipynb").stat().st_size:,}')


if __name__ == '__main__':
    main()
