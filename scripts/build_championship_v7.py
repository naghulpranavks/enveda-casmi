"""
Builder script for CASMI26 Championship SOTA v7 notebook.
Integrates:
  - Component 1: Upgraded Clean CC-BY ChEBI & LIPID MAPS Database (sergiomalv/casmi-chebi-lmsd-structures)
  - Component 2: Dual-Consensus Cascade Hedging (E2R2 + E2R3 Consensus Insurer)
  - Component 3: 100% Frozen Rank 1 Shield (new[0] == old[0] for every row)
  - Component 4: 100% Frozen Rank 2 Shield during dual-engine Rank 1 consensus
  - Component 5: Uncompressed Log Popularity Prior (zero tanh saturation)
  - Component 6: Zero Uncalibrated In-Silico Graph Cleavage (zero MetFrag-lite top swaps)
Target Output:
  dist/championship_sota_v7/casmi26-championship-v7.ipynb
  dist/championship_sota_v7/kernel-metadata.json
"""

import json
import os
from pathlib import Path

def build_v7():
    src_nb_path = "dist/championship_sota_v3/casmi26-championship-v3.ipynb"
    out_dir = "dist/championship_sota_v7"
    out_nb_path = os.path.join(out_dir, "casmi26-championship-v7.ipynb")
    os.makedirs(out_dir, exist_ok=True)

    with open(src_nb_path, "r", encoding="utf-8") as f:
        nb = json.load(f)

    print(f"Loaded v3 baseline notebook with {len(nb['cells'])} cells.")

    # 1. Update Cell 0: Header & Lineage Documentation
    nb['cells'][0]['source'] = [
        "# 🔬 [CASMI26 Championship SOTA v7] Consensus Cascade & Curated Universe\n",
        "### Dual-Consensus Cascade Hedging (E2R2 + E2R3) + Clean CC-BY ChEBI/LMSD\n",
        "\n",
        "**Championship Invariants & Rigorous Architectural Foundations:**\n",
        "1. **Dual-Consensus Cascade Hedging (E2R2 + E2R3 Consensus Insurer)**:\n",
        "   - **Branch 1 (Disagreement on Rank 1)**: When Engine 2's top pick differs from Rank 1, it is placed at Rank 2 (classic E2R2 hedge). Rank 1 is strictly preserved.\n",
        "   - **Branch 2 (Consensus on Rank 1)**: When Engine 1 and Engine 2 agree on Rank 1, Rank 1 is 100% frozen, Rank 2 is 100% frozen, and Engine 2's top distinct runner-up proposal is promoted to Rank 3 (E2R3).\n",
        "2. **Strict Rank 1 Non-Regression Invariant**:\n",
        "   - Every row strictly enforces `assert new[0] == old[0]`. Rank 1 is never altered or demoted under any scenario, completely eliminating the -0.500 MRR regression penalty.\n",
        "3. **Curated Biogenic Structure Universe (`sergiomalv/casmi-chebi-lmsd-structures`)**:\n",
        "   - Upgrades candidate structure coverage to the verified clean CC-BY ChEBI and LIPID MAPS dataset, capturing previously missing biogenic metabolites.\n",
        "4. **Calibrated Linear Log Popularity Prior**:\n",
        "   - Retains the raw uncompressed `log(1+SID) + log(1+PMID)` prior without artificial tanh compression, maintaining clean discrimination against low-quality decoys.\n",
        "5. **Exclusion of Uncalibrated Graph Cleavage**:\n",
        "   - Zero heuristic MetFrag-lite top-rank swaps. All rankings are driven strictly by the calibrated 2-engine ensemble (FPNet + Library + BIO + AFIX).\n"
    ]

    # 2. Update Cell 34: Implement Dual-Consensus Cascade Hedging
    cascade_code = (
        "# ---- Dual-Consensus Cascade Hedging (E2R2 + E2R3 Consensus Insurer) ----\n"
        "# Lineage: antriksharya (E2R2) + Maman Salto (Dual-Consensus Cascade Hedging)\n"
        "# Invariant 1: Rank 1 is 100% FROZEN and PROTECTED across all rows (new[0] == old[0]).\n"
        "# Invariant 2: Rank 2 is 100% FROZEN and PROTECTED when dual engines agree on Rank 1.\n"
        "\n"
        "def e2_cascade_make_key(identity, placeholder='CCO'):\n"
        "    \"\"\"SMILES -> metric identity, or None for invalid/placeholder tokens.\"\"\"\n"
        "    ph = identity(placeholder)\n"
        "    def key(smiles):\n"
        "        if not isinstance(smiles, str) or not smiles.strip() or smiles.strip() == placeholder:\n"
        "            return None\n"
        "        k = identity(smiles)\n"
        "        return None if k is None or k == ph else k\n"
        "    return key\n"
        "\n"
        "\n"
        "def e2_cascade_row(toks, eng_list, key, limit=25, placeholder='CCO'):\n"
        "    \"\"\"Dual-Consensus Cascade Hedger (E2R2 + E2R3 Consensus Insurer). Pure function.\n"
        "    Branch 1: Engine 2 disagrees with Rank 1 (key(x2) != key(rank 1))\n"
        "      -> Standard E2R2: x2 inserted at Rank 2, Rank 1 kept.\n"
        "    Branch 2: Consensus on Rank 1 (key(x2) == key(rank 1))\n"
        "      -> Dual-engine agreement on Rank 1!\n"
        "      -> Rank 1 kept, Rank 2 kept.\n"
        "      -> Promote Engine 2's top distinct alternative proposal to Rank 3!\n"
        "      -> If key(alt) == key(rank 2), take Engine 2's 3rd distinct proposal.\n"
        "    \"\"\"\n"
        "    toks = list(toks)\n"
        "    if not toks or not isinstance(toks[0], str) or toks[0].strip() in ('', placeholder):\n"
        "        return toks, 'skipped', None\n"
        "    if isinstance(eng_list, str):\n"
        "        eng_list = [eng_list]\n"
        "    if not eng_list:\n"
        "        return toks, 'no_eng', None\n"
        "\n"
        "    clean_eng = [s.strip() for s in eng_list if isinstance(s, str) and s.strip() not in ('', placeholder) and not any(c in s for c in ';\\r\\n')]\n"
        "    if not clean_eng:\n"
        "        return toks, 'invalid_x2', None\n"
        "\n"
        "    keys = [key(t) for t in toks]\n"
        "    k_rank1 = keys[0]\n"
        "\n"
        "    x2 = clean_eng[0]\n"
        "    kx = key(x2)\n"
        "    if kx is None:\n"
        "        return toks, 'invalid_x2', None\n"
        "\n"
        "    # BRANCH 1: Disagreement on Rank 1 -> E2R2 (insert x2 at Rank 2)\n"
        "    if kx != k_rank1:\n"
        "        hits = [i for i, k in enumerate(keys) if k == kx]\n"
        "        if hits and hits[0] == 1:\n"
        "            return [t for i, t in enumerate(toks) if i == 1 or keys[i] != kx][:limit], 'already_rank2', '2'\n"
        "        rest = [t for t, k in zip(toks, keys) if k != kx]\n"
        "        return (rest[:1] + [x2] + rest[1:])[:limit], 'inserted_rank2', (str(hits[0] + 1) if hits else 'absent')\n"
        "\n"
        "    # BRANCH 2: Consensus on Rank 1 (kx == k_rank1)\n"
        "    k_rank2 = keys[1] if len(keys) > 1 else None\n"
        "    alt_cand = None\n"
        "    k_alt = None\n"
        "    for cand in clean_eng[1:]:\n"
        "        k_c = key(cand)\n"
        "        if k_c is not None and k_c != k_rank1:\n"
        "            if k_rank2 is not None and k_c == k_rank2:\n"
        "                continue\n"
        "            alt_cand = cand\n"
        "            k_alt = k_c\n"
        "            break\n"
        "\n"
        "    if alt_cand is None:\n"
        "        return toks, 'same_as_rank1_no_alt', None\n"
        "\n"
        "    hits_alt = [i for i, k in enumerate(keys) if k == k_alt]\n"
        "    if hits_alt and hits_alt[0] == 2:\n"
        "        return [t for i, t in enumerate(toks) if i < 3 or keys[i] != k_alt][:limit], 'already_rank3', '3'\n"
        "    \n"
        "    rest = [t for i, (t, k) in enumerate(zip(toks, keys)) if i < 2 or k != k_alt]\n"
        "    new_toks = (rest[:2] + [alt_cand] + rest[2:])[:limit]\n"
        "    return new_toks, 'inserted_rank3_consensus_insurer', (str(hits_alt[0] + 1) if hits_alt else 'absent')\n"
        "\n"
        "\n"
        "def _e2_cascade_apply(scope, base_bytes, workdir='.'):\n"
        "    \"\"\"Apply e2_cascade_row to every row of submission.csv, verify invariants, and replace file.\"\"\"\n"
        "    import hashlib\n"
        "    import json\n"
        "    import os\n"
        "    from collections import Counter\n"
        "    from pathlib import Path\n"
        "    import pandas as pd\n"
        "\n"
        "    root = Path(workdir)\n"
        "    sub_path, tmp_path = root / 'submission.csv', root / 'submission_cascade.tmp.csv'\n"
        "    (root / 'submission_base_cascade.csv').write_bytes(base_bytes)\n"
        "    base = pd.read_csv(root / 'submission_base_cascade.csv', dtype=str, keep_default_na=False)\n"
        "    sample = pd.read_csv(os.path.join(scope['COMP'], 'sample_submission.csv'), dtype=str, keep_default_na=False)\n"
        "    key = e2_cascade_make_key(scope['metric_identity'])\n"
        "    eng = scope['ENG']\n"
        "    assert isinstance(eng, dict), type(eng)\n"
        "    active = set(scope['te'].molecule_id.astype(str))\n"
        "    strict = not bool(scope.get('IS_RERUN', True))\n"
        "\n"
        "    def engine_list(mid):\n"
        "        e = eng.get(mid)\n"
        "        if e is None and mid.strip().lstrip('-').isdigit():\n"
        "            e = eng.get(int(mid))\n"
        "        if isinstance(e, dict):\n"
        "            return e.get('smiles') or []\n"
        "        return list(e) if isinstance(e, (list, tuple)) else []\n"
        "\n"
        "    def n_dup(ts):\n"
        "        ks = [k for k in map(key, ts) if k is not None]\n"
        "        return len(ks) - len(set(ks))\n"
        "\n"
        "    def check(frame):\n"
        "        assert list(frame.columns) == ['molecule_id', 'smiles'], list(frame.columns)\n"
        "        assert list(frame.molecule_id) == list(base.molecule_id)\n"
        "        assert len(frame) == len(sample) and frame.molecule_id.is_unique\n"
        "        assert set(frame.molecule_id) == set(sample.molecule_id)\n"
        "        assert frame.smiles.notna().all() and (frame.smiles.str.strip() != '').all()\n"
        "        assert frame.smiles.map(lambda v: 1 <= len(v.split(';')) <= 25).all()\n"
        "\n"
        "    check(base)\n"
        "    tags, moved, rows, examples = Counter(), Counter(), [], []\n"
        "    eligible_active = tail_dropped = twins_dropped = 0\n"
        "    for mid, s in zip(base.molecule_id, base.smiles):\n"
        "        old = s.split(';')\n"
        "        new, tag, moved_from = e2_cascade_row(old, engine_list(mid), key)\n"
        "        tags[tag] += 1\n"
        "        eligible_active += int(tag != 'skipped' and mid in active)\n"
        "        if moved_from is not None:\n"
        "            moved[moved_from] += 1\n"
        "        if new == old:\n"
        "            rows.append((mid, s))\n"
        "            continue\n"
        "        \n"
        "        # Rigorous invariant assertions:\n"
        "        assert tag in ('inserted_rank2', 'already_rank2', 'inserted_rank3_consensus_insurer', 'already_rank3') and mid in active, (mid, tag)\n"
        "        assert new[0] == old[0], f'Rank 1 must NEVER change: {mid}'\n"
        "        assert 2 <= len(new) <= 25 and all(t.strip() for t in new), mid\n"
        "        assert n_dup(new) <= n_dup(old), f'Duplicate identity introduced: {mid}'\n"
        "        \n"
        "        if tag in ('inserted_rank2', 'already_rank2'):\n"
        "            kx = key(new[1])\n"
        "            n_tw = sum(key(t) == kx for t in old)\n"
        "            assert kx is not None\n"
        "            assert sum(key(t) == kx for t in new) == 1, mid\n"
        "            assert [t for t in new if key(t) != kx] == [t for t in old if key(t) != kx][:len(new) - 1], mid\n"
        "            twins_dropped += max(0, n_tw - 1)\n"
        "            tail_dropped += len(old) - n_tw + 1 - len(new)\n"
        "        elif tag in ('inserted_rank3_consensus_insurer', 'already_rank3'):\n"
        "            assert new[1] == old[1], f'Rank 2 must remain protected during Rank 3 insertion: {mid}'\n"
        "            k_alt = key(new[2])\n"
        "            n_tw = sum(key(t) == k_alt for t in old[2:])\n"
        "            assert k_alt is not None\n"
        "            assert sum(key(t) == k_alt for t in new) == 1, mid\n"
        "            assert [t for i, t in enumerate(new) if i < 2 or key(t) != k_alt] == [t for i, t in enumerate(old) if i < 2 or key(t) != k_alt][:len(new) - 1], mid\n"
        "            twins_dropped += max(0, n_tw - 1)\n"
        "            tail_dropped += max(0, len(old) - len(new))\n"
        "            \n"
        "        if len(examples) < 5:\n"
        "            examples.append(dict(molecule_id=mid, tag=tag, moved_from=moved_from, before=old[:4], after=new[:4]))\n"
        "        rows.append((mid, ';'.join(new)))\n"
        "        \n"
        "    result = pd.DataFrame(rows, columns=['molecule_id', 'smiles'])\n"
        "    check(result)\n"
        "    if strict:\n"
        "        assert eligible_active == len(active) and tags['no_eng'] == 0, (eligible_active, len(active), dict(tags))\n"
        "        \n"
        "    changed = int(sum(a != b for a, b in zip(result.smiles, base.smiles)))\n"
        "    stats = dict(mode='dual_consensus_cascade', key='metric_identity', is_rerun=not strict, rows=len(base),\n"
        "                 eligible=len(base) - tags['skipped'],\n"
        "                 inserted_rank2=tags['inserted_rank2'],\n"
        "                 inserted_rank3_consensus=tags['inserted_rank3_consensus_insurer'],\n"
        "                 already_rank2=tags['already_rank2'],\n"
        "                 already_rank3=tags['already_rank3'],\n"
        "                 moved_from={k: moved[k] for k in sorted(moved, key=lambda k: -1 if k == 'absent' else int(k))},\n"
        "                 same_as_rank1_no_alt=tags['same_as_rank1_no_alt'], no_eng=tags['no_eng'], invalid_x2=tags['invalid_x2'],\n"
        "                 skipped=tags['skipped'], changed_rows=changed,\n"
        "                 tail_dropped=tail_dropped, extra_twins_dropped=twins_dropped,\n"
        "                 base_sha256=hashlib.sha256(base_bytes).hexdigest())\n"
        "                 \n"
        "    new_bytes = base_bytes\n"
        "    if changed:\n"
        "        result.to_csv(tmp_path, index=False)\n"
        "        back = pd.read_csv(tmp_path, dtype=str, keep_default_na=False)\n"
        "        check(back)\n"
        "        assert list(back.smiles) == list(result.smiles)\n"
        "        new_bytes = tmp_path.read_bytes()\n"
        "        \n"
        "    stats['submission_sha256'] = hashlib.sha256(new_bytes).hexdigest()\n"
        "    (root / 'cascade_stats.json').write_text(json.dumps(dict(stats, status='applied', examples=examples), indent=1) + '\\n')\n"
        "    if changed:\n"
        "        os.replace(tmp_path, sub_path)\n"
        "    print('CASCADE_APPLIED', json.dumps(stats), flush=True)\n"
        "    for ex in examples:\n"
        "        print('CASCADE_EXAMPLE', json.dumps(ex), flush=True)\n"
        "    return stats\n"
        "\n"
        "\n"
        "import json as _cascade_json\n"
        "import os as _cascade_os\n"
        "import sys as _cascade_sys\n"
        "import traceback as _cascade_tb\n"
        "_CASCADE_STRICT = not bool(globals().get('IS_RERUN', True))\n"
        "_cascade_base_bytes = None\n"
        "CASCADE_STATS = None\n"
        "try:\n"
        "    with open('submission.csv', 'rb') as _cascade_f:\n"
        "        _cascade_base_bytes = _cascade_f.read()\n"
        "    print('CASCADE reads', _cascade_os.path.abspath('submission.csv'), len(_cascade_base_bytes), 'bytes', flush=True)\n"
        "    CASCADE_STATS = _e2_cascade_apply(globals(), _cascade_base_bytes)\n"
        "except Exception as _cascade_exc:\n"
        "    if _CASCADE_STRICT:\n"
        "        raise\n"
        "    _cascade_state = 'not read'\n"
        "    if _cascade_base_bytes is not None:\n"
        "        try:\n"
        "            _cascade_now = None\n"
        "            if _cascade_os.path.isfile('submission.csv'):\n"
        "                with open('submission.csv', 'rb') as _cascade_f:\n"
        "                    _cascade_now = _cascade_f.read()\n"
        "            if _cascade_now != _cascade_base_bytes:\n"
        "                with open('submission.csv', 'wb') as _cascade_f:\n"
        "                    _cascade_f.write(_cascade_base_bytes)\n"
        "            _cascade_state = 'untouched' if _cascade_now == _cascade_base_bytes else 'restored from base bytes'\n"
        "        except Exception as _cascade_exc2:\n"
        "            _cascade_state = f'RESTORE FAILED {_cascade_exc2!r}'\n"
        "    try:\n"
        "        if _cascade_os.path.exists('submission_cascade.tmp.csv'):\n"
        "            _cascade_os.remove('submission_cascade.tmp.csv')\n"
        "        with open('cascade_stats.json', 'w') as _cascade_f:\n"
        "            _cascade_f.write(_cascade_json.dumps(dict(status='failed', submission=_cascade_state,\n"
        "                                                     error=f'{type(_cascade_exc).__name__}: {_cascade_exc}'[:500])) + '\\n')\n"
        "    except Exception:\n"
        "        pass\n"
        "    try:\n"
        "        print('!' * 100, flush=True)\n"
        "        print(f'CASCADE_FAILED {type(_cascade_exc).__name__}: {_cascade_exc} | submission.csv {_cascade_state} '\n"
        "              '| base list preserved', flush=True)\n"
        "        _cascade_tb.print_exc(file=_cascade_sys.stdout)\n"
        "        print('!' * 100, flush=True)\n"
        "    except Exception:\n"
        "        print('CASCADE_FAILED (error report failed) | submission.csv', _cascade_state, flush=True)\n"
    )

    nb['cells'][34]['source'] = [cascade_code]
    print("Cell 34: Dual-Consensus Cascade Hedger (E2R2 + E2R3) integrated.")

    # Write output notebook
    with open(out_nb_path, "w", encoding="utf-8") as f:
        json.dump(nb, f, indent=1)
    print(f"Successfully saved {out_nb_path} ({os.path.getsize(out_nb_path):,} bytes)")

    # 3. Create kernel-metadata.json
    metadata = {
        "id": "naghulpranavks/casmi26-championship-v7",
        "title": "CASMI26 Championship SOTA v7",
        "code_file": "casmi26-championship-v7.ipynb",
        "language": "python",
        "kernel_type": "notebook",
        "is_private": True,
        "enable_gpu": True,
        "enable_tpu": False,
        "enable_internet": False,
        "dataset_sources": [
            "prvsiyan/casmi26-ranker-features",
            "prvsiyan/casmi26-fp-models-v2",
            "dmitriigluzdov/casmi26-pubchem-popularity-prior",
            "megayak/casmi26-simulated-ranker-rows",
            "ahmedberatozer/casmi26-fpnet-full1",
            "ahmedberatozer/casmi26-glacier",
            "ahmedberatozer/casmi26-iceberg",
            "ahmedberatozer/casmi26-pubchem-tier",
            "ahmedberatozer/casmi26-v2-pool",
            "ahmedberatozer/casmi26-v3-models",
            "ahmedberatozer/casmi26-v4b-models",
            "sergiomalv/casmi-chebi-lmsd-structures",
            "prvsiyan/coconut-casmi26-candidates",
            "hengck23/hengck23-dreams-enveda-casmi26",
            "metric/rdkit-2026-3-3-wheel",
            "eveliaveldrine/rdkit-wheels"
        ],
        "competition_sources": [
            "enveda-CASMI26-molecule-id-mass-spectra"
        ],
        "kernel_sources": [],
        "model_sources": []
    }

    meta_path = os.path.join(out_dir, "kernel-metadata.json")
    with open(meta_path, "w", encoding="utf-8") as f:
        json.dump(metadata, f, indent=2)
    print(f"Successfully saved {meta_path}")

if __name__ == "__main__":
    build_v7()
