"""
Sovereign-MS Feature Engine: High-Performance 8,192-Bit Fingerprinter.
Computes multi-scale molecular fingerprints dynamically in C++/RDKit:
- Morgan Radius 2 (2048 bits)
- Morgan Radius 3 (2048 bits)
- RDKit Topological Path (2048 bits)
- Topological Torsion / MACCS (2048 bits)
Total = 8,192 bits.
Designed for on-the-fly execution (< 10 ms per 100 candidates).
"""

from typing import List, Optional, Tuple
import numpy as np
from rdkit import Chem
from rdkit.Chem import rdFingerprintGenerator
from rdkit.Chem import MACCSkeys


class MultiScaleFingerprinter:
    """
    Generates aligned 8,192-bit binary fingerprints from SMILES.
    Re-uses C++ fingerprint generators for maximum speed.
    """
    def __init__(self):
        # 1. Circular Morgan Fingerprints
        self.m2_gen = rdFingerprintGenerator.GetMorganGenerator(radius=2, fpSize=2048)
        self.m3_gen = rdFingerprintGenerator.GetMorganGenerator(radius=3, fpSize=2048)
        
        # 2. Linear Topological Path Fingerprints
        self.rk_gen = rdFingerprintGenerator.GetRDKitFPGenerator(fpSize=2048, maxPath=7)
        
        # 3. Topological Torsion Fingerprints
        self.tt_gen = rdFingerprintGenerator.GetTopologicalTorsionGenerator(fpSize=2048)

    def mol_to_fingerprint(self, mol: Chem.Mol) -> Optional[np.ndarray]:
        """Converts an RDKit Mol to an 8,192-bit binary uint8 array."""
        if mol is None:
            return None
        try:
            fp_m2 = self.m2_gen.GetFingerprintAsNumPy(mol)
            fp_m3 = self.m3_gen.GetFingerprintAsNumPy(mol)
            fp_rk = self.rk_gen.GetFingerprintAsNumPy(mol)
            fp_tt = self.tt_gen.GetFingerprintAsNumPy(mol)
            
            # Concatenate into 8,192 bits
            return np.concatenate([fp_m2, fp_m3, fp_rk, fp_tt]).astype(np.uint8)
        except Exception:
            return None

    def smiles_to_fingerprint(self, smiles: str) -> Optional[np.ndarray]:
        """Parses SMILES and converts to 8,192-bit binary uint8 array."""
        if not smiles:
            return None
        mol = Chem.MolFromSmiles(smiles)
        return self.mol_to_fingerprint(mol)

    def batch_smiles_to_matrix(self, smiles_list: List[str]) -> Tuple[np.ndarray, List[int]]:
        """
        Converts a list of candidate SMILES to a (N_valid, 8192) float32 matrix.
        Returns:
        (fp_matrix, valid_indices)
        """
        fps = []
        valid_indices = []
        for i, smi in enumerate(smiles_list):
            fp = self.smiles_to_fingerprint(smi)
            if fp is not None:
                fps.append(fp)
                valid_indices.append(i)
                
        if not fps:
            return np.zeros((0, 8192), dtype=np.float32), []
            
        fp_matrix = np.vstack(fps).astype(np.float32)
        return fp_matrix, valid_indices
