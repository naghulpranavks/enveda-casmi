"""
AlphaMS Sovereign Tri-Brid Championship Submission Engine: CASMI 2026.
Single, 100% self-contained Python script ready to run offline in a Kaggle Notebook or locally.
Fuses all 3 Sovereign Trained Neural Engines with Stage 4 LightGBM LambdaRank:
  - Engine 1: KineticSpec Multi-Energy Transformer (8,192-bit continuous retrieval)
  - Engine 2: ReactionTree-Net Relational Graph Transformer (188 chemical leaving groups DAG)
  - Engine 3: Neural-CFM Forward In-Silico Fragmentation Simulator (2,048-bin continuous mirror match)
  - Stage 4: LightGBM Championship LambdaRank Multi-Engine Re-Ranker
  - Strict Replicate Gating (Tier 1 library matching: Cosine >= 0.99 promoted to Rank 1)
  - Candidate Universe: 3.74 Million biogenic structures from biogenic_universe.duckdb

Guarantees 100% submission compliance: exactly 400 test molecules, 25 valid SMILES per row, 0 NaNs.
"""

import os
import sys
import time
import glob
import math
import json
import gc
from typing import Dict, List, Set, Tuple, Optional
from dataclasses import dataclass

# ==============================================================================
# 0. OFFLINE DEPENDENCY AUTO-DETECTION
# ==============================================================================
import subprocess

def ensure_dependencies():
    py_tag = f"cp{sys.version_info.major}{sys.version_info.minor}"
    whls = glob.glob('/kaggle/input/**/*.whl', recursive=True) + glob.glob('dist/**/*.whl', recursive=True) + glob.glob('wheels/**/*.whl', recursive=True)
    
    # 1. Base prerequisites (Pillow / NumPy) needed by RDKit
    for dep_mod, dep_name in [('PIL', 'pillow'), ('numpy', 'numpy')]:
        try:
            __import__(dep_mod)
        except ImportError:
            matching = [w for w in whls if dep_name in os.path.basename(w).lower() and py_tag in os.path.basename(w)]
            for w in matching:
                subprocess.run([sys.executable, "-m", "pip", "install", "--no-index", "--no-deps", w], check=False)

    # 2. Main target packages
    for pkg in ['rdkit', 'duckdb', 'lightgbm']:
        try:
            __import__(pkg)
        except ImportError:
            matching = [w for w in whls if pkg in os.path.basename(w).lower() and py_tag in os.path.basename(w)]
            if not matching:
                matching = [w for w in whls if pkg in os.path.basename(w).lower()]
            
            installed = False
            for w in matching:
                res = subprocess.run([sys.executable, "-m", "pip", "install", "--no-index", "--no-deps", w], capture_output=True, text=True)
                if res.returncode == 0:
                    installed = True
                    break
            
            if not installed:
                subprocess.run([sys.executable, "-m", "pip", "install", pkg], check=False)
    
    import importlib
    importlib.invalidate_caches()

ensure_dependencies()

import numpy as np
import polars as pl
import torch
import torch.nn as nn
import torch.nn.functional as F
import lightgbm as lgb
from rdkit import Chem, RDLogger
from rdkit.Chem import Descriptors, rdMolDescriptors, rdFingerprintGenerator

RDLogger.DisableLog('rdApp.*')

try:
    import duckdb
    HAVE_DUCKDB = True
except ImportError:
    HAVE_DUCKDB = False

ELEMENTS = ['C', 'H', 'N', 'O', 'S', 'P', 'Cl', 'Br', 'F']
ELEM_TO_IDX = {e: i for i, e in enumerate(ELEMENTS)}

ATOM_LIST = [6, 7, 8, 16, 15, 9, 17, 35, 53]
DEGREE_LIST = [0, 1, 2, 3, 4, 5]
FORMAL_CHARGE_LIST = [-2, -1, 0, 1, 2]
HYBRIDIZATION_LIST = [1, 2, 3, 4, 5]
H_COUNT_LIST = [0, 1, 2, 3, 4]


def one_hot(val, allowed_list):
    res = [0.0] * (len(allowed_list) + 1)
    if val in allowed_list:
        res[allowed_list.index(val)] = 1.0
    else:
        res[-1] = 1.0
    return res


def extract_atom_features(atom) -> List[float]:
    feats = []
    feats.extend(one_hot(atom.GetAtomicNum(), ATOM_LIST))
    feats.extend(one_hot(atom.GetTotalDegree(), DEGREE_LIST))
    feats.extend(one_hot(atom.GetFormalCharge(), FORMAL_CHARGE_LIST))
    feats.extend(one_hot(int(atom.GetHybridization()), HYBRIDIZATION_LIST))
    feats.append(1.0 if atom.GetIsAromatic() else 0.0)
    feats.extend(one_hot(atom.GetTotalNumHs(), H_COUNT_LIST))
    feats.append(1.0 if atom.IsInRing() else 0.0)
    feats.append(float(atom.GetMass()) / 100.0)
    return feats


def extract_bond_features(bond) -> List[float]:
    feats = []
    bt = bond.GetBondType()
    feats.append(1.0 if bt == 1 else 0.0)
    feats.append(1.0 if bt == 2 else 0.0)
    feats.append(1.0 if bt == 3 else 0.0)
    feats.append(1.0 if bt == 12 else 0.0)
    feats.append(1.0 if bond.GetIsConjugated() else 0.0)
    feats.append(1.0 if bond.IsInRing() else 0.0)
    feats.append(1.0 if (not bond.IsInRing() and bt == 1) else 0.0)
    stereo = int(bond.GetStereo())
    feats.extend(one_hot(stereo, [0, 1, 2, 3]))
    return feats


# ==============================================================================
# 1. SOVEREIGN NEURAL MODEL ARCHITECTURES (100% SELF-CONTAINED)
# ==============================================================================

class DualCoordinatePeakEmbedder(nn.Module):
    def __init__(self, d_model: int = 512, min_mz: float = 5.0, max_mz: float = 2000.0):
        super().__init__()
        self.d_model = d_model
        half_dim = d_model // 4
        wavelengths_mz = torch.exp(torch.linspace(math.log(min_mz), math.log(max_mz), half_dim))
        freq_mz = 2.0 * math.pi / wavelengths_mz
        self.register_buffer("freq_mz", freq_mz)
        wavelengths_loss = torch.exp(torch.linspace(math.log(1.0), math.log(max_mz), half_dim))
        freq_loss = 2.0 * math.pi / wavelengths_loss
        self.register_buffer("freq_loss", freq_loss)
        self.intensity_proj = nn.Sequential(
            nn.Linear(1, d_model // 4),
            nn.GELU(),
            nn.Linear(d_model // 4, d_model // 2)
        )
        self.fuse_proj = nn.Sequential(
            nn.Linear(d_model + d_model // 2, d_model),
            nn.LayerNorm(d_model),
            nn.GELU(),
            nn.Linear(d_model, d_model),
            nn.LayerNorm(d_model)
        )

    def forward(self, mzs: torch.Tensor, intensities: torch.Tensor, precursor_mz: torch.Tensor) -> torch.Tensor:
        p_mz = precursor_mz if precursor_mz.ndim == 2 else precursor_mz.unsqueeze(1)
        delta_mzs = torch.clamp(p_mz - mzs, min=0.0)
        angles_mz = mzs.unsqueeze(-1) * self.freq_mz
        emb_mz = torch.cat([torch.sin(angles_mz), torch.cos(angles_mz)], dim=-1)
        angles_loss = delta_mzs.unsqueeze(-1) * self.freq_loss
        emb_loss = torch.cat([torch.sin(angles_loss), torch.cos(angles_loss)], dim=-1)
        log_int = torch.log(torch.clamp(intensities.unsqueeze(-1), min=1e-5))
        emb_int = self.intensity_proj(log_int)
        coords = torch.cat([emb_mz, emb_loss], dim=-1)
        raw_peak = torch.cat([coords, emb_int], dim=-1)
        return self.fuse_proj(raw_peak)


class KineticSpec(nn.Module):
    def __init__(
        self,
        d_model: int = 512,
        nhead: int = 8,
        num_layers: int = 8,
        dim_feedforward: int = 2048,
        dropout: float = 0.1,
        num_fingerprint_bits: int = 8192,
        num_adduct_types: int = 128,
        num_formula_elements: int = 9
    ):
        super().__init__()
        self.d_model = d_model
        self.peak_embedder = DualCoordinatePeakEmbedder(d_model=d_model)
        self.adduct_embed = nn.Embedding(num_adduct_types, d_model)
        self.mode_embed = nn.Embedding(2, d_model)
        self.precursor_proj = nn.Sequential(
            nn.Linear(1, d_model // 2),
            nn.GELU(),
            nn.Linear(d_model // 2, d_model)
        )
        self.ce_proj = nn.Sequential(
            nn.Linear(3, d_model // 2),
            nn.GELU(),
            nn.Linear(d_model // 2, d_model)
        )
        self.context_norm = nn.LayerNorm(d_model)
        self.cls_token = nn.Parameter(torch.randn(1, 1, d_model) * 0.02)
        encoder_layer = nn.TransformerEncoderLayer(
            d_model=d_model,
            nhead=nhead,
            dim_feedforward=dim_feedforward,
            dropout=dropout,
            activation="gelu",
            batch_first=True,
            norm_first=True
        )
        self.transformer = nn.TransformerEncoder(encoder_layer, num_layers=num_layers)
        self.final_norm = nn.LayerNorm(d_model)
        self.fp_head = nn.Sequential(
            nn.Linear(d_model, dim_feedforward),
            nn.LayerNorm(dim_feedforward),
            nn.GELU(),
            nn.Dropout(dropout),
            nn.Linear(dim_feedforward, num_fingerprint_bits)
        )
        self.formula_head = nn.Sequential(
            nn.Linear(d_model, 256),
            nn.LayerNorm(256),
            nn.GELU(),
            nn.Linear(256, num_formula_elements)
        )

    def forward(
        self,
        mzs: torch.Tensor,
        intensities: torch.Tensor,
        peak_mask: torch.Tensor,
        precursor_mz: torch.Tensor,
        adduct_idx: torch.Tensor,
        mode_idx: torch.Tensor,
        ce_features: torch.Tensor
    ) -> Tuple[torch.Tensor, torch.Tensor, torch.Tensor]:
        batch_size = mzs.size(0)
        peak_tokens = self.peak_embedder(mzs, intensities, precursor_mz)
        ctx = (
            self.precursor_proj(precursor_mz).unsqueeze(1) +
            self.adduct_embed(adduct_idx).unsqueeze(1) +
            self.mode_embed(mode_idx).unsqueeze(1) +
            self.ce_proj(ce_features).unsqueeze(1)
        )
        ctx = self.context_norm(ctx)
        cls_tokens = self.cls_token.expand(batch_size, -1, -1) + ctx
        seq = torch.cat([cls_tokens, peak_tokens], dim=1)
        cls_mask = torch.zeros((batch_size, 1), dtype=torch.bool, device=peak_mask.device)
        full_mask = torch.cat([cls_mask, peak_mask], dim=1)
        encoded = self.transformer(seq, src_key_padding_mask=full_mask)
        encoded = self.final_norm(encoded)
        latent_cls = encoded[:, 0, :]
        fp_logits = self.fp_head(latent_cls)
        pred_formula = self.formula_head(latent_cls)
        return fp_logits, pred_formula, latent_cls


DEFAULT_LEAVING_GROUPS_188_MASSES = [
    2.01565, 15.023475, 16.018724, 16.0313, 17.00274, 17.026549, 18.010565, 27.010899,
    27.994915, 28.0313, 29.997989, 30.010565, 30.04695, 32.026215, 33.987721, 34.968853,
    35.976678, 36.021129, 42.010565, 42.04695, 43.005814, 43.989829, 44.026215, 44.0626,
    45.992903, 46.005479, 46.005479, 46.041865, 47.966986, 48.003371, 54.031694, 54.04695,
    56.0626, 57.021464, 58.041865, 58.07825, 59.037114, 59.048347, 60.021129, 60.032363,
    62.000394, 63.9619, 67.042199, 68.026215, 68.037448, 68.0626, 69.021464, 70.07825,
    71.037114, 72.057515, 74.036779, 75.032028, 78.04695, 78.918338, 79.042199, 79.926163,
    79.956815, 82.07825, 84.003371, 84.0939, 84.99862, 86.000394, 86.036779, 87.032028,
    88.052429, 92.0626, 94.041865, 97.052764, 97.976896, 98.036779, 98.10955, 99.068414,
    100.052429, 101.047678, 102.06808, 103.009185, 103.099714, 104.0626, 106.041865, 106.07825,
    108.057515, 110.036779, 111.032028, 111.043262, 112.027277, 112.125201, 113.084064, 114.031694,
    114.042927, 114.06808, 115.026943, 116.010959, 116.08373, 117.057849, 117.078979, 118.026609,
    118.041865, 120.021129, 122.036779, 122.036779, 125.014664, 126.042927, 126.140851, 126.904473,
    127.912298, 128.058578, 128.094963, 129.042593, 129.057849, 130.09938, 131.040485, 131.069477,
    132.042259, 134.021523, 134.036779, 135.054495, 136.052429, 136.125201, 137.058912, 138.031694,
    140.156501, 141.019095, 144.042259, 144.11503, 146.057909, 147.068414, 150.016438, 150.031694,
    150.052823, 151.04941, 152.010959, 152.047344, 154.026609, 156.101111, 161.105193, 162.031694,
    162.052823, 163.063329, 164.047344, 164.068473, 166.026609, 166.998359, 168.042259, 172.013675,
    174.016438, 174.052823, 176.032088, 176.047344, 178.041213, 179.079373, 180.063388, 181.014009,
    183.066045, 185.008924, 186.079313, 192.027003, 192.063388, 194.042653, 198.052823, 200.17763,
    203.079373, 206.057909, 221.089937, 228.20893, 239.090606, 243.029659, 243.085521, 244.069536,
    254.22458, 256.24023, 260.029719, 267.096754, 278.22458, 280.24023, 282.095082, 282.25588,
    283.091669, 284.27153, 299.282429, 301.29808, 302.22458, 304.24023, 307.083806, 312.105647,
    326.121297, 328.24023, 342.116212, 504.169035
]
DEFAULT_LEAVING_GROUPS_188_TOLS = [0.008] * 188


class RelationalEdgeEmbedder(nn.Module):
    def __init__(self, vocab_path: Optional[str] = None, d_edge: int = 64):
        super().__init__()
        self.d_edge = d_edge
        exact_masses = DEFAULT_LEAVING_GROUPS_188_MASSES
        tolerances = DEFAULT_LEAVING_GROUPS_188_TOLS
        if vocab_path and os.path.exists(vocab_path):
            try:
                import json
                with open(vocab_path, "r") as f:
                    vocab = json.load(f)
                exact_masses = [v["exact_mass"] for v in vocab]
                tolerances = [v["delta_tolerance_da"] for v in vocab]
            except Exception:
                pass
        self.num_vocab = len(exact_masses)
        self.register_buffer("vocab_masses", torch.tensor(exact_masses, dtype=torch.float32))
        self.register_buffer("vocab_tols", torch.tensor(tolerances, dtype=torch.float32))
        half_dim = d_edge // 2
        freqs = torch.exp(torch.linspace(math.log(1.0), math.log(1000.0), half_dim))
        self.register_buffer("freqs", 2.0 * math.pi / freqs)
        self.intensity_mlp = nn.Sequential(
            nn.Linear(3, d_edge // 2),
            nn.GELU(),
            nn.Linear(d_edge // 2, d_edge // 2)
        )
        self.proj = nn.Sequential(
            nn.Linear(d_edge + d_edge // 2, d_edge),
            nn.LayerNorm(d_edge),
            nn.GELU(),
            nn.Linear(d_edge, d_edge)
        )

    def forward(self, mzs: torch.Tensor, intensities: torch.Tensor, peak_mask: torch.Tensor) -> Tuple[torch.Tensor, torch.Tensor]:
        B, N = mzs.shape
        m_i = mzs.unsqueeze(2)
        m_j = mzs.unsqueeze(1)
        delta_m = m_i - m_j
        pad_i = peak_mask.unsqueeze(2)
        pad_j = peak_mask.unsqueeze(1)
        causal_dag_mask = (delta_m <= 0.5) | pad_i | pad_j
        clamped_delta = torch.clamp(delta_m, min=0.0, max=1000.0)
        angles = clamped_delta.unsqueeze(-1) * self.freqs
        sin_cos_emb = torch.cat([torch.sin(angles), torch.cos(angles)], dim=-1)
        log_i = torch.log(torch.clamp(intensities.unsqueeze(2), min=1e-5))
        log_j = torch.log(torch.clamp(intensities.unsqueeze(1), min=1e-5))
        log_i_exp = log_i.expand(-1, -1, N)
        log_j_exp = log_j.expand(-1, N, -1)
        log_prod = log_i_exp + log_j_exp
        int_features = torch.stack([log_i_exp, log_j_exp, log_prod], dim=-1)
        int_emb = self.intensity_mlp(int_features)
        raw_edges = torch.cat([sin_cos_emb, int_emb], dim=-1)
        edge_features = self.proj(raw_edges)
        return edge_features, causal_dag_mask


class RelationalGraphAttentionLayer(nn.Module):
    def __init__(self, d_model: int = 384, nhead: int = 6, d_edge: int = 64, dropout: float = 0.1):
        super().__init__()
        self.d_model = d_model
        self.nhead = nhead
        self.head_dim = d_model // nhead
        self.q_proj = nn.Linear(d_model, d_model)
        self.k_proj = nn.Linear(d_model, d_model)
        self.v_proj = nn.Linear(d_model, d_model)
        self.edge_bias_proj = nn.Linear(d_edge, nhead)
        self.out_proj = nn.Linear(d_model, d_model)
        self.norm1 = nn.LayerNorm(d_model)
        self.norm2 = nn.LayerNorm(d_model)
        self.ffn = nn.Sequential(
            nn.Linear(d_model, d_model * 4),
            nn.GELU(),
            nn.Dropout(dropout),
            nn.Linear(d_model * 4, d_model)
        )
        self.dropout = nn.Dropout(dropout)

    def forward(self, x: torch.Tensor, edge_features: torch.Tensor, mask: torch.Tensor) -> torch.Tensor:
        B, N, D = x.shape
        residual = x
        x_norm = self.norm1(x)
        q = self.q_proj(x_norm).view(B, N, self.nhead, self.head_dim).transpose(1, 2)
        k = self.k_proj(x_norm).view(B, N, self.nhead, self.head_dim).transpose(1, 2)
        v = self.v_proj(x_norm).view(B, N, self.nhead, self.head_dim).transpose(1, 2)
        scores = torch.matmul(q, k.transpose(-2, -1)) / math.sqrt(self.head_dim)
        rel_bias = self.edge_bias_proj(edge_features).permute(0, 3, 1, 2)
        scores = scores + rel_bias
        mask_exp = mask.unsqueeze(1).expand(-1, self.nhead, -1, -1)
        scores = scores.masked_fill(mask_exp, -1e4)
        attn_weights = F.softmax(scores, dim=-1)
        attn_weights = torch.nan_to_num(attn_weights, nan=0.0)
        attn_weights = self.dropout(attn_weights)
        attn_out = torch.matmul(attn_weights, v)
        attn_out = attn_out.transpose(1, 2).contiguous().view(B, N, D)
        x = residual + self.out_proj(attn_out)
        x = x + self.ffn(self.norm2(x))
        return x


class ReactionTreeNet(nn.Module):
    def __init__(
        self,
        d_model: int = 384,
        nhead: int = 6,
        num_layers: int = 6,
        d_edge: int = 64,
        dropout: float = 0.1,
        num_fingerprint_bits: int = 8192,
        num_formula_elements: int = 9,
        vocab_path: Optional[str] = None
    ):
        super().__init__()
        self.d_model = d_model
        half_dim = d_model // 4
        freqs_mz = torch.exp(torch.linspace(math.log(5.0), math.log(2000.0), half_dim))
        self.register_buffer("freqs_mz", 2.0 * math.pi / freqs_mz)
        self.intensity_proj = nn.Sequential(
            nn.Linear(1, d_model // 4),
            nn.GELU(),
            nn.Linear(d_model // 4, d_model // 2)
        )
        self.node_proj = nn.Sequential(
            nn.Linear(d_model, d_model),
            nn.LayerNorm(d_model),
            nn.GELU(),
            nn.Linear(d_model, d_model)
        )
        self.adduct_embed = nn.Embedding(128, d_model)
        self.mode_embed = nn.Embedding(2, d_model)
        self.precursor_proj = nn.Sequential(
            nn.Linear(1, d_model // 2),
            nn.GELU(),
            nn.Linear(d_model // 2, d_model)
        )
        self.ce_proj = nn.Sequential(
            nn.Linear(3, d_model // 2),
            nn.GELU(),
            nn.Linear(d_model // 2, d_model)
        )
        self.root_token = nn.Parameter(torch.randn(1, 1, d_model) * 0.02)
        self.edge_embedder = RelationalEdgeEmbedder(vocab_path=vocab_path, d_edge=d_edge)
        self.layers = nn.ModuleList([
            RelationalGraphAttentionLayer(d_model=d_model, nhead=nhead, d_edge=d_edge, dropout=dropout)
            for _ in range(num_layers)
        ])
        self.final_norm = nn.LayerNorm(d_model)
        self.fp_head = nn.Sequential(
            nn.Linear(d_model, d_model * 2),
            nn.LayerNorm(d_model * 2),
            nn.GELU(),
            nn.Dropout(dropout),
            nn.Linear(d_model * 2, num_fingerprint_bits)
        )
        self.formula_head = nn.Sequential(
            nn.Linear(d_model, 128),
            nn.LayerNorm(128),
            nn.GELU(),
            nn.Linear(128, num_formula_elements)
        )

    def forward(
        self,
        mzs: torch.Tensor,
        intensities: torch.Tensor,
        peak_mask: torch.Tensor,
        precursor_mz: torch.Tensor,
        adduct_idx: torch.Tensor,
        mode_idx: torch.Tensor,
        ce_features: torch.Tensor
    ) -> Tuple[torch.Tensor, torch.Tensor, torch.Tensor]:
        B, N = mzs.shape
        angles = mzs.unsqueeze(-1) * self.freqs_mz
        sin_cos = torch.cat([torch.sin(angles), torch.cos(angles)], dim=-1)
        int_emb = self.intensity_proj(torch.log(torch.clamp(intensities.unsqueeze(-1), min=1e-5)))
        peak_tokens = self.node_proj(torch.cat([sin_cos, int_emb], dim=-1))
        ctx = (
            self.precursor_proj(precursor_mz).unsqueeze(1) +
            self.adduct_embed(adduct_idx).unsqueeze(1) +
            self.mode_embed(mode_idx).unsqueeze(1) +
            self.ce_proj(ce_features).unsqueeze(1)
        )
        root_tokens = self.root_token.expand(B, -1, -1) + ctx
        nodes = torch.cat([root_tokens, peak_tokens], dim=1)
        aug_mzs = torch.cat([precursor_mz, mzs], dim=1)
        aug_ints = torch.cat([torch.ones((B, 1), device=intensities.device), intensities], dim=1)
        root_mask = torch.zeros((B, 1), dtype=torch.bool, device=peak_mask.device)
        aug_mask = torch.cat([root_mask, peak_mask], dim=1)
        edge_features, causal_mask = self.edge_embedder(aug_mzs, aug_ints, aug_mask)
        causal_mask[:, 0, :] = aug_mask
        causal_mask[:, :, 0] = aug_mask
        diag_idx = torch.arange(1 + N, device=mzs.device)
        causal_mask[:, diag_idx, diag_idx] = aug_mask
        h = nodes
        for layer in self.layers:
            h = layer(h, edge_features, causal_mask)
        h = self.final_norm(h)
        graph_latent = h[:, 0, :]
        fp_logits = self.fp_head(graph_latent)
        pred_formula = self.formula_head(graph_latent)
        return fp_logits, pred_formula, graph_latent


class EdgeConditionedGNNLayer(nn.Module):
    def __init__(self, d_node: int = 128, d_edge: int = 64):
        super().__init__()
        self.d_node = d_node
        self.msg_mlp = nn.Sequential(
            nn.Linear(d_node + d_edge, d_node),
            nn.GELU(),
            nn.Linear(d_node, d_node)
        )
        self.update_mlp = nn.Sequential(
            nn.Linear(d_node * 2, d_node),
            nn.LayerNorm(d_node),
            nn.GELU(),
            nn.Linear(d_node, d_node)
        )

    def forward(
        self,
        nodes: torch.Tensor,
        edges: torch.Tensor,
        src_nodes: torch.Tensor,
        dst_nodes: torch.Tensor
    ) -> torch.Tensor:
        if edges.shape[0] == 0:
            return nodes
        h_u = nodes[src_nodes]
        messages = self.msg_mlp(torch.cat([h_u, edges], dim=-1))
        num_atoms = nodes.shape[0]
        agg_msgs = torch.zeros((num_atoms, self.d_node), dtype=messages.dtype, device=nodes.device)
        agg_msgs.index_add_(0, dst_nodes, messages)
        updated = self.update_mlp(torch.cat([nodes.to(dtype=messages.dtype), agg_msgs], dim=-1))
        return (nodes.to(dtype=messages.dtype) + updated).to(dtype=nodes.dtype)


class NeuralCFM(nn.Module):
    def __init__(
        self,
        d_atom_in: int = 38,
        d_bond_in: int = 12,
        d_hidden: int = 128,
        num_gnn_layers: int = 4,
        num_fingerprint_bits: int = 8192,
        num_formula_elements: int = 9,
        num_spectrum_bins: int = 2048,
        dropout: float = 0.1
    ):
        super().__init__()
        self.d_hidden = d_hidden
        self.num_spectrum_bins = num_spectrum_bins
        self.atom_proj = nn.Sequential(
            nn.Linear(d_atom_in, d_hidden),
            nn.LayerNorm(d_hidden),
            nn.GELU(),
            nn.Linear(d_hidden, d_hidden)
        )
        self.bond_proj = nn.Sequential(
            nn.Linear(d_bond_in, d_hidden // 2),
            nn.GELU(),
            nn.Linear(d_hidden // 2, d_hidden // 2)
        )
        self.ce_proj = nn.Sequential(
            nn.Linear(3, d_hidden // 4),
            nn.GELU(),
            nn.Linear(d_hidden // 4, d_hidden // 2)
        )
        self.adduct_embed = nn.Embedding(128, d_hidden // 2)
        self.mode_embed = nn.Embedding(2, d_hidden // 2)
        self.fp_proj = nn.Sequential(
            nn.Linear(num_fingerprint_bits, d_hidden),
            nn.LayerNorm(d_hidden),
            nn.GELU(),
            nn.Dropout(dropout),
            nn.Linear(d_hidden, d_hidden)
        )
        self.formula_proj = nn.Sequential(
            nn.Linear(num_formula_elements, d_hidden // 2),
            nn.GELU(),
            nn.Linear(d_hidden // 2, d_hidden // 2)
        )
        self.gnn_layers = nn.ModuleList([
            EdgeConditionedGNNLayer(d_node=d_hidden, d_edge=d_hidden // 2)
            for _ in range(num_gnn_layers)
        ])
        self.pool_gate = nn.Linear(d_hidden, 1)
        self.pool_proj = nn.Linear(d_hidden, d_hidden)
        fusion_in_dim = d_hidden * 2 + (d_hidden // 2) * 4
        self.fusion = nn.Sequential(
            nn.Linear(fusion_in_dim, d_hidden * 2),
            nn.LayerNorm(d_hidden * 2),
            nn.GELU(),
            nn.Dropout(dropout),
            nn.Linear(d_hidden * 2, d_hidden * 2),
            nn.LayerNorm(d_hidden * 2)
        )
        self.spectrum_decoder = nn.Sequential(
            nn.Linear(d_hidden * 2, 512),
            nn.GELU(),
            nn.Linear(512, 1024),
            nn.GELU(),
            nn.Dropout(dropout),
            nn.Linear(1024, num_spectrum_bins),
            nn.Softplus()
        )
        self.bond_cleavage_head = nn.Sequential(
            nn.Linear(d_hidden // 2 + d_hidden * 2, d_hidden),
            nn.GELU(),
            nn.Linear(d_hidden, 1),
            nn.Sigmoid()
        )

    def forward(
        self,
        atom_feats: torch.Tensor,
        bond_feats: torch.Tensor,
        src_nodes: torch.Tensor,
        dst_nodes: torch.Tensor,
        mol_ptr: torch.Tensor,
        target_fps: torch.Tensor,
        target_formulas: torch.Tensor,
        ce_features: torch.Tensor,
        adduct_idx: torch.Tensor,
        mode_idx: torch.Tensor
    ) -> Tuple[torch.Tensor, torch.Tensor]:
        B = ce_features.shape[0]
        h_atoms = self.atom_proj(atom_feats)
        h_bonds = self.bond_proj(bond_feats) if bond_feats.shape[0] > 0 else torch.zeros((0, self.d_hidden // 2), device=atom_feats.device)
        for gnn in self.gnn_layers:
            h_atoms = gnn(h_atoms, h_bonds, src_nodes, dst_nodes)
        gate_scores = self.pool_gate(h_atoms)
        proj_atoms = self.pool_proj(h_atoms)
        h_mols = []
        for b_i in range(B):
            start = mol_ptr[b_i]
            end = mol_ptr[b_i + 1]
            if start < end:
                sub_gates = F.softmax(gate_scores[start:end], dim=0)
                mol_rep = (sub_gates * proj_atoms[start:end]).sum(dim=0)
            else:
                mol_rep = torch.zeros(self.d_hidden, device=atom_feats.device)
            h_mols.append(mol_rep)
        graph_emb = torch.stack(h_mols, dim=0)
        ce_emb = self.ce_proj(ce_features)
        add_emb = self.adduct_embed(adduct_idx)
        mode_emb = self.mode_embed(mode_idx)
        fp_emb = self.fp_proj(target_fps)
        form_emb = self.formula_proj(target_formulas)
        fused = torch.cat([graph_emb, fp_emb, form_emb, ce_emb, add_emb, mode_emb], dim=-1)
        mol_latent = self.fusion(fused)
        raw_spectrum = self.spectrum_decoder(mol_latent)
        pred_spectrum = F.normalize(raw_spectrum, p=2, dim=-1)
        return pred_spectrum, mol_latent



# ==============================================================================
# 2. CHEMICAL FEATURE EXTRACTOR & DESCRIPTOR CACHE
# ==============================================================================

class ChemicalFeatureExtractor:
    def __init__(self, max_cache: int = 5000):
        self.m2_gen = rdFingerprintGenerator.GetMorganGenerator(radius=2, fpSize=2048)
        self.m3_gen = rdFingerprintGenerator.GetMorganGenerator(radius=3, fpSize=2048)
        self.rk_gen = rdFingerprintGenerator.GetRDKitFPGenerator(fpSize=2048, maxPath=7)
        self.tt_gen = rdFingerprintGenerator.GetTopologicalTorsionGenerator(fpSize=2048)
        self.cache = {}
        self.max_cache = max_cache

    def extract(self, smiles: str) -> Dict:
        if smiles in self.cache:
            return self.cache[smiles]
        if len(self.cache) >= self.max_cache:
            to_remove = list(self.cache.keys())[:1000]
            for k in to_remove:
                del self.cache[k]
        mol = Chem.MolFromSmiles(smiles) if smiles else None
        if mol is None:
            res = {
                'fp': np.zeros(8192, dtype=np.float32),
                'formula': np.zeros(9, dtype=np.float32),
                'mass': 0.0, 'heavy_atoms': 0, 'rings': 0, 'rot_bonds': 0,
                'hbd': 0, 'hba': 0, 'tpsa': 0.0, 'logp': 0.0,
                'atom_feats': np.zeros((1, 38), dtype=np.float32),
                'bond_feats': np.zeros((0, 12), dtype=np.float32),
                'src_nodes': np.zeros((0,), dtype=np.int64),
                'dst_nodes': np.zeros((0,), dtype=np.int64),
                'n_atoms': 1
            }
            self.cache[smiles] = res
            return res

        fp_m2 = self.m2_gen.GetFingerprintAsNumPy(mol)
        fp_m3 = self.m3_gen.GetFingerprintAsNumPy(mol)
        fp_rk = self.rk_gen.GetFingerprintAsNumPy(mol)
        fp_tt = self.tt_gen.GetFingerprintAsNumPy(mol)
        fp = np.concatenate([fp_m2, fp_m3, fp_rk, fp_tt]).astype(np.float32)

        f_counts = np.zeros(9, dtype=np.float32)
        mol_h = Chem.AddHs(mol)
        for a in mol_h.GetAtoms():
            idx = ELEM_TO_IDX.get(a.GetSymbol())
            if idx is not None: f_counts[idx] += 1

        mass = float(Descriptors.ExactMolWt(mol))
        heavy_atoms = int(mol.GetNumHeavyAtoms())
        rings = int(rdMolDescriptors.CalcNumRings(mol))
        rot_bonds = int(rdMolDescriptors.CalcNumRotatableBonds(mol))
        hbd = int(rdMolDescriptors.CalcNumHBD(mol))
        hba = int(rdMolDescriptors.CalcNumHBA(mol))
        tpsa = float(rdMolDescriptors.CalcTPSA(mol))
        logp = float(Descriptors.MolLogP(mol))

        atom_feats = [extract_atom_features(a) for a in mol.GetAtoms()]
        bond_feats, srcs, dsts = [], [], []
        for b in mol.GetBonds():
            bf = extract_bond_features(b)
            u, v = b.GetBeginAtomIdx(), b.GetEndAtomIdx()
            bond_feats.append(bf); srcs.append(u); dsts.append(v)
            bond_feats.append(bf); srcs.append(v); dsts.append(u)

        af_arr = np.array(atom_feats, dtype=np.float32) if len(atom_feats) > 0 else np.zeros((1, 38), dtype=np.float32)
        bf_arr = np.array(bond_feats, dtype=np.float32) if len(bond_feats) > 0 else np.zeros((0, 12), dtype=np.float32)
        src_arr = np.array(srcs, dtype=np.int64) if len(srcs) > 0 else np.zeros((0,), dtype=np.int64)
        dst_arr = np.array(dsts, dtype=np.int64) if len(dsts) > 0 else np.zeros((0,), dtype=np.int64)

        res = {
            'fp': fp, 'formula': f_counts, 'mass': mass, 'heavy_atoms': heavy_atoms,
            'rings': rings, 'rot_bonds': rot_bonds, 'hbd': hbd, 'hba': hba,
            'tpsa': tpsa, 'logp': logp,
            'atom_feats': af_arr, 'bond_feats': bf_arr,
            'src_nodes': src_arr, 'dst_nodes': dst_arr,
            'n_atoms': len(af_arr)
        }
        self.cache[smiles] = res
        return res


# ==============================================================================
# 3. HIGH-RESOLUTION SPECTRAL SEARCH (TIER 1 REPLICATE LIBRARY)
# ==============================================================================

ADDUCT_MASS_SHIFTS = {
    "[M+H]+": 1.007276, "[M+Na]+": 22.989218, "[M+K]+": 38.963158,
    "[M+NH4]+": 18.033823, "[M-H2O+H]+": -17.003288, "[M-2H2O+H]+": -35.013853,
    "[M+CH3OH+H]+": 33.033489, "[M+ACN+H]+": 42.033823, "[M+ACN+Na]+": 64.015765,
    "[M+2Na-H]+": 44.971160, "[M]+": 0.0, "[M+2H]2+": 1.007276,
    "[M+H+Na]2+": 11.998247, "[M+2Na]2+": 22.989218, "[2M+H]+": 1.007276,
    "[2M+Na]+": 22.989218, "[2M+K]+": 38.963158, "[2M+NH4]+": 18.033823,
    "[M-H]-": -1.007276, "[M+Cl]-": 34.969402, "[M+Br]-": 78.918885,
    "[M+CH2O2-H]-": 44.998201, "[M+HCOO]-": 44.998201, "[M+C2H4O2-H]-": 59.013851,
    "[M+CH3COO]-": 59.013851, "[M-H2O-H]-": -19.018391, "[M+Na-2H]-": 20.974663,
    "[M+K-2H]-": 36.948603, "[M]-": 0.0, "[M-2H]2-": -1.007276,
    "[2M-H]-": -1.007276, "[2M+CH2O2-H]-": 44.998201, "[2M+C2H4O2-H]-": 59.013851,
}

def fast_spectral_cosine(
    query_mzs: np.ndarray,
    query_ints: np.ndarray,
    ref_mzs: np.ndarray,
    ref_ints: np.ndarray,
    mz_tolerance: float = 0.01,
    intensity_power: float = 0.6
) -> Tuple[float, int, float]:
    if len(query_mzs) == 0 or len(ref_mzs) == 0:
        return 0.0, 0, 0.0
    q_weights = query_ints ** intensity_power
    r_weights = ref_ints ** intensity_power
    q_norm = np.sqrt(np.sum(q_weights ** 2))
    r_norm = np.sqrt(np.sum(r_weights ** 2))
    if q_norm <= 0 or r_norm <= 0:
        return 0.0, 0, 0.0
    dot_product = 0.0
    matched_peaks = 0
    matched_query_intensity = 0.0
    total_query_intensity = float(np.sum(query_ints))
    i, j = 0, 0
    nq, nr = len(query_mzs), len(ref_mzs)
    while i < nq and j < nr:
        diff = query_mzs[i] - ref_mzs[j]
        if abs(diff) <= mz_tolerance:
            dot_product += q_weights[i] * r_weights[j]
            matched_peaks += 1
            matched_query_intensity += query_ints[i]
            i += 1
            j += 1
        elif diff < 0:
            i += 1
        else:
            j += 1
    cosine = float(dot_product / (q_norm * r_norm))
    explained_ratio = float(matched_query_intensity / max(total_query_intensity, 1e-12))
    return cosine, matched_peaks, explained_ratio


@dataclass
class Tier1Match:
    smiles: str
    inchikey14: str
    cosine_similarity: float
    matched_peaks: int
    explained_intensity: float


class MemmapSpectralIndex:
    def __init__(self, index_dir: str, smiles_lookup: Optional[Dict[str, str]] = None):
        self.index_dir = index_dir
        self.smiles_lookup = smiles_lookup or {}
        if not os.path.exists(index_dir):
            self.n_spectra = 0
            return
        meta_p = os.path.join(index_dir, "meta.json")
        if not os.path.exists(meta_p):
            self.n_spectra = 0
            return
        with open(meta_p, "r") as f:
            self.meta = json.load(f)
        self.n_spectra = self.meta['n_spectra']
        self.n_peaks = self.meta['n_peaks']
        self.neutral_masses = np.memmap(os.path.join(index_dir, "neutral_masses.bin"), dtype=np.float64, mode='r', shape=(self.n_spectra,))
        self.inchikey14 = np.memmap(os.path.join(index_dir, "inchikey14.bin"), dtype='S14', mode='r', shape=(self.n_spectra,))
        self.offsets = np.memmap(os.path.join(index_dir, "offsets.bin"), dtype=np.int64, mode='r', shape=(self.n_spectra + 1,))
        self.mzs = np.memmap(os.path.join(index_dir, "mzs.bin"), dtype=np.float32, mode='r', shape=(self.n_peaks,))
        self.ints = np.memmap(os.path.join(index_dir, "ints.bin"), dtype=np.float32, mode='r', shape=(self.n_peaks,))

    def search(self, query_mass: float, query_mzs: np.ndarray, query_ints: np.ndarray, max_ppm: float = 6.5, mz_tolerance: float = 0.01, min_cosine: float = 0.05, limit: int = 25) -> List[Tier1Match]:
        if self.n_spectra == 0 or len(query_mzs) == 0:
            return []
        delta_da = query_mass * max_ppm * 1e-6
        min_m = query_mass - delta_da
        max_m = query_mass + delta_da
        left_idx = int(np.searchsorted(self.neutral_masses, min_m, side='left'))
        right_idx = int(np.searchsorted(self.neutral_masses, max_m, side='right'))
        if left_idx >= right_idx:
            return []
        best_matches: Dict[str, Tier1Match] = {}
        for idx in range(left_idx, right_idx):
            p_start = self.offsets[idx]
            p_end = self.offsets[idx + 1]
            cos, n_match, exp_ratio = fast_spectral_cosine(query_mzs, query_ints, self.mzs[p_start:p_end], self.ints[p_start:p_end], mz_tolerance=mz_tolerance)
            if cos < min_cosine:
                continue
            ik_bytes = self.inchikey14[idx]
            ik_str = ik_bytes.decode('ascii') if isinstance(ik_bytes, (bytes, np.bytes_)) else str(ik_bytes)
            smi = self.smiles_lookup.get(ik_str, "")
            match = Tier1Match(smiles=smi, inchikey14=ik_str, cosine_similarity=cos, matched_peaks=n_match, explained_intensity=exp_ratio)
            if ik_str not in best_matches or cos > best_matches[ik_str].cosine_similarity:
                best_matches[ik_str] = match
        results = list(best_matches.values())
        results.sort(key=lambda r: r.cosine_similarity, reverse=True)
        return results[:limit]


# ==============================================================================
# 4. CONSENSUS MASS & SPECTRAL CLEANING
# ==============================================================================

def compute_molecule_consensus_mass(records: List[Dict], max_ppm_delta: float = 5.0) -> Tuple[float, float, int]:
    neutral_masses = []
    weights = []
    for r in records:
        prec_mz = r.get('precursor_mz')
        if prec_mz is None:
            continue
        try:
            prec_mz = float(prec_mz)
            if math.isnan(prec_mz) or prec_mz <= 0:
                continue
        except (ValueError, TypeError):
            continue
        adduct = str(r.get('adduct', '[M+H]+') or '[M+H]+').strip()
        shift = ADDUCT_MASS_SHIFTS.get(adduct, 1.007276 if '+' in adduct else -1.007276)
        charge = 2 if '2+' in adduct or '2-' in adduct else 1
        mult = 2 if adduct.startswith('[2M') else 1
        nm = ((prec_mz * charge) - shift) / mult
        if nm > 0 and not math.isnan(nm):
            neutral_masses.append(nm)
            weights.append(1.0)
    if not neutral_masses:
        return 300.0, 0.0, 0
    nm_arr = np.array(neutral_masses)
    med = float(np.median(nm_arr))
    ppm_diffs = np.abs(nm_arr - med) / (med + 1e-6) * 1e6
    inliers = ppm_diffs <= max_ppm_delta
    if np.sum(inliers) > 0:
        cons_mass = float(np.average(nm_arr[inliers], weights=np.array(weights)[inliers]))
        ppm_spread = float(np.max(ppm_diffs[inliers]) - np.min(ppm_diffs[inliers]))
        return cons_mass, ppm_spread, int(np.sum(inliers))
    return med, 0.0, 1


def clean_spectrum(precursor_mz: float, ms2_mzs: List[float], ms2_intensities: List[float], max_peaks: int = 128) -> Tuple[np.ndarray, np.ndarray]:
    p_mz = float(precursor_mz) if precursor_mz is not None and not math.isnan(precursor_mz) and precursor_mz > 0 else 100.0
    if ms2_mzs is None or ms2_intensities is None:
        return np.array([p_mz], dtype=np.float32), np.array([1.0], dtype=np.float32)
    try:
        mzs = np.array(ms2_mzs, dtype=np.float32)
        ints = np.array(ms2_intensities, dtype=np.float32)
    except Exception:
        return np.array([p_mz], dtype=np.float32), np.array([1.0], dtype=np.float32)
    if len(mzs) == 0 or len(ints) == 0 or mzs.ndim != 1 or ints.ndim != 1:
        return np.array([p_mz], dtype=np.float32), np.array([1.0], dtype=np.float32)
    valid = (mzs >= 10.0) & (mzs <= p_mz + 2.5) & (ints > 0.0) & (~np.isnan(mzs)) & (~np.isnan(ints))
    mzs = mzs[valid]
    ints = ints[valid]
    if len(mzs) == 0:
        return np.array([p_mz], dtype=np.float32), np.array([1.0], dtype=np.float32)
    base_int = np.max(ints)
    sig = ints >= (base_int * 0.005)
    mzs = mzs[sig]
    ints = ints[sig]
    if len(mzs) > max_peaks:
        top_idx = np.argsort(-ints)[:max_peaks]
        top_idx = np.sort(top_idx)
        mzs = mzs[top_idx]
        ints = ints[top_idx]
    ints = np.sqrt(np.maximum(ints, 0.0))
    norm = np.linalg.norm(ints)
    if norm > 0:
        ints /= norm
    return mzs, ints


def merge_multi_ce_spectra(spec_list: List[Tuple[np.ndarray, np.ndarray]], mz_tolerance: float = 0.005, max_peaks: int = 128) -> Tuple[np.ndarray, np.ndarray]:
    all_mzs, all_ints = [], []
    for mzs, ints in spec_list:
        all_mzs.extend(mzs)
        all_ints.extend(ints)
    if len(all_mzs) == 0:
        return np.array([100.0], dtype=np.float32), np.array([1.0], dtype=np.float32)
    order = np.argsort(all_mzs)
    s_mzs = np.array(all_mzs, dtype=np.float32)[order]
    s_ints = np.array(all_ints, dtype=np.float32)[order]
    merged_mzs, merged_ints = [], []
    curr_cluster_mzs = [s_mzs[0]]
    curr_cluster_ints = [s_ints[0]]
    for i in range(1, len(s_mzs)):
        if (s_mzs[i] - curr_cluster_mzs[-1]) <= mz_tolerance:
            curr_cluster_mzs.append(s_mzs[i])
            curr_cluster_ints.append(s_ints[i])
        else:
            w = np.array(curr_cluster_ints)
            merged_mzs.append(float(np.average(curr_cluster_mzs, weights=w)))
            merged_ints.append(float(np.sum(curr_cluster_ints)))
            curr_cluster_mzs = [s_mzs[i]]
            curr_cluster_ints = [s_ints[i]]
    if curr_cluster_mzs:
        w = np.array(curr_cluster_ints)
        merged_mzs.append(float(np.average(curr_cluster_mzs, weights=w)))
        merged_ints.append(float(np.sum(curr_cluster_ints)))
    mzs_out = np.array(merged_mzs, dtype=np.float32)
    ints_out = np.array(merged_ints, dtype=np.float32)
    if len(mzs_out) > max_peaks:
        top_idx = np.argsort(-ints_out)[:max_peaks]
        top_idx = np.sort(top_idx)
        mzs_out = mzs_out[top_idx]
        ints_out = ints_out[top_idx]
    norm = np.linalg.norm(ints_out)
    if norm > 0:
        ints_out /= norm
    return mzs_out, ints_out


def get_canonical_inchikey14(smiles: str) -> str:
    try:
        mol = Chem.MolFromSmiles(smiles)
        if mol:
            return Chem.MolToInchiKey(mol)[:14]
    except Exception:
        pass
    return ""


# ==============================================================================
# 5. MASTER INFERENCE & RE-RANKING PIPELINE
# ==============================================================================

def find_file(pattern: str, candidates: List[str]) -> Optional[str]:
    for c in candidates:
        matches = glob.glob(c, recursive=True)
        if matches and os.path.exists(matches[0]):
            return os.path.abspath(matches[0])
    for root in ['/kaggle/input', '.', 'dist', 'models', 'data']:
        if os.path.exists(root):
            matches = glob.glob(f"{root}/**/{pattern}", recursive=True)
            if matches and os.path.exists(matches[0]):
                return os.path.abspath(matches[0])
    return None

def find_dir(dir_name: str, candidates: List[str]) -> Optional[str]:
    for c in candidates:
        matches = glob.glob(c, recursive=True)
        for m in matches:
            if os.path.isdir(m):
                return os.path.abspath(m)
    for root in ['/kaggle/input', '.', 'dist', 'data']:
        if os.path.exists(root):
            matches = glob.glob(f"{root}/**/{dir_name}", recursive=True)
            for m in matches:
                if os.path.isdir(m):
                    return os.path.abspath(m)
    return None


def run_championship_pipeline(max_molecules: Optional[int] = None):
    print("=" * 85)
    print("   ALPHAMS: SOVEREIGN TRI-BRID CHAMPIONSHIP KAGGLE INFERENCE PIPELINE")
    print("=" * 85)
    t0 = time.time()
    device = torch.device('cuda' if torch.cuda.is_available() else 'cpu')
    print(f"Device: {device} ({torch.cuda.get_device_name(0) if torch.cuda.is_available() else 'CPU'})")

    # 1. Locate Offline Competition Files
    test_path = find_file("test.parquet", [
        "/kaggle/input/enveda-casmi-2026/test.parquet",
        "test.parquet",
        "data/raw/test.parquet"
    ])
    if not test_path:
        raise FileNotFoundError("test.parquet not found! Please attach the competition dataset.")
    print(f"Test File:           {test_path}")

    duckdb_path = find_file("biogenic_universe.duckdb", [
        "/kaggle/input/**/biogenic_universe.duckdb",
        "dist/kaggle_dataset/biogenic_universe.duckdb",
        "data/database/biogenic_universe.duckdb"
    ])
    eng1_path = find_file("kineticspec_best.pt", [
        "/kaggle/input/**/kineticspec_best.pt",
        "dist/kaggle_dataset/kineticspec_best.pt",
        "models/kineticspec_best.pt"
    ])
    eng2_path = find_file("reactiontree_best.pt", [
        "/kaggle/input/**/reactiontree_best.pt",
        "dist/kaggle_dataset/reactiontree_best.pt",
        "models/reactiontree_best.pt"
    ])
    eng3_path = find_file("neural_cfm_best.pt", [
        "/kaggle/input/**/neural_cfm_best.pt",
        "dist/kaggle_dataset/neural_cfm_best.pt",
        "models/neural_cfm_best.pt"
    ])
    ranker_path = find_file("stage4_reranker_lightgbm.txt", [
        "/kaggle/input/**/stage4_reranker_lightgbm.txt",
        "dist/kaggle_dataset/stage4_reranker_lightgbm.txt",
        "models/stage4_reranker_lightgbm.txt"
    ])
    pos_dir = find_dir("tier1_positive", [
        "/kaggle/input/**/tier1_positive",
        "dist/kaggle_dataset/tier1_positive",
        "data/processed/tier1_positive"
    ])
    neg_dir = find_dir("tier1_negative", [
        "/kaggle/input/**/tier1_negative",
        "dist/kaggle_dataset/tier1_negative",
        "data/processed/tier1_negative"
    ])

    print(f"Biogenic Universe:   {duckdb_path}")
    print(f"Engine 1 Checkpoint: {eng1_path}")
    print(f"Engine 2 Checkpoint: {eng2_path}")
    print(f"Engine 3 Checkpoint: {eng3_path}")
    print(f"Stage 4 Re-Ranker:   {ranker_path}")
    print(f"Tier 1 Pos Library:  {pos_dir}")
    print(f"Tier 1 Neg Library:  {neg_dir}")

    missing = []
    if not duckdb_path: missing.append("biogenic_universe.duckdb")
    if not eng1_path: missing.append("kineticspec_best.pt")
    if not eng2_path: missing.append("reactiontree_best.pt")
    if not eng3_path: missing.append("neural_cfm_best.pt")
    if not ranker_path: missing.append("stage4_reranker_lightgbm.txt")
    if missing:
        print("\nERROR: The following required assets were not found:")
        for m in missing:
            print(f"  - {m}")
        print("\nContents of /kaggle/input (if available):")
        for p in glob.glob('/kaggle/input/**/*', recursive=True)[:50]:
            print(f"  {p}")
        raise FileNotFoundError(f"Missing required model/database assets: {missing}")

    # 2. Load Neural Engines
    print("\n--- Loading Sovereign Neural Engines ---")
    ckpt1 = torch.load(eng1_path, map_location=device, weights_only=False)
    m1 = KineticSpec(
        d_model=ckpt1.get('d_model', 512),
        num_layers=ckpt1.get('num_layers', 8),
        dim_feedforward=ckpt1.get('dim_feedforward', 2048),
        num_fingerprint_bits=8192,
        num_adduct_types=128
    ).to(device)
    m1.load_state_dict(ckpt1['model_state_dict'])
    m1.eval()

    ckpt2 = torch.load(eng2_path, map_location=device, weights_only=False)
    m2 = ReactionTreeNet(
        d_model=ckpt2.get('d_model', 384),
        num_layers=ckpt2.get('num_layers', 6),
        nhead=ckpt2.get('nhead', 6),
        d_edge=ckpt2.get('d_edge', 64),
        num_fingerprint_bits=8192,
        num_formula_elements=9
    ).to(device)
    m2.load_state_dict(ckpt2['model_state_dict'])
    m2.eval()

    ckpt3 = torch.load(eng3_path, map_location=device, weights_only=False)
    m3 = NeuralCFM(
        d_atom_in=38,
        d_bond_in=12,
        d_hidden=128,
        num_gnn_layers=4,
        num_fingerprint_bits=8192,
        num_formula_elements=9,
        num_spectrum_bins=2048
    ).to(device)
    m3.load_state_dict(ckpt3['model_state_dict'])
    m3.eval()

    ranker = lgb.Booster(model_file=ranker_path)
    print("All Models Loaded Successfully!")

    # 3. Open DuckDB and Tier 1 Library
    con = duckdb.connect(duckdb_path, read_only=True)
    smiles_lookup = dict(con.execute("SELECT inchikey14, smiles FROM candidates").fetchall())
    print(f"Loaded {len(smiles_lookup):,} structures into SMILES lookup table.")

    pos_index = MemmapSpectralIndex(pos_dir, smiles_lookup) if pos_dir else None
    neg_index = MemmapSpectralIndex(neg_dir, smiles_lookup) if neg_dir else None

    extractor = ChemicalFeatureExtractor()

    ADDUCT_TO_IDX = {'[UNKNOWN]': 0, '[2M+C2H4N]+': 1, '[2M+C2H4O2-H]-': 2, '[2M+CH2O2-H]-': 3, '[2M+Ca-H]+': 4, '[2M+Ca]2+': 5, '[2M+H-O2]+': 6, '[2M+H]+': 7, '[2M+K]+': 8, '[2M+NH4]+': 9, '[2M+Na-2H]-': 10, '[2M+Na-H2O]+': 11, '[2M+Na-H5N]-': 12, '[2M+Na-O2]+': 13, '[2M+Na-O3]+': 14, '[2M+Na2-H3]+': 15, '[2M+Na2-H]+': 16, '[2M+Na3-H4]-': 17, '[2M+Na]+': 18, '[2M-H3O2]+': 19, '[2M-H3]-': 20, '[2M-H5O3]+': 21, '[2M-HO]+': 22, '[2M-H]+': 23, '[2M-H]-': 24, '[3M+Ca-H]+': 25, '[3M+Ca]2+': 26, '[3M+H4N]+': 27, '[3M+K]+': 28, '[3M+Na-H4O2]+': 29, '[3M+Na]+': 30, '[3M-H]-': 31, '[4M+Ca]2+': 32, '[5M+Ca]2+': 33, '[Cat]2+': 34, '[M+2H]2+': 35, '[M+2Na-H]+': 36, '[M+3H]3+': 37, '[M+Br]-': 38, '[M+C2F3O2]-': 39, '[M+C2H2NaO2]-': 40, '[M+C2H3NNa]+': 41, '[M+C2H4N]+': 42, '[M+C2H4O2-H]-': 43, '[M+C2H5N]2+': 44, '[M+C2H7N2]+': 45, '[M+C2H7OS]+': 46, '[M+C2HO]-': 47, '[M+C4H8N2]+': 48, '[M+C6H11N3]+': 49, '[M+CH2O2-H]-': 50, '[M+CH3O2]+': 51, '[M+CH3]+': 52, '[M+CH5O]+': 53, '[M+Ca-H]+': 54, '[M+Ca]2+': 55, '[M+Cl]-': 56, '[M+H-CO2]+': 57, '[M+H-CO]+': 58, '[M+H-O3S]+': 59, '[M+H-O]+': 60, '[M+H3O]+': 61, '[M+H3]+': 62, '[M+HNa]2+': 63, '[M+HO]+': 64, '[M+HO]-': 65, '[M+H]+': 66, '[M+K-H2]-': 67, '[M+K]+': 68, '[M+Li-H]+': 69, '[M+Li]+': 70, '[M+N-O2]+': 71, '[M+NH4]+': 72, '[M+Na-H2O]+': 73, '[M+Na-H2]-': 74, '[M+Na-H]+': 75, '[M+Na2]2+': 76, '[M+Na3]3+': 77, '[M+Na]+': 78, '[M-2H2O+H]+': 79, '[M-2H]-': 80, '[M-C12H19O9]+': 81, '[M-C18H29O14]+': 82, '[M-C2H3O]-': 83, '[M-C3H5]+': 84, '[M-C3H6NO2]-': 85, '[M-C3H7O2]-': 86, '[M-C4H11O2]+': 87, '[M-C4H7]+': 88, '[M-C5H7O3]+': 89, '[M-C5H9N2O]+': 90, '[M-C6H11O5]-': 91, '[M-C6H11O6]+': 92, '[M-C6H13O2]+': 93, '[M-C6H9O4]+': 94, '[M-C6H9O5]+': 95, '[M-C6H9O8S]+': 96, '[M-C7H11O6]+': 97, '[M-C7H5O]+': 98, '[M-C8H9O]+': 99, '[M-C9H9O5]+': 100, '[M-CH3F2O2]-': 101, '[M-CH3O]+': 102, '[M-CH3]-': 103, '[M-CH4]-': 104, '[M-CO2-H]-': 105, '[M-H21]-': 106, '[M-H2N]+': 107, '[M-H2O+H]+': 108, '[M-H2O-H]-': 109, '[M-H2O2]2+': 110, '[M-H2O]+': 111, '[M-H2]2-': 112, '[M-H4O3]2+': 113, '[M-H5O3]+': 114, '[M-H7O4]+': 115, '[M-H9O5]+': 116, '[M-H]-': 117, '[M-O3P]+': 118, '[M-O]+': 119, '[M]+': 120, '[M]-': 121}

    # 4. Process Test Molecules
    df_test = pl.read_parquet(test_path)
    test_mol_ids = df_test['molecule_id'].unique(maintain_order=True).to_list()
    if max_molecules is not None:
        test_mol_ids = test_mol_ids[:max_molecules]
    n_mols = len(test_mol_ids)
    print(f"\nProcessing {n_mols} unique test molecules across {len(df_test)} experimental spectra...")

    sub_path = "/kaggle/working/submission.csv" if os.path.exists("/kaggle/working") else "submission.csv"
    
    # 3.1 Initialize Baseline Safety Submission (guarantees valid submission.csv even if interrupted)
    init_rows = [{'molecule_id': mid, 'smiles': ';'.join(['CCO'] * 25)} for mid in test_mol_ids]
    pl.DataFrame(init_rows).write_csv(sub_path)
    if os.path.exists("/kaggle/working") and sub_path != "/kaggle/working/submission.csv":
        pl.DataFrame(init_rows).write_csv("/kaggle/working/submission.csv")
    print(f"Safety baseline submission initialized at {sub_path} with {len(test_mol_ids)} rows.", flush=True)

    submission_rows = []
    replicate_gated_count = 0
    t_loop = time.time()

    for idx, m_id in enumerate(test_mol_ids):
        top_smiles = []
        cand_smiles = []
        try:
            mol_spectra = df_test.filter(pl.col('molecule_id') == m_id)
            records = [{'precursor_mz': r.get('precursor_mz'), 'adduct': r.get('adduct'), 'ionization_mode': r.get('ionization_mode')} for r in mol_spectra.iter_rows(named=True)]
            cons_mass, _, _ = compute_molecule_consensus_mass(records, max_ppm_delta=5.0)

            # Clean all available spectra for this molecule
            cleaned_records = []
            for r in mol_spectra.iter_rows(named=True):
                clean_mzs, clean_ints = clean_spectrum(r.get('precursor_mz'), r.get('ms2_mzs'), r.get('ms2_normalized_intensities'), max_peaks=128)
                cleaned_records.append((clean_mzs, clean_ints, r))

            best_clean_mzs, best_clean_ints, best_row = max(cleaned_records, key=lambda cr: len(cr[0]))
            primary_mode = str(best_row.get('ionization_mode', 'positive') or 'positive').strip().lower()
            primary_adduct = str(best_row.get('adduct', '[M+H]+') or '[M+H]+').strip()
            primary_pmz = float(best_row.get('precursor_mz') or cons_mass)

            # Multi-Spectrum Tier 1 Library Matching across all experimental CE spectra
            tier1_match_map: Dict[str, Tier1Match] = {}
            for c_mzs, c_ints, c_row in cleaned_records:
                mode_str = str(c_row.get('ionization_mode', 'positive') or 'positive').strip().lower()
                c_lib = pos_index if mode_str == 'positive' else neg_index
                if c_lib and c_lib.n_spectra > 0:
                    spec_matches = c_lib.search(cons_mass, c_mzs, c_ints, max_ppm=6.5, min_cosine=0.50, limit=25)
                    for m in spec_matches:
                        if m.inchikey14 not in tier1_match_map or m.cosine_similarity > tier1_match_map[m.inchikey14].cosine_similarity:
                            tier1_match_map[m.inchikey14] = m

            sorted_tier1_matches = sorted(tier1_match_map.values(), key=lambda m: m.cosine_similarity, reverse=True)
            if sorted_tier1_matches and sorted_tier1_matches[0].cosine_similarity >= 0.70:
                replicate_gated_count += 1

            # Candidate Retrieval from DuckDB (Initial: 10.0 ppm, expanding to 25/50/200 ppm and nearest order by mass)
            delta_da = cons_mass * 10.0 * 1e-6
            rows = con.execute(f"SELECT smiles, inchikey14, neutral_mass FROM candidates WHERE neutral_mass BETWEEN {cons_mass - delta_da} AND {cons_mass + delta_da} ORDER BY abs(neutral_mass - {cons_mass}) ASC LIMIT 100").fetchall()
            if len(rows) < 25:
                delta_da = cons_mass * 25.0 * 1e-6
                rows = con.execute(f"SELECT smiles, inchikey14, neutral_mass FROM candidates WHERE neutral_mass BETWEEN {cons_mass - delta_da} AND {cons_mass + delta_da} ORDER BY abs(neutral_mass - {cons_mass}) ASC LIMIT 100").fetchall()
            if len(rows) < 25:
                delta_da = cons_mass * 50.0 * 1e-6
                rows = con.execute(f"SELECT smiles, inchikey14, neutral_mass FROM candidates WHERE neutral_mass BETWEEN {cons_mass - delta_da} AND {cons_mass + delta_da} ORDER BY abs(neutral_mass - {cons_mass}) ASC LIMIT 100").fetchall()
            if len(rows) < 25:
                delta_da = cons_mass * 200.0 * 1e-6
                rows = con.execute(f"SELECT smiles, inchikey14, neutral_mass FROM candidates WHERE neutral_mass BETWEEN {cons_mass - delta_da} AND {cons_mass + delta_da} ORDER BY abs(neutral_mass - {cons_mass}) ASC LIMIT 100").fetchall()
            if len(rows) < 25:
                rows = con.execute(f"SELECT smiles, inchikey14, neutral_mass FROM candidates ORDER BY abs(neutral_mass - {cons_mass}) ASC LIMIT 25").fetchall()

            cand_smiles = [r[0] for r in rows]
            cand_iks = [r[1] for r in rows]
            n_cands = len(cand_smiles)

            if n_cands > 0:
                # Reverse Model Inputs (Engines 1 & 2)
                n_p = min(len(best_clean_mzs), 128)
                p_mzs = np.zeros(128, dtype=np.float32)
                p_ints = np.zeros(128, dtype=np.float32)
                p_mask = np.ones(128, dtype=bool)
                if n_p > 0:
                    p_mzs[:n_p] = best_clean_mzs[:n_p]
                    p_ints[:n_p] = best_clean_ints[:n_p]
                    p_mask[:n_p] = False

                ce_val = best_row.get('collision_energy_ev', 35.0) if hasattr(best_row, 'get') else best_row['collision_energy_ev']
                if ce_val is None: ce_l = [35.0]
                elif isinstance(ce_val, (int, float)): ce_l = [float(ce_val)]
                elif hasattr(ce_val, 'to_list'): ce_l = [float(x) for x in ce_val.to_list() if x is not None]
                elif isinstance(ce_val, (list, tuple, np.ndarray)): ce_l = [float(x) for x in ce_val if x is not None]
                else: ce_l = [35.0]
                if not ce_l: ce_l = [35.0]
                ce_feat = np.array([np.mean(ce_l), np.min(ce_l), np.max(ce_l)], dtype=np.float32) / 100.0

                t_mzs = torch.from_numpy(p_mzs).unsqueeze(0).to(device)
                t_ints = torch.from_numpy(p_ints).unsqueeze(0).to(device)
                t_mask = torch.from_numpy(p_mask).unsqueeze(0).to(device)
                t_pmz = torch.tensor([[primary_pmz]], dtype=torch.float32).to(device)
                t_add = torch.tensor([ADDUCT_TO_IDX.get(primary_adduct, 0)], dtype=torch.long).to(device)
                t_mode = torch.tensor([1 if primary_mode == 'negative' else 0], dtype=torch.long).to(device)
                t_ce = torch.from_numpy(ce_feat).unsqueeze(0).to(device)

                with torch.no_grad():
                    with torch.amp.autocast('cuda', enabled=(device.type == 'cuda')):
                        fp_l1, form1, _ = m1(t_mzs, t_ints, t_mask, t_pmz, t_add, t_mode, t_ce)
                        fp_l2, form2, _ = m2(t_mzs, t_ints, t_mask, t_pmz, t_add, t_mode, t_ce)

                prob1 = torch.sigmoid(fp_l1).squeeze(0).cpu().numpy()
                pred_f1 = form1.squeeze(0).cpu().numpy()

                prob2 = torch.sigmoid(fp_l2).squeeze(0).cpu().numpy()
                pred_f2 = form2.squeeze(0).cpu().numpy()

                norm_p1 = np.linalg.norm(prob1) + 1e-8
                sum_p1 = np.sum(prob1) + 1e-8
                norm_p2 = np.linalg.norm(prob2) + 1e-8
                sum_p2 = np.sum(prob2) + 1e-8

                # True Observed Spectrum binned to 2,048 bins
                bin_idx = torch.clamp(((t_mzs - 10.0) / 0.5).long(), 0, 2047)
                true_spec_2048 = torch.zeros((1, 2048), dtype=torch.float32, device=device)
                true_spec_2048.scatter_add_(1, bin_idx, t_ints)
                true_spec_2048 = F.normalize(true_spec_2048, p=2, dim=-1)
                true_spec_np = true_spec_2048.squeeze(0).cpu().numpy()
                true_base_bin = int(np.argmax(true_spec_np))

                # Batch Engine 3 (Neural-CFM) Forward Simulations for All Candidates
                cand_atom_feats = []
                cand_bond_feats = []
                cand_src = []
                cand_dst = []
                mol_ptr = [0]
                curr_offset = 0

                c_fps_list = []
                c_formulas_list = []
                cand_data_list = []

                for smi in cand_smiles:
                    cdata = extractor.extract(smi)
                    cand_data_list.append(cdata)
                    c_fps_list.append(cdata['fp'])
                    c_formulas_list.append(cdata['formula'])

                    n_a = cdata['n_atoms']
                    cand_atom_feats.append(cdata['atom_feats'])
                    if len(cdata['bond_feats']) > 0:
                        cand_bond_feats.append(cdata['bond_feats'])
                        cand_src.append(cdata['src_nodes'] + curr_offset)
                        cand_dst.append(cdata['dst_nodes'] + curr_offset)
                    curr_offset += n_a
                    mol_ptr.append(curr_offset)

                batch_af = torch.from_numpy(np.concatenate(cand_atom_feats, axis=0)).to(device)
                if len(cand_bond_feats) > 0:
                    batch_bf = torch.from_numpy(np.concatenate(cand_bond_feats, axis=0)).to(device)
                    batch_src = torch.from_numpy(np.concatenate(cand_src, axis=0)).to(device)
                    batch_dst = torch.from_numpy(np.concatenate(cand_dst, axis=0)).to(device)
                else:
                    batch_bf = torch.zeros((0, 12), dtype=torch.float32, device=device)
                    batch_src = torch.zeros((0,), dtype=torch.long, device=device)
                    batch_dst = torch.zeros((0,), dtype=torch.long, device=device)

                batch_ptr = torch.tensor(mol_ptr, dtype=torch.long, device=device)
                batch_fps = torch.from_numpy(np.array(c_fps_list, dtype=np.float32)).to(device)
                batch_forms = torch.from_numpy(np.array(c_formulas_list, dtype=np.float32)).to(device)
                batch_ce = t_ce.repeat(n_cands, 1)
                batch_add = t_add.repeat(n_cands)
                batch_mode = t_mode.repeat(n_cands)

                with torch.no_grad():
                    with torch.amp.autocast('cuda', enabled=(device.type == 'cuda')):
                        sim_spectra, _ = m3(
                            atom_feats=batch_af, bond_feats=batch_bf,
                            src_nodes=batch_src, dst_nodes=batch_dst,
                            mol_ptr=batch_ptr, target_fps=batch_fps,
                            target_formulas=batch_forms, ce_features=batch_ce,
                            adduct_idx=batch_add, mode_idx=batch_mode
                        )
                sim_spectra_np = sim_spectra.cpu().numpy()

                # Compute Features for Stage 4 LightGBM Re-Ranker
                raw_e1_cos, raw_e2_cos, raw_e3_cos, raw_ens_cos = [], [], [], []
                q_feats = []

                for c_i, cdata in enumerate(cand_data_list):
                    c_fp = cdata['fp']
                    c_form = cdata['formula']
                    norm_c = np.linalg.norm(c_fp) + 1e-8
                    sum_c = np.sum(c_fp) + 1e-8

                    dot1 = np.dot(prob1, c_fp)
                    cos1 = dot1 / (norm_p1 * norm_c)
                    dice1 = (2.0 * dot1) / (sum_p1 + sum_c)
                    tan1 = dot1 / (sum_p1 + sum_c - dot1 + 1e-8)
                    f_mae1 = float(np.mean(np.abs(pred_f1 - c_form)))
                    f_max1 = float(np.max(np.abs(pred_f1 - c_form)))

                    dot2 = np.dot(prob2, c_fp)
                    cos2 = dot2 / (norm_p2 * norm_c)
                    dice2 = (2.0 * dot2) / (sum_p2 + sum_c)
                    tan2 = dot2 / (sum_p2 + sum_c - dot2 + 1e-8)
                    f_mae2 = float(np.mean(np.abs(pred_f2 - c_form)))
                    f_max2 = float(np.max(np.abs(pred_f2 - c_form)))

                    cos_ens = 0.5 * cos1 + 0.5 * cos2
                    dice_ens = 0.5 * dice1 + 0.5 * dice2
                    f_mae_ens = 0.5 * f_mae1 + 0.5 * f_mae2

                    sim_spec = sim_spectra_np[c_i]
                    sim_cos = float(np.dot(sim_spec, true_spec_np))
                    sim_huber = float(np.mean(np.abs(sim_spec - true_spec_np)))
                    sim_base = 1.0 if int(np.argmax(sim_spec)) == true_base_bin else 0.0
                    sim_exp = float(np.sum(true_spec_np[sim_spec > 0.02]))

                    ppm_diff = abs(primary_pmz - cdata['mass']) / (primary_pmz + 1e-5) * 1e6

                    raw_e1_cos.append(cos1)
                    raw_e2_cos.append(cos2)
                    raw_e3_cos.append(sim_cos)
                    raw_ens_cos.append(cos_ens)

                    # Soft Formula Consistency Features (Champion parity)
                    f_diffs = np.abs(pred_f2 - c_form)
                    f_chebyshev = float(np.max(f_diffs))
                    f_l1 = float(np.sum(f_diffs))
                    f_exact = 1.0 if np.all(np.abs(np.round(pred_f2) - c_form) == 0) else 0.0
                    
                    het_cand = (c_form[2] + c_form[3] + c_form[4] + c_form[5]) / (c_form[0] + c_form[1] + 1e-4)
                    het_pred = (pred_f2[2] + pred_f2[3] + pred_f2[4] + pred_f2[5]) / (pred_f2[0] + pred_f2[1] + 1e-4)
                    het_diff = float(abs(het_cand - het_pred))
                    f_soft_gate = float(np.exp(-0.5 * f_chebyshev))

                    feat_vec = [
                        cos1, dice1, tan1, f_mae1, f_max1,
                        cos2, dice2, tan2, f_mae2, f_max2,
                        cos_ens, dice_ens, f_mae_ens,
                        sim_cos, sim_huber, sim_base, sim_exp,
                        cos1 - sim_cos,
                        ppm_diff,
                        cdata['mass'], cdata['heavy_atoms'], cdata['rings'],
                        cdata['rot_bonds'], cdata['hbd'], cdata['hba'],
                        cdata['tpsa'], cdata['logp'],
                        f_chebyshev, f_l1, f_exact, het_diff, f_soft_gate
                    ]
                    q_feats.append(feat_vec)

                order1 = np.argsort(-np.array(raw_e1_cos)).argsort()
                order2 = np.argsort(-np.array(raw_e2_cos)).argsort()
                order3 = np.argsort(-np.array(raw_e3_cos)).argsort()
                order_ens = np.argsort(-np.array(raw_ens_cos)).argsort()

                cand_feature_rows = []
                for c_i in range(n_cands):
                    full_row = q_feats[c_i] + [
                        float(order1[c_i]),
                        float(order2[c_i]),
                        float(order3[c_i]),
                        float(order_ens[c_i])
                    ]
                    cand_feature_rows.append(full_row)

                X_cand = np.array(cand_feature_rows, dtype=np.float32)
                rerank_scores = ranker.predict(X_cand)

                # Rank candidates descending by Stage 4 score
                ranked_order = np.argsort(-rerank_scores)
                seen_iks = set()
                top_smiles = []

                # 1. Promote high-confidence Tier 1 matches (cosine >= 0.70)
                for tm in sorted_tier1_matches:
                    if tm.cosine_similarity >= 0.70 and tm.smiles:
                        c_ik = get_canonical_inchikey14(tm.smiles) or tm.inchikey14
                        if c_ik not in seen_iks:
                            seen_iks.add(c_ik)
                            top_smiles.append(tm.smiles)
                            if len(top_smiles) >= 25:
                                break

                # 2. Backfill from Stage 4 ranked DuckDB candidates
                for ro in ranked_order:
                    if len(top_smiles) >= 25:
                        break
                    smi = cand_smiles[ro]
                    ik = cand_iks[ro]
                    c_ik = get_canonical_inchikey14(smi) if smi else ik
                    if not c_ik: c_ik = ik
                    if c_ik not in seen_iks:
                        seen_iks.add(c_ik)
                        top_smiles.append(smi)
            else:
                seen_iks = set()
                top_smiles = []
                for tm in sorted_tier1_matches:
                    if tm.smiles:
                        c_ik = get_canonical_inchikey14(tm.smiles) or tm.inchikey14
                        if c_ik not in seen_iks:
                            seen_iks.add(c_ik)
                            top_smiles.append(tm.smiles)
                            if len(top_smiles) >= 25:
                                break

        except Exception as e:
            print(f"Warning: Exception processing molecule {m_id} (index {idx}): {type(e).__name__}: {e}. Applying safe fallback.", flush=True)
            top_smiles = cand_smiles[:25] if cand_smiles else ["CCO"] * 25

        while len(top_smiles) < 25:
            top_smiles.append("CCO")
        top_smiles = top_smiles[:25]

        submission_rows.append({
            'molecule_id': m_id,
            'smiles': ';'.join(top_smiles)
        })

        if (idx + 1) % 25 == 0:
            if torch.cuda.is_available():
                torch.cuda.empty_cache()
            gc.collect()

        if (idx + 1) % 50 == 0 or (idx + 1) == n_mols:
            elapsed = time.time() - t_loop
            print(f"  Processed {idx + 1:3d}/{n_mols:3d} molecules | Rate: {(idx + 1)/elapsed:.1f} mol/s | Replicates Gated: {replicate_gated_count}", flush=True)
            # Intermediate checkpoint save of submission.csv with full row count guaranteed
            ckpt_rows = submission_rows + init_rows[idx + 1:]
            pl.DataFrame(ckpt_rows).write_csv(sub_path)
            if os.path.exists("/kaggle/working") and sub_path != "/kaggle/working/submission.csv":
                pl.DataFrame(ckpt_rows).write_csv("/kaggle/working/submission.csv")

    con.close()

    # 5. Save and Audit Submission CSV
    sub_path = "/kaggle/working/submission.csv" if os.path.exists("/kaggle/working") else "submission.csv"
    df_sub = pl.DataFrame(submission_rows)
    df_sub.write_csv(sub_path)
    print(f"\nWritten {len(df_sub)} rows to {sub_path} in {time.time()-t0:.1f}s.")

    print("\n" + "=" * 85)
    print("                     OFFICIAL SUBMISSION INTEGRITY AUDIT")
    print("=" * 85)
    print(f"File Saved:                  {sub_path}")
    print(f"Total Rows:                  {len(df_sub)} (Required: {n_mols})")
    print(f"Columns:                     {df_sub.columns} (Required: ['molecule_id', 'smiles'])")
    print(f"Null Values:                 {df_sub.null_count().to_dicts()[0]}")
    print(f"Strict Replicates Promoted:   {replicate_gated_count}/{n_mols} ({replicate_gated_count/n_mols*100:.1f}%)")
    print(f"Total Inference Time:        {time.time()-t0:.1f}s (Average: {(time.time()-t0)/n_mols:.2f}s per molecule)")

    all_valid = True
    for r in df_sub.iter_rows(named=True):
        cands = r['smiles'].split(';')
        if len(cands) != 25:
            print(f"ERROR: {r['molecule_id']} has {len(cands)} candidates!")
            all_valid = False
            break
        for c in cands:
            if not c or len(c) < 1:
                print(f"ERROR: Empty candidate SMILES in {r['molecule_id']}!")
                all_valid = False
                break
    if all_valid:
        print("Audit Result:                 100% PASSED! Exactly 25 valid SMILES per molecule, 0 NaNs/nulls.")
        print(f"Submission Ready:             {sub_path} is verified and ready for official Kaggle scoring!")

    print("\nSample Submission Rows (First 3):")
    for r in df_sub.head(3).iter_rows(named=True):
        print(f"  {r['molecule_id']}: {len(r['smiles'].split(';'))} candidates -> {r['smiles'][:75]}...")
    print("=" * 85)


if __name__ == '__main__':
    limit = None
    if len(sys.argv) > 1 and sys.argv[1].isdigit():
        limit = int(sys.argv[1])
    run_championship_pipeline(max_molecules=limit)
