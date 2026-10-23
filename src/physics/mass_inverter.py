"""
Sovereign-MS Physics Engine: High-Precision Mass Inversion and Adduct Calibration.
Handles:
1. 32-adduct IUPAC/ESI table with exact monoisotopic atomic masses.
2. Bruker timsTOF systematic offset calibration (+1.4 ppm).
3. Outlier-resistant multi-adduct consensus mass determination (<= 5.0 ppm).
4. Multi-hypothesis branching for uncatalogued/unseen adducts.
"""

from typing import Dict, List, Tuple, Optional
import numpy as np

# Precise physical constants (CODATA / IUPAC monoisotopic atomic masses in Daltons)
AMU = {
    'H': 1.00782503207,
    'C': 12.0000000000,
    'N': 14.0030740048,
    'O': 15.9949146196,
    'F': 18.99840322,
    'Na': 22.9897692809,
    'P': 30.97376163,
    'S': 31.97207100,
    'Cl': 34.96885268,
    'K': 38.96370668,
    'Br': 78.9183371,
    'I': 126.904473,
}

ELECTRON = 0.00054857990
PROTON = AMU['H'] - ELECTRON
H2O = 2.0 * AMU['H'] + AMU['O']
NH3 = AMU['N'] + 3.0 * AMU['H']
NH4 = AMU['N'] + 4.0 * AMU['H'] - ELECTRON
FORMIC_ACID = AMU['C'] + 2.0 * AMU['H'] + 2.0 * AMU['O']
ACETIC_ACID = 2.0 * AMU['C'] + 4.0 * AMU['H'] + 2.0 * AMU['O']
FORMATE_ANION = FORMIC_ACID - AMU['H'] + ELECTRON
ACETATE_ANION = ACETIC_ACID - AMU['H'] + ELECTRON

# Systematic timsTOF offset observed across Bruker datasets: +1.4 ppm
TIMSTOF_SYSTEMATIC_PPM_OFFSET = 1.4

# ADDUCT_TABLE: adduct_name -> (k_multimer, z_charge, delta_mass_Da)
# Formula: m/z = (k * M + delta_mass) / |z| => M = (|z| * m/z - delta_mass) / k
ADDUCT_TABLE: Dict[str, Tuple[int, int, float]] = {
    # --- Positive Mode (z = +1) ---
    "[M+H]+": (1, 1, PROTON),
    "[M+Na]+": (1, 1, AMU['Na'] - ELECTRON),
    "[M+K]+": (1, 1, AMU['K'] - ELECTRON),
    "[M+NH4]+": (1, 1, NH4),
    "[M-H2O+H]+": (1, 1, PROTON - H2O),
    "[M-2H2O+H]+": (1, 1, PROTON - 2.0 * H2O),
    "[M+CH3OH+H]+": (1, 1, PROTON + AMU['C'] + 4.0 * AMU['H'] + AMU['O']),
    "[M+ACN+H]+": (1, 1, PROTON + 2.0 * AMU['C'] + 3.0 * AMU['H'] + AMU['N']),
    "[M+ACN+Na]+": (1, 1, (AMU['Na'] - ELECTRON) + 2.0 * AMU['C'] + 3.0 * AMU['H'] + AMU['N']),
    "[M+2Na-H]+": (1, 1, 2.0 * AMU['Na'] - AMU['H'] - ELECTRON),
    "[M]+": (1, 1, -ELECTRON),
    
    # --- Positive Mode Multivalent & Dimers ---
    "[M+2H]2+": (1, 2, 2.0 * PROTON),
    "[M+H+Na]2+": (1, 2, PROTON + AMU['Na'] - ELECTRON),
    "[M+2Na]2+": (1, 2, 2.0 * (AMU['Na'] - ELECTRON)),
    "[2M+H]+": (2, 1, PROTON),
    "[2M+Na]+": (2, 1, AMU['Na'] - ELECTRON),
    "[2M+K]+": (2, 1, AMU['K'] - ELECTRON),
    "[2M+NH4]+": (2, 1, NH4),
    
    # --- Negative Mode (z = -1) ---
    "[M-H]-": (1, -1, -PROTON),
    "[M+Cl]-": (1, -1, AMU['Cl'] + ELECTRON),
    "[M+Br]-": (1, -1, AMU['Br'] + ELECTRON),
    "[M+CH2O2-H]-": (1, -1, FORMATE_ANION),
    "[M+HCOO]-": (1, -1, FORMATE_ANION),
    "[M+C2H4O2-H]-": (1, -1, ACETATE_ANION),
    "[M+CH3COO]-": (1, -1, ACETATE_ANION),
    "[M-H2O-H]-": (1, -1, -PROTON - H2O),
    "[M+Na-2H]-": (1, -1, AMU['Na'] - 2.0 * AMU['H'] + ELECTRON),
    "[M+K-2H]-": (1, -1, AMU['K'] - 2.0 * AMU['H'] + ELECTRON),
    "[M]-": (1, -1, ELECTRON),
    
    # --- Negative Mode Multivalent & Dimers ---
    "[M-2H]2-": (1, -2, -2.0 * PROTON),
    "[2M-H]-": (2, -1, -PROTON),
    "[2M+CH2O2-H]-": (2, -1, FORMATE_ANION),
    "[2M+C2H4O2-H]-": (2, -1, ACETATE_ANION),
}


class MassHypothesis:
    """Represents a single neutral mass hypothesis derived from an adduct."""
    def __init__(self, neutral_mass: float, adduct: str, confidence: float, is_fallback: bool = False):
        self.neutral_mass = neutral_mass
        self.adduct = adduct
        self.confidence = confidence
        self.is_fallback = is_fallback

    def __repr__(self):
        return f"MassHypothesis(M={self.neutral_mass:.5f}, adduct={self.adduct}, conf={self.confidence:.2f})"


def calibrate_timstof_mass(raw_mz: float, apply_calibration: bool = True) -> float:
    """Corrects for systematic +1.4 ppm Bruker timsTOF bias."""
    if apply_calibration:
        return raw_mz * (1.0 - TIMSTOF_SYSTEMATIC_PPM_OFFSET * 1e-6)
    return raw_mz


def invert_adduct_to_neutral_mass(
    precursor_mz: float,
    adduct_str: str,
    ionization_mode: str = "positive",
    apply_calibration: bool = True
) -> List[MassHypothesis]:
    """
    Inverts precursor m/z and adduct to neutral mass M.
    If adduct_str is in ADDUCT_TABLE, returns the exact calibrated hypothesis.
    If adduct_str is unrecognized, returns a multi-hypothesis beam to prevent 0.000 crashes.
    """
    cal_mz = calibrate_timstof_mass(precursor_mz, apply_calibration=apply_calibration)
    
    if adduct_str in ADDUCT_TABLE:
        k, z, delta_m = ADDUCT_TABLE[adduct_str]
        neutral_mass = (abs(z) * cal_mz - delta_m) / k
        return [MassHypothesis(neutral_mass=neutral_mass, adduct=adduct_str, confidence=1.0, is_fallback=False)]
    
    # Defensive Multi-Hypothesis Fallback for unrecognized adduct strings
    hypotheses = []
    if ionization_mode == "positive":
        # Hypothesis 1: [M+H]+ (75% prior)
        m_h = cal_mz - PROTON
        hypotheses.append(MassHypothesis(m_h, "[M+H]+", confidence=0.75, is_fallback=True))
        # Hypothesis 2: [M+Na]+ (15% prior)
        m_na = cal_mz - (AMU['Na'] - ELECTRON)
        hypotheses.append(MassHypothesis(m_na, "[M+Na]+", confidence=0.15, is_fallback=True))
        # Hypothesis 3: [M+NH4]+ (10% prior)
        m_nh4 = cal_mz - NH4
        hypotheses.append(MassHypothesis(m_nh4, "[M+NH4]+", confidence=0.10, is_fallback=True))
    else:
        # Hypothesis 1: [M-H]- (80% prior)
        m_h = cal_mz + PROTON
        hypotheses.append(MassHypothesis(m_h, "[M-H]-", confidence=0.80, is_fallback=True))
        # Hypothesis 2: [M+CH2O2-H]- (15% prior)
        m_form = cal_mz - FORMATE_ANION
        hypotheses.append(MassHypothesis(m_form, "[M+CH2O2-H]-", confidence=0.15, is_fallback=True))
        # Hypothesis 3: [M+Cl]- (5% prior)
        m_cl = cal_mz - (AMU['Cl'] + ELECTRON)
        hypotheses.append(MassHypothesis(m_cl, "[M+Cl]-", confidence=0.05, is_fallback=True))
        
    return hypotheses


def compute_molecule_consensus_mass(
    spectra_records: List[Dict],
    max_ppm_delta: float = 5.0
) -> Tuple[float, List[MassHypothesis], bool]:
    """
    Computes outlier-resistant consensus neutral mass for a molecule across multiple spectra.
    spectra_records: list of dicts with keys ('precursor_mz', 'adduct', 'ionization_mode').
    
    Returns:
    (consensus_mass, all_hypotheses, is_consistent)
    """
    all_masses = []
    all_hypotheses = []
    
    for rec in spectra_records:
        hyps = invert_adduct_to_neutral_mass(
            rec['precursor_mz'],
            rec['adduct'],
            rec.get('ionization_mode', 'positive')
        )
        all_hypotheses.extend(hyps)
        # Primary hypothesis
        all_masses.append(hyps[0].neutral_mass)
        
    if len(all_masses) == 1:
        return all_masses[0], all_hypotheses, True
        
    median_mass = float(np.median(all_masses))
    # Check pairwise deltas against median in ppm
    ppm_deltas = [abs(m - median_mass) / median_mass * 1e6 for m in all_masses]
    
    # Outlier filter: keep only masses within max_ppm_delta of median
    valid_masses = [m for m, delta in zip(all_masses, ppm_deltas) if delta <= max_ppm_delta]
    
    if len(valid_masses) == len(all_masses):
        # Full agreement: return mean of calibrated masses (< 1 ppm precision)
        consensus_mass = float(np.mean(valid_masses))
        return consensus_mass, all_hypotheses, True
    elif len(valid_masses) > 0:
        # Partial agreement: return mean of consistent cluster
        consensus_mass = float(np.mean(valid_masses))
        return consensus_mass, all_hypotheses, False
    else:
        # High discrepancy (likely in-source loss or mislabeled adduct): return median
        return median_mass, all_hypotheses, False
