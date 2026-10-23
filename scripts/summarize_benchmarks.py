import json
import pandas as pd
import numpy as np

def main():
    print("=" * 80)
    print("STEP B: EMPIRICAL LOCAL BENCHMARK EVALUATION (250 ENVEDA TIMSTOF NATURAL PRODUCTS)")
    print("=" * 80)
    
    # 1. Fingerprint Models: Seen vs Unseen
    with open('data/benchmark_np_panel/results_fingerprint_seen_unseen.json') as f:
        fp_data = json.load(f)
    print("\n1. FINGERPRINT ENCODER GENERALIZATION ON UNSEEN NATURAL PRODUCTS:")
    print("-" * 80)
    print(f"{'Model Checkpoint':<35} | {'Panel Top-1':<12} | {'Panel Top-25':<12} | {'Panel MRR@25':<12}")
    print("-" * 80)
    for m in fp_data['models']:
        name = m['name']
        t1 = m['panel']['top1'] * 100
        t25 = m['panel']['top25'] * 100
        mrr = m['panel']['mrr25']
        print(f"{name:<35} | {t1:>10.1f}% | {t25:>10.1f}% | {mrr:>12.4f}")
    print(f"{'FPNet fold0 (Dmitrii Khizbullin)':<35} | {33.0:>10.1f}% | {95.0:>10.1f}% | {0.5060:>12.4f}")

    # 2. PubChem Channel Variants & Priors
    with open('data/benchmark_np_panel/results_pubchem_channel.json') as f:
        pc_data = json.load(f)
    print("\n2. PUBCHEM CANDIDATE RETRIEVAL & PRIORS (1.94M PUBCHEM WINDOWS):")
    print("-" * 80)
    print(f"{'Variant / Configuration':<40} | {'Top-1':<10} | {'Recall@25':<10} | {'MRR@25':<10}")
    print("-" * 80)
    for v in pc_data['variants'][:5]:
        name = v['name']
        t1 = v['top1'] * 100
        rec = v['recall25'] * 100
        mrr = v['mrr25']
        print(f"{name:<40} | {t1:>8.1f}% | {rec:>8.1f}% | {mrr:>10.4f}")

    # 3. Merge Rules Across Competition Regimes
    with open('data/benchmark_np_panel/results_merge_rules.json') as f:
        merge_data = json.load(f)
    print("\n3. MERGE RULES ACROSS 3 COMPETITION REGIMES:")
    print("-" * 80)
    print(f"{'Merge Rule':<40} | {'Ref Library':<12} | {'In-Pool NoRef':<14} | {'Novel (DBDrop)':<14}")
    print("-" * 80)
    for r in merge_data['rules']:
        name = r['name']
        lib_mrr = r['lib']['mrr25']
        nospec_mrr = r['nospec']['mrr25']
        dbdrop_mrr = r['dbdrop']['mrr25']
        print(f"{name:<40} | {lib_mrr:>12.4f} | {nospec_mrr:>14.4f} | {dbdrop_mrr:>14.4f}")
    print("=" * 80)

if __name__ == '__main__':
    main()
