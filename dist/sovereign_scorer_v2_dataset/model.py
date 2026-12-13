"""Standalone model definition for Sovereign Scorer V2 / V2.2 / V2.3 / V2.4 / V2.5 / V2.6 / Ensemble."""
import math
import torch
from torch import nn
from torch.nn import functional as F


class _BaseScorerV22(nn.Module):
    """4-layer [CLS]-pooled dual-tower spectrum-to-structure scorer (V2 / V2.2)."""

    def __init__(self, cfg):
        super().__init__()
        d = cfg['width']
        self.cfg = cfg
        self.register_buffer('freq', 2.0 ** torch.arange(10).float())
        self.peak = nn.Linear(44, d)
        self.meta = nn.Sequential(nn.Linear(4, d), nn.GELU(), nn.Linear(d, d))
        self.adduct = nn.Embedding(16, d)
        self.cls = nn.Parameter(torch.zeros(1, 1, d))
        layer = nn.TransformerEncoderLayer(
            d, cfg['heads'], d * 4, cfg['dropout'], batch_first=True, norm_first=True
        )
        self.transformer = nn.TransformerEncoder(layer, cfg['layers'], enable_nested_tensor=False)
        self.norm = nn.LayerNorm(d)
        self.spec_projection = nn.Linear(d, cfg['embedding'])
        self.fp_head = nn.Linear(d, cfg['fp2_bits'])
        self.molecule = nn.Sequential(
            nn.Linear(cfg['mol_in_dims'], 768),
            nn.LayerNorm(768),
            nn.GELU(),
            nn.Dropout(cfg['dropout']),
            nn.Linear(768, 384),
            nn.LayerNorm(384),
            nn.GELU(),
            nn.Dropout(cfg['dropout']),
            nn.Linear(384, cfg['embedding']),
        )

    def encode_spectra(self, x, lengths, meta, adduct):
        a = x[:, :, [0, 3]].unsqueeze(-1) * self.freq * torch.pi
        p = torch.cat([x, a.sin().flatten(2), a.cos().flatten(2)], dim=-1)
        tokens = self.peak(p)
        cls = self.cls.expand(len(x), -1, -1) + self.meta(meta)[:, None] + self.adduct(adduct)[:, None]
        tokens = torch.cat([cls, tokens], dim=1)
        mask = torch.arange(x.shape[1] + 1, device=x.device)[None] > lengths[:, None]
        h = self.norm(self.transformer(tokens, src_key_padding_mask=mask)[:, 0])
        return F.normalize(self.spec_projection(h), dim=-1), self.fp_head(h)

    def encode_molecules(self, mol_feat):
        return F.normalize(self.molecule(mol_feat), dim=-1)


class _ScorerV23(nn.Module):
    """6-layer [CLS]+Mean-pooled dual-tower scorer (V2.3 fp2-only and V2.4/V2.5/V2.6 multi-FP)."""

    def __init__(self, cfg):
        super().__init__()
        d = cfg['width']
        h1, h2 = cfg.get('mol_hidden', [1024, 512])
        aux_bits = int(cfg.get('aux_bits', cfg['fp2_bits']))
        self.cfg = cfg
        self.register_buffer('freq', 2.0 ** torch.arange(10).float())
        self.peak = nn.Linear(44, d)
        self.meta = nn.Sequential(nn.Linear(4, d), nn.GELU(), nn.Linear(d, d))
        self.adduct = nn.Embedding(16, d)
        self.cls = nn.Parameter(torch.zeros(1, 1, d))
        layer = nn.TransformerEncoderLayer(
            d, cfg['heads'], d * 4, cfg['dropout'], batch_first=True, norm_first=True
        )
        self.transformer = nn.TransformerEncoder(layer, cfg['layers'], enable_nested_tensor=False)
        self.norm = nn.LayerNorm(d)
        self.spec_projection = nn.Linear(d * 2, cfg['embedding'])
        self.fp_head = nn.Linear(d * 2, aux_bits)
        self.molecule = nn.Sequential(
            nn.Linear(cfg['mol_in_dims'], h1),
            nn.LayerNorm(h1),
            nn.GELU(),
            nn.Dropout(cfg['dropout']),
            nn.Linear(h1, h2),
            nn.LayerNorm(h2),
            nn.GELU(),
            nn.Dropout(cfg['dropout']),
            nn.Linear(h2, cfg['embedding']),
        )

    def encode_spectra(self, x, lengths, meta, adduct):
        a = x[:, :, [0, 3]].unsqueeze(-1) * self.freq * torch.pi
        p = torch.cat([x, a.sin().flatten(2), a.cos().flatten(2)], dim=-1)
        tokens = self.peak(p)
        cls = self.cls.expand(len(x), -1, -1) + self.meta(meta)[:, None] + self.adduct(adduct)[:, None]
        tokens = torch.cat([cls, tokens], dim=1)
        mask = torch.arange(x.shape[1] + 1, device=x.device)[None] > lengths[:, None]
        out = self.norm(self.transformer(tokens, src_key_padding_mask=mask))
        cls_h = out[:, 0]
        peak_valid = (~mask[:, 1:]).unsqueeze(-1).to(out.dtype)
        mean_h = (out[:, 1:] * peak_valid).sum(dim=1) / peak_valid.sum(dim=1).clamp_min(1.0)
        h = torch.cat([cls_h, mean_h], dim=-1)
        return F.normalize(self.spec_projection(h), dim=-1), self.fp_head(h)

    def encode_molecules(self, mol_feat):
        return F.normalize(self.molecule(mol_feat), dim=-1)


def _build_member(cfg):
    arch = cfg.get('arch', 'v2')
    if arch in ('v2_3_cls_mean', 'v2_4_multifp'):
        return _ScorerV23(cfg)
    return _BaseScorerV22(cfg)


class SovereignScorerV2(nn.Module):
    """Unified wrapper supporting single checkpoints and weighted multi-model ensembles."""

    def __init__(self, cfg):
        super().__init__()
        self.cfg = cfg
        self.is_ensemble = cfg.get('arch') == 'ensemble_v2'
        self.temp = float(cfg.get('temperature', 0.08))
        if self.is_ensemble:
            weights = [float(w) for w in cfg.get('weights', [1.0 / len(cfg['members'])] * len(cfg['members']))]
            tot = sum(weights)
            self.weights = [w / tot for w in weights]
            self.cos_scales = [
                math.sqrt(w * (self.temp / float(mc.get('temperature', self.temp))))
                for w, mc in zip(self.weights, cfg['members'])
            ]
            self.sub_models = nn.ModuleList([_build_member(mc) for mc in cfg['members']])
        else:
            self.core = _build_member(cfg)

    def encode_spectra(self, x, lengths, meta, adduct):
        if not self.is_ensemble:
            return self.core.encode_spectra(x, lengths, meta, adduct)
        zs, p_sum = [], 0
        for m, w, cs in zip(self.sub_models, self.weights, self.cos_scales):
            z, p = m.encode_spectra(x, lengths, meta, adduct)
            zs.append(z * cs)
            p_sum = p_sum + p * w
        return torch.cat(zs, dim=-1), p_sum

    def encode_molecules(self, mol_feat):
        if not self.is_ensemble:
            return self.core.encode_molecules(mol_feat)
        ms = [m.encode_molecules(mol_feat) * cs for m, cs in zip(self.sub_models, self.cos_scales)]
        return torch.cat(ms, dim=-1)
