"""
Sovereign-MS Signal Preprocessor: High-Fidelity MS/MS Spectrum Cleaner.
Handles:
1. Continuous adaptive intensity floor (zero step discontinuity).
2. Precursor neutral loss immunity (peaks within 35 Da of precursor).
3. Windowed dynamic peak filtering (top-16 per 50 Da window, max 128 peaks).
4. Contextual ESI contaminant tagging (phthalates, siloxanes, solvents).
5. Continuous multi-hot collision energy parsing and stepped-sweep flag.
"""

from typing import List, Tuple, Optional, Set
import numpy as np
from dataclasses import dataclass

# Common ESI Background Contaminants (MassBank / Keller et al. 2008)
# Masses rounded to 4 decimals for high-resolution matching (within 0.008 Da)
COMMON_ESI_CONTAMINANTS: Set[float] = {
    149.0233,  # Phthalic anhydride / protonated phthalate fragment
    223.0643,  # Diethyl phthalate [M+H]+
    279.1591,  # Dibutyl phthalate [M+H]+
    301.1410,  # Dibutyl phthalate [M+Na]+
    391.2843,  # Bis(2-ethylhexyl) phthalate (DEHP) [M+H]+
    413.2662,  # DEHP [M+Na]+
    297.0820,  # Polysiloxane / column bleed (D4)
    371.1008,  # Polysiloxane (D5)
    445.1197,  # Polysiloxane (D6)
    113.0345,  # TFA-related / solvent cluster
    227.0763,  # Myristic acid / lipid background
    255.1075,  # Palmitic acid background
    283.1388,  # Stearic acid background
    338.3414,  # Erucamide / slip agent
}


@dataclass
class CleanedSpectrum:
    spectrum_id: str
    molecule_id: str
    precursor_mz: float
    mzs: np.ndarray             # Cleaned Float32 m/z array
    intensities: np.ndarray     # Normalized Float32 intensity array (base peak = 1.0)
    collision_energies: List[float] # Absolute collision energies in eV
    is_stepped_sweep: bool      # True if multiple collision energies were merged
    contaminant_flags: np.ndarray # Bool array: True if peak is a known contaminant candidate
    raw_peak_count: int
    cleaned_peak_count: int


def calculate_adaptive_intensity_floor(num_peaks: int) -> float:
    """
    Computes a continuous intensity floor without step-function cliff.
    N <= 50: floor = 0.0 (preserves all peaks in sparse spectra)
    N >= 150: floor = 0.002 (0.2% base peak in dense spectra)
    50 < N < 150: smooth linear interpolation
    """
    if num_peaks <= 50:
        return 0.0
    elif num_peaks >= 150:
        return 0.002
    else:
        return 0.002 * (float(num_peaks - 50) / 100.0)


def clean_spectrum(
    spectrum_id: str,
    molecule_id: str,
    precursor_mz: float,
    raw_mzs: List[float],
    raw_intensities: List[float],
    raw_ce_list: List[float],
    max_peaks: int = 128,
    peaks_per_50da_window: int = 16,
    precursor_loss_immunity_da: float = 35.0
) -> CleanedSpectrum:
    """
    Cleans a single MS/MS spectrum with zero-side-effect guardrails:
    - Adaptive continuous intensity floor
    - High-mass neutral loss preservation
    - Local windowed density control
    - Soft contaminant tagging
    """
    mzs = np.asarray(raw_mzs, dtype=np.float32)
    intensities = np.asarray(raw_intensities, dtype=np.float32)
    raw_count = len(mzs)
    
    if raw_count == 0:
        return CleanedSpectrum(
            spectrum_id=spectrum_id,
            molecule_id=molecule_id,
            precursor_mz=precursor_mz,
            mzs=np.array([], dtype=np.float32),
            intensities=np.array([], dtype=np.float32),
            collision_energies=[abs(x) for x in raw_ce_list],
            is_stepped_sweep=len(raw_ce_list) > 1,
            contaminant_flags=np.array([], dtype=bool),
            raw_peak_count=0,
            cleaned_peak_count=0
        )
        
    # Normalize base peak to 1.0
    base_int = float(np.max(intensities)) if len(intensities) > 0 else 1.0
    if base_int > 0:
        norm_intensities = intensities / base_int
    else:
        norm_intensities = intensities

    # Step 1: Physical Bounds Check & Continuous Adaptive Intensity Floor
    floor_val = calculate_adaptive_intensity_floor(raw_count)
    
    # Physical validity: fragment cannot be heavier than precursor ion or lighter than 10 Da
    valid_mz = (mzs >= 10.0) & (mzs <= (precursor_mz + 2.0))
    # Immunity mask: any peak within 35 Da of precursor is NEVER filtered by intensity floor (if <= precursor + 2.0)
    immunity_mask = (mzs >= (precursor_mz - precursor_loss_immunity_da)) & (mzs <= (precursor_mz + 2.0))
    valid_mask = valid_mz & ((norm_intensities >= floor_val) | immunity_mask) & (norm_intensities > 0.0) & (~np.isnan(mzs)) & (~np.isnan(norm_intensities))
    
    mzs_step1 = mzs[valid_mask]
    ints_step1 = norm_intensities[valid_mask]
    
    # Re-normalize base peak after removing chimera spikes
    if len(ints_step1) > 0:
        clean_max = float(np.max(ints_step1))
        if clean_max > 0:
            ints_step1 = ints_step1 / clean_max
    
    # Step 2: Windowed Density Control (Top-16 per 50 Da bucket)
    if len(mzs_step1) > max_peaks:
        keep_indices = []
        min_mz = float(np.min(mzs_step1))
        max_mz = float(np.max(mzs_step1))
        
        # 50 Da buckets
        cur_mz = np.floor(min_mz / 50.0) * 50.0
        while cur_mz <= max_mz:
            in_window = np.where((mzs_step1 >= cur_mz) & (mzs_step1 < cur_mz + 50.0))[0]
            if len(in_window) > 0:
                if len(in_window) <= peaks_per_50da_window:
                    keep_indices.extend(in_window.tolist())
                else:
                    # Top-K in this bucket by intensity
                    top_k_local = in_window[np.argsort(-ints_step1[in_window])[:peaks_per_50da_window]]
                    keep_indices.extend(top_k_local.tolist())
            cur_mz += 50.0
            
        keep_indices = sorted(list(set(keep_indices)))
        mzs_step2 = mzs_step1[keep_indices]
        ints_step2 = ints_step1[keep_indices]
        
        # If still over max_peaks, keep global top-N by intensity
        if len(mzs_step2) > max_peaks:
            top_global = np.argsort(-ints_step2)[:max_peaks]
            top_global = sorted(top_global)
            mzs_clean = mzs_step2[top_global]
            ints_clean = ints_step2[top_global]
        else:
            mzs_clean = mzs_step2
            ints_clean = ints_step2
    else:
        mzs_clean = mzs_step1
        ints_clean = ints_step1

    # Step 3: Contaminant Tagging (Soft mask, never deleted)
    contam_flags = np.zeros(len(mzs_clean), dtype=bool)
    for i, mz in enumerate(mzs_clean):
        for c_mz in COMMON_ESI_CONTAMINANTS:
            if abs(mz - c_mz) <= 0.008:
                contam_flags[i] = True
                break
                
    # Parse collision energies
    if raw_ce_list is None:
        ces = []
    else:
        ces = [abs(float(x)) for x in raw_ce_list]
    is_stepped = (len(ces) > 1)
    
    return CleanedSpectrum(
        spectrum_id=spectrum_id,
        molecule_id=molecule_id,
        precursor_mz=precursor_mz,
        mzs=mzs_clean,
        intensities=ints_clean,
        collision_energies=ces,
        is_stepped_sweep=is_stepped,
        contaminant_flags=contam_flags,
        raw_peak_count=raw_count,
        cleaned_peak_count=len(mzs_clean)
    )
