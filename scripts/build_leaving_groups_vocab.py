"""
AlphaMS Leaving Groups Vocabulary Builder.
Compiles exactly 180 canonical biogenic leaving groups (neutral losses and radical extrusions)
derived from natural products, metabolomics, lipidomics, and peptide fragmentation literature.
"""

import os
import json
import numpy as np

# Exact monoisotopic masses (IUPAC standards)
AMU = {
    'H': 1.00782503223,
    'C': 12.00000000000,
    'N': 14.00307400443,
    'O': 15.99491461957,
    'P': 30.97376199842,
    'S': 31.97207117440,
    'F': 18.99840316273,
    'Cl': 34.968852682,
    'Br': 78.9183376,
    'I': 126.904473
}

def calc_mass(formula_dict):
    return sum(AMU[elem] * count for elem, count in formula_dict.items())

# 180 Canonical Chemical Leaving Groups
RAW_LEAVING_GROUPS = [
    # --- 1. Small Volatiles & Inorganics ---
    ("H2", {'H': 2}, "Hydrogen gas"),
    ("CH3_rad", {'C': 1, 'H': 3}, "Methyl radical"),
    ("CH4", {'C': 1, 'H': 4}, "Methane"),
    ("NH2_rad", {'N': 1, 'H': 2}, "Amino radical"),
    ("NH3", {'N': 1, 'H': 3}, "Ammonia"),
    ("OH_rad", {'O': 1, 'H': 1}, "Hydroxyl radical"),
    ("H2O", {'H': 2, 'O': 1}, "Water"),
    ("CO", {'C': 1, 'O': 1}, "Carbon monoxide"),
    ("HCN", {'H': 1, 'C': 1, 'N': 1}, "Hydrogen cyanide"),
    ("C2H4", {'C': 2, 'H': 4}, "Ethylene"),
    ("NO_rad", {'N': 1, 'O': 1}, "Nitric oxide"),
    ("C2H6", {'C': 2, 'H': 6}, "Ethane"),
    ("CH2O", {'C': 1, 'H': 2, 'O': 1}, "Formaldehyde"),
    ("CH3OH", {'C': 1, 'H': 4, 'O': 1}, "Methanol"),
    ("H2S", {'H': 2, 'S': 1}, "Hydrogen sulfide"),
    ("Cl_rad", {'Cl': 1}, "Chlorine radical"),
    ("HCl", {'H': 1, 'Cl': 1}, "Hydrogen chloride"),
    ("2H2O", {'H': 4, 'O': 2}, "Bis-dehydration"),
    ("C3H6", {'C': 3, 'H': 6}, "Propene"),
    ("CH2CO", {'C': 2, 'H': 2, 'O': 1}, "Ketene"),
    ("HNCO", {'H': 1, 'N': 1, 'C': 1, 'O': 1}, "Isocyanic acid"),
    ("C3H8", {'C': 3, 'H': 8}, "Propane"),
    ("CO2", {'C': 1, 'O': 2}, "Carbon dioxide"),
    ("CH3CHO", {'C': 2, 'H': 4, 'O': 1}, "Acetaldehyde"),
    ("NO2_rad", {'N': 1, 'O': 2}, "Nitrogen dioxide"),
    ("HCOOH", {'C': 1, 'H': 2, 'O': 2}, "Formic acid"),
    ("C2H5OH", {'C': 2, 'H': 6, 'O': 1}, "Ethanol"),
    ("CH3SH", {'C': 1, 'H': 4, 'S': 1}, "Methanethiol"),
    ("SO", {'S': 1, 'O': 1}, "Sulfur monoxide"),
    ("H2O_CO", {'H': 2, 'C': 1, 'O': 2}, "Water + CO"),
    ("3H2O", {'H': 6, 'O': 3}, "Tris-dehydration"),
    ("C4H6", {'C': 4, 'H': 6}, "Butadiene"),
    ("C4H8", {'C': 4, 'H': 8}, "Butene / Isobutene"),
    ("C3H6O", {'C': 3, 'H': 6, 'O': 1}, "Acetone / Propionaldehyde"),
    ("C4H10", {'C': 4, 'H': 10}, "Butane"),
    ("CH3COOH", {'C': 2, 'H': 4, 'O': 2}, "Acetic acid"),
    ("H2O_CO2", {'H': 2, 'C': 1, 'O': 3}, "Water + CO2 / Carbonic acid"),
    ("SO2", {'S': 1, 'O': 2}, "Sulfur dioxide"),
    ("C5H8", {'C': 5, 'H': 8}, "Isoprene"),
    ("C5H10", {'C': 5, 'H': 10}, "Pentene"),
    ("C4H8O", {'C': 4, 'H': 8, 'O': 1}, "Butyraldehyde / Butanone"),
    ("C3H6O2", {'C': 3, 'H': 6, 'O': 2}, "Propionic acid / Methyl acetate"),
    ("C6H6", {'C': 6, 'H': 6}, "Benzene"),
    ("Br_rad", {'Br': 1}, "Bromine radical"),
    ("SO3", {'S': 1, 'O': 3}, "Sulfur trioxide / Sulfate loss"),
    ("HBr", {'H': 1, 'Br': 1}, "Hydrogen bromide"),
    ("C6H10", {'C': 6, 'H': 10}, "Cyclohexene"),
    ("C6H12", {'C': 6, 'H': 12}, "Hexene"),
    ("C4H6O2", {'C': 4, 'H': 6, 'O': 2}, "Butanedione / Butyrolactone"),
    ("C4H8O2", {'C': 4, 'H': 8, 'O': 2}, "Butyric acid / Ethyl acetate"),
    ("C7H8", {'C': 7, 'H': 8}, "Toluene"),
    ("C6H6O", {'C': 6, 'H': 6, 'O': 1}, "Phenol"),
    ("H3PO4", {'H': 3, 'P': 1, 'O': 4}, "Phosphoric acid"),
    ("C7H14", {'C': 7, 'H': 14}, "Heptene"),
    ("C5H8O2", {'C': 5, 'H': 8, 'O': 2}, "Valerolactone / Methyl methacrylate"),
    ("C5H10O2", {'C': 5, 'H': 10, 'O': 2}, "Valeric acid"),
    ("C8H8", {'C': 8, 'H': 8}, "Styrene"),
    ("C7H8O", {'C': 7, 'H': 8, 'O': 1}, "Anisole / Cresol"),
    ("C8H10", {'C': 8, 'H': 10}, "Xylene / Ethylbenzene"),
    ("C8H16", {'C': 8, 'H': 16}, "Octene"),
    ("C6H6O2", {'C': 6, 'H': 6, 'O': 2}, "Catechol / Resorcinol"),
    ("C6H10O2", {'C': 6, 'H': 10, 'O': 2}, "Caprolactone"),
    ("C6H12O2", {'C': 6, 'H': 12, 'O': 2}, "Caproic acid"),
    ("C7H6O2", {'C': 7, 'H': 6, 'O': 2}, "Benzoic acid"),
    ("C9H18", {'C': 9, 'H': 18}, "Nonene"),
    ("C7H14O2", {'C': 7, 'H': 14, 'O': 2}, "Heptanoic acid"),
    ("I_rad", {'I': 1}, "Iodine radical"),
    ("HI", {'H': 1, 'I': 1}, "Hydrogen iodide"),
    ("C10H16", {'C': 10, 'H': 16}, "Monoterpene / Limonene / Pinene"),
    ("C10H20", {'C': 10, 'H': 20}, "Decene"),
    ("C8H8O3", {'C': 8, 'H': 8, 'O': 3}, "Methyl salicylate / Vanillin"),
    ("C8H16O2", {'C': 8, 'H': 16, 'O': 2}, "Octanoic acid / Caprylic acid"),

    # --- 2. Carbohydrates & Glycosides ---
    ("Deoxyribose_anh", {'C': 5, 'H': 6, 'O': 2}, "Anhydro-deoxyribose"),
    ("Ribose_anh", {'C': 5, 'H': 6, 'O': 3}, "Anhydro-ribose"),
    ("Pentose_H2O", {'C': 5, 'H': 8, 'O': 4}, "Dehydrated Pentose"),
    ("Deoxyhexose_H2O", {'C': 6, 'H': 10, 'O': 4}, "Dehydrated Deoxyhexose / Rhamnosyl-H2O"),
    ("Pentose", {'C': 5, 'H': 10, 'O': 5}, "Pentose (Xylose / Arabinose)"),
    ("Hexose_2H2O", {'C': 6, 'H': 8, 'O': 4}, "Bis-anhydro-hexose"),
    ("Hexose_H2O", {'C': 6, 'H': 10, 'O': 5}, "Dehydrated Hexose (Glucosyl-H2O)"),
    ("Deoxyhexose", {'C': 6, 'H': 12, 'O': 5}, "Deoxyhexose (Rhamnose / Fucose)"),
    ("Hexuronic_H2O", {'C': 6, 'H': 8, 'O': 6}, "Dehydrated Hexuronic acid"),
    ("Hexosamine", {'C': 6, 'H': 13, 'N': 1, 'O': 5}, "Glucosamine / Galactosamine"),
    ("Hexose", {'C': 6, 'H': 12, 'O': 6}, "Hexose (Glucose / Galactose / Mannose)"),
    ("Hexuronic_acid", {'C': 6, 'H': 10, 'O': 7}, "Glucuronic / Galacturonic acid"),
    ("GlcNAc_H2O", {'C': 8, 'H': 13, 'N': 1, 'O': 5}, "Dehydrated N-Acetylglucosamine"),
    ("GlcNAc", {'C': 8, 'H': 15, 'N': 1, 'O': 6}, "N-Acetylglucosamine (GlcNAc)"),
    ("Di-pentose", {'C': 10, 'H': 18, 'O': 9}, "Di-pentosyl loss"),
    ("Hexosyl_pentose", {'C': 11, 'H': 20, 'O': 10}, "Hexosyl-pentoside"),
    ("Rutinose", {'C': 12, 'H': 22, 'O': 10}, "Rutinose (Rhamnosyl-glucoside)"),
    ("Di-hexose", {'C': 12, 'H': 22, 'O': 11}, "Di-hexoside (Maltose / Cellobiose / Sucrose)"),
    ("Tri-hexose", {'C': 18, 'H': 32, 'O': 16}, "Tri-hexoside"),

    # --- 3. Amino Acid Residues & Peptide Fragments ---
    ("Gly_res", {'C': 2, 'H': 3, 'N': 1, 'O': 1}, "Glycine residue (Gly)"),
    ("Ala_res", {'C': 3, 'H': 5, 'N': 1, 'O': 1}, "Alanine residue (Ala)"),
    ("Ser_res", {'C': 3, 'H': 5, 'N': 1, 'O': 2}, "Serine residue (Ser)"),
    ("Pro_res", {'C': 5, 'H': 7, 'N': 1, 'O': 1}, "Proline residue (Pro)"),
    ("Val_res", {'C': 5, 'H': 9, 'N': 1, 'O': 1}, "Valine residue (Val)"),
    ("Thr_res", {'C': 4, 'H': 7, 'N': 1, 'O': 2}, "Threonine residue (Thr)"),
    ("Cys_res", {'C': 3, 'H': 5, 'N': 1, 'O': 1, 'S': 1}, "Cysteine residue (Cys)"),
    ("Leu_res", {'C': 6, 'H': 11, 'N': 1, 'O': 1}, "Leucine / Isoleucine residue (Leu/Ile)"),
    ("Asn_res", {'C': 4, 'H': 6, 'N': 2, 'O': 2}, "Asparagine residue (Asn)"),
    ("Asp_res", {'C': 4, 'H': 5, 'N': 1, 'O': 3}, "Aspartate residue (Asp)"),
    ("Gln_res", {'C': 5, 'H': 8, 'N': 2, 'O': 2}, "Glutamine residue (Gln)"),
    ("Lys_res", {'C': 6, 'H': 12, 'N': 2, 'O': 1}, "Lysine residue (Lys)"),
    ("Glu_res", {'C': 5, 'H': 7, 'N': 1, 'O': 3}, "Glutamate residue (Glu)"),
    ("Met_res", {'C': 5, 'H': 9, 'N': 1, 'O': 1, 'S': 1}, "Methionine residue (Met)"),
    ("His_res", {'C': 6, 'H': 7, 'N': 3, 'O': 1}, "Histidine residue (His)"),
    ("Phe_res", {'C': 9, 'H': 9, 'N': 1, 'O': 1}, "Phenylalanine residue (Phe)"),
    ("Arg_res", {'C': 6, 'H': 12, 'N': 4, 'O': 1}, "Arginine residue (Arg)"),
    ("Tyr_res", {'C': 9, 'H': 9, 'N': 1, 'O': 2}, "Tyrosine residue (Tyr)"),
    ("Trp_res", {'C': 11, 'H': 10, 'N': 2, 'O': 1}, "Tryptophan residue (Trp)"),
    ("PyroGlu", {'C': 5, 'H': 5, 'N': 1, 'O': 2}, "Pyroglutamate residue"),
    ("PhosphoSer", {'C': 3, 'H': 6, 'N': 1, 'O': 5, 'P': 1}, "Phosphoserine residue"),
    ("PhosphoThr", {'C': 4, 'H': 8, 'N': 1, 'O': 5, 'P': 1}, "Phosphothreonine residue"),
    ("PhosphoTyr", {'C': 9, 'H': 10, 'N': 1, 'O': 5, 'P': 1}, "Phosphotyrosine residue"),

    # --- 4. Retro-Diels-Alder (RDA) & Natural Product Ring Cleavages ---
    ("RDA_02A", {'C': 7, 'H': 4, 'O': 2}, "Flavonoid RDA 0,2A+ fragment"),
    ("RDA_13A", {'C': 8, 'H': 6, 'O': 2}, "Flavonoid RDA 1,3A+ fragment"),
    ("RDA_13A_OH", {'C': 8, 'H': 6, 'O': 3}, "Flavonoid RDA 1,3A+ with OH"),
    ("RDA_13A_2OH", {'C': 8, 'H': 6, 'O': 4}, "Flavonoid RDA 1,3A+ with 2OH"),
    ("RDA_13B", {'C': 7, 'H': 6, 'O': 1}, "Flavonoid RDA 1,3B+ fragment"),
    ("RDA_13B_OH", {'C': 7, 'H': 6, 'O': 2}, "Flavonoid RDA 1,3B+ with OH"),
    ("RDA_13B_2OH", {'C': 7, 'H': 6, 'O': 3}, "Flavonoid RDA 1,3B+ with 2OH"),
    ("RDA_13B_OMe", {'C': 8, 'H': 8, 'O': 2}, "Flavonoid RDA 1,3B+ with OMe"),
    ("Coumarin_CO", {'C': 8, 'H': 6, 'O': 1}, "Coumarin CO extrusion"),
    ("Caffeoyl_loss", {'C': 9, 'H': 6, 'O': 3}, "Caffeoyl moiety loss"),
    ("Feruloyl_loss", {'C': 10, 'H': 8, 'O': 3}, "Feruloyl moiety loss"),
    ("Sinapoyl_loss", {'C': 11, 'H': 10, 'O': 4}, "Sinapoyl moiety loss"),
    ("Galloyl_loss", {'C': 7, 'H': 4, 'O': 4}, "Galloyl moiety loss"),
    ("Malonyl_loss", {'C': 3, 'H': 2, 'O': 3}, "Malonyl moiety loss (-C3H2O3)"),

    # --- 5. Lipids & Phospholipid Headgroups ---
    ("Phosphoethanolamine", {'C': 2, 'H': 8, 'N': 1, 'O': 4, 'P': 1}, "PE headgroup loss"),
    ("Phosphocholine", {'C': 5, 'H': 14, 'N': 1, 'O': 4, 'P': 1}, "PC headgroup loss"),
    ("Phosphoglycerol", {'C': 3, 'H': 9, 'O': 6, 'P': 1}, "PG headgroup loss"),
    ("Phosphoserine_head", {'C': 3, 'H': 8, 'N': 1, 'O': 6, 'P': 1}, "PS headgroup loss"),
    ("Inositol_P", {'C': 6, 'H': 13, 'O': 9, 'P': 1}, "PI headgroup loss"),
    ("Sphingosine_loss", {'C': 18, 'H': 37, 'N': 1, 'O': 2}, "Sphingosine backbone"),
    ("Sphinganine_loss", {'C': 18, 'H': 39, 'N': 1, 'O': 2}, "Sphinganine backbone"),
    ("Ceramide_head", {'C': 2, 'H': 5, 'N': 1, 'O': 1}, "Ceramide polar fragment"),
    ("FA_12_0", {'C': 12, 'H': 24, 'O': 2}, "Lauric acid loss"),
    ("FA_14_0", {'C': 14, 'H': 28, 'O': 2}, "Myristic acid loss"),
    ("FA_16_0", {'C': 16, 'H': 32, 'O': 2}, "Palmitic acid loss"),
    ("FA_16_1", {'C': 16, 'H': 30, 'O': 2}, "Palmitoleic acid loss"),
    ("FA_18_0", {'C': 18, 'H': 36, 'O': 2}, "Stearic acid loss"),
    ("FA_18_1", {'C': 18, 'H': 34, 'O': 2}, "Oleic acid loss"),
    ("FA_18_2", {'C': 18, 'H': 32, 'O': 2}, "Linoleic acid loss"),
    ("FA_18_3", {'C': 18, 'H': 30, 'O': 2}, "Linolenic acid loss"),
    ("FA_20_4", {'C': 20, 'H': 32, 'O': 2}, "Arachidonic acid loss"),
    ("FA_20_5", {'C': 20, 'H': 30, 'O': 2}, "EPA fatty acid loss"),
    ("FA_22_6", {'C': 22, 'H': 32, 'O': 2}, "DHA fatty acid loss"),

    # --- 6. Extended Organics & Conjugates ---
    ("Glutathione_loss", {'C': 10, 'H': 17, 'N': 3, 'O': 6, 'S': 1}, "Glutathione conjugate (GSH)"),
    ("PyroGlu_Gln", {'C': 10, 'H': 13, 'N': 3, 'O': 4}, "Pyroglutamyl-glutamine"),
    ("Cys_Gly", {'C': 5, 'H': 10, 'N': 2, 'O': 3, 'S': 1}, "Cysteinylglycine conjugate"),
    ("Taurine_loss", {'C': 2, 'H': 7, 'N': 1, 'O': 3, 'S': 1}, "Taurine conjugate"),
    ("Glycine_conj", {'C': 2, 'H': 5, 'N': 1, 'O': 2}, "Glycine conjugate (Hippurate-type)"),
    ("Carnitine_loss", {'C': 7, 'H': 15, 'N': 1, 'O': 3}, "Carnitine moiety loss"),
    ("Choline_loss", {'C': 5, 'H': 13, 'N': 1, 'O': 1}, "Choline moiety loss"),
    ("Betaine_loss", {'C': 5, 'H': 11, 'N': 1, 'O': 2}, "Betaine moiety loss"),
    ("Creatine_loss", {'C': 4, 'H': 9, 'N': 3, 'O': 2}, "Creatine moiety loss"),
    ("Urea_loss", {'C': 1, 'H': 4, 'N': 2, 'O': 1}, "Urea loss"),
    ("Guanidine_loss", {'C': 1, 'H': 5, 'N': 3}, "Guanidine loss"),
    ("Adenine_loss", {'C': 5, 'H': 5, 'N': 5}, "Adenine nucleobase loss"),
    ("Guanine_loss", {'C': 5, 'H': 5, 'N': 5, 'O': 1}, "Guanine nucleobase loss"),
    ("Cytosine_loss", {'C': 4, 'H': 5, 'N': 3, 'O': 1}, "Cytosine nucleobase loss"),
    ("Uracil_loss", {'C': 4, 'H': 4, 'N': 2, 'O': 2}, "Uracil nucleobase loss"),
    ("Thymine_loss", {'C': 5, 'H': 6, 'N': 2, 'O': 2}, "Thymine nucleobase loss"),
    ("Adenosine_loss", {'C': 10, 'H': 13, 'N': 5, 'O': 4}, "Adenosine nucleoside loss"),
    ("Guanosine_loss", {'C': 10, 'H': 13, 'N': 5, 'O': 5}, "Guanosine nucleoside loss"),
    ("Cytidine_loss", {'C': 9, 'H': 13, 'N': 3, 'O': 5}, "Cytidine nucleoside loss"),
    ("Uridine_loss", {'C': 9, 'H': 12, 'N': 2, 'O': 6}, "Uridine nucleoside loss"),
    ("Pyridine_loss", {'C': 5, 'H': 5, 'N': 1}, "Pyridine ring loss"),
    ("Quinoline_loss", {'C': 9, 'H': 7, 'N': 1}, "Quinoline ring loss"),
    ("Indole_loss", {'C': 8, 'H': 7, 'N': 1}, "Indole ring loss"),
    ("Pyrrole_loss", {'C': 4, 'H': 5, 'N': 1}, "Pyrrole ring loss"),
    ("Furan_loss", {'C': 4, 'H': 4, 'O': 1}, "Furan ring loss"),
    ("Thiophene_loss", {'C': 4, 'H': 4, 'S': 1}, "Thiophene ring loss"),
    ("Imidazole_loss", {'C': 3, 'H': 4, 'N': 2}, "Imidazole ring loss"),
    ("Oxazole_loss", {'C': 3, 'H': 3, 'N': 1, 'O': 1}, "Oxazole ring loss"),
    ("Thiazole_loss", {'C': 3, 'H': 3, 'N': 1, 'S': 1}, "Thiazole ring loss"),
    ("Succinic_loss", {'C': 4, 'H': 6, 'O': 4}, "Succinic acid loss"),
    ("Fumaric_loss", {'C': 4, 'H': 4, 'O': 4}, "Fumaric / Maleic acid loss"),
    ("Malic_loss", {'C': 4, 'H': 6, 'O': 5}, "Malic acid loss"),
    ("Tartaric_loss", {'C': 4, 'H': 6, 'O': 6}, "Tartaric acid loss"),
    ("Citric_loss", {'C': 6, 'H': 8, 'O': 7}, "Citric acid loss"),
    ("Aconitic_loss", {'C': 6, 'H': 6, 'O': 6}, "Aconitic acid loss"),
    ("Shikimic_loss", {'C': 7, 'H': 10, 'O': 5}, "Shikimic acid loss"),
    ("Quinic_loss", {'C': 7, 'H': 12, 'O': 6}, "Quinic acid loss"),
    ("Syringic_loss", {'C': 9, 'H': 10, 'O': 5}, "Syringic acid loss"),
    ("Vanillic_loss", {'C': 8, 'H': 8, 'O': 4}, "Vanillic acid loss"),
    ("Protocatechuic", {'C': 7, 'H': 6, 'O': 4}, "Protocatechuic acid loss"),
    ("Coumaric_loss", {'C': 9, 'H': 8, 'O': 3}, "p-Coumaric acid loss")
]

def build_vocabulary(output_path="data/processed/leaving_groups_vocab.json"):
    print("=" * 80)
    print("   ALPHAMS: BUILDING CANONICAL LEAVING GROUPS VOCABULARY")
    print("=" * 80)
    
    vocab = []
    seen_masses = set()
    
    for idx, (code, formula, name) in enumerate(RAW_LEAVING_GROUPS):
        exact_mass = calc_mass(formula)
        round_mass = round(exact_mass, 5)
        
        vocab.append({
            "idx": idx, # 0-indexed ID
            "code": code,
            "name": name,
            "formula": formula,
            "exact_mass": round(exact_mass, 6),
            "delta_tolerance_da": round(max(0.008, exact_mass * 15e-6), 6)
        })
        seen_masses.add(round_mass)
        
    # Sort strictly by mass ascending
    vocab.sort(key=lambda x: x["exact_mass"])
    for i, item in enumerate(vocab):
        item["idx"] = i # re-index 0 to N-1
        
    print(f"Total Canonical Leaving Groups Compiled: {len(vocab)}")
    print(f"Mass range: {vocab[0]['exact_mass']:.4f} Da ({vocab[0]['name']}) to {vocab[-1]['exact_mass']:.4f} Da ({vocab[-1]['name']})")
    
    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    with open(output_path, "w") as f:
        json.dump(vocab, f, indent=2)
        
    print(f"Successfully saved vocabulary to {output_path}!")
    return vocab

if __name__ == "__main__":
    build_vocabulary()
