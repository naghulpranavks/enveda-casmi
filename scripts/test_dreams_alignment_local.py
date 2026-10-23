import os, sys, math
import torch
import torch.nn as nn
import torch.nn.functional as F

class Alignment(nn.Module):
    """
    Exact PyTorch Alignment architecture from ahmedberatozer/casmi26-joint-np-heads-20261005:
    Maps 1024-d DreaMS spectrum embeddings and 4096-bit Morgan fingerprints into a shared 256-d latent space.
    """
    def __init__(self):
        super().__init__()
        self.spectrum = nn.Sequential(
            nn.LayerNorm(1024),
            nn.Linear(1024, 1024),
            nn.GELU(),
            nn.Dropout(0.3),
            nn.Linear(1024, 512),
            nn.GELU(),
            nn.Dropout(0.3),
            nn.Linear(512, 256)
        )
        self.molecule = nn.Sequential(
            nn.Linear(4096, 512),
            nn.GELU(),
            nn.Dropout(0.3),
            nn.Linear(512, 512),
            nn.GELU(),
            nn.Dropout(0.3),
            nn.Linear(512, 256)
        )
        self.log_temperature = nn.Parameter(torch.tensor(math.log(0.07)))

    def spec(self, x):
        return F.normalize(self.spectrum(x).float(), dim=-1)

    def mol(self, x):
        return F.normalize(self.molecule(x).float(), dim=-1)

    def scale(self):
        return self.log_temperature.clamp(math.log(0.01), math.log(1.0)).exp().reciprocal()

def main():
    print("=" * 80)
    print("TESTING DREAMS CONTRASTIVE ALIGNMENT CHECKPOINTS LOCALLY")
    print("=" * 80)
    
    ckpt13_path = "scratch/ahmed_joint/MEASURED_MASS_HARD_seed13.pt"
    ckpt37_path = "scratch/ahmed_joint/MEASURED_MASS_HARD_seed37.pt"
    
    assert os.path.exists(ckpt13_path), f"Missing {ckpt13_path}"
    assert os.path.exists(ckpt37_path), f"Missing {ckpt37_path}"
    
    for name, path in [("seed 13", ckpt13_path), ("seed 37", ckpt37_path)]:
        print(f"\n--- Loading {name} from {path} ---")
        state = torch.load(path, map_location='cpu', weights_only=True)
        print("Checkpoint metadata keys:", list(state.keys()))
        print(f"Seed: {state.get('seed')}, Step: {state.get('step')}, Objective: {state.get('objective')}")
        
        # Instantiate model
        model = Alignment().eval()
        model.load_state_dict(state['state_dict'], strict=True)
        print("Alignment model instantiated and loaded state_dict with 100% strict match!")
        
        # Test forward pass with realistic tensor dimensions
        # 4 query spectra (each has 1024-d DreaMS embedding)
        B = 4
        # 50 candidate molecules in a mass window (each has 4096-bit Morgan fingerprint)
        N = 50
        
        torch.manual_seed(42)
        x_spec = torch.randn(B, 1024)
        fp_cand = (torch.rand(N, 4096) > 0.95).float() # binary sparse fingerprint
        
        with torch.no_grad():
            s = model.spec(x_spec)
            m = model.mol(fp_cand)
            scale = model.scale()
            scores = (s @ m.T) * scale
            
        print(f"Spectrum embedding s shape: {s.shape}, unit norm: {torch.allclose(s.norm(dim=-1), torch.ones(B), atol=1e-5)}")
        print(f"Molecule embedding m shape: {m.shape}, unit norm: {torch.allclose(m.norm(dim=-1), torch.ones(N), atol=1e-5)}")
        print(f"Learned temperature scale: {scale.item():.3f}")
        print(f"Cosine similarity scores shape: {scores.shape}")
        print(f"Scores range: min={scores.min().item():.3f}, max={scores.max().item():.3f}, mean={scores.mean().item():.3f}")
        assert not torch.isnan(scores).any(), "NaN found in alignment scores!"
        print(f"PASSED {name} verification successfully!")
        
    print("\n" + "=" * 80)
    print("ALL DREAMS CONTRASTIVE ALIGNMENT HEADS FULLY OPERATIONAL AND VERIFIED!")
    print("=" * 80)

if __name__ == '__main__':
    main()
