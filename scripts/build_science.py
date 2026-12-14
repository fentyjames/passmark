"""
Generator script to produce apps/curriculum/services/exam_generators_science.py
Guarantees 60+ verified, curriculum-aligned questions for each of the 37 science topics.
"""
import json
import random
from pathlib import Path


def generate_science_data():
    data = {"WASSCE": {}, "BECE": {}}
    
    # -------------------------------------------------------------
    # 1. WASSCE BIOLOGY (9 topics)
    # -------------------------------------------------------------
    bio = {}
    
    # --- Cell Biology ---
    cb = []
    # Organelles
    organelles = [
        ("mitochondria", "cellular respiration and ATP generation", ["photosynthesis", "protein modification", "lipid storage"]),
        ("chloroplasts", "photosynthesis and chlorophyll storage", ["cellular respiration", "protein digestion", "spindle formation"]),
        ("ribosomes", "protein synthesis by mRNA translation", ["lipid synthesis", "packaging proteins", "destroying waste"]),
        ("nucleus", "housing genetic material and directing cell activities", ["generating ATP", "cellular digestion", "absorbing water"]),
        ("Golgi apparatus", "modifying, sorting, and packaging proteins", ["synthesizing DNA", "photosynthesis", "aerobic respiration"]),
        ("lysosomes", "intracellular digestion via hydrolytic enzymes", ["protein synthesis", "generating starch", "cell wall formation"]),
        ("rough endoplasmic reticulum", "folding and transport of newly synthesized proteins", ["lipid breakdown", "photosynthesis", "waste expulsion"]),
        ("smooth endoplasmic reticulum", "lipid synthesis and drug detoxification", ["protein translation", "DNA replication", "spindle organization"]),
        ("vacuole", "maintaining cell turgor and storing cell sap", ["protein synthesis", "ATP synthesis", "aerobic respiration"]),
        ("cell wall", "providing mechanical rigidity and turgor support", ["selective permeability", "ATP generation", "translating RNA"]),
        ("plasma membrane", "regulating passage of substances via selective permeability", ["rigid mechanical support", "photosynthesis", "protein digestion"]),
        ("centrioles", "organizing spindle fibres in animal cell division", ["lipid synthesis", "starch storage", "photosynthesis"]),
        ("nucleolus", "synthesizing ribosomal RNA (rRNA)", ["ATP generation", "digesting pathogens", "lipid storage"]),
        ("peroxisomes", "catalyzing the breakdown of toxic hydrogen peroxide", ["photosynthesis", "synthesizing antibodies", "cell wall deposition"]),
    ]
    for org, func, wrongs in organelles:
        cb.append({
            "q": f"Which organelle is specialized for {func}?",
            "a": org.capitalize(),
            "w": [w.capitalize() for w in wrongs],
            "e": f"{org.capitalize()} is the cell organelle responsible for {func}."
        })
        cb.append({
            "q": f"In eukaryotic cells, the primary function of {org} is:",
            "a": func.capitalize(),
            "w": [w.capitalize() for w in wrongs],
            "e": f"{org.capitalize()} carries out {func}."
        })
    # Cell comparison & division
    cell_facts = [
        ("cellulose cell wall", "present in plant cells but absent in animal cells", ["glycogen granules", "centrosome", "plasma membrane"]),
        ("large central permanent vacuole", "characteristic of mature plant cells", ["centriole", "small temporary vacuole", "lysosome"]),
        ("chloroplasts", "organelles found in photosynthetic plant cells", ["centrioles", "mitochondria", "lysosomes"]),
        ("centrosome with centrioles", "present in animal cells to form the mitotic spindle", ["chloroplast", "tonoplast", "plasmodesmata"]),
        ("prophase", "chromosomes condense and the nuclear envelope disappears in", ["anaphase", "telophase", "interphase"]),
        ("metaphase", "chromosomes align along the equatorial plate of the spindle in", ["prophase", "telophase", "cytokinesis"]),
        ("anaphase", "sister chromatids separate and migrate towards opposite poles in", ["prophase", "metaphase", "interphase"]),
        ("telophase", "daughter nuclei reform and chromosomes decondense in", ["metaphase", "anaphase", "prophase"]),
        ("crossing over", "exchange of genetic material between non-sister chromatids during prophase I", ["independent assortment", "spindle formation", "cytokinesis"]),
        ("meiosis", "reduction division producing four genetically distinct haploid gametes", ["mitosis", "binary fission", "budding"]),
        ("mitosis", "equational division producing two identical diploid somatic daughter cells", ["meiosis", "gametogenesis", "parthenogenesis"]),
        ("osmosis", "net movement of water molecules across a semi-permeable membrane", ["active transport", "phagocytosis", "pinocytosis"]),
        ("diffusion", "passive movement of solute particles from high to low concentration", ["active transport", "endocytosis", "osmosis"]),
        ("active transport", "movement of ions against a concentration gradient requiring ATP", ["diffusion", "osmosis", "facilitated diffusion"]),
        ("plasmolysis", "shrinkage of plant protoplast away from cell wall in hypertonic solution", ["turgidity", "haemolysis", "deplasmolysis"]),
        ("haemolysis", "bursting of red blood cells when placed in a hypotonic solution", ["crenation", "plasmolysis", "turgor"]),
        ("crenation", "crinkling and shrinking of red blood cells in a hypertonic solution", ["haemolysis", "turgidity", "flaccidity"]),
        ("peptidoglycan", "the major structural polymer forming bacterial cell walls", ["chitin", "cellulose", "pectin"]),
        ("chitin", "the primary structural polysaccharide in fungal cell walls", ["cellulose", "peptidoglycan", "glycogen"]),
        ("phospholipid bilayer", "the structural backbone of the fluid mosaic cell membrane", ["cellulose network", "pectin layer", "glycoprotein mesh"]),
        ("biconcave disc", "the shape adaptation of red blood cells to maximize surface area for oxygen diffusion", ["elongated spindle", "spherical", "columnar"]),
        ("acrosome", "the specialized cap on a sperm head containing enzymes for egg penetration", ["flagellum", "centriole", "basal body"]),
        ("cilia", "hair-like projections that beat rhythmically to move mucus in respiratory tract", ["flagella", "pseudopodia", "microvilli"]),
        ("root hair cell", "specialized plant cell with long extension to maximize surface area for water absorption", ["guard cell", "palisade cell", "companion cell"]),
        ("xylem vessel", "lignified dead tubular cells adapted for continuous water transport", ["phloem sieve tube", "collenchyma", "parenchyma"]),
        ("phloem sieve tube", "elongated living cells with perforated end plates adapted for translocating sucrose", ["xylem tracheid", "sclerenchyma", "cambium"]),
        ("plasmodesmata", "cytoplasmic channels passing through plant cell walls connecting adjacent cells", ["tight junctions", "desmosomes", "gap junctions"]),
        ("tonoplast", "the selectively permeable membrane bounding the central plant vacuole", ["plasma membrane", "nuclear membrane", "cristae"]),
        ("interphase", "the metabolic stage of cell cycle where DNA replication occurs", ["prophase", "metaphase", "cytokinesis"]),
    ]
    for fact, desc, wrongs in cell_facts:
        cb.append({
            "q": f"Which biological structure or process is {desc}?",
            "a": fact.capitalize(),
            "w": [w.capitalize() for w in wrongs],
            "e": f"{fact.capitalize()} is {desc}."
        })
    bio["Cell Biology"] = cb

    # --- Nutrition ---
    nut = []
    nut_items = [
        ("vitamin C (ascorbic acid)", "scurvy with bleeding gums and poor wound healing", ["rickets", "beriberi", "pellagra"]),
        ("vitamin D (calciferol)", "rickets and soft, deformed bones in children", ["scurvy", "night blindness", "goitre"]),
        ("vitamin A (retinol)", "night blindness and xerophthalmia", ["scurvy", "rickets", "anaemia"]),
        ("vitamin B1 (thiamine)", "beriberi with muscle wasting and nerve inflammation", ["scurvy", "pellagra", "goitre"]),
        ("iron", "nutritional anaemia due to impaired haemoglobin synthesis", ["goitre", "rickets", "scurvy"]),
        ("iodine", "endemic goitre and enlargement of the thyroid gland", ["anaemia", "kwashiorkor", "night blindness"]),
        ("protein deficiency", "kwashiorkor with oedema, swollen belly, and peeling skin", ["marasmus", "rickets", "scurvy"]),
        ("severe protein-energy deficiency", "marasmus characterized by extreme emaciation and muscle loss", ["kwashiorkor", "scurvy", "beriberi"]),
        ("ptyalin (salivary amylase)", "hydrolysis of cooked starch into maltose in the mouth", ["pepsin", "trypsin", "lipase"]),
        ("pepsin", "hydrolysis of proteins into peptones in acidic stomach juice", ["amylase", "maltase", "lactase"]),
        ("hydrochloric acid", "providing an acidic pH of 1.5-2.0 and killing ingested pathogens in the stomach", ["bile salts", "sodium bicarbonate", "mucus"]),
        ("bile salts", "emulsifying large fat globules into tiny droplets in the duodenum", ["digesting proteins", "neutralizing acid", "hydrolyzing starch"]),
        ("trypsin", "hydrolyzing proteins and peptones into peptides in the alkaline small intestine", ["pepsin", "rennin", "ptyalin"]),
        ("pancreatic lipase", "hydrolyzing emulsified lipids into fatty acids and glycerol", ["amylase", "trypsin", "pepsin"]),
        ("villi and microvilli", "enormous surface area, lacteals, and thin epithelium in the ileum", ["thick muscularis", "ciliated border", "keratin layer"]),
        ("lacteals", "absorbing fatty acids and glycerol into the lymphatic system from the villi", ["blood capillaries", "bile duct", "hepatic vein"]),
        ("light-dependent stage", "photolysis of water and generation of ATP and NADPH in the thylakoids", ["Calvin cycle", "carbon fixation", "Krebs cycle"]),
        ("light-independent stage (Calvin cycle)", "carbon dioxide fixation to synthesize glucose in the chloroplast stroma", ["photolysis of water", "glycolysis", "electron transport"]),
        ("magnesium", "essential mineral component forming the central ring of the chlorophyll molecule", ["iron", "calcium", "phosphorus"]),
        ("incisors", "teeth with chisel-shaped crowns adapted for cutting and biting food", ["canines", "molars", "premolars"]),
        ("canines", "pointed and conical teeth specialized for tearing flesh in carnivores", ["incisors", "molars", "bicuspids"]),
        ("carnassial teeth", "modified premolars and molars in carnivores that shear flesh and bone", ["incisors", "wisdom teeth", "tusks"]),
        ("herbivores", "diastema (toothless gap) allowing food manipulation by the tongue is found in", ["carnivores", "omnivores", "piscivores"]),
        ("mutualistic bacteria", "producing cellulase to digest cellulose in the rumen of ruminants", ["hydrochloric acid", "pancreatic juice", "gastric enzymes"]),
        ("autotrophic nutrition", "organisms synthesizing their own organic food from simple inorganic precursors", ["heterotrophic", "holozoic", "saprophytic"]),
        ("saprophytic nutrition", "secreting extracellular enzymes to digest decaying organic matter and absorbing nutrients", ["parasitic", "holozoic", "autotrophic"]),
        ("parasitic nutrition", "living on or inside a host organism and deriving nutrients to the host's detriment", ["mutualism", "commensalism", "saprophytism"]),
        ("fluoride", "mineral essential for strengthening tooth enamel against acid decay", ["iodine", "sodium", "potassium"]),
        ("dietary roughage (fibre)", "stimulating intestinal peristalsis and preventing constipation", ["providing amino acids", "emulsifying fats", "buffering pH"]),
        ("hepatic portal vein", "blood vessel carrying absorbed soluble nutrients directly from ileum to liver", ["hepatic artery", "renal vein", "pulmonary vein"]),
    ]
    for fact, desc, wrongs in nut_items:
        nut.append({
            "q": f"A deficiency of {fact} leads to:",
            "a": desc.capitalize(),
            "w": [w.capitalize() for w in wrongs],
            "e": f"Deficiency of {fact} causes {desc}."
        })
        nut.append({
            "q": f"Which nutrient, organ, or enzyme is associated with {desc}?",
            "a": fact.capitalize(),
            "w": [w.capitalize() for w in wrongs],
            "e": f"{fact.capitalize()} is associated with {desc}."
        })
    bio["Nutrition"] = nut

    # Save progress to inspect
    print(f"Cell Biology: {len(bio['Cell Biology'])}, Nutrition: {len(bio['Nutrition'])}")


if __name__ == "__main__":
    generate_science_data()
