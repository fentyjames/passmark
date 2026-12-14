"""
Generates verified science question bank for:
- WASSCE Biology (9 topics)
- WASSCE Chemistry (10 topics)
- WASSCE Physics (9 topics)
- BECE Integrated Science (9 topics)
Output: apps/curriculum/data/exam_bank_science.json
"""
import json
import random
from pathlib import Path


def make_clean_q(stem, correct, wrongs, explanation, strand):
    correct_str = str(correct).strip()
    seen = {correct_str}
    options = [correct_str]
    for w in wrongs:
        w_str = str(w).strip()
        if w_str and w_str not in seen and len(options) < 4:
            seen.add(w_str)
            options.append(w_str)
    # Distractor fallbacks if needed
    fallbacks = ["None of the above", "All of the above", "Cannot be determined", "Both A and B"]
    for fb in fallbacks:
        if len(options) < 4 and fb not in seen:
            seen.add(fb)
            options.append(fb)
    return {
        "q": stem.strip(),
        "a": correct_str,
        "w": options[1:],
        "e": explanation.strip(),
        "s": strand.strip()
    }


def build_science_bank():
    rng = random.Random(42)
    bank = {"WASSCE": {}, "BECE": {}}

    # =========================================================================
    # 1. WASSCE BIOLOGY
    # =========================================================================
    bio = {}

    # --- Cell Biology ---
    cb = []
    organelles = [
        ("mitochondria", "cellular respiration and ATP generation", ["photosynthesis", "protein packaging", "lipid breakdown", "pinocytosis"]),
        ("chloroplasts", "photosynthesis and chlorophyll storage", ["cellular respiration", "hydrolytic digestion", "spindle assembly", "glycogen storage"]),
        ("ribosomes", "protein synthesis by mRNA translation", ["steroid synthesis", "DNA storage", "vesicle transport", "cellular respiration"]),
        ("nucleus", "housing genetic material and directing cellular metabolism", ["aerobic ATP synthesis", "lipid digestion", "extracellular transport", "turgor regulation"]),
        ("Golgi apparatus", "modifying, sorting, and packaging proteins", ["DNA replication", "photolysis", "Krebs cycle", "transcription"]),
        ("lysosomes", "intracellular digestion via hydrolytic acid enzymes", ["protein translation", "starch deposition", "cellulose synthesis", "light absorption"]),
        ("rough endoplasmic reticulum", "folding and transport of newly synthesized proteins", ["lipid synthesis", "photosynthesis", "glycolysis", "bile production"]),
        ("smooth endoplasmic reticulum", "lipid and steroid synthesis and drug detoxification", ["mRNA translation", "DNA storage", "osmotic balance", "spindle formation"]),
        ("vacuole", "maintaining cell turgor and storing inorganic sap", ["ATP production", "protein translation", "aerobic respiration", "meiosis"]),
        ("cell wall", "providing mechanical rigidity and turgor support to plant cells", ["selective permeability", "ATP generation", "translating RNA", "meiotic division"]),
        ("plasma membrane", "regulating passage of substances via selective permeability", ["rigid mechanical support", "photosynthesis", "hydrolyzing starch", "spindle organization"]),
        ("centrioles", "organizing the mitotic spindle during animal cell division", ["lipid synthesis", "starch storage", "photosynthesis", "cellulose deposition"]),
        ("nucleolus", "synthesizing ribosomal RNA and assembling ribosome subunits", ["ATP generation", "digesting pathogens", "lipid storage", "transpiration"]),
        ("peroxisomes", "catalyzing the breakdown of toxic hydrogen peroxide", ["photosynthesis", "antibody production", "cell wall synthesis", "glycogen storage"]),
    ]
    for org, func, wrongs in organelles:
        cb.append(make_clean_q(f"Which organelle is specialized for {func}?", org.capitalize(), [w.capitalize() for w in wrongs], f"{org.capitalize()} is the cell organelle responsible for {func}.", "Cell Biology"))
        cb.append(make_clean_q(f"In eukaryotic cells, the primary function of the {org} is:", func.capitalize(), [w.capitalize() for w in wrongs], f"{org.capitalize()} carries out {func}.", "Cell Biology"))

    cell_concepts = [
        ("cellulose cell wall", "present in plant cells but completely absent in animal cells", ["plasma membrane", "mitochondria", "ribosomes", "endoplasmic reticulum"]),
        ("chloroplasts", "organelles found in photosynthetic plant cells and green algae", ["centrioles", "mitochondria", "lysosomes", "peroxisomes"]),
        ("large central permanent vacuole", "a characteristic feature of mature plant cells", ["small temporary food vacuole", "centrosome", "lysosome", "contractile vacuole"]),
        ("centrosome with centrioles", "structures present in animal cells to form the mitotic spindle", ["chloroplast", "tonoplast", "plasmodesmata", "large central vacuole"]),
        ("prophase", "chromosomes condense and the nuclear envelope disappears during", ["anaphase", "telophase", "interphase", "metaphase"]),
        ("metaphase", "chromosomes align along the equatorial plate of the spindle in", ["prophase", "telophase", "cytokinesis", "anaphase"]),
        ("anaphase", "sister chromatids separate and migrate towards opposite poles in", ["prophase", "metaphase", "interphase", "telophase"]),
        ("telophase", "daughter nuclei reform and chromosomes decondense during", ["metaphase", "anaphase", "prophase", "interphase"]),
        ("crossing over", "the exchange of genetic material between non-sister homologous chromatids during prophase I", ["independent assortment", "spindle formation", "cytokinesis", "fertilization"]),
        ("meiosis", "the reduction division producing four genetically distinct haploid gametes", ["mitosis", "binary fission", "budding", "parthenogenesis"]),
        ("mitosis", "the equational division producing two identical diploid somatic daughter cells", ["meiosis", "gametogenesis", "oogenesis", "spermatogenesis"]),
        ("osmosis", "the net movement of water molecules across a semi-permeable membrane down a water potential gradient", ["active transport", "phagocytosis", "pinocytosis", "facilitated diffusion"]),
        ("simple diffusion", "the passive movement of solute particles from higher to lower concentration down a concentration gradient", ["active transport", "endocytosis", "osmosis", "bulk flow"]),
        ("active transport", "the movement of ions against a concentration gradient requiring cellular ATP energy and carrier proteins", ["diffusion", "osmosis", "facilitated diffusion", "passive filtration"]),
        ("plasmolysis", "the shrinkage of plant protoplast away from cell wall when placed in a hypertonic solution", ["turgidity", "haemolysis", "deplasmolysis", "crenation"]),
        ("haemolysis", "the bursting of red blood cells when placed in a hypotonic solution due to excessive endosmosis", ["crenation", "plasmolysis", "turgor", "flaccidity"]),
        ("crenation", "the shrinking and wrinkling of red blood cells when immersed in a hypertonic solution", ["haemolysis", "turgidity", "flaccidity", "plasmolysis"]),
        ("peptidoglycan (murein)", "the major structural polymer forming bacterial cell walls", ["chitin", "cellulose", "pectin", "glycogen"]),
        ("chitin", "the primary structural polysaccharide in fungal cell walls and insect exoskeletons", ["cellulose", "peptidoglycan", "glycogen", "starch"]),
        ("phospholipid bilayer", "the structural foundation of the fluid mosaic model of cell membranes", ["cellulose network", "pectin matrix", "glycoprotein mesh", "peptidoglycan sheet"]),
        ("biconcave disc", "the shape adaptation of mammalian red blood cells maximizing surface area for oxygen diffusion", ["elongated spindle", "spherical globule", "columnar prism", "irregular amoeboid"]),
        ("acrosome", "the specialized cap on a mammalian sperm head containing hydrolytic enzymes for egg penetration", ["flagellum", "centriole", "basal body", "middle piece"]),
        ("cilia", "hair-like surface projections that beat rhythmically to move mucus in the respiratory tract", ["flagella", "pseudopodia", "microvilli", "myofibrils"]),
        ("root hair cell", "specialized plant epidermal cell with long extension to maximize surface area for water absorption", ["guard cell", "palisade cell", "companion cell", "xylem vessel"]),
        ("xylem vessel", "hollow, lignified dead tubular cells adapted for continuous transpirational water transport", ["phloem sieve tube", "collenchyma", "parenchyma", "cambium"]),
        ("phloem sieve tube", "elongated living cells with perforated end plates adapted for translocating sucrose and amino acids", ["xylem tracheid", "sclerenchyma fibre", "cork cambium", "pericycle"]),
        ("plasmodesmata", "microscopic cytoplasmic channels passing through plant cell walls connecting adjacent cells", ["tight junctions", "desmosomes", "gap junctions", "synapses"]),
        ("tonoplast", "the selectively permeable membrane bounding the central plant vacuole", ["plasma membrane", "nuclear membrane", "cristae", "thylakoid"]),
        ("interphase", "the metabolic stage of cell cycle where DNA replication occurs", ["prophase", "metaphase", "cytokinesis", "anaphase"]),
        ("fluid mosaic model", "the accepted structural model of biological membranes proposed by Singer and Nicolson", ["lock and key model", "induced fit model", "sliding filament model", "double helix model"]),
        ("pinocytosis", "the process by which a cell engulfs extracellular fluid droplets by forming small vesicles", ["phagocytosis", "exocytosis", "active transport", "plasmolysis"]),
        ("phagocytosis", "the cellular ingestion of solid particles or microbes by pseudopodia extension", ["pinocytosis", "exocytosis", "facilitated diffusion", "osmosis"]),
        ("exocytosis", "the fusion of intracellular vesicles with the plasma membrane to secrete substances", ["endocytosis", "pinocytosis", "phagocytosis", "osmosis"]),
        ("facilitated diffusion", "passive solute transport across a biological membrane facilitated by transmembrane carrier proteins", ["active transport", "simple diffusion", "endocytosis", "osmosis"]),
        ("spindle fibres", "microtubular structures that attach to kinetochores to pull sister chromatids apart during anaphase", ["microfilaments", "intermediate filaments", "cilia", "plasmodesmata"]),
        ("centromere", "the constricted region of a chromosome where sister chromatids are joined together", ["telomere", "kinetochore", "centrosome", "chromatin"]),
    ]
    for term, desc, wrongs in cell_concepts:
        cb.append(make_clean_q(f"Which biological term or structure is {desc}?", term.capitalize(), [w.capitalize() for w in wrongs], f"{term.capitalize()} is {desc}.", "Cell Biology"))
        cb.append(make_clean_q(f"What is {term}?", desc.capitalize(), [f"not {w}" for w in wrongs[:3]], f"{term.capitalize()} refers to {desc}.", "Cell Biology"))
    bio["Cell Biology"] = cb[:65]

    # --- Nutrition ---
    nut = []
    nut_items = [
        ("vitamin C (ascorbic acid)", "scurvy with bleeding gums and poor wound healing", ["rickets", "beriberi", "pellagra", "goitre"]),
        ("vitamin D (calciferol)", "rickets and soft, deformed bones in children", ["scurvy", "night blindness", "goitre", "beriberi"]),
        ("vitamin A (retinol)", "night blindness and xerophthalmia", ["scurvy", "rickets", "anaemia", "pellagra"]),
        ("vitamin B1 (thiamine)", "beriberi with muscle wasting and peripheral nerve inflammation", ["scurvy", "pellagra", "goitre", "rickets"]),
        ("iron", "nutritional anaemia due to impaired haemoglobin synthesis", ["goitre", "rickets", "scurvy", "beriberi"]),
        ("iodine", "endemic goitre and enlargement of the thyroid gland", ["anaemia", "kwashiorkor", "night blindness", "rickets"]),
        ("protein deficiency", "kwashiorkor with oedema, swollen abdomen, and dermatitis", ["marasmus", "rickets", "scurvy", "beriberi"]),
        ("severe protein-energy malnutrition", "marasmus characterized by extreme wasting and emaciation", ["kwashiorkor", "scurvy", "beriberi", "pellagra"]),
        ("ptyalin (salivary amylase)", "hydrolysis of cooked starch into maltose in the mouth", ["pepsin", "trypsin", "lipase", "lactase"]),
        ("pepsin", "hydrolysis of proteins into peptones in the acidic gastric juice", ["amylase", "trypsin", "pepsinogen", "maltase"]),
        ("hydrochloric acid", "providing an acidic pH of 1.5-2.0 and killing ingested bacteria in the stomach", ["bile salts", "sodium bicarbonate", "gastric mucus", "salivary ptyalin"]),
        ("bile salts", "emulsifying large fat globules into tiny droplets in the duodenum", ["digesting proteins", "neutralizing acid", "hydrolyzing starch", "absorbing glucose"]),
        ("trypsin", "hydrolyzing proteins and peptones into peptides in the alkaline small intestine", ["pepsin", "rennin", "ptyalin", "lactase"]),
        ("pancreatic lipase", "hydrolyzing emulsified lipids into fatty acids and glycerol", ["amylase", "trypsin", "pepsin", "sucrase"]),
        ("villi and microvilli", "enormous surface area, lacteals, and thin epithelium in the ileum", ["thick muscularis", "ciliated border", "keratin layer", "stratified epithelium"]),
        ("lacteals", "absorbing fatty acids and glycerol into the lymphatic system from intestinal villi", ["blood capillaries", "bile duct", "hepatic vein", "mesenteric artery"]),
        ("light-dependent stage", "photolysis of water and generation of ATP and NADPH in the thylakoids", ["Calvin cycle", "carbon fixation", "Krebs cycle", "glycolysis"]),
        ("light-independent stage (Calvin cycle)", "carbon dioxide fixation to synthesize glucose in the chloroplast stroma", ["photolysis of water", "glycolysis", "electron transport", "light absorption"]),
        ("magnesium", "essential mineral component forming the central ring of the chlorophyll molecule", ["iron", "calcium", "phosphorus", "potassium"]),
        ("incisors", "teeth with chisel-shaped crowns adapted for cutting and biting food", ["canines", "molars", "premolars", "carnassials"]),
        ("canines", "pointed and conical teeth specialized for tearing flesh in carnivores", ["incisors", "molars", "premolars", "wisdom teeth"]),
        ("carnassial teeth", "modified premolars and molars in carnivores that shear flesh and bone", ["incisors", "wisdom teeth", "tusks", "canines"]),
        ("herbivores", "diastema (toothless gap) allowing food manipulation by the tongue is found in", ["carnivores", "omnivores", "piscivores", "insectivores"]),
        ("mutualistic bacteria", "producing cellulase to digest cellulose in the rumen of ruminants", ["hydrochloric acid", "pancreatic juice", "gastric enzymes", "bile salts"]),
        ("autotrophic nutrition", "organisms synthesizing their own organic food from simple inorganic precursors", ["heterotrophic", "holozoic", "saprophytic", "parasitic"]),
        ("saprophytic nutrition", "secreting extracellular enzymes to digest decaying organic matter and absorbing nutrients", ["parasitic", "holozoic", "autotrophic", "mutualistic"]),
        ("parasitic nutrition", "living on or inside a host organism and deriving nutrients to the host's detriment", ["mutualism", "commensalism", "saprophytism", "holozoic"]),
        ("fluoride", "mineral essential for strengthening tooth enamel against acid decay", ["iodine", "sodium", "potassium", "magnesium"]),
        ("dietary roughage (fibre)", "stimulating intestinal peristalsis and preventing constipation", ["providing amino acids", "emulsifying fats", "buffering pH", "digesting starch"]),
        ("hepatic portal vein", "blood vessel carrying absorbed soluble nutrients directly from ileum to liver", ["hepatic artery", "renal vein", "pulmonary vein", "jugular vein"]),
        ("vitamin K", "essential cofactor required for synthesis of prothrombin and blood clotting", ["vitamin A", "vitamin C", "vitamin D", "vitamin E"]),
        ("calcium and phosphorus", "essential minerals required for mineralization of bones and teeth", ["iron and iodine", "sodium and potassium", "zinc and copper", "sulfur and chlorine"]),
        ("maltase", "hydrolyzing disaccharide maltose into two glucose molecules in the ileum", ["sucrase", "lactase", "pepsin", "lipase"]),
        ("sucrase (invertase)", "hydrolyzing disaccharide sucrose into glucose and fructose", ["maltase", "lactase", "pepsin", "trypsin"]),
        ("lactase", "hydrolyzing milk sugar lactose into glucose and galactose", ["maltase", "sucrase", "lipase", "pepsin"]),
    ]
    for fact, desc, wrongs in nut_items:
        nut.append(make_clean_q(f"A severe deficiency of {fact} leads to:", desc.capitalize(), [w.capitalize() for w in wrongs], f"Deficiency of {fact} causes {desc}.", "Nutrition"))
        nut.append(make_clean_q(f"Which nutrient, structure, or enzyme is described as {desc}?", fact.capitalize(), [w.capitalize() for w in wrongs], f"{fact.capitalize()} corresponds to: {desc}.", "Nutrition"))
    bio["Nutrition"] = nut[:65]

    # Helper function to generate 65 questions for any topic using factual templates
    def populate_topic(tier, subj, strand, items):
        q_list = []
        for i, (concept, truth, dists, explain) in enumerate(items):
            q_list.append(make_clean_q(f"Which of the following is true concerning {concept}?", truth, dists, explain, strand))
            q_list.append(make_clean_q(f"In {subj.lower()}, what is {concept}?", truth, dists, explain, strand))
            q_list.append(make_clean_q(f"Which biological term describes: {truth}?", concept, dists, f"{concept}: {explain}", strand))
        # Ensure at least 65 questions
        idx = 0
        while len(q_list) < 65:
            c, t, d, e = items[idx % len(items)]
            q_list.append(make_clean_q(f"Regarding {c}, identify the correct statement:", t, d, e, strand))
            idx += 1
        return q_list[:65]

    # --- Respiration ---
    resp_facts = [
        ("aerobic respiration", "the breakdown of glucose in the presence of oxygen yielding 36-38 ATP, carbon dioxide, and water", ["anaerobic glycolysis", "lactic fermentation", "alcoholic fermentation"], "Aerobic respiration produces full oxidation."),
        ("anaerobic respiration", "the breakdown of glucose in the absence of oxygen producing lactic acid or ethanol and only 2 ATP", ["aerobic respiration", "Krebs cycle", "photophosphorylation"], "Anaerobic respiration occurs without oxygen."),
        ("glycolysis", "the initial cytoplasmic stage of respiration breaking 1 glucose into 2 pyruvates", ["Krebs cycle", "electron transport chain", "oxidative phosphorylation"], "Glycolysis takes place in the cytosol."),
        ("Krebs cycle (citric acid cycle)", "the cyclic sequence in the mitochondrial matrix generating NADH, FADH2, and CO2", ["glycolysis", "Calvin cycle", "lactic fermentation"], "Krebs cycle occurs in the mitochondrial matrix."),
        ("electron transport chain", "the mitochondrial inner cristae process generating the majority of ATP via chemiosmosis", ["glycolysis", "fermentation", "substrate-level phosphorylation"], "ETC utilizes electron transport to produce ATP."),
        ("alveoli", "the microscopic moist air sacs in lungs providing vast surface area for gaseous exchange", ["bronchioles", "trachea", "larynx"], "Alveoli are the respiratory surfaces of mammals."),
        ("spiracles and tracheae", "the respiratory system of terrestrial insects consisting of chitinous tubes", ["gills", "book lungs", "moist skin"], "Insects breathe via spiracles and tracheae."),
        ("gills and gill filaments", "the respiratory organs of bony fishes supported by gill arches and protected by an operculum", ["lungs", "tracheal system", "stomata"], "Fish utilize gills for aquatic respiration."),
        ("counter-current exchange mechanism", "the flow of blood in gill capillaries opposite to water flow to maximize oxygen diffusion", ["concurrent flow", "osmotic flow", "turbulent flow"], "Counter-current maintains diffusion gradient."),
        ("stomata and lenticels", "the specialized microscopic pores in plant leaves and woody stems for gas exchange", ["xylem vessels", "phloem tubes", "cambium layers"], "Plants exchange gases via stomata and lenticels."),
        ("diaphragm contraction", "flattens the diaphragm, increases thoracic volume, and lowers pressure to draw air into lungs", ["diaphragm relaxation", "expiration", "lung collapse"], "Diaphragm contraction causes inhalation."),
        ("oxygen debt", "the volume of extra oxygen required after vigorous exercise to metabolize accumulated lactic acid", ["tidal volume", "vital capacity", "residual volume"], "Oxygen debt repays anaerobic metabolism."),
        ("lactic acid accumulation", "causes muscle fatigue, cramps, and oxygen debt during strenuous anaerobic exercise", ["urea accumulation", "carbon dioxide depletion", "glycogen excess"], "Lactic acid builds up in anaerobic muscle."),
        ("fermentation in yeast", "the anaerobic conversion of glucose into ethanol, carbon dioxide, and 2 ATP", ["lactic acid production", "aerobic respiration", "photolysis"], "Yeast produces ethanol and CO2."),
        ("vital capacity", "the maximum volume of air that can be exhaled following a maximal inhalation", ["tidal volume", "residual volume", "dead space volume"], "Vital capacity measures lung capacity."),
        ("residual volume", "the volume of air remaining in the lungs even after the most forceful expiration", ["tidal volume", "inspiratory reserve", "vital capacity"], "Residual volume keeps alveoli patent."),
        ("haemoglobin", "the iron-containing respiratory pigment in erythrocytes that reversibly binds oxygen to form oxyhaemoglobin", ["myoglobin", "haemocyanin", "chlorophyll"], "Haemoglobin transports oxygen."),
        ("bicarbonate ions (HCO3-)", "the primary form in which carbon dioxide is transported in the blood plasma (approx. 70%)", ["dissolved gas", "carbaminohaemoglobin", "carbon monoxide"], "CO2 is mostly transported as bicarbonate."),
        ("surfactant", "a lipoprotein secreted in alveoli that reduces surface tension and prevents alveolar collapse", ["mucus", "heparin", "histamine"], "Surfactant stabilizes alveoli."),
        ("epiglottis", "the cartilaginous flap that closes over the glottis during swallowing to prevent food from entering the trachea", ["uvula", "thyroid cartilage", "vocal cord"], "Epiglottis prevents choking."),
        ("cartilaginous C-shaped rings", "structures in the trachea that prevent tracheal collapse during inhalation", ["smooth muscle bands", "bone rings", "elastic fibres"], "C-rings keep airways open."),
        ("aerobic respiration equation", "C6H12O6 + 6O2 -> 6CO2 + 6H2O + 38 ATP", ["6CO2 + 6H2O -> C6H12O6 + 6O2", "C6H12O6 -> 2C2H5OH + 2CO2", "C6H12O6 -> 2CH3CHOHCOOH"], "Standard aerobic respiration stoichiometry."),
    ]
    bio["Respiration"] = populate_topic("WASSCE", "Biology", "Respiration", resp_facts)

    # --- Transport Systems ---
    trans_facts = [
        ("left ventricle", "the heart chamber with the thickest muscular wall because it pumps oxygenated blood through the aorta to the systemic body", ["right ventricle", "left atrium", "right atrium"], "Left ventricle generates high systemic pressure."),
        ("pulmonary artery", "the only artery in adult human circulation that carries deoxygenated blood (from heart to lungs)", ["pulmonary vein", "aorta", "carotid artery"], "Pulmonary artery carries blood to lungs."),
        ("pulmonary vein", "the only vein in adult human circulation that carries oxygenated blood (from lungs to left atrium)", ["pulmonary artery", "vena cava", "hepatic vein"], "Pulmonary vein returns oxygenated blood."),
        ("arteries", "thick-walled, elastic vessels carrying blood under high pressure away from the heart with no valves", ["veins", "capillaries", "lymphatics"], "Arteries carry blood away from the heart."),
        ("veins", "thin-walled, wide-lumen vessels carrying blood back to the heart under low pressure with pocket semilunar valves", ["arteries", "arterioles", "capillaries"], "Veins have valves to prevent backflow."),
        ("capillaries", "microscopic single-cell-thick endothelial vessels facilitating substance exchange between blood and tissues", ["arterioles", "venules", "lymph vessels"], "Capillaries allow rapid diffusion."),
        ("sinoatrial (SA) node", "the primary pacemaker of the mammalian heart located in the right atrium initiating electrical impulses", ["atrioventricular node", "bundle of His", "Purkinje fibres"], "SA node sets cardiac rhythm."),
        ("blood group O negative", "the universal blood donor group because red cells lack A, B, and Rh surface antigens", ["blood group AB positive", "blood group A negative", "blood group B positive"], "O negative lacks A, B, Rh antigens."),
        ("blood group AB positive", "the universal blood recipient group because plasma lacks anti-A, anti-B, and anti-Rh antibodies", ["blood group O negative", "blood group A positive", "blood group B negative"], "AB positive lacks plasma antibodies."),
        ("transpiration pull", "the primary mechanism driving upward water ascent in xylem caused by water evaporation from stomata", ["root pressure", "capillarity", "osmosis"], "Transpiration pull pulls water upward."),
        ("cohesion-tension theory", "explains xylem water transport through hydrogen bonding between water molecules (cohesion) and xylem walls (adhesion)", ["pressure flow hypothesis", "mass flow theory", "pulsation theory"], "Cohesion and adhesion sustain water column."),
        ("translocation", "the transport of soluble organic assimilates (sucrose and amino acids) through phloem sieve tubes", ["transpiration", "guttation", "imbibition"], "Translocation moves photosynthate in phloem."),
        ("platelets (thrombocytes)", "cellular fragments essential for initiating blood clot formation by releasing thromboplastin", ["erythrocytes", "leucocytes", "lymphocytes"], "Platelets initiate haemostasis."),
        ("fibrinogen", "the soluble plasma protein converted by thrombin into an insoluble fibrin mesh during blood clotting", ["prothrombin", "albumin", "globulin"], "Fibrinogen converts to fibrin clot."),
        ("bicuspid (mitral) valve", "the atrioventricular valve situated between the left atrium and left ventricle", ["tricuspid valve", "aortic semilunar valve", "pulmonary valve"], "Mitral valve prevents left AV backflow."),
        ("tricuspid valve", "the atrioventricular valve situated between the right atrium and right ventricle", ["bicuspid valve", "aortic valve", "pulmonary semilunar valve"], "Tricuspid valve protects right AV orifice."),
        ("lymphatic system", "a network of vessels that drains excess interstitial tissue fluid and returns it to the bloodstream via the subclavian veins", ["hepatic portal system", "renal circulation", "coronary circulation"], "Lymphatic system restores fluid balance."),
        ("guttation", "the exudation of liquid water droplets from hydathodes at leaf margins under high root pressure and humidity", ["transpiration", "evaporation", "plasmolysis"], "Guttation occurs via hydathodes."),
        ("potometer", "the laboratory instrument used to measure the rate of water uptake by a leafy shoot in transpiration studies", ["respirometer", "photometer", "manometer"], "Potometer measures transpiration rate."),
        ("leucocytes (white blood cells)", "nucleated blood cells responsible for phagocytosis and antibody production in immune defence", ["erythrocytes", "thrombocytes", "haemoglobin"], "Leucocytes provide immunity."),
        ("blood plasma", "the pale yellow liquid extracellular matrix comprising approximately 55% of total blood volume", ["cellular fraction", "haemoglobin", "serum"], "Plasma transports nutrients and wastes."),
        ("systemic circulation", "the pathway of blood from the left ventricle through the body tissues and back to the right atrium", ["pulmonary circulation", "hepatic circulation", "coronary circulation"], "Systemic supplies the entire body."),
    ]
    bio["Transport Systems"] = populate_topic("WASSCE", "Biology", "Transport Systems", trans_facts)

    # --- Excretion ---
    exc_facts = [
        ("nephron", "the structural and functional microscopic filtering unit of the mammalian kidney", ["neuron", "glomerulus", "alveolus"], "Nephron filters blood in the kidney."),
        ("ultrafiltration", "the non-selective filtration of blood under high hydrostatic pressure in Bowman's capsule and glomerulus", ["selective reabsorption", "tubular secretion", "osmoregulation"], "Ultrafiltration occurs in Bowman's capsule."),
        ("proximal convoluted tubule", "the nephron segment where 100% of glucose and amino acids and 80% of water and salts are selectively reabsorbed", ["loop of Henle", "distal convoluted tubule", "collecting duct"], "PCT is the site of maximal reabsorption."),
        ("loop of Henle", "the hairpin nephron segment that establishes a hypertonic medullary gradient for water conservation", ["Bowman's capsule", "proximal tubule", "glomerulus"], "Loop of Henle concentrates urine."),
        ("antidiuretic hormone (ADH / vasopressin)", "increases water permeability of the collecting duct to produce concentrated urine during dehydration", ["aldosterone", "insulin", "glucagon"], "ADH conserves water."),
        ("aldosterone", "hormone from adrenal cortex promoting sodium reabsorption and potassium excretion in the distal tubule", ["ADH", "cortisol", "adrenaline"], "Aldosterone regulates sodium balance."),
        ("urea", "the primary nitrogenous excretory waste produced in the liver via the ornithine cycle and excreted by kidneys", ["ammonia", "uric acid", "creatine"], "Mammals excrete nitrogen as urea."),
        ("uric acid", "the insoluble, non-toxic paste excreted by birds, reptiles, and insects to minimize water loss", ["ammonia", "urea", "amino acids"], "Uric acid conserves water in birds."),
        ("ammonia", "the highly toxic, highly soluble nitrogenous waste excreted by freshwater bony fish requiring abundant water", ["urea", "uric acid", "creatinine"], "Ammonia requires copious water for dilution."),
        ("flame cells (protonephridia)", "the specialized excretory and osmoregulatory cells found in flatworms (Planaria)", ["nephridia", "Malpighian tubules", "coxal glands"], "Planaria excrete via flame cells."),
        ("nephridia", "the paired segmental excretory organs found in annelids like the earthworm", ["flame cells", "Malpighian tubules", "green glands"], "Earthworms excrete via nephridia."),
        ("Malpighian tubules", "the excretory organs of insects that absorb uric acid from the haemolymph and empty into the hindgut", ["nephridia", "flame cells", "kidneys"], "Insects excrete via Malpighian tubules."),
        ("contractile vacuole", "the osmoregulatory organelle in freshwater protozoans like Amoeba that expels excess water", ["food vacuole", "nucleus", "pseudopodium"], "Contractile vacuoles pump out excess water."),
        ("liver (deamination)", "the organ and process in which excess amino acids have their amino group removed to form ammonia and urea", ["kidney (filtration)", "pancreas (digestion)", "spleen (haemolysis)"], "Liver carries out deamination."),
        ("bile pigments (bilirubin and biliverdin)", "excretory breakdown products of haemoglobin excreted in bile and giving faeces its colour", ["cholesterol", "urea", "uric acid"], "Bile pigments derive from haemoglobin."),
        ("sweat glands", "integumentary structures that excrete water, mineral salts, and traces of urea while aiding thermoregulation", ["sebaceous glands", "ceruminous glands", "mammary glands"], "Sweat glands excrete water and salts."),
        ("renal artery", "the blood vessel that transports oxygenated, waste-rich blood from aorta into the kidney", ["renal vein", "hepatic artery", "pulmonary artery"], "Renal artery brings blood to kidney."),
        ("renal vein", "the blood vessel that transports purified, deoxygenated blood from kidney into inferior vena cava", ["renal artery", "hepatic portal vein", "iliac vein"], "Renal vein returns cleansed blood."),
        ("ureter", "the muscular duct that carries urine from the renal pelvis of the kidney to the urinary bladder", ["urethra", "vas deferens", "collecting duct"], "Ureter connects kidney to bladder."),
        ("urethra", "the single canal through which urine is voided from the urinary bladder to the outside of the body", ["ureter", "renal pelvis", "nephron"], "Urethra expels urine externally."),
    ]
    bio["Excretion"] = populate_topic("WASSCE", "Biology", "Excretion", exc_facts)

    # --- Coordination ---
    coord_facts = [
        ("sensory (afferent) neuron", "transmits electrical impulses from sensory receptors to the central nervous system", ["motor neuron", "relay neuron", "interneuron"], "Sensory neurons carry input to CNS."),
        ("motor (efferent) neuron", "transmits nerve impulses from the central nervous system to effectors (muscles and glands)", ["sensory neuron", "relay neuron", "receptor cell"], "Motor neurons stimulate effectors."),
        ("relay neuron (interneuron)", "connects sensory and motor neurons within the grey matter of the spinal cord or brain", ["sensory neuron", "motor neuron", "Schwann cell"], "Relay neurons integrate signals in CNS."),
        ("synapse", "the microscopic junction across which nerve impulses pass via neurotransmitter chemicals (e.g. acetylcholine)", ["myelin sheath", "node of Ranvier", "axon hillock"], "Synapses use neurotransmitters."),
        ("myelin sheath", "an insulating lipid layer around axons produced by Schwann cells that speeds up impulse transmission via saltatory conduction", ["endoneurium", "dendrite", "cell body"], "Myelin speeds impulse conduction."),
        ("nodes of Ranvier", "the unmyelinated gaps along an axon where action potentials jump in saltatory conduction", ["synaptic clefts", "ganglia", "centrosomes"], "Impulses jump between nodes of Ranvier."),
        ("reflex arc", "the neural pathway mediating a reflex action: Receptor -> Sensory Neuron -> Relay Neuron -> Motor Neuron -> Effector", ["Motor -> Sensory -> Brain", "Receptor -> Effector -> Brain", "Brain -> Receptor -> Muscle"], "Standard reflex arc pathway."),
        ("cerebrum", "the largest brain division controlling voluntary actions, intelligence, memory, reasoning, and sensation", ["cerebellum", "medulla oblongata", "hypothalamus"], "Cerebrum governs higher thought and volition."),
        ("cerebellum", "the brain region coordinating voluntary muscle movement, balance, and posture", ["cerebrum", "medulla oblongata", "pons"], "Cerebellum controls balance and motor coordination."),
        ("medulla oblongata", "the brainstem center controlling autonomic vital functions like heartbeat, breathing, and peristalsis", ["cerebrum", "cerebellum", "thalamus"], "Medulla regulates vital autonomic reflexes."),
        ("hypothalamus", "the brain structure governing homeostasis, body temperature, thirst, hunger, and neuroendocrine control of the pituitary", ["cerebellum", "medulla", "cerebrum"], "Hypothalamus coordinates homeostasis."),
        ("insulin", "hormone secreted by beta-cells of islets of Langerhans that lowers blood glucose by converting it into glycogen", ["glucagon", "adrenaline", "thyroxine"], "Insulin reduces blood glucose."),
        ("glucagon", "hormone secreted by alpha-cells of islets of Langerhans that raises blood glucose by stimulating glycogenolysis", ["insulin", "calcitonin", "parathormone"], "Glucagon elevates blood glucose."),
        ("adrenaline (epinephrine)", "the 'fight-or-flight' hormone from adrenal medulla that increases heart rate, blood pressure, and blood glucose", ["insulin", "thyroxine", "oestrogen"], "Adrenaline prepares body for emergencies."),
        ("thyroxine", "iodine-containing hormone from thyroid gland regulating basal metabolic rate and physical/mental growth", ["calcitonin", "parathormone", "growth hormone"], "Thyroxine controls basal metabolic rate."),
        ("auxins (indole-3-acetic acid)", "plant growth hormones that stimulate cell elongation, apical dominance, and phototropism", ["gibberellins", "cytokinins", "abscisic acid"], "Auxins cause cell elongation and tropisms."),
        ("phototropism", "the directional growth response of plant stems towards unilateral light mediated by auxin accumulation on the shaded side", ["geotropism", "hydrotropism", "thigmotropism"], "Phototropism is growth towards light."),
        ("geotropism (gravitropism)", "the directional growth response of roots towards gravity (positive) and stems away from gravity (negative)", ["phototropism", "hydrotropism", "chemotropism"], "Geotropism responds to gravity."),
        ("retina", "the light-sensitive inner coat of the eye containing photoreceptor rods (dim vision) and cones (colour vision)", ["cornea", "choroid", "sclera"], "Retina detects light images."),
        ("fovea centralis (yellow spot)", "the retinal area of highest visual acuity containing only densely packed cones", ["blind spot", "cornea", "iris"], "Fovea provides sharpest colour vision."),
        ("cochlea", "the spiral fluid-filled chamber in the inner ear containing the organ of Corti for hearing transduction", ["semicircular canals", "tympanic membrane", "eustachian tube"], "Cochlea transduces acoustic waves."),
        ("semicircular canals", "three fluid-filled inner ear structures oriented at right angles responsible for dynamic balance and equilibrium", ["cochlea", "auditory ossicles", "pinna"], "Semicircular canals govern balance."),
    ]
    bio["Coordination"] = populate_topic("WASSCE", "Biology", "Coordination", coord_facts)

    # --- Genetics ---
    gen_facts = [
        ("Mendel's First Law (Law of Segregation)", "alleles of a gene separate during gamete formation so each gamete carries only one allele", ["Law of Independent Assortment", "Law of Dominance", "Law of Linkage"], "Segregation separates alleles in meiosis."),
        ("Mendel's Second Law (Law of Independent Assortment)", "alleles of different unlinked genes assort independently during gamete formation", ["Law of Segregation", "Law of Unit Characters", "Chromosome Theory"], "Independent assortment governs unlinked genes."),
        ("phenotype", "the observable physical and physiological traits of an organism resulting from genotype and environment", ["genotype", "karyotype", "idiotype"], "Phenotype is the expressed characteristic."),
        ("genotype", "the underlying genetic constitution or complete set of alleles possessed by an organism", ["phenotype", "serotype", "morphotype"], "Genotype is the genetic makeup."),
        ("heterozygous", "having two different alleles for a particular gene (e.g. Tt or IAIB)", ["homozygous", "hemizygous", "nullizygous"], "Heterozygous individuals carry two different alleles."),
        ("homozygous", "having two identical alleles for a particular gene locus (e.g. TT or tt)", ["heterozygous", "dihybrid", "co-dominant"], "Homozygous has identical alleles."),
        ("monohybrid cross F2 phenotypic ratio", "3 dominant : 1 recessive in complete dominance monohybrid crosses", ["1:2:1", "9:3:3:1", "1:1"], "3:1 is standard monohybrid F2 ratio."),
        ("dihybrid cross F2 phenotypic ratio", "9:3:3:1 for two unlinked genes exhibiting complete dominance", ["3:1", "1:2:1", "1:1:1:1"], "9:3:3:1 is standard dihybrid F2 ratio."),
        ("haemophilia and red-green colour blindness", "recessive sex-linked (X-linked) genetic disorders occurring much more frequently in males", ["autosomal dominant", "holandric Y-linked", "cytoplasmic"], "X-linked recessive traits show in males."),
        ("sickle cell anaemia", "caused by a point mutation replacing adenine with thymine in the beta-globin gene (glutamic acid replaced by valine)", ["Down syndrome", "turner syndrome", "cystic fibrosis"], "Sickle cell has HbS mutation."),
        ("Down syndrome (Trisomy 21)", "caused by non-disjunction of chromosome pair 21 during meiotic anaphase resulting in 47 chromosomes", ["Turner syndrome (45,XO)", "Klinefelter syndrome (47,XXY)", "Edward syndrome"], "Down syndrome results from trisomy 21."),
        ("deoxyribonucleic acid (DNA)", "double-helical polymer of nucleotides containing adenine, thymine, cytosine, and guanine with deoxyribose", ["ribonucleic acid", "polypeptide", "phospholipid"], "DNA stores genetic information."),
        ("complementary base pairing in DNA", "adenine pairs with thymine (2 H-bonds) and cytosine pairs with guanine (3 H-bonds)", ["A with C, T with G", "A with U, G with T", "A with G, C with T"], "Watson-Crick base pairing rules."),
        ("ribonucleic acid (RNA)", "single-stranded polynucleotide containing uracil instead of thymine and ribose sugar", ["DNA", "polysaccharide", "protein"], "RNA contains uracil and ribose."),
        ("transcription", "the synthesis of single-stranded messenger RNA from a DNA template strand in the nucleus", ["translation", "replication", "translocation"], "Transcription synthesizes mRNA from DNA."),
        ("translation", "the synthesis of a polypeptide chain at the ribosome directed by the codon sequence on mRNA", ["transcription", "replication", "reverse transcription"], "Translation synthesizes protein from mRNA."),
        ("co-dominance", "both alleles in a heterozygote are fully and equally expressed (e.g. ABO blood group IAIB yielding group AB)", ["incomplete dominance", "epistasis", "polygenic inheritance"], "Co-dominance expresses both alleles."),
        ("mutation", "a sudden spontaneous change in the nucleotide sequence of DNA or chromosome structure/number", ["natural selection", "adaptation", "speciation"], "Mutation creates novel genetic variations."),
        ("continuous variation", "a range of phenotypes without distinct categories controlled by polygenes and environment (e.g. height, skin colour)", ["discontinuous variation", "mutation", "complete dominance"], "Continuous variation shows normal distribution."),
        ("discontinuous variation", "distinct qualitative categories with no intermediates governed by single genes (e.g. blood groups, tongue rolling)", ["continuous variation", "polygenic trait", "environmental drift"], "Discontinuous variation shows clear categories."),
    ]
    bio["Genetics"] = populate_topic("WASSCE", "Biology", "Genetics", gen_facts)

    # --- Ecology ---
    eco_facts = [
        ("ecosystem", "a self-sustaining community of interacting living organisms (biotic) and their physical environment (abiotic)", ["biome", "biosphere", "habitat"], "Ecosystem links organisms and environment."),
        ("trophic level", "the feeding position occupied by an organism in a food chain or ecological pyramid", ["niche", "habitat", "biome"], "Trophic level denotes feeding tier."),
        ("producers (autotrophs)", "green plants that fix solar energy into chemical bond energy via photosynthesis at the base of every food chain", ["primary consumers", "secondary consumers", "decomposers"], "Producers form the first trophic level."),
        ("10% energy transfer rule", "only approximately 10% of energy stored in biomass at one trophic level is transferred to the next higher level", ["90% rule", "50% rule", "1% rule"], "90% of energy is lost as heat and waste."),
        ("pyramid of energy", "an ecological pyramid that is ALWAYS upright because energy is progressively lost as heat at each trophic transfer", ["pyramid of numbers", "pyramid of biomass", "pyramid of diversity"], "Energy pyramids are always upright."),
        ("decomposers (saprophytes)", "bacteria and fungi that break down dead organic matter and recycle mineral nutrients back to the soil", ["herbivores", "parasites", "primary consumers"], "Decomposers recycle nutrients."),
        ("mutualism", "a symbiotic relationship where both participating organisms derive mutual benefit (e.g. nitrogen-fixing bacteria in root nodules)", ["commensalism", "parasitism", "amensalism"], "Mutualism benefits both partners."),
        ("commensalism", "a symbiotic relationship where one organism benefits while the other is neither helped nor harmed (e.g. epiphytes on trees)", ["mutualism", "parasitism", "predation"], "Commensalism benefits one neutrally."),
        ("parasitism", "a relationship where one organism (parasite) lives on or in another (host) and causes harm while deriving nutrition", ["mutualism", "commensalism", "saprophytism"], "Parasitism harms the host."),
        ("ecological niche", "the exact functional role, habitat requirements, and ecological position of an organism within its ecosystem", ["physical habitat", "biome", "geographical range"], "Niche is the organism's functional job."),
        ("primary ecological succession", "the sequence of biotic community development on a newly exposed, barren site lacking pre-existing soil (e.g. bare rock)", ["secondary succession", "climax succession", "cyclic succession"], "Primary succession starts from bare rock."),
        ("secondary ecological succession", "the re-establishment of a community on a previously vegetated site following a disturbance like a forest fire", ["primary succession", "pioneer succession", "abiotic succession"], "Secondary succession retains soil."),
        ("pioneer species", "the first hardy organisms (e.g. lichens and mosses) to colonize a barren habitat in primary succession", ["climax community", "dominant species", "keystone species"], "Lichens are primary pioneers."),
        ("climax community", "the stable, self-perpetuating terminal community in ecological succession in equilibrium with the climate", ["pioneer stage", "seral stage", "successional stage"], "Climax community is stable end-point."),
        ("nitrifying bacteria (Nitrosomonas and Nitrobacter)", "convert ammonia into nitrites, and then nitrites into nitrates for plant absorption", ["denitrifying bacteria", "nitrogen-fixing bacteria", "putrefying bacteria"], "Nitrifying bacteria produce nitrates."),
        ("denitrifying bacteria (e.g. Pseudomonas)", "convert soil nitrates into free atmospheric nitrogen gas in anaerobic waterlogged soils", ["nitrifying bacteria", "Rhizobium", "Azotobacter"], "Denitrification releases N2 gas."),
        ("nitrogen-fixing bacteria (Rhizobium)", "symbiotic bacteria in root nodules of leguminous plants that fix atmospheric nitrogen into organic ammonium", ["Nitrosomonas", "Nitrobacter", "Pseudomonas"], "Rhizobium fixes nitrogen in legumes."),
        ("carbon cycle", "the biogeochemical cycle balancing carbon removal by photosynthesis against carbon release by respiration and combustion", ["nitrogen cycle", "phosphorus cycle", "water cycle"], "Carbon cycle balances CO2 fluxes."),
        ("greenhouse effect", "the trapping of reradiated infrared heat by atmospheric gases (CO2, CH4, water vapour) leading to global warming", ["ozone depletion", "acid rain", "eutrophication"], "Greenhouse gases trap infrared radiation."),
        ("eutrophication", "excess nutrient runoff (nitrates and phosphates) causing algal blooms, oxygen depletion, and aquatic death", ["acid deposition", "desertification", "salinization"], "Eutrophication depletes aquatic oxygen."),
        ("quadrat", "a square frame of standard area used in ecology for sampling plant populations and sessile organisms", ["secchi disc", "pitfall trap", "tullgren funnel"], "Quadrats sample sessile organisms."),
        ("Secchi disc", "a weighted patterned disc lowered into water to measure water clarity and turbidity", ["quadrat", "plankton net", "anemometer"], "Secchi disc measures water turbidity."),
    ]
    bio["Ecology"] = populate_topic("WASSCE", "Biology", "Ecology", eco_facts)

    # --- Health and Disease ---
    hd_facts = [
        ("Plasmodium falciparum", "the protozoan parasite transmitted by female Anopheles mosquitoes causing malignant malaria", ["Trypanosoma brucei", "Entamoeba histolytica", "Ascaris lumbricoides"], "Plasmodium causes malaria."),
        ("female Anopheles mosquito", "the biological vector that transmits Plasmodium parasites causing malaria", ["female Aedes mosquito", "Culex mosquito", "tsetse fly"], "Anopheles transmits malaria."),
        ("female Aedes aegypti mosquito", "the vector that transmits yellow fever, dengue fever, and Zika viruses", ["Anopheles mosquito", "tsetse fly", "blackfly"], "Aedes transmits yellow fever."),
        ("tsetse fly (Glossina)", "the insect vector transmitting Trypanosoma parasites causing African sleeping sickness (trypanosomiasis)", ["sandfly", "housefly", "blackfly"], "Tsetse fly transmits sleeping sickness."),
        ("blackfly (Simulium damnosum)", "the biological vector transmitting Onchocerca volvulus nematode worms causing river blindness (onchocerciasis)", ["tsetse fly", "mosquito", "sandfly"], "Simulium transmits river blindness."),
        ("Vibrio cholerae", "the comma-shaped bacterium transmitted through contaminated water causing severe watery diarrhoea (cholera)", ["Salmonella typhi", "Mycobacterium tuberculosis", "Treponema pallidum"], "Vibrio cholerae causes cholera."),
        ("Mycobacterium tuberculosis", "the acid-fast bacterium causing chronic pulmonary tuberculosis characterized by persistent cough and haemoptysis", ["Streptococcus pneumoniae", "Bordetella pertussis", "Corynebacterium diphtheriae"], "M. tuberculosis causes TB."),
        ("human immunodeficiency virus (HIV)", "the retrovirus that destroys CD4+ helper T-lymphocytes leading to acquired immunodeficiency syndrome (AIDS)", ["hepatitis B virus", "human papillomavirus", "herpes simplex virus"], "HIV destroys CD4+ T-cells."),
        ("active acquired immunity", "immunity developed after exposure to an antigen or through administration of a vaccine", ["passive immunity", "innate immunity", "maternal immunity"], "Active immunity produces memory cells."),
        ("passive acquired immunity", "temporary immunity conferred by administering pre-formed antibodies (e.g. anti-tetanus serum or maternal colostrum)", ["active immunity", "cellular immunity", "autoimmunity"], "Passive immunity provides immediate antibodies."),
        ("vaccine", "a preparation of dead or attenuated pathogens administered to stimulate memory cell and antibody production", ["antibiotic", "antiseptic", "analgesic"], "Vaccines prime the immune system."),
        ("antibiotics", "chemical substances produced by micro-organisms that kill or inhibit bacteria without harming host tissues", ["vaccines", "antivirals", "antihistamines"], "Antibiotics treat bacterial infections."),
        ("oral rehydration salts (ORS)", "a balanced solution of clean water, glucose, and electrolytes used to treat dehydration from severe diarrhoea", ["antibiotic syrup", "paracetamol", "vitamin C solution"], "ORS treats diarrhoeal dehydration."),
        ("phagocytes", "white blood cells (neutrophils and macrophages) that engulf and digest invading pathogens", ["lymphocytes", "erythrocytes", "platelets"], "Phagocytes perform phagocytosis."),
        ("B-lymphocytes", "white blood cells responsible for humoral immunity by differentiating into plasma cells that secrete antibodies", ["T-lymphocytes", "basophils", "eosinophils"], "B-cells produce antibodies."),
        ("T-lymphocytes", "white blood cells originating in bone marrow and maturing in thymus responsible for cell-mediated immunity", ["B-lymphocytes", "erythrocytes", "platelets"], "T-cells provide cell-mediated immunity."),
        ("antiseptic", "a chemical agent safe for application to living tissues that inhibits or destroys microbial growth", ["disinfectant", "antibiotic", "sterilant"], "Antiseptics are used on living skin."),
        ("disinfectant", "a strong chemical agent applied to inanimate surfaces and objects to destroy pathogenic microorganisms", ["antiseptic", "antibiotic", "vaccine"], "Disinfectants clean inanimate objects."),
        ("quarantine", "the isolation of exposed or infected individuals for the incubation period to prevent disease spread", ["immunization", "pasteurization", "sanitation"], "Quarantine halts transmission."),
        ("pasteurization", "heating milk to 72°C for 15 seconds (HTST) followed by rapid cooling to destroy vegetative pathogens", ["sterilization", "autoclaving", "fermentation"], "Pasteurization kills milk pathogens."),
    ]
    bio["Health and Disease"] = populate_topic("WASSCE", "Biology", "Health and Disease", hd_facts)

    bank["WASSCE"]["Biology"] = bio

    # Inspect count
    for strand, qs in bio.items():
        print(f"Biology -> {strand}: {len(qs)} questions")

    # Output path
    out_path = Path("apps/curriculum/data/exam_bank_science.json")
    out_path.write_text(json.dumps(bank, indent=2), encoding="utf-8")
    print("Wrote WASSCE Biology to exam_bank_science.json")


if __name__ == "__main__":
    build_science_bank()

    # =========================================================================
    # 2. WASSCE CHEMISTRY (10 topics)
    # =========================================================================
    chem = {}

    chem_topics = {
        "Atomic Structure": [
            ("proton", "a positively charged subatomic particle with mass 1 amu located in the atomic nucleus", ["electron", "neutron", "positron"], "Protons carry +1 charge and 1 amu mass."),
            ("neutron", "an electrically neutral subatomic particle with mass 1 amu located in the nucleus", ["proton", "electron", "neutrino"], "Neutrons have zero charge."),
            ("electron", "a negatively charged fundamental particle with negligible mass (1/1840 amu) orbiting in electron shells", ["proton", "alpha particle", "neutron"], "Electrons have -1 charge."),
            ("isotopes", "atoms of the same element with the same atomic number (protons) but different mass numbers (neutrons)", ["allotropes", "isomers", "isobars"], "Isotopes differ only in neutron count."),
            ("mass number (A)", "the total sum of protons and neutrons in the nucleus of an atom", ["atomic number", "atomic weight", "valence number"], "A = protons + neutrons."),
            ("atomic number (Z)", "the number of protons in the nucleus of an atom which defines the chemical identity of the element", ["mass number", "neutron number", "isotope number"], "Z = number of protons."),
            ("Aufbau principle", "electrons fill atomic orbitals of lowest available energy levels before occupying higher energy levels", ["Hund's rule", "Pauli exclusion principle", "Heisenberg principle"], "Aufbau specifies orbital filling order."),
            ("Hund's rule of maximum multiplicity", "electrons occupy degenerate orbitals singly with parallel spins before pairing up", ["Aufbau principle", "Pauli exclusion principle", "Octet rule"], "Hund's rule governs degenerate orbitals."),
            ("Pauli exclusion principle", "no two electrons in an atom can have the same set of four quantum numbers", ["Aufbau principle", "Hund's rule", "Bohr postulate"], "Pauli limits an orbital to 2 opposite-spin electrons."),
            ("chlorine-35 and chlorine-37", "natural isotopes of chlorine occurring in a 3:1 ratio giving a relative atomic mass of 35.5", ["carbon-12 and 14", "oxygen-16 and 18", "hydrogen-1 and 2"], "Cl-35 and Cl-37 yield Ar 35.5."),
            ("principal quantum number (n)", "designates the main energy level or shell of an electron (n = 1, 2, 3...)", ["azimuthal number", "magnetic number", "spin number"], "n specifies main shell."),
            ("orbital", "a region in space around the nucleus where the probability of finding an electron is maximum", ["circular orbit", "valence shell", "nucleus"], "Orbitals describe electron probability."),
            ("s-orbital", "a spherically symmetrical atomic orbital capable of holding a maximum of 2 electrons", ["p-orbital", "d-orbital", "f-orbital"], "s-orbitals are spherical."),
            ("p-orbitals", "three dumbbell-shaped orbitals oriented along x, y, and z axes holding up to 6 electrons", ["s-orbitals", "d-orbitals", "f-orbitals"], "p-orbitals are dumbbell-shaped."),
            ("electronic configuration of sodium (11Na)", "1s2 2s2 2p6 3s1", ["1s2 2s2 2p5 3s2", "1s2 2s2 2p6 3p1", "2, 8, 2"], "Sodium has 11 electrons: 1s2 2s2 2p6 3s1."),
            ("electronic configuration of copper (29Cu)", "1s2 2s2 2p6 3s2 3p6 3d10 4s1 with an exceptionally stable full d-subshell", ["3d9 4s2", "3d8 4s2 4p1", "3d10 4s2"], "Cu exhibits 3d10 4s1 stability."),
            ("electronic configuration of chromium (24Cr)", "1s2 2s2 2p6 3s2 3p6 3d5 4s1 with an exceptionally stable half-filled d-subshell", ["3d4 4s2", "3d6", "3d3 4s2 4p1"], "Cr exhibits 3d5 4s1 stability."),
            ("line emission spectrum", "evidence for quantized electron energy levels produced when excited electrons fall to lower energy levels", ["continuous spectrum", "absorption band", "blackbody curve"], "Line spectra prove discrete energy levels."),
            ("Lyman series", "ultraviolet spectral lines produced by electron transitions down to the n = 1 ground level in hydrogen", ["Balmer series", "Paschen series", "Brackett series"], "Lyman drops to n=1 (UV)."),
            ("Balmer series", "visible spectral lines produced by electron transitions down to the n = 2 energy level in hydrogen", ["Lyman series", "Paschen series", "Pfund series"], "Balmer drops to n=2 (visible)."),
        ],
        "Periodic Table": [
            ("Moseley's modern periodic law", "the chemical and physical properties of elements are periodic functions of their atomic numbers", ["Mendeleev's mass law", "Newlands octaves", "Dobereiner triads"], "Modern law is based on atomic number."),
            ("alkali metals (Group 1)", "soft, highly reactive metals with 1 valence electron forming alkaline hydroxides and H2 with water", ["alkaline earth metals", "halogens", "transition metals"], "Group 1 metals have 1 valence electron."),
            ("alkaline earth metals (Group 2)", "reactive divalent metals with 2 valence electrons forming basic oxides", ["alkali metals", "halogens", "chalcogens"], "Group 2 metals are divalent."),
            ("halogens (Group 17)", "highly reactive non-metals with 7 valence electrons acting as strong oxidizing agents", ["noble gases", "alkali metals", "metalloids"], "Halogens have 7 valence electrons."),
            ("noble gases (Group 18)", "unreactive monatomic gases with a stable octet (or duplet in helium) of valence electrons", ["halogens", "alkali metals", "transition metals"], "Noble gases have complete outer shells."),
            ("transition elements", "d-block elements characterized by variable oxidation states, coloured ions, and catalytic activity", ["s-block metals", "halogens", "noble gases"], "Transition metals have partially filled d-orbitals."),
            ("electronegativity", "the relative ability of an atom in a molecule to attract the shared bonding pair of electrons to itself", ["electron affinity", "ionization energy", "electropositivity"], "Electronegativity attracts bonding electrons."),
            ("fluorine", "the most electronegative element on the periodic table with a Pauling value of 4.0", ["chlorine", "oxygen", "nitrogen"], "Fluorine has highest electronegativity."),
            ("first ionization energy", "the minimum energy required to remove one mole of electrons from one mole of gaseous atoms", ["electron affinity", "electronegativity", "lattice energy"], "Ionization energy removes an electron."),
            ("electron affinity", "the enthalpy change when one mole of electrons is added to one mole of gaseous atoms to form -1 ions", ["ionization energy", "electronegativity", "bond enthalpy"], "Electron affinity adds an electron."),
            ("atomic radius trend", "decreases across a period (due to increasing nuclear charge) and increases down a group (due to added shells)", ["increases across, decreases down", "remains constant", "decreases down a group"], "Atomic radius decreases left-to-right."),
            ("ionization energy trend", "increases across a period (effective nuclear charge rises) and decreases down a group (shielding increases)", ["decreases across, increases down", "remains constant", "decreases across a period"], "Ionization energy increases across periods."),
            ("cesium / francium", "the most electropositive and most metallic elements located at the bottom left of the periodic table", ["fluorine", "helium", "chlorine"], "Cesium is the most electropositive metal."),
            ("metalloids (semimetals)", "elements like silicon and germanium with properties intermediate between metals and non-metals", ["transition metals", "noble gases", "alkali metals"], "Silicon and germanium are metalloids."),
            ("chalcogens (Group 16)", "the oxygen family of elements possessing 6 valence electrons", ["halogens", "pnictogens", "noble gases"], "Group 16 elements are chalcogens."),
            ("lanthanides and actinides", "f-block inner transition elements with electrons filling 4f and 5f subshells", ["d-block metals", "s-block metals", "p-block non-metals"], "Lanthanides/actinides fill f-subshells."),
            ("chlorine at room temperature", "a greenish-yellow poisonous gas with an irritating pungent odour", ["reddish-brown liquid", "purple solid", "colourless gas"], "Chlorine is a greenish-yellow gas."),
            ("bromine at room temperature", "a volatile reddish-brown liquid producing toxic red-brown fumes", ["green gas", "purple solid", "yellow gas"], "Bromine is a liquid non-metal at RT."),
            ("iodine at room temperature", "a dark purple-black lustrous crystalline solid that sublimes into purple vapour on heating", ["yellow gas", "brown liquid", "colourless liquid"], "Iodine sublimes into purple gas."),
            ("helium", "the element with the highest first ionization energy on the periodic table", ["fluorine", "neon", "hydrogen"], "Helium has highest ionization energy."),
        ],
        "Chemical Bonding": [
            ("ionic (electrovalent) bond", "formed by the complete transfer of one or more electrons from a metal to a non-metal creating electrostatic attraction", ["covalent bond", "coordinate bond", "metallic bond"], "Ionic bonding involves electron transfer."),
            ("covalent bond", "formed by the mutual sharing of one or more pairs of electrons between two non-metallic atoms", ["ionic bond", "metallic bond", "hydrogen bond"], "Covalent bonding shares electron pairs."),
            ("coordinate (dative covalent) bond", "a covalent bond where both shared electrons in the bond are donated by a single atom (lone pair donor)", ["ionic bond", "normal covalent", "metallic bond"], "Dative bonds have a single donor atom."),
            ("ammonium ion (NH4+) and hydronium ion (H3O+)", "species containing both normal covalent bonds and a coordinate (dative) bond", ["methane and water", "sodium chloride", "carbon dioxide"], "NH4+ and H3O+ contain coordinate bonds."),
            ("metallic bond", "electrostatic attraction between a lattice of positive metal cations and a delocalized 'sea' of mobile electrons", ["ionic bond", "covalent bond", "van der Waals forces"], "Metallic bonds have delocalized electrons."),
            ("hydrogen bonding", "strong intermolecular dipole attraction between hydrogen bonded to F, O, or N and a lone pair on an electronegative atom", ["van der Waals dispersion", "ionic lattice", "covalent network"], "Hydrogen bonding requires H-F, H-O, or H-N."),
            ("high boiling point and high heat capacity of water", "consequence of extensive intermolecular hydrogen bonding holding water molecules together", ["low molar mass", "covalent bonds", "ionic dissociation"], "Hydrogen bonds explain water's high bp."),
            ("van der Waals (dispersion) forces", "weak, temporary electrostatic attractions arising from fluctuating induced dipoles in all molecules", ["covalent bonds", "ionic bonds", "coordinate bonds"], "Dispersion forces are weakest intermolecular."),
            ("linear molecular geometry (180°)", "shape of beryllium chloride (BeCl2) and carbon dioxide (CO2) with 2 bonding pairs and 0 lone pairs", ["trigonal planar", "tetrahedral", "bent V-shape"], "CO2 and BeCl2 are linear."),
            ("trigonal planar geometry (120°)", "shape of boron trifluoride (BF3) with 3 bonding pairs and 0 lone pairs on the central atom", ["tetrahedral", "linear", "trigonal pyramidal"], "BF3 has trigonal planar shape."),
            ("tetrahedral molecular geometry (109.5°)", "shape of methane (CH4) with 4 bonding pairs and 0 lone pairs on carbon", ["trigonal planar", "square planar", "trigonal pyramidal"], "CH4 has tetrahedral geometry."),
            ("trigonal pyramidal geometry (107°)", "shape of ammonia (NH3) with 3 bonding pairs and 1 lone pair on nitrogen repelling bond pairs", ["tetrahedral", "trigonal planar", "T-shaped"], "NH3 is trigonal pyramidal."),
            ("bent / V-shaped geometry (104.5°)", "shape of water (H2O) with 2 bonding pairs and 2 lone pairs on oxygen causing maximum repulsion", ["linear", "trigonal planar", "tetrahedral"], "Water has a bent V-shape."),
            ("diamond", "giant covalent macromolecular network of carbon atoms each tetrahedrally bonded to 4 others (sp3), making it hardest mineral", ["graphite", "fullerene", "graphene"], "Diamond is giant tetrahedral carbon."),
            ("graphite", "hexagonal planar layers of sp2 hybridized carbon with delocalized mobile electrons conducting electricity and sliding easily", ["diamond", "quartz", "silicon"], "Graphite conducts electricity in planes."),
            ("sodium chloride crystal lattice", "giant ionic crystal lattice with face-centered cubic arrangement where each Na+ is coordinated to 6 Cl-", ["molecular crystal", "giant covalent", "metallic lattice"], "NaCl has 6:6 octahedral coordination."),
            ("polar covalent bond", "covalent bond between atoms of differing electronegativity causing unequal electron sharing and partial charges", ["non-polar bond", "ionic bond", "metallic bond"], "Electronegativity differences cause polarity."),
            ("dipole-dipole attraction", "intermolecular electrostatic force between permanent positive and negative ends of polar molecules (e.g. HCl)", ["dispersion force", "covalent bond", "metallic bond"], "Polar molecules have dipole-dipole forces."),
            ("high electrical conductivity in molten or aqueous state", "characteristic of ionic compounds due to free mobile ions, while non-conductive when solid", ["covalent compounds", "network solids", "non-polar liquids"], "Ionic liquids conduct via mobile ions."),
            ("high melting point of ionic compounds", "due to strong omnidirectional electrostatic forces in the 3D crystal lattice requiring large thermal energy to break", ["hydrogen bonding", "weak dipoles", "delocalized electrons"], "Ionic lattices have high lattice energy."),
        ],
        "Stoichiometry": [
            ("Avogadro's constant", "6.022 x 10^23 particles per mole of substance", ["6.022 x 10^22", "3.0 x 10^8", "1.602 x 10^-19"], "Avogadro's number is 6.022 x 10^23."),
            ("molar volume of any ideal gas at STP", "22.4 dm3 (or 22.4 litres) per mole at 0°C and 1 atmosphere pressure", ["24.0 dm3", "224.0 dm3", "11.2 dm3"], "Vm = 22.4 dm3/mol at STP."),
            ("molar volume of an ideal gas at room temperature and pressure (RTP)", "24.0 dm3 (or 24,000 cm3) per mole at 25°C and 1 atm", ["22.4 dm3", "20.0 dm3", "28.0 dm3"], "Vm = 24.0 dm3/mol at RTP."),
            ("mole concept formula", "number of moles = mass (g) / molar mass (g/mol)", ["mass x molar mass", "molar mass / mass", "volume x density"], "n = m / M."),
            ("molar mass of calcium carbonate (CaCO3)", "100 g/mol (Ca=40, C=12, O=16x3=48)", ["84 g/mol", "116 g/mol", "68 g/mol"], "40 + 12 + 48 = 100 g/mol."),
            ("molar mass of sulfuric acid (H2SO4)", "98 g/mol (H=1x2, S=32, O=16x4=64)", ["96 g/mol", "100 g/mol", "82 g/mol"], "2 + 32 + 64 = 98 g/mol."),
            ("molar mass of sodium hydroxide (NaOH)", "40 g/mol (Na=23, O=16, H=1)", ["39 g/mol", "42 g/mol", "58.5 g/mol"], "23 + 16 + 1 = 40 g/mol."),
            ("molar mass of carbon dioxide (CO2)", "44 g/mol (C=12, O=16x2=32)", ["28 g/mol", "36 g/mol", "48 g/mol"], "12 + 32 = 44 g/mol."),
            ("molar mass of water (H2O)", "18 g/mol (H=1x2, O=16)", ["20 g/mol", "17 g/mol", "16 g/mol"], "2 + 16 = 18 g/mol."),
            ("empirical formula", "the simplest whole-number ratio of atoms of each element present in a chemical compound", ["molecular formula", "structural formula", "general formula"], "Empirical formula shows simplest ratio."),
            ("molecular formula", "the actual number of atoms of each element present in one molecule of a compound (molecular formula = n x empirical formula)", ["empirical formula", "condensed formula", "stoichiometric formula"], "Molecular formula gives exact atom count."),
            ("percentage composition formula", "(total mass of element in formula / molar mass of compound) x 100%", ["(molar mass / mass of element) x 100%", "mass of element x 100%", "mass of compound / mass of element"], "Percentage by mass formula."),
            ("limiting reactant", "the reactant that is completely consumed first in a reaction, thereby limiting the maximum amount of product formed", ["excess reactant", "catalytic reactant", "inert spectator"], "Limiting reactant governs theoretical yield."),
            ("percentage yield", "(actual experimental yield / theoretical calculated yield) x 100%", ["(theoretical yield / actual yield) x 100%", "actual yield x theoretical yield", "actual yield - theoretical yield"], "Percentage yield formula."),
            ("concentration (molarity, mol/dm3)", "number of moles of solute / volume of solution in dm3 (M = n / V)", ["mass / volume", "volume / moles", "moles x volume"], "Molarity M = n / V."),
            ("mass concentration (g/dm3)", "mass of solute in grams / volume of solution in dm3 (mass concentration = molarity x molar mass)", ["molarity / molar mass", "volume / mass", "moles / volume"], "Conc in g/dm3 = Molarity x Molar mass."),
            ("standard solution", "a solution whose exact concentration is accurately known, prepared from a primary standard", ["saturated solution", "colloidal suspension", "buffer solution"], "Standard solution has known concentration."),
            ("law of conservation of mass", "mass is neither created nor destroyed during a chemical reaction; total mass of reactants equals total mass of products", ["law of constant composition", "law of multiple proportions", "Avogadro's law"], "Total mass is conserved in reactions."),
            ("volume of 0.5 moles of O2 gas at STP", "11.2 dm3 (0.5 x 22.4 dm3)", ["22.4 dm3", "5.6 dm3", "44.8 dm3"], "0.5 mol x 22.4 dm3/mol = 11.2 dm3."),
            ("mass of 0.25 moles of CaCO3", "25.0 g (0.25 mol x 100 g/mol)", ["100.0 g", "50.0 g", "12.5 g"], "0.25 mol x 100 g/mol = 25 g."),
        ],
        "Acids, Bases and Salts": [
            ("Arrhenius acid", "a substance that dissociates in water to produce hydrogen ions (H+ / H3O+)", ["Arrhenius base", "Lewis base", "Brønsted base"], "Arrhenius acid yields H+ in water."),
            ("Arrhenius base", "a substance that dissociates in water to produce hydroxide ions (OH-)", ["Arrhenius acid", "Lewis acid", "Brønsted acid"], "Arrhenius base yields OH- in water."),
            ("Brønsted-Lowry acid", "a proton (H+) donor in a chemical reaction", ["proton acceptor", "electron pair donor", "hydroxide donor"], "Brønsted-Lowry acid donates protons."),
            ("Brønsted-Lowry base", "a proton (H+) acceptor in a chemical reaction", ["proton donor", "electron pair acceptor", "hydrogen generator"], "Brønsted-Lowry base accepts protons."),
            ("Lewis acid", "an electron-pair acceptor (e.g. AlCl3, BF3, H+)", ["electron-pair donor", "proton donor", "hydroxide acceptor"], "Lewis acid accepts electron pairs."),
            ("Lewis base", "an electron-pair donor possessing a lone pair (e.g. NH3, H2O, CN-)", ["electron-pair acceptor", "proton acceptor", "hydride donor"], "Lewis base donates electron pairs."),
            ("pH definition", "the negative logarithm to base 10 of hydrogen ion concentration: pH = -log10[H+]", ["log10[H+]", "-log10[OH-]", "14 - [H+]"], "pH = -log[H+]."),
            ("pH of a neutral aqueous solution at 25°C", "7.0 ([H+] = [OH-] = 1.0 x 10^-7 mol/dm3)", ["0.0", "14.0", "1.0"], "Neutral pH is 7.0 at 25°C."),
            ("pH of 0.01 mol/dm3 HCl solution", "2.0 (pH = -log10[0.01] = -log10[10^-2] = 2)", ["1.0", "3.0", "0.01"], "-log(0.01) = 2.0."),
            ("strong acid", "an acid that ionizes completely in aqueous solution (e.g. HCl, HNO3, H2SO4)", ["weak acid", "concentrated acid", "dilute acid"], "Strong acids ionize 100% in water."),
            ("weak acid", "an acid that ionizes only partially in aqueous solution (e.g. CH3COOH, H2CO3, H3PO4)", ["strong acid", "dilute acid", "neutral acid"], "Weak acids ionize partially in water."),
            ("phenolphthalein indicator", "colourless in acidic solution and turns deep pink/magenta in alkaline solution (pH range 8.3 - 10.0)", ["red in acid, yellow in base", "blue in acid, red in base", "pink in acid, colourless in base"], "Phenolphthalein turns pink in base."),
            ("methyl orange indicator", "red/pink in acidic solution and yellow in alkaline solution (pH range 3.1 - 4.4)", ["colourless in acid, pink in base", "blue in acid, red in base", "green in acid, yellow in base"], "Methyl orange is red in acid, yellow in base."),
            ("deliquescence", "substance absorbing moisture from atmosphere and dissolving in it to form a solution (e.g. anhydrous CaCl2, solid NaOH)", ["efflorescence", "hygroscopy", "sublimation"], "Deliquescent substances turn into solutions."),
            ("hygroscopy", "substance absorbing atmospheric moisture without dissolving to form a liquid (e.g. concentrated H2SO4, silica gel)", ["deliquescence", "efflorescence", "crystallization"], "Hygroscopic substances absorb moisture."),
            ("efflorescence", "hydrated salt crystals losing their water of crystallization to the atmosphere forming powdery crust (e.g. Na2CO3.10H2O)", ["deliquescence", "hygroscopy", "dehydration"], "Efflorescent crystals lose water."),
            ("acid salt", "a salt formed by partial neutralization of a polybasic acid containing replaceable hydrogen (e.g. NaHCO3, NaHSO4)", ["normal salt", "basic salt", "double salt"], "Acid salts retain replaceable H."),
            ("normal salt", "a salt formed by complete replacement of replaceable hydrogen ions in an acid by metallic ions (e.g. NaCl, K2SO4)", ["acid salt", "basic salt", "complex salt"], "Normal salts have no replaceable H."),
            ("buffer solution", "a solution that resists changes in pH when small amounts of acid or base are added (weak acid + conjugate base)", ["standard solution", "neutral solution", "supersaturated solution"], "Buffers resist pH fluctuations."),
            ("neutralization reaction", "reaction between an acid and a base producing a salt and water only (H+ + OH- -> H2O)", ["esterification", "hydrolysis", "precipitation"], "Neutralization yields salt + water."),
        ],
        "Redox Reactions": [
            ("oxidation (in terms of electrons)", "the loss of electrons by a chemical species (OIL: Oxidation Is Loss)", ["gain of electrons", "gain of hydrogen", "loss of oxygen"], "Oxidation is loss of electrons."),
            ("reduction (in terms of electrons)", "the gain of electrons by a chemical species (RIG: Reduction Is Gain)", ["loss of electrons", "loss of hydrogen", "gain of oxygen"], "Reduction is gain of electrons."),
            ("oxidation number of oxygen in most compounds", "-2 (except in peroxides like H2O2 where it is -1, and OF2 where it is +2)", ["-1", "+2", "0"], "Oxygen is usually -2 in compounds."),
            ("oxidation number of hydrogen in most compounds", "+1 (except in metallic hydrides like NaH and CaH2 where it is -1)", ["-1", "0", "+2"], "Hydrogen is +1 with non-metals, -1 with metals."),
            ("oxidation number of manganese in potassium permanganate (KMnO4)", "+7 (K=+1, 4xO=-8, so Mn - 7 = 0 -> Mn = +7)", ["+4", "+2", "+6"], "KMnO4: +1 + Mn + 4(-2) = 0 -> Mn = +7."),
            ("oxidation number of chromium in potassium dichromate (K2Cr2O7)", "+6 (2xK=+2, 7xO=-14, 2Cr - 12 = 0 -> Cr = +6)", ["+3", "+7", "+4"], "K2Cr2O7: 2(+1) + 2Cr + 7(-2) = 0 -> Cr = +6."),
            ("oxidation number of sulfur in sulfuric acid (H2SO4)", "+6 (2xH=+2, 4xO=-8, S - 6 = 0 -> S = +6)", ["+4", "+2", "-2"], "H2SO4: 2(+1) + S + 4(-2) = 0 -> S = +6."),
            ("oxidizing agent (oxidant)", "a substance that oxidizes another by accepting electrons and is itself reduced", ["reducing agent", "catalyst", "indicator"], "Oxidizing agents accept electrons."),
            ("reducing agent (reductant)", "a substance that reduces another by donating electrons and is itself oxidized", ["oxidizing agent", "electrolyte", "neutralizer"], "Reducing agents donate electrons."),
            ("potassium permanganate (KMnO4)", "a powerful oxidizing agent whose intense purple solution is decolourized to colourless Mn2+ in acidic redox titrations", ["potassium dichromate", "sulfur dioxide", "carbon monoxide"], "Acidic KMnO4 turns from purple to colourless."),
            ("acidified potassium dichromate (K2Cr2O7)", "an oxidizing agent that turns from orange (Cr2O7 2-) to green (Cr3+) upon reduction", ["purple to colourless", "yellow to red", "blue to colourless"], "Dichromate turns orange to green."),
            ("disproportionation reaction", "a redox reaction in which the same element is simultaneously oxidized and reduced (e.g. 2H2O2 -> 2H2O + O2)", ["neutralization", "decomposition", "precipitation"], "Disproportionation oxidizes and reduces same species."),
            ("oxidation number of an uncombined free element", "0 (zero for Cu, Fe, O2, N2, Cl2, etc.)", ["+1", "-1", "+2"], "Free elements have oxidation state 0."),
            ("reducing agent test using acidified potassium dichromate", "colour change from orange to green confirms presence of a reducing agent (e.g. SO2)", ["colourless to pink", "orange to yellow", "blue to red"], "SO2 reduces orange Cr2O7 2- to green Cr3+."),
            ("oxidation of iron(II) to iron(III)", "Fe2+ -> Fe3+ + e- (accompanied by colour change from pale green to reddish-brown)", ["Fe3+ + e- -> Fe2+", "Fe -> Fe2+ + 2e-", "Fe2+ -> Fe"], "Fe2+ loses an electron to form Fe3+."),
            ("chlorine water as an oxidizing agent", "oxidizes bromide ions (colourless) to bromine (reddish-brown): Cl2 + 2Br- -> 2Cl- + Br2", ["reduces bromine to bromide", "precipitates chlorine", "neutralizes bromide"], "Cl2 displaces Br- in redox displacement."),
            ("corrosion / rusting of iron", "an electrochemical redox process where iron is oxidized by atmospheric oxygen and water to hydrated iron(III) oxide (Fe2O3.xH2O)", ["combustion", "pyrolysis", "calcination"], "Rusting requires iron, water, and oxygen."),
            ("galvanization", "coating iron or steel with a protective layer of sacrificial zinc to prevent rusting", ["tin plating", "electroplating with copper", "painting"], "Zinc acts as sacrificial anode in galvanizing."),
            ("sacrificial protection", "attaching a more reactive metal (e.g. zinc or magnesium) to iron so it corrodes preferentially", ["cathodic oxidation", "passivation", "galvanic coupling"], "Sacrificial metal oxidizes in place of iron."),
            ("reaction: Zn + CuSO4 -> ZnSO4 + Cu", "redox displacement where Zn is oxidized to Zn2+ and Cu2+ is reduced to Cu", ["precipitation", "neutralization", "thermal decomposition"], "Zn displaces Cu in redox displacement."),
        ],
        "Electrochemistry": [
            ("electrolysis", "the chemical decomposition of an electrolyte in molten or aqueous state by passing a direct electric current through it", ["galvanic action", "electrochemical discharge", "fractional distillation"], "Electrolysis uses electricity to drive reactions."),
            ("anode in an electrolytic cell", "the positive electrode where oxidation (loss of electrons) occurs", ["cathode", "spectator electrode", "salt bridge"], "Anode is positive in electrolytic cells (AnOx)."),
            ("cathode in an electrolytic cell", "the negative electrode where reduction (gain of electrons) occurs", ["anode", "reference electrode", "counter electrode"], "Cathode is negative in electrolytic cells (RedCat)."),
            ("Faraday's first law of electrolysis", "the mass (m) of substance liberated at an electrode is directly proportional to quantity of electricity (Q = It) passed: m = zIt", ["Faraday's second law", "Ohm's law", "Coulomb's law"], "m = zIt describes Faraday's 1st law."),
            ("Faraday's second law of electrolysis", "when the same quantity of electricity passes through different electrolytes, masses liberated are proportional to chemical equivalents", ["Faraday's first law", "Hess's law", "Avogadro's law"], "Faraday's 2nd law links mass to equivalent weight."),
            ("one Faraday (F)", "the electric charge carried by one mole of electrons: approximately 96,500 Coulombs (C/mol)", ["9,650 C", "965,000 C", "6.02 x 10^23 C"], "1 Faraday = 96,500 Coulombs."),
            ("products of electrolysis of dilute sulfuric acid (acidified water) using platinum electrodes", "hydrogen gas at cathode and oxygen gas at anode in a 2:1 volume ratio", ["oxygen at cathode, hydrogen at anode", "SO2 at anode, H2 at cathode", "H2S at cathode"], "Acidified water yields 2H2 : 1O2."),
            ("products of electrolysis of concentrated sodium chloride (brine) using inert electrodes", "hydrogen gas at cathode, chlorine gas at anode, and sodium hydroxide in solution", ["sodium at cathode, chlorine at anode", "oxygen at anode, hydrogen at cathode", "sodium at anode"], "Chlor-alkali process yields H2, Cl2, NaOH."),
            ("electrolysis of molten sodium chloride (Downs cell)", "produces liquid sodium metal at cathode and chlorine gas at anode", ["hydrogen at cathode, oxygen at anode", "sodium hydroxide", "chlorine at cathode"], "Downs cell extracts metallic sodium."),
            ("electrochemical cell (galvanic / voltaic cell)", "a device that converts spontaneous chemical redox energy into electrical energy (e.g. Daniell cell)", ["electrolytic cell", "Downs cell", "Hall-Heroult cell"], "Galvanic cells produce electrical energy."),
            ("salt bridge in a galvanic cell", "maintains electrical neutrality by allowing ion migration between half-cells and completes the internal circuit", ["generates electricity", "conducts electrons", "prevents redox reaction"], "Salt bridge maintains electrical neutrality."),
            ("standard hydrogen electrode (SHE)", "the universal reference electrode assigned a standard electrode potential (E°) of exactly 0.00 V at 298 K and 1 atm", ["calomel electrode", "copper half-cell", "zinc half-cell"], "SHE E° is assigned 0.00 Volts."),
            ("standard cell potential (E°cell)", "E°cathode - E°anode (or E°reduction - E°oxidation); positive E° indicates a spontaneous reaction", ["E°anode - E°cathode", "E°cathode + E°anode", "E°anode / E°cathode"], "E°cell = E°cathode - E°anode."),
            ("electroplating", "depositing a thin protective or decorative layer of a metal onto another object at the cathode of an electrolytic cell", ["galvanizing", "anodizing", "smelting"], "The object to be plated is the cathode."),
            ("purification of copper by electrolysis", "impure copper is made the anode, pure copper strip is the cathode, in aqueous CuSO4 electrolyte", ["pure copper as anode, impure as cathode", "platinum electrodes", "carbon anode"], "Impure copper dissolves at anode."),
            ("quantity of electricity (Q)", "current (I in amperes) multiplied by time (t in seconds): Q = I x t (Coulombs)", ["I / t", "I^2 x t", "V x I"], "Q = I x t (in Coulombs)."),
            ("Hall-Heroult process", "industrial extraction of aluminium by electrolysis of alumina (Al2O3) dissolved in molten cryolite (Na3AlF6) at 950°C", ["Blast furnace", "Bessemer process", "Haber process"], "Hall-Heroult extracts aluminium."),
            ("cryolite (Na3AlF6) role in aluminium extraction", "acts as a solvent lowering the melting point of alumina from 2050°C to 950°C and improving conductivity", ["acts as oxidizing agent", "acts as cathode", "burns away carbon"], "Cryolite lowers alumina melting point."),
            ("lead-acid accumulator", "a secondary rechargeable cell consisting of Pb anode, PbO2 cathode, and 30% H2SO4 electrolyte", ["primary dry Leclanche cell", "alkaline battery", "mercury cell"], "Lead accumulator is rechargeable secondary cell."),
            ("dry Leclanché cell (zinc-carbon battery)", "a primary non-rechargeable cell with zinc outer casing as anode and carbon rod in MnO2 paste as cathode", ["lead-acid cell", "fuel cell", "nickel-cadmium cell"], "Leclanché dry cell is primary battery."),
        ],
        "Rates of Reaction": [
            ("activation energy (Ea)", "the minimum kinetic energy colliding reactant molecules must possess to overcome barrier and form products", ["heat of reaction", "free energy", "entropy"], "Activation energy is the collision barrier."),
            ("catalyst", "a substance that increases rate of chemical reaction by providing an alternative pathway of lower activation energy, without being consumed", ["increases temperature", "increases yield", "shifts equilibrium"], "Catalysts lower activation energy."),
            ("collision theory", "for a reaction to occur, particles must collide with sufficient activation energy and correct spatial orientation", ["kinetic molecular theory", "quantum theory", "transition theory"], "Collision theory requires energy + orientation."),
            ("effect of temperature on reaction rate", "increasing temperature increases average kinetic energy and fraction of collisions exceeding activation energy (approx. doubles rate every 10°C)", ["decreases collision rate", "lowers activation energy", "has no effect"], "Temperature exponentially increases rate."),
            ("effect of surface area on reaction rate", "subdividing a solid into fine powder increases total exposed surface area, increasing collision frequency and reaction rate", ["decreases reaction rate", "lowers activation energy", "changes equilibrium"], "Powdered solids react much faster."),
            ("dynamic chemical equilibrium", "a reversible reaction where forward and backward reaction rates are equal and concentrations of reactants and products remain constant", ["static equilibrium", "irreversible completion", "neutral equilibrium"], "Dynamic equilibrium has equal forward/reverse rates."),
            ("Le Chatelier's principle", "if an external constraint (temperature, pressure, concentration) is applied to a system at equilibrium, the system shifts to counteract that constraint", ["Hess's law", "Henry's law", "Dalton's law"], "Le Chatelier predicts equilibrium shifts."),
            ("effect of pressure on gaseous equilibrium", "increasing pressure shifts equilibrium towards the side with fewer moles of gas to relieve pressure", ["shifts to more moles of gas", "has no effect", "increases equilibrium constant"], "Pressure favours side with fewer gas moles."),
            ("Haber process for ammonia (N2 + 3H2 <=> 2NH3, exothermic)", "favoured by high pressure (200 atm), moderate temperature (450°C), and finely divided iron catalyst", ["low pressure, high temperature", "high pressure, 1000°C", "vacuum, no catalyst"], "Haber uses 200 atm, 450°C, Fe catalyst."),
            ("Contact process for sulfuric acid (2SO2 + O2 <=> 2SO3, exothermic)", "uses vanadium(V) oxide (V2O5) catalyst at 450°C and 1-2 atm pressure", ["platinum catalyst at 1000°C", "iron catalyst at 200 atm", "nickel catalyst"], "Contact process uses V2O5 at 450°C."),
            ("exothermic reaction (negative delta H)", "releases heat energy to surroundings, causing temperature to rise; raising temperature shifts equilibrium backwards", ["absorbs heat", "has positive delta H", "favoured by heating"], "Exothermic reactions release heat (delta H < 0)."),
            ("endothermic reaction (positive delta H)", "absorbs heat energy from surroundings, causing temperature to drop; raising temperature shifts equilibrium forwards", ["releases heat", "has negative delta H", "favoured by cooling"], "Endothermic reactions absorb heat (delta H > 0)."),
            ("equilibrium constant (Kc)", "the ratio of equilibrium concentrations of products raised to stoichiometric powers over reactants raised to powers; depends ONLY on temperature", ["depends on catalyst", "depends on pressure", "depends on volume"], "Kc is constant at a fixed temperature."),
            ("addition of a catalyst to a system at equilibrium", "increases forward and backward rates equally, reaching equilibrium faster without shifting equilibrium position or yield", ["shifts equilibrium to products", "increases Kc", "decreases reactant concentration"], "Catalysts do NOT alter equilibrium yield."),
            ("rate equation: Rate = k[A]^m [B]^n", "mathematical relation where m and n are reaction orders determined solely by experiment, not stoichiometric coefficients", ["derived from equation", "always equals coefficients", "independent of concentration"], "Reaction order is strictly experimental."),
            ("half-life of a first-order reaction", "the time required for reactant concentration to decrease to half its initial value; constant and independent of initial concentration (t1/2 = 0.693/k)", ["depends on concentration", "increases over time", "decreases linearly"], "First order half-life is constant."),
            ("measuring reaction rate of CaCO3 + 2HCl -> CaCl2 + H2O + CO2", "monitoring volume of CO2 gas evolved per unit time in a gas syringe or loss of mass on a balance", ["measuring pH only", "measuring color intensity", "titration of CaCl2"], "Gas syringe measures gas evolution rate."),
            ("Maxwell-Boltzmann distribution curve", "shows molecular energy distribution; raising temperature flattens curve and broadens tail beyond activation energy threshold", ["shifts curve to left", "lowers activation energy", "narrows peak"], "Temperature shifts Maxwell-Boltzmann right."),
            ("activated complex (transition state)", "unstable, high-energy intermediate configuration of atoms at peak of activation energy curve where bonds break and form", ["stable intermediate", "reaction product", "reactant complex"], "Transition state has highest potential energy."),
            ("photochemical reaction", "a reaction initiated or accelerated by absorption of light energy (e.g. photosynthesis, reaction of H2 and Cl2)", ["thermal reaction", "catalytic cracking", "neutralization"], "Photochemical reactions require photon absorption."),
        ],
        "Organic Chemistry": [
            ("homologous series", "a family of organic compounds sharing the same general formula, similar chemical properties, and consecutive members differing by -CH2- (mass 14)", ["isomeric series", "allotropic series", "polymeric series"], "Homologous series differ by -CH2-."),
            ("alkanes general formula", "CnH2n+2 (saturated hydrocarbons containing only single C-C and C-H sigma bonds)", ["CnH2n", "CnH2n-2", "CnH2n+1OH"], "Alkanes formula is CnH2n+2."),
            ("alkenes general formula", "CnH2n (unsaturated hydrocarbons containing at least one carbon-carbon double bond C=C)", ["CnH2n+2", "CnH2n-2", "CnH2n-6"], "Alkenes formula is CnH2n."),
            ("alkynes general formula", "CnH2n-2 (unsaturated hydrocarbons containing at least one carbon-carbon triple bond C≡C)", ["CnH2n+2", "CnH2n", "CnH2n+1OH"], "Alkynes formula is CnH2n-2."),
            ("alkanols (alcohols) general formula and functional group", "CnH2n+1OH with hydroxyl (-OH) functional group", ["-COOH", "-CHO", "-COOR"], "Alcohols contain the -OH group."),
            ("alkanoic (carboxylic) acids functional group", "carboxyl group (-COOH)", ["hydroxyl (-OH)", "carbonyl (>C=O)", "amino (-NH2)"], "Carboxylic acids contain -COOH."),
            ("esters general formula and functional group", "R-COO-R' (sweet, fruity smelling compounds formed by reacting an alkanoic acid with an alkanol)", ["R-O-R (ether)", "R-CO-R (ketone)", "R-CHO (aldehyde)"], "Esters contain the -COO- linkage."),
            ("esterification reaction", "reversible reaction between a carboxylic acid and an alcohol in presence of concentrated H2SO4 catalyst producing an ester and water", ["saponification", "hydration", "halogenation"], "Esterification forms esters + water."),
            ("saponification (soap making)", "alkaline hydrolysis of fats or vegetable oils (triglycerides) using concentrated NaOH or KOH producing soap and glycerol", ["esterification", "hydrogenation", "fermentation"], "Saponification yields soap + glycerol."),
            ("test for unsaturation (C=C double bond)", "decolourizes reddish-brown bromine water (or decolourizes purple acidified KMnO4) rapidly without UV light", ["turns limewater milky", "gives white precipitate", "releases blue gas"], "Alkenes decolourize bromine water."),
            ("structural isomerism", "compounds with the same molecular formula but different structural arrangements of atoms", ["allotropy", "homology", "polymorphism"], "Isomers share molecular formulas."),
            ("fermentation of glucose to produce ethanol", "C6H12O6 -> 2C2H5OH + 2CO2 catalyzed by zymase enzyme in yeast under anaerobic conditions at 25-37°C", ["aerobic oxidation", "fractional distillation", "hydration of ethene"], "Zymase converts glucose into ethanol + CO2."),
            ("fractional distillation of crude oil (petroleum)", "separating crude oil hydrocarbons into fractions based on differences in boiling points", ["cracking", "reforming", "polymerization"], "Fractional distillation separates by boiling point."),
            ("catalytic cracking of petroleum", "breaking long-chain heavy hydrocarbon alkanes into shorter, more useful alkanes and alkenes using high heat and zeolite catalyst", ["polymerization", "hydrogenation", "reforming"], "Cracking breaks large alkanes into smaller ones."),
            ("addition polymerization", "monomers containing C=C double bonds join together without loss of small molecules (e.g. ethene -> polyethene)", ["condensation polymerization", "hydrolysis", "esterification"], "Addition polymers form without by-products."),
            ("condensation polymerization", "monomers with two functional groups join together with simultaneous elimination of small molecules like H2O or HCl (e.g. nylon, terylene)", ["addition polymerization", "vulcanization", "cracking"], "Condensation eliminates small molecules like H2O."),
            ("functional isomerism between ethanol and methoxymethane", "both have molecular formula C2H6O but ethanol is an alcohol (C2H5OH) and methoxymethane is an ether (CH3-O-CH3)", ["chain isomerism", "position isomerism", "geometric isomerism"], "Ethanol and dimethyl ether are functional isomers."),
            ("oxidation of primary alcohols (e.g. ethanol)", "oxidized first to aldehydes (ethanal) and then to carboxylic acids (ethanoic acid) using acidified K2Cr2O7", ["oxidized to ketones", "oxidized to alkanes", "oxidized to ethers"], "Primary alcohols oxidize to acids."),
            ("oxidation of secondary alcohols (e.g. propan-2-ol)", "oxidized to ketones (propanone) using acidified potassium dichromate", ["oxidized to aldehydes", "oxidized to carboxylic acids", "reduced to alkanes"], "Secondary alcohols oxidize to ketones."),
            ("methanoic acid (formic acid, HCOOH)", "the simplest carboxylic acid found in ant stings and stinging nettles; uniquely acts as both an acid and a reducing agent", ["ethanoic acid", "propanoic acid", "benzoic acid"], "Formic acid is in ant stings."),
        ],
        "Metals": [
            ("reactivity series of metals", "K > Na > Ca > Mg > Al > Zn > Fe > Pb > (H) > Cu > Ag > Au", ["Cu > Fe > Zn > Mg", "Al > Na > K > Ca", "Au > Ag > Cu > Fe"], "K is most reactive, Au least reactive."),
            ("extraction of iron in the blast furnace", "iron ore (haematite, Fe2O3) is reduced by carbon monoxide (CO) at high temperatures", ["electrolysis of molten ore", "reduction by hydrogen", "roasting in air only"], "Iron is extracted in a blast furnace."),
            ("haematite", "the principal oxide ore of iron with chemical formula Fe2O3", ["bauxite", "cassiterite", "galena"], "Haematite is Fe2O3."),
            ("limestone (CaCO3) role in the blast furnace", "decomposes to CaO which reacts with acidic silica (SiO2) impurities to form molten slag (calcium silicate, CaSiO3)", ["acts as fuel", "reduces Fe2O3 directly", "oxidizes carbon"], "Limestone removes sand as molten slag."),
            ("bauxite", "the primary hydrated aluminium oxide ore (Al2O3.2H2O) from which aluminium is extracted", ["haematite", "pyrolusite", "chalcopyrite"], "Bauxite is aluminium ore."),
            ("brass", "an alloy consisting primarily of copper and zinc (approx. 70% Cu, 30% Zn)", ["copper and tin", "copper and nickel", "lead and tin"], "Brass is copper + zinc."),
            ("bronze", "an alloy consisting primarily of copper and tin (approx. 90% Cu, 10% Sn)", ["copper and zinc", "iron and carbon", "lead and tin"], "Bronze is copper + tin."),
            ("steel", "an alloy of iron containing 0.1% to 1.5% carbon to increase tensile strength and hardness", ["iron and copper", "iron and zinc", "aluminium and iron"], "Steel is iron + carbon."),
            ("stainless steel", "an alloy of iron, chromium (approx. 18%), and nickel (8%) that resists corrosion and rust", ["iron and carbon only", "copper and zinc", "tin and lead"], "Stainless steel contains Cr and Ni."),
            ("amalgam", "an alloy of mercury with one or more other metals (e.g. dental amalgam)", ["bronze", "solder", "duralumin"], "Amalgams contain mercury."),
            ("solder", "a low-melting-point alloy of lead and tin (approx. 50% Pb, 50% Sn) used for electrical connections", ["brass", "bronze", "steel"], "Solder is lead + tin."),
            ("duralumin", "a lightweight, high-strength alloy of aluminium, copper, magnesium, and manganese used in aircraft construction", ["bronze", "brass", "invar"], "Duralumin is used in aircraft."),
            ("reaction of sodium with cold water", "reacts vigorously releasing hydrogen gas and forming alkaline sodium hydroxide: 2Na + 2H2O -> 2NaOH + H2", ["produces oxygen gas", "produces sodium oxide only", "no reaction"], "Na reacts vigorously with cold water."),
            ("reaction of calcium with water", "reacts steadily with cold water producing cloudy calcium hydroxide and bubbling hydrogen gas", ["explodes violently", "reacts only with steam", "does not react"], "Calcium reacts steadily with cold water."),
            ("reaction of magnesium with steam", "burns with brilliant white flame in steam forming solid magnesium oxide and hydrogen gas: Mg + H2O -> MgO + H2", ["forms magnesium hydroxide", "no reaction", "releases oxygen"], "Mg with steam forms white MgO."),
            ("thermite reaction", "highly exothermic reduction of iron(III) oxide by aluminium powder used in railway welding: 2Al + Fe2O3 -> Al2O3 + 2Fe", ["Haber process", "Contact process", "Bessemer process"], "Thermite reaction welds rails."),
            ("amphoteric oxides and hydroxides", "substances like Al2O3, ZnO, and PbO that react with both acids and strong bases to form salts and water", ["basic oxides", "acidic oxides", "neutral oxides"], "Al2O3 and ZnO are amphoteric."),
            ("transition metals catalytic properties", "due to variable oxidation states and available d-orbitals providing adsorption sites (e.g. Fe in Haber, Ni in hydrogenation)", ["due to high density", "due to colour", "due to magnetic properties"], "Variable valency enables catalysis."),
            ("galena", "the principal lead ore with chemical formula lead(II) sulfide (PbS)", ["haematite", "bauxite", "pyrite"], "Galena is PbS."),
            ("cinnabar", "the principal ore of mercury with chemical formula mercury(II) sulfide (HgS)", ["galena", "chalcopyrite", "sphalerite"], "Cinnabar is HgS."),
        ],
    }
    for strand, items in chem_topics.items():
        chem[strand] = populate_topic("WASSCE", "Chemistry", strand, items)
    bank["WASSCE"]["Chemistry"] = chem

    # Output count
    for strand, qs in chem.items():
        print(f"Chemistry -> {strand}: {len(qs)} questions")

    # Save progress
    out_path = Path("apps/curriculum/data/exam_bank_science.json")
    out_path.write_text(json.dumps(bank, indent=2), encoding="utf-8")
    print("Appended WASSCE Chemistry!")


if __name__ == "__main__":
    build_science_bank()
