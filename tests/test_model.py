"""
Unit tests for FPNet-v2 Transformer and Bayes Candidate Scorer.
"""

import os
import sys
import time
import torch
import numpy as np

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from src.models import FPNetV2, BayesCandidateScorer


def test_fpnet_forward():
    batch_size = 4
    num_peaks = 64
    d_model = 128
    num_bits = 8192

    model = FPNetV2(
        d_model=d_model,
        nhead=4,
        num_layers=2, # Small config for fast CPU testing
        dim_feedforward=256,
        num_fingerprint_bits=num_bits
    )
    model.eval()

    # Synthetic inputs
    mzs = torch.rand(batch_size, num_peaks) * 500.0
    intensities = torch.rand(batch_size, num_peaks)
    peak_mask = torch.zeros(batch_size, num_peaks, dtype=torch.bool)
    # Mask last 10 peaks as padding
    peak_mask[:, -10:] = True
    
    precursor_mz = torch.tensor([[300.0]] * batch_size)
    adduct_idx = torch.tensor([0, 1, 0, 2])
    mode_idx = torch.tensor([0, 1, 0, 1])
    ce_features = torch.tensor([[20.0, 40.0, 60.0]] * batch_size)

    with torch.no_grad():
        t0 = time.time()
        logits = model(mzs, intensities, peak_mask, precursor_mz, adduct_idx, mode_idx, ce_features)
        dt = (time.time() - t0) * 1000

    print(f"FPNet-v2 forward pass: batch={batch_size}, output_shape={logits.shape}, latency={dt:.2f} ms")
    assert logits.shape == (batch_size, num_bits)
    print("test_fpnet_forward passed.")


def test_bayes_candidate_scorer():
    scorer = BayesCandidateScorer(temperature=1.0)
    
    # 50 candidate molecules, 8,192 bits
    np.random.seed(42)
    candidate_matrix = (np.random.rand(50, 8192) > 0.95).astype(np.float32)
    
    # Model predicted logits (positive on candidate 0's active bits)
    predicted_logits = np.random.randn(8192).astype(np.float32)
    predicted_logits[candidate_matrix[0] > 0] += 5.0 # Make candidate 0 the ground truth
    
    t0 = time.time()
    raw_scores, softmax_probs, ranked_indices = scorer.score_candidate_matrix(
        candidate_matrix, predicted_logits
    )
    dt = (time.time() - t0) * 1000
    
    print(f"Bayes Candidate Scorer: 50 candidates, top_index={ranked_indices[0]}, top_prob={softmax_probs[ranked_indices[0]]:.4f}, latency={dt:.2f} ms")
    assert ranked_indices[0] == 0, "Ground truth candidate 0 should be ranked #1"
    assert abs(np.sum(softmax_probs) - 1.0) < 1e-4, "Softmax probabilities must sum to 1.0"
    print("test_bayes_candidate_scorer passed.")


if __name__ == '__main__':
    test_fpnet_forward()
    test_bayes_candidate_scorer()
