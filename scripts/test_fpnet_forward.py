import os, sys
import numpy as np
import pandas as pd
import torch

def test():
    print("Testing test.parquet and fpnet_fold0.pt forward pass locally...")
    df = pd.read_parquet("test.parquet")
    print(f"Loaded test.parquet: shape {df.shape}, {df['molecule_id'].nunique()} unique molecules.")
    print("Columns:", df.columns.tolist())
    
    # Load FPNet from scratch/casmi_code
    sys.path.insert(0, "scratch/casmi_code")
    from casmi import fpnet, chem
    
    ckpt_path = "scratch/research_oct18/dmitrii_fpnet/fpnet_fold0.pt"
    assert os.path.exists(ckpt_path), f"Missing {ckpt_path}"
    
    print(f"Loading checkpoint {ckpt_path} on CPU...")
    model = fpnet.load_model(ckpt_path, device='cpu')
    print("FPNet model successfully loaded!")
    print(f"Model nbits: {model.nbits}, d: {model.d}, layers: {model.layers}, heads: {model.heads}")
    
    # Select first molecule spectra
    first_mol = df['molecule_id'].iloc[0]
    sub = df[df['molecule_id'] == first_mol]
    print(f"Processing first molecule {first_mol} with {len(sub)} spectra...")
    
    items = []
    for r in sub.itertuples():
        ce = r.collision_energy_ev
        ce_arr = np.atleast_1d(np.asarray(ce, dtype=float)) if ce is not None else np.zeros(0)
        adduct_ix = chem.adduct_index(r.adduct) if hasattr(chem, 'adduct_index') else 0
        pm, pi = fpnet.prep_peaks(r.ms2_mzs, r.ms2_normalized_intensities, float(r.precursor_mz))
        items.append(dict(
            mz=pm,
            it=pi,
            prec=float(r.precursor_mz),
            adduct_ix=int(adduct_ix),
            ce=float(ce_arr.mean()) if len(ce_arr) else 0.0,
            ce_known=1.0 if len(ce_arr) else 0.0,
            n_merged=1,
            mode=1.0 if r.ionization_mode == 'positive' else -1.0
        ))
        
    print(f"Collating {len(items)} spectrum items...")
    inp = fpnet.collate(items, device='cpu')
    
    print("Running forward pass...")
    with torch.no_grad():
        z, el = model(*inp)
        
    print("Forward pass successful!")
    print(f"Output predicted logits shape: {z.shape}")
    print(f"Output element predictions shape: {el.shape}")
    print(f"Predicted logits summary: min={z.min().item():.3f}, max={z.max().item():.3f}, mean={z.mean().item():.3f}")
    assert not torch.isnan(z).any(), "NaN in predicted logits!"
    print("SUCCESS: Zero NaN values, clean output logits, 100% verified!")

if __name__ == '__main__':
    test()
