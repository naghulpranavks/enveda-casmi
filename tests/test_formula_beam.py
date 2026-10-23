"""
Unit tests for Bayesian Multi-Formula Beam Determinant.
"""

import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from src.retrieval import (
    FormulaCandidate,
    validate_seven_golden_rules,
    generate_formula_beam
)


def test_seven_golden_rules_valences():
    # Valid: Aspirin C9 H8 O4 -> valence sum = 36 + 8 + 8 = 52 (even)
    assert validate_seven_golden_rules(9, 8, 4, 0) is True
    
    # Invalid: Odd valence sum (e.g. C9 H7 O4 -> 36 + 7 + 8 = 51)
    assert validate_seven_golden_rules(9, 7, 4, 0) is False
    
    # Invalid: Unrealistic H/C ratio (e.g. C10 H35 O2 -> H/C = 3.5 > 3.0)
    assert validate_seven_golden_rules(10, 35, 2, 0) is False
    
    print("test_seven_golden_rules_valences passed.")


def test_quercetin_formula_generation():
    # Quercetin: C15 H10 O7
    # Exact mass: 15*12 + 10*1.00782503 + 7*15.9949146 = 302.04265
    target_m = 302.04265
    beam = generate_formula_beam(target_m, max_ppm=5.0, cumulative_prob_threshold=0.995)
    
    assert len(beam) > 0, "Formula beam generated 0 candidates for Quercetin!"
    formula_strings = [c.formula_str for c in beam]
    print(f"Formulas generated for target mass {target_m}: {formula_strings}")
    
    assert "C15H10O7" in formula_strings, "True formula C15H10O7 not in formula beam!"
    top_cand = beam[0]
    print(f"Top candidate: {top_cand.formula_str} (ppm error: {top_cand.ppm_error:.3f}, prior: {top_cand.prior_prob:.3f})")
    assert top_cand.formula_str == "C15H10O7", "Quercetin was not ranked #1 in formula beam!"
    print("test_quercetin_formula_generation passed.")


if __name__ == '__main__':
    test_seven_golden_rules_valences()
    test_quercetin_formula_generation()
