# CASMI26 0.531 End-to-End Labeled Validation Harness (`naghulpranavks/casmi26-0531-val-harness`)

Commit-only validation benchmark (NEVER submitted to competition scoring). Replays the full 0.531 pipeline on 200 labeled `enveda-np-examples` molecules (`102` pos-only, `80` dual-mode, `18` neg-only; `150` stripped from `train.parquet` & ExtLib, `50` retaining public non-Enveda spectra), evaluates every stage against ground truth (`val_report.json`), and exports `val_bundle.tar.gz` for local offline ablation replay.
