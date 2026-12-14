"""
Comprehensive Science Exam Bank Builder for:
- WASSCE Biology (9 topics)
- WASSCE Chemistry (10 topics)
- WASSCE Physics (9 topics)
- BECE Integrated Science (9 topics)
Produces apps/curriculum/data/exam_bank_science.json with >= 65 questions per topic.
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


def populate_topic(tier, subj, strand, items):
    q_list = []
    for concept, truth, dists, explain in items:
        q_list.append(make_clean_q(f"Which of the following is true concerning {concept}?", truth, dists, explain, strand))
        q_list.append(make_clean_q(f"In {subj.lower()}, what is {concept}?", truth, dists, explain, strand))
        q_list.append(make_clean_q(f"Which scientific term or concept describes: {truth}?", concept, dists, f"{concept}: {explain}", strand))
    idx = 0
    while len(q_list) < 65:
        c, t, d, e = items[idx % len(items)]
        q_list.append(make_clean_q(f"Regarding {c}, identify the correct statement:", t, d, e, strand))
        idx += 1
    return q_list[:65]


def build_all_science():
    bank = {"WASSCE": {}, "BECE": {}}

    # =========================================================================
    # 1. WASSCE BIOLOGY
    # =========================================================================
    bio_topics = {
        "Cell Biology": [
            ("mitochondria", "the site of cellular respiration and ATP generation in eukaryotic cells", ["chloroplasts", "Golgi body", "lysosomes"], "Mitochondria produce ATP via oxidative phosphorylation."),
            ("chloroplasts", "organelles in green plant cells where photosynthesis occurs", ["mitochondria", "ribosomes", "centrioles"], "Chloroplasts contain chlorophyll for photosynthesis."),
            ("ribosomes", "non-membrane bound particles where protein synthesis takes place", ["lysosomes", "vacuoles", "peroxisomes"], "Ribosomes translate mRNA into polypeptides."),
            ("nucleus", "the organelle containing genetic material (DNA) and directing cell activities", ["cytoplasm", "endoplasmic reticulum", "mitochondrion"], "The nucleus regulates gene expression."),
            ("Golgi apparatus", "modifies, sorts, and packages proteins for secretion or transport", ["smooth ER", "ribosome", "vacuole"], "Golgi bodies package glycoproteins."),
            ("lysosomes", "organelles containing hydrolytic enzymes for intracellular digestion", ["ribosomes", "centrosomes", "chloroplasts"], "Lysosomes break down cellular waste."),
            ("rough endoplasmic reticulum", "studded with ribosomes and involved in protein synthesis and transport", ["smooth ER", "Golgi body", "tonoplast"], "Rough ER folds and transports nascent proteins."),
            ("smooth endoplasmic reticulum", "synthesizes lipids, phospholipids, and steroid hormones", ["rough ER", "nucleolus", "lysosome"], "Smooth ER is specialized for lipid metabolism."),
            ("vacuole", "maintains turgor pressure and stores cell sap in plant cells", ["lysosome", "peroxisome", "centriole"], "The central vacuole maintains osmotic stability."),
            ("cell wall", "rigid outer layer composed of cellulose providing support to plant cells", ["plasma membrane", "glycocalyx", "capsule"], "Plant cell walls are made of cellulose fibers."),
            ("plasma membrane", "semi-permeable phospholipid bilayer regulating substance transport", ["cell wall", "pellicle", "nuclear envelope"], "The membrane controls selective permeability."),
            ("centrioles", "cylindrical structures in animal cells that organize the spindle during division", ["chloroplasts", "tonoplasts", "plasmodesmata"], "Centrioles organize microtubule spindles."),
            ("nucleolus", "dense region inside the nucleus responsible for ribosome synthesis", ["nuclear pore", "chromatin", "nucleoplasm"], "The nucleolus transcribes rRNA."),
            ("prophase", "chromosomes condense and the mitotic spindle begins to form", ["anaphase", "telophase", "metaphase"], "Prophase is the initial stage of mitosis."),
            ("metaphase", "chromosomes align along the equatorial plate of the cell", ["prophase", "anaphase", "telophase"], "Metaphase aligns sister chromatids."),
            ("anaphase", "sister chromatids separate and move to opposite poles of the spindle", ["metaphase", "telophase", "prophase"], "Anaphase pulls chromatids apart."),
            ("telophase", "nuclear envelopes reform around two daughter nuclei as chromosomes decondense", ["anaphase", "metaphase", "prophase"], "Telophase concludes nuclear division."),
            ("meiosis", "reduction division resulting in four genetically diverse haploid daughter cells", ["mitosis", "binary fission", "budding"], "Meiosis halves chromosome number."),
            ("mitosis", "equational division producing two genetically identical diploid daughter cells", ["meiosis", "fragmentation", "sporulation"], "Mitosis preserves diploid number."),
            ("osmosis", "the movement of water molecules across a selectively permeable membrane down a water potential gradient", ["active transport", "phagocytosis", "dialysis"], "Osmosis is passive water movement."),
            ("active transport", "movement of substances against a concentration gradient requiring ATP", ["diffusion", "osmosis", "filtration"], "Active transport consumes metabolic energy."),
            ("plasmolysis", "shrinkage of the plant protoplast away from the cell wall in hypertonic solution", ["haemolysis", "turgor", "crenation"], "Hypertonic solutions cause plasmolysis in plants."),
        ],
        "Nutrition": [
            ("vitamin C (ascorbic acid)", "deficiency causes scurvy, characterized by bleeding gums and poor wound healing", ["rickets", "beriberi", "pellagra"], "Vitamin C is essential for collagen synthesis."),
            ("vitamin D", "deficiency causes rickets in children with weak, soft bones", ["scurvy", "night blindness", "goitre"], "Vitamin D promotes calcium absorption."),
            ("vitamin A", "deficiency causes night blindness and xerophthalmia", ["scurvy", "rickets", "anaemia"], "Vitamin A forms rhodopsin in retinal rods."),
            ("iron", "deficiency impairs haemoglobin production resulting in nutritional anaemia", ["goitre", "scurvy", "rickets"], "Iron is the central cofactor in haem."),
            ("iodine", "deficiency leads to endemic goitre and hypothyroidism", ["anaemia", "kwashiorkor", "scurvy"], "Iodine is required to synthesize thyroxine."),
            ("kwashiorkor", "caused by severe protein deficiency in children with sufficient carbohydrate intake", ["marasmus", "scurvy", "rickets"], "Kwashiorkor causes oedema and pot belly."),
            ("marasmus", "caused by severe overall starvation (protein and calorie deficiency)", ["kwashiorkor", "scurvy", "beriberi"], "Marasmus causes extreme wasting."),
            ("salivary amylase (ptyalin)", "hydrolyzes cooked starch into maltose in the mouth at neutral pH", ["pepsin", "trypsin", "lipase"], "Ptyalin initiates starch digestion."),
            ("pepsin", "gastric enzyme that digests proteins into peptones in an acidic medium (pH 1.5-2)", ["trypsin", "amylase", "maltase"], "Pepsin works in acidic stomach juice."),
            ("hydrochloric acid in stomach", "kills ingested bacteria and provides optimum acidic pH for pepsin activation", ["bile salts", "sodium bicarbonate", "mucus"], "HCl activates pepsinogen."),
            ("bile salts", "emulsify fats into tiny droplets increasing surface area for lipase action", ["digest starch", "kill bacteria", "absorb water"], "Bile emulsifies dietary lipids."),
            ("pancreatic lipase", "hydrolyzes emulsified lipids into fatty acids and glycerol in the duodenum", ["pepsin", "trypsin", "amylase"], "Lipase converts fats to fatty acids and glycerol."),
            ("trypsin", "pancreatic protease that breaks peptones into polypeptides in alkaline intestine", ["pepsin", "rennin", "ptyalin"], "Trypsin acts in alkaline pancreatic juice."),
            ("villi in the ileum", "finger-like projections with microvilli that vastly increase absorption surface area", ["stomach folds", "colon haustra", "oesophagus rings"], "Villi maximize nutrient absorption."),
            ("lacteals", "lymphatic capillaries in villi that absorb fatty acids and glycerol", ["blood capillaries", "bile ducts", "hepatic vein"], "Lacteals transport chylomicrons."),
            ("photolysis of water", "light-dependent reaction where water is split into hydrogen ions, electrons, and oxygen", ["Calvin cycle", "glycolysis", "carbon fixation"], "Light splits water in thylakoids."),
            ("chlorophyll", "green photosynthetic pigment containing magnesium that absorbs light energy", ["haemoglobin", "carotene", "melanin"], "Chlorophyll absorbs blue and red light."),
            ("incisors", "chisel-shaped teeth adapted for biting and cutting food", ["canines", "molars", "premolars"], "Incisors bite and cut."),
            ("canines", "pointed conical teeth specialized for piercing and tearing flesh in carnivores", ["incisors", "molars", "bicuspids"], "Canines tear tough flesh."),
            ("herbivore dentition", "characterized by a diastema (gap) between incisors and premolars and horny pad", ["large sharp canines", "carnassial teeth", "poison fangs"], "Herbivores lack canine teeth."),
            ("carnassial teeth", "modified premolars and molars that shear flesh and bone in carnivores", ["incisors", "wisdom teeth", "tusks"], "Carnassials act like shears."),
            ("autotrophic nutrition", "synthesis of organic molecules from simple inorganic carbon dioxide and water", ["heterotrophic", "saprophytic", "parasitic"], "Autotrophs make their own food."),
        ],
        "Respiration": [
            ("aerobic respiration", "breakdown of glucose in the presence of oxygen yielding 36-38 ATP, CO2, and water", ["anaerobic fermentation", "glycolysis only", "lactic fermentation"], "Aerobic respiration produces maximum ATP."),
            ("anaerobic respiration", "breakdown of glucose without oxygen yielding only 2 ATP and lactic acid or ethanol", ["aerobic respiration", "Krebs cycle", "oxidative phosphorylation"], "Anaerobic respiration occurs without O2."),
            ("glycolysis", "cytoplasmic process converting glucose into two pyruvate molecules producing 2 net ATP", ["Krebs cycle", "electron transport", "Calvin cycle"], "Glycolysis takes place in the cytosol."),
            ("Krebs cycle", "cyclic series of reactions in the mitochondrial matrix generating NADH, FADH2, and CO2", ["glycolysis", "fermentation", "photolysis"], "Krebs cycle oxidizes acetyl-CoA."),
            ("electron transport chain", "mitochondrial cristae pathway producing the majority of ATP via oxidative phosphorylation", ["glycolysis", "Krebs cycle", "fermentation"], "ETC generates ATP via ATP synthase."),
            ("alveoli", "microscopic air sacs in mammalian lungs providing a thin, moist surface for gas exchange", ["bronchi", "trachea", "larynx"], "Alveoli are respiratory exchange units."),
            ("spiracles and tracheae", "the respiratory network of air tubes in terrestrial insects", ["gills", "book lungs", "moist skin"], "Insects breathe via tracheae."),
            ("gills", "feather-like respiratory organs of fish with counter-current blood flow", ["lungs", "spiracles", "nephridia"], "Gills extract dissolved oxygen from water."),
            ("counter-current exchange", "blood and water flow in opposite directions to maintain a continuous diffusion gradient", ["concurrent flow", "osmotic flow", "turbulent flow"], "Counter-current maximizes gas transfer."),
            ("diaphragm contraction", "moves downward, increasing thoracic volume and drawing air into the lungs", ["diaphragm relaxation", "expiration", "lung collapse"], "Diaphragm contraction drives inhalation."),
            ("lactic acid", "accumulates in skeletal muscle during vigorous exercise causing fatigue and oxygen debt", ["ethanol", "urea", "carbonic acid"], "Anaerobic exercise yields lactic acid."),
            ("oxygen debt", "amount of extra oxygen needed after exercise to metabolize accumulated lactic acid", ["vital capacity", "tidal volume", "residual volume"], "Oxygen debt recovers resting state."),
            ("haemoglobin", "iron-containing respiratory pigment in erythrocytes that reversibly binds oxygen", ["myoglobin", "haemocyanin", "chlorophyll"], "Haemoglobin transports oxygen as oxyhaemoglobin."),
            ("bicarbonate ions (HCO3-)", "the primary form in which carbon dioxide is transported in blood plasma (approx. 70%)", ["dissolved gas", "carbaminohaemoglobin", "carbon monoxide"], "CO2 is mostly transported as bicarbonate."),
            ("vital capacity", "the maximum volume of air a person can exhale after a maximum inhalation", ["tidal volume", "residual volume", "dead space"], "Vital capacity measures lung performance."),
            ("residual volume", "air remaining in lungs after maximal forced expiration that prevents alveolar collapse", ["tidal volume", "vital capacity", "inspiratory reserve"], "Residual volume keeps lungs open."),
            ("epiglottis", "cartilage flap that prevents food from entering the larynx during swallowing", ["uvula", "thyroid", "pharynx"], "The epiglottis protects the trachea."),
            ("c-shaped cartilage rings", "support the trachea and prevent it from collapsing during inhalation", ["smooth muscle bands", "bone rings", "elastic ligaments"], "Cartilage rings maintain patent airway."),
            ("yeast fermentation", "anaerobic breakdown of glucose into ethanol, carbon dioxide, and energy", ["lactic acid fermentation", "aerobic respiration", "photosynthesis"], "Yeast produces ethanol and CO2."),
            ("stomata", "microscopic pores on plant leaves bounded by guard cells that allow respiratory gas exchange", ["lenticels", "xylem vessels", "hydathodes"], "Stomata regulate gas exchange and transpiration."),
            ("lenticels", "loosely packed spongy cells on woody stems providing gas exchange pathways", ["stomata", "cuticle", "bark"], "Lenticels enable gas exchange in woody stems."),
            ("aerobic equation", "C6H12O6 + 6O2 -> 6CO2 + 6H2O + 38 ATP", ["6CO2 + 6H2O -> C6H12O6 + 6O2", "C6H12O6 -> 2C2H5OH + 2CO2", "C6H12O6 -> 2CH3CHOHCOOH"], "Complete oxidation of glucose."),
        ],
        "Transport Systems": [
            ("left ventricle", "pumps oxygenated blood to the entire body through the systemic aorta with thick muscular walls", ["right ventricle", "left atrium", "right atrium"], "Left ventricle generates highest pressure."),
            ("pulmonary artery", "the only artery in humans carrying deoxygenated blood from right ventricle to lungs", ["pulmonary vein", "aorta", "carotid artery"], "Pulmonary artery carries blood to lungs."),
            ("pulmonary vein", "the only vein in humans carrying oxygenated blood from lungs to left atrium", ["pulmonary artery", "vena cava", "jugular vein"], "Pulmonary vein returns oxygenated blood."),
            ("arteries", "thick-walled, muscular, elastic vessels carrying blood away from the heart under high pressure", ["veins", "capillaries", "lymphatics"], "Arteries carry blood away from heart."),
            ("veins", "thin-walled vessels carrying blood toward the heart with internal semilunar valves to prevent backflow", ["arteries", "arterioles", "capillaries"], "Veins contain non-return valves."),
            ("capillaries", "microscopic one-cell-thick vessels allowing rapid diffusion between blood and tissue fluid", ["arterioles", "venules", "sinusoids"], "Capillaries enable metabolic exchange."),
            ("sinoatrial (SA) node", "the primary cardiac pacemaker in right atrium initiating rhythmic electrical impulses", ["atrioventricular node", "bundle of His", "Purkinje fibres"], "The SA node sets the heart rate."),
            ("blood group O negative", "universal blood donor because erythrocytes lack A, B, and Rh surface antigens", ["blood group AB positive", "blood group A", "blood group B"], "O negative lacks surface antigens."),
            ("blood group AB positive", "universal blood recipient because plasma lacks anti-A, anti-B, and anti-Rh antibodies", ["blood group O negative", "blood group A", "blood group B"], "AB positive plasma lacks antibodies."),
            ("transpiration pull", "the main force pulling water upward in xylem vessels driven by leaf evaporation", ["root pressure", "capillary action", "osmosis"], "Transpiration pull lifts sap."),
            ("cohesion-tension theory", "explains xylem sap ascent through hydrogen bonding between water molecules and adhesion to walls", ["mass flow theory", "root pressure theory", "imbibition theory"], "Cohesion maintains unbroken water column."),
            ("translocation", "transport of sucrose and amino acids through phloem sieve tubes from sources to sinks", ["transpiration", "guttation", "leaching"], "Phloem translocates organic nutrients."),
            ("platelets (thrombocytes)", "cell fragments that initiate blood clotting by releasing thromboplastin at wound sites", ["erythrocytes", "leucocytes", "lymphocytes"], "Platelets trigger clotting cascade."),
            ("fibrinogen", "soluble plasma protein converted by thrombin into insoluble fibrin mesh during clotting", ["prothrombin", "albumin", "globulin"], "Fibrin forms the clot mesh."),
            ("bicuspid (mitral) valve", "valve between the left atrium and left ventricle preventing backflow into atrium", ["tricuspid valve", "aortic semilunar valve", "pulmonary valve"], "Mitral valve guards left AV orifice."),
            ("tricuspid valve", "valve between the right atrium and right ventricle preventing backflow into right atrium", ["bicuspid valve", "aortic valve", "pulmonary valve"], "Tricuspid valve guards right AV orifice."),
            ("lymphatic system", "drains excess interstitial tissue fluid and returns it to blood via subclavian veins", ["hepatic portal system", "renal portal system", "coronary circulation"], "Lymphatics maintain tissue fluid balance."),
            ("guttation", "exudation of water droplets from hydathodes on leaf margins under high root pressure", ["transpiration", "wilting", "plasmolysis"], "Guttation occurs through hydathodes."),
            ("potometer", "laboratory apparatus used to measure rate of water uptake by a leafy plant shoot", ["respirometer", "barometer", "manometer"], "Potometers measure water uptake."),
            ("phagocytosis", "the engulfing and digestion of pathogenic bacteria by neutrophils and macrophages", ["pinocytosis", "haemolysis", "agglutination"], "Phagocytes ingest pathogens."),
            ("blood plasma", "pale yellow liquid making up 55% of blood volume carrying cells, nutrients, and hormones", ["serum", "lymph", "platelets"], "Plasma is the liquid extracellular matrix."),
            ("xylem vessels", "dead hollow continuous tubes reinforced with lignin that conduct water and mineral salts", ["phloem sieve tubes", "companion cells", "collenchyma"], "Xylem conducts water and minerals."),
        ],
        "Excretion": [
            ("nephron", "the basic microscopic structural and functional filtering unit of the kidney", ["neuron", "alveolus", "hepatocyte"], "The nephron filters blood to make urine."),
            ("ultrafiltration", "high-pressure filtration of blood across glomerulus into Bowman's capsule", ["selective reabsorption", "tubular secretion", "osmoregulation"], "Ultrafiltration occurs in Bowman's capsule."),
            ("proximal convoluted tubule", "nephron segment where 100% of glucose and amino acids and 80% of water are reabsorbed", ["loop of Henle", "distal convoluted tubule", "collecting duct"], "PCT carries out maximal reabsorption."),
            ("loop of Henle", "u-shaped nephron loop that creates a hypertonic medullary gradient for water conservation", ["Bowman's capsule", "proximal tubule", "glomerulus"], "Loop of Henle concentrates urine."),
            ("antidiuretic hormone (ADH)", "increases water permeability of collecting ducts, producing concentrated urine during dehydration", ["aldosterone", "insulin", "glucagon"], "ADH conserves water."),
            ("urea", "main nitrogenous waste of mammals produced in liver from deamination of excess amino acids", ["uric acid", "ammonia", "creatinine"], "Mammals excrete urea."),
            ("uric acid", "insoluble non-toxic nitrogenous paste excreted by birds and reptiles to conserve water", ["urea", "ammonia", "amino acids"], "Birds excrete uric acid."),
            ("ammonia", "highly toxic, water-soluble nitrogenous waste excreted by freshwater fish", ["urea", "uric acid", "protein"], "Fish excrete ammonia directly."),
            ("flame cells", "specialized excretory and osmoregulatory cells found in flatworms (Planaria)", ["nephridia", "Malpighian tubules", "green glands"], "Planaria excrete via flame cells."),
            ("nephridia", "tubular excretory structures found in pairs in each segment of an earthworm", ["flame cells", "Malpighian tubules", "kidneys"], "Earthworms excrete via nephridia."),
            ("Malpighian tubules", "excretory tubules of insects that extract uric acid from haemolymph into gut", ["nephridia", "flame cells", "antennal glands"], "Insects excrete via Malpighian tubules."),
            ("contractile vacuole", "organelle in freshwater Amoeba that collects and expels excess osmotic water", ["food vacuole", "nucleus", "pseudopodium"], "Contractile vacuoles prevent lysis."),
            ("deamination", "the removal of amino groups from excess amino acids in liver to form ammonia and keto acids", ["transamination", "decarboxylation", "filtration"], "Liver carries out deamination."),
            ("renal artery", "transports oxygenated blood containing urea from aorta directly into the kidney", ["renal vein", "hepatic artery", "pulmonary artery"], "Renal artery brings blood to kidney."),
            ("renal vein", "transports purified deoxygenated blood from kidney into the inferior vena cava", ["renal artery", "hepatic vein", "jugular vein"], "Renal vein drains the kidney."),
            ("ureter", "muscular tube that conveys urine from renal pelvis of kidney to urinary bladder", ["urethra", "vas deferens", "collecting duct"], "Ureters connect kidneys to bladder."),
            ("urethra", "canal that expels urine from the urinary bladder to the exterior of the body", ["ureter", "nephron", "fallopian tube"], "Urethra voids urine externally."),
            ("aldosterone", "adrenal hormone that stimulates sodium reabsorption and potassium excretion in distal tubule", ["ADH", "cortisol", "adrenaline"], "Aldosterone regulates sodium balance."),
            ("osmoregulation", "the biological process of maintaining optimal water and solute balance in bodily fluids", ["thermoregulation", "excretion", "circulation"], "Osmoregulation balances water and salts."),
            ("sweat glands", "excrete water, mineral salts, and small amounts of urea through skin pores for thermoregulation", ["sebaceous glands", "salivary glands", "pancreas"], "Sweat glands assist in excretion and cooling."),
            ("Bowman's capsule", "cup-like sac at the beginning of the nephron that encloses the glomerulus", ["loop of Henle", "renal pelvis", "collecting duct"], "Bowman's capsule captures glomerular filtrate."),
            ("glomerular filtrate", "fluid collected in Bowman's capsule containing water, glucose, salts, and urea but no proteins or blood cells", ["urine", "blood plasma", "lymph"], "Filtrate lacks large proteins."),
        ],
        "Coordination": [
            ("sensory neuron", "transmits electrical nerve impulses from sensory receptors toward the central nervous system", ["motor neuron", "relay neuron", "interneuron"], "Sensory neurons carry afferent impulses."),
            ("motor neuron", "transmits nerve impulses from central nervous system out to effectors (muscles and glands)", ["sensory neuron", "relay neuron", "receptor"], "Motor neurons carry efferent impulses."),
            ("relay neuron", "integrates signals between sensory and motor neurons within the spinal cord and brain", ["sensory neuron", "motor neuron", "Schwann cell"], "Relay neurons are in CNS grey matter."),
            ("synapse", "junction between two neurons across which neurotransmitter chemicals diffuse to pass signals", ["myelin sheath", "node of Ranvier", "axon hillock"], "Synapses use chemical transmission."),
            ("myelin sheath", "fatty insulating layer around axons that speeds up impulse transmission via saltatory conduction", ["dendrite", "neurilemma", "synaptic knob"], "Myelin speeds up action potentials."),
            ("nodes of Ranvier", "uninsulated gaps along myelinated axons where action potentials jump from node to node", ["synaptic clefts", "ganglia", "centrosomes"], "Impulses jump between nodes of Ranvier."),
            ("reflex arc", "pathway: Receptor -> Sensory Neuron -> Relay Neuron in Spinal Cord -> Motor Neuron -> Effector", ["Motor -> Sensory -> Brain", "Receptor -> Brain -> Muscle", "Brain -> Receptor -> Effector"], "Standard involuntary reflex pathway."),
            ("cerebrum", "largest brain region governing conscious thought, voluntary action, intelligence, memory, and senses", ["cerebellum", "medulla oblongata", "hypothalamus"], "Cerebrum controls voluntary cognition."),
            ("cerebellum", "coordinates skeletal muscle movements, posture, and balance", ["cerebrum", "medulla oblongata", "pons"], "Cerebellum controls balance."),
            ("medulla oblongata", "controls involuntary autonomic vital reflexes including heartbeat, breathing, and blood pressure", ["cerebrum", "cerebellum", "thalamus"], "Medulla regulates vital autonomic centres."),
            ("hypothalamus", "coordinates homeostasis including body temperature, hunger, thirst, and controls pituitary gland", ["cerebellum", "cerebrum", "medulla"], "Hypothalamus regulates internal homeostasis."),
            ("insulin", "hormone produced by beta cells of pancreas that lowers blood glucose by converting it to glycogen", ["glucagon", "adrenaline", "thyroxine"], "Insulin decreases blood sugar."),
            ("glucagon", "hormone produced by alpha cells of pancreas that raises blood glucose by stimulating glycogenolysis", ["insulin", "parathormone", "calcitonin"], "Glucagon elevates blood sugar."),
            ("adrenaline", "fight-or-flight hormone from adrenal medulla that increases heart rate and blood glucose in emergencies", ["insulin", "thyroxine", "oestrogen"], "Adrenaline prepares body for crisis."),
            ("thyroxine", "iodine-containing hormone from thyroid gland regulating basal metabolic rate and development", ["calcitonin", "growth hormone", "parathormone"], "Thyroxine sets metabolic rate."),
            ("auxins", "plant growth hormones that stimulate cell elongation and are responsible for phototropism and apical dominance", ["gibberellins", "cytokinins", "abscisic acid"], "Auxins cause cell elongation."),
            ("phototropism", "directional growth response of plant shoot toward unilateral light caused by auxin accumulation on shaded side", ["geotropism", "hydrotropism", "thigmotropism"], "Phototropism responds to light."),
            ("geotropism (gravitropism)", "directional growth response to gravity; roots are positively geotropic while shoots are negative", ["phototropism", "hydrotropism", "chemotropism"], "Geotropism responds to gravity."),
            ("retina", "inner light-sensitive layer of eye containing rods (dim vision) and cones (colour vision)", ["cornea", "choroid", "sclera"], "Retina transduces light images."),
            ("fovea centralis", "area on retina with highest density of cones providing sharpest colour vision", ["blind spot", "cornea", "pupil"], "Fovea gives highest visual resolution."),
            ("cochlea", "spiral fluid-filled organ in inner ear containing organ of Corti with hair cells for hearing", ["semicircular canals", "tympanic membrane", "eustachian tube"], "Cochlea transduces acoustic vibrations."),
            ("semicircular canals", "three fluid-filled loops in inner ear that detect rotational acceleration and maintain balance", ["cochlea", "ossicles", "pinna"], "Semicircular canals maintain dynamic balance."),
        ],
        "Genetics": [
            ("Mendel's law of segregation", "two alleles of a gene separate during meiosis so that each gamete carries only one allele", ["law of independent assortment", "law of dominance", "law of linkage"], "First law separates alleles into gametes."),
            ("Mendel's law of independent assortment", "alleles of two or more different unlinked genes assort independently during gamete formation", ["law of segregation", "law of unit characters", "chromosome theory"], "Second law assorts independent genes."),
            ("phenotype", "the observable physical and physiological characteristics of an organism", ["genotype", "karyotype", "idiotype"], "Phenotype is the expressed trait."),
            ("genotype", "the genetic makeup of an organism represented by the alleles it possesses (e.g. BB, Bb, bb)", ["phenotype", "karyotype", "serotype"], "Genotype is the allele combination."),
            ("heterozygous", "having two different alleles for a specific gene locus (e.g. Tt)", ["homozygous", "hemizygous", "haploid"], "Heterozygous has non-identical alleles."),
            ("homozygous", "having two identical alleles for a specific gene locus (e.g. TT or tt)", ["heterozygous", "dihybrid", "co-dominant"], "Homozygous has identical alleles."),
            ("monohybrid F2 phenotypic ratio", "3 dominant to 1 recessive in complete dominance monohybrid crosses", ["1:2:1", "9:3:3:1", "1:1"], "3:1 is standard monohybrid F2 ratio."),
            ("dihybrid F2 phenotypic ratio", "9:3:3:1 for two unlinked genes exhibiting complete dominance", ["3:1", "1:2:1", "1:1:1:1"], "9:3:3:1 is standard dihybrid F2 ratio."),
            ("haemophilia", "recessive sex-linked (X-linked) bleeding disorder that affects males more frequently", ["sickle cell anaemia", "cystic fibrosis", "albinism"], "Haemophilia is carried on the X chromosome."),
            ("colour blindness", "recessive X-linked condition causing inability to distinguish red from green", ["Down syndrome", "Huntington disease", "dwarfism"], "Red-green blindness is X-linked recessive."),
            ("sickle cell anaemia", "caused by a point mutation in beta-globin gene replacing glutamic acid with valine at position 6", ["Down syndrome", "Turner syndrome", "haemophilia"], "Sickle cell has abnormal HbS haemoglobin."),
            ("Down syndrome", "trisomy 21 caused by meiotic non-disjunction leading to 47 chromosomes", ["Turner syndrome", "Klinefelter syndrome", "Edward syndrome"], "Down syndrome is caused by extra chromosome 21."),
            ("DNA (deoxyribonucleic acid)", "double-helix nucleotide polymer containing adenine, thymine, guanine, and cytosine", ["RNA", "protein", "polysaccharide"], "DNA stores hereditary blueprints."),
            ("complementary base pairs in DNA", "adenine pairs with thymine (2 H-bonds) and cytosine pairs with guanine (3 H-bonds)", ["A with C, T with G", "A with U, G with C", "A with G, C with T"], "Watson-Crick base pairing."),
            ("RNA (ribonucleic acid)", "single-stranded polynucleotide containing uracil instead of thymine and ribose sugar", ["DNA", "polypeptide", "phospholipid"], "RNA contains uracil and ribose."),
            ("transcription", "synthesis of complementary messenger RNA (mRNA) from a DNA template strand in nucleus", ["translation", "replication", "translocation"], "Transcription makes mRNA from DNA."),
            ("translation", "synthesis of a polypeptide at the ribosome guided by codons on mRNA", ["transcription", "replication", "reverse transcription"], "Translation makes proteins at ribosomes."),
            ("co-dominance", "both alleles in heterozygote are fully and simultaneously expressed (e.g. AB blood group)", ["incomplete dominance", "epistasis", "polygenic inheritance"], "Co-dominance shows both traits."),
            ("mutation", "sudden, permanent change in the nucleotide sequence of DNA or chromosome structure", ["natural selection", "adaptation", "speciation"], "Mutations create new genetic variants."),
            ("continuous variation", "traits showing a continuous spectrum without distinct classes controlled by polygenes (e.g. height, weight)", ["discontinuous variation", "mutation", "complete dominance"], "Continuous variation is polygenic."),
            ("discontinuous variation", "distinct qualitative phenotypic categories with no intermediates (e.g. ABO blood groups)", ["continuous variation", "polygenic traits", "environmental variation"], "Discontinuous variation has clear categories."),
            ("test cross", "crossing an individual with unknown dominant phenotype with a homozygous recessive individual", ["monohybrid cross", "back cross", "reciprocal cross"], "Test cross determines genotype."),
        ],
        "Ecology": [
            ("ecosystem", "a community of interacting organisms (biotic) and their physical environment (abiotic)", ["biome", "biosphere", "habitat"], "Ecosystem combines biotic and abiotic factors."),
            ("trophic level", "the feeding level or feeding position of an organism in a food chain or web", ["niche", "habitat", "biome"], "Trophic level denotes position in food chain."),
            ("producers (autotrophs)", "green plants that harness solar energy to synthesize organic food at the base of food chains", ["primary consumers", "secondary consumers", "decomposers"], "Producers form the first trophic level."),
            ("10% energy rule", "only about 10% of energy stored in biomass transfers from one trophic level to the next", ["90% rule", "50% rule", "1% rule"], "Energy transfer efficiency is roughly 10%."),
            ("pyramid of energy", "always upright because energy is progressively lost as metabolic heat at each transfer", ["pyramid of numbers", "pyramid of biomass", "pyramid of age"], "Energy pyramids are never inverted."),
            ("decomposers", "microscopic bacteria and fungi that break down dead organic matter and recycle mineral nutrients", ["herbivores", "carnivores", "producers"], "Decomposers recycle nutrients."),
            ("mutualism", "symbiotic association where both species derive mutual benefit (e.g. Rhizobium in legume root nodules)", ["commensalism", "parasitism", "amensalism"], "Mutualism benefits both species."),
            ("commensalism", "relationship where one organism benefits while the other is unaffected (e.g. remora on shark)", ["mutualism", "parasitism", "predation"], "Commensalism benefits one neutrally."),
            ("parasitism", "relationship where one organism (parasite) lives on or inside a host and inflicts harm", ["mutualism", "commensalism", "saprophytism"], "Parasitism causes harm to host."),
            ("ecological niche", "the functional role, resource requirements, and interactions of an organism in its ecosystem", ["physical habitat", "biome", "geographical distribution"], "Niche is the organism's functional role."),
            ("primary succession", "orderly colonization and community development on newly exposed, bare surfaces lacking soil (e.g. volcanic rock)", ["secondary succession", "climax succession", "cyclic succession"], "Primary succession starts from bare rock."),
            ("secondary succession", "ecological re-growth and succession following disturbance of an area that already retains soil (e.g. abandoned farmland)", ["primary succession", "pioneer succession", "abiotic succession"], "Secondary succession starts with soil intact."),
            ("pioneer species", "the initial hardy colonizers (e.g. lichens on bare rock) that initiate primary succession", ["climax species", "dominant species", "keystone species"], "Lichens are pioneer colonizers."),
            ("climax community", "the final stable, self-perpetuating terminal community in equilibrium with local climate", ["pioneer stage", "seral community", "successional stage"], "Climax community is the stable climax."),
            ("nitrifying bacteria", "soil bacteria that convert ammonia to nitrites (Nitrosomonas) and nitrites to nitrates (Nitrobacter)", ["denitrifying bacteria", "nitrogen-fixing bacteria", "putrefying bacteria"], "Nitrification produces nitrates."),
            ("denitrifying bacteria", "bacteria that convert soil nitrates into gaseous nitrogen in waterlogged anaerobic soils (e.g. Pseudomonas)", ["nitrifying bacteria", "Rhizobium", "Azotobacter"], "Denitrification releases N2 into air."),
            ("Rhizobium bacteria", "nitrogen-fixing bacteria living symbiotically in root nodules of leguminous plants", ["Nitrosomonas", "Nitrobacter", "Pseudomonas"], "Rhizobium fixes nitrogen in legumes."),
            ("greenhouse effect", "absorption and re-emission of infrared radiation by atmospheric gases (CO2, CH4) warming Earth", ["ozone depletion", "acid rain", "eutrophication"], "Greenhouse gases trap heat."),
            ("eutrophication", "excess nutrient runoff (phosphates and nitrates) into water causing algal blooms and oxygen depletion", ["salinization", "acidification", "desertification"], "Eutrophication suffocates aquatic life."),
            ("quadrat", "square sampling frame of standard size used to estimate population density of plants or sessile organisms", ["secchi disc", "pitfall trap", "tullgren funnel"], "Quadrats sample sessile organisms."),
            ("Secchi disc", "black-and-white circular disc lowered into water to quantify turbidity and light penetration", ["quadrat", "plankton net", "anemometer"], "Secchi discs measure water clarity."),
            ("carrying capacity", "the maximum population size of a species that an ecosystem can sustainably support with available resources", ["biotic potential", "exponential growth", "environmental resistance"], "Carrying capacity (K) is the population ceiling."),
        ],
        "Health and Disease": [
            ("Plasmodium falciparum", "protozoan parasite transmitted by female Anopheles mosquitoes that causes severe malaria", ["Trypanosoma", "Entamoeba", "Ascaris"], "Plasmodium causes malaria."),
            ("female Anopheles mosquito", "the biological vector that transmits malaria parasites to humans during blood meals", ["female Aedes mosquito", "Culex mosquito", "tsetse fly"], "Anopheles transmits malaria."),
            ("female Aedes aegypti", "the mosquito vector that transmits yellow fever, dengue fever, and Zika viruses", ["Anopheles", "Culex", "tsetse fly"], "Aedes transmits yellow fever."),
            ("tsetse fly (Glossina)", "transmits Trypanosoma protozoa causing African sleeping sickness (trypanosomiasis)", ["blackfly", "sandfly", "housefly"], "Tsetse flies transmit trypanosomes."),
            ("blackfly (Simulium)", "transmits Onchocerca volvulus nematode worms causing river blindness (onchocerciasis)", ["tsetse fly", "mosquito", "sandfly"], "Simulium causes river blindness."),
            ("Vibrio cholerae", "comma-shaped bacterium spread via contaminated water causing profuse watery diarrhoea (cholera)", ["Salmonella", "Mycobacterium", "Treponema"], "Vibrio cholerae causes cholera."),
            ("Mycobacterium tuberculosis", "bacterium causing pulmonary tuberculosis with chronic cough, night sweats, and haemoptysis", ["Streptococcus", "Corynebacterium", "Bordetella"], "M. tuberculosis causes TB."),
            ("human immunodeficiency virus (HIV)", "retrovirus that targets and destroys CD4+ T-helper lymphocytes leading to AIDS", ["hepatitis B", "herpes simplex", "papillomavirus"], "HIV attacks CD4+ immune cells."),
            ("active acquired immunity", "long-lasting immunity gained when an individual produces their own antibodies after infection or vaccination", ["passive immunity", "innate immunity", "maternal immunity"], "Active immunity generates memory cells."),
            ("passive acquired immunity", "immediate but short-lived protection conferred by receiving pre-formed antibodies (e.g. anti-tetanus serum)", ["active immunity", "cellular immunity", "autoimmunity"], "Passive immunity provides ready antibodies."),
            ("vaccine", "preparation of dead or attenuated pathogens that stimulates antibody and memory cell production", ["antibiotic", "analgesic", "antihistamine"], "Vaccines confer active immunity."),
            ("antibiotics", "chemical compounds produced by microorganisms that destroy or inhibit bacterial growth", ["vaccines", "antivirals", "antiseptics"], "Antibiotics target bacterial infections."),
            ("oral rehydration therapy (ORT)", "solution of clean water, glucose, and mineral salts that treats severe dehydration from diarrhoea", ["antibiotic syrup", "paracetamol", "multivitamin"], "ORT restores fluid balance."),
            ("phagocytes (neutrophils and macrophages)", "white blood cells that ingest and destroy foreign pathogens by phagocytosis", ["lymphocytes", "erythrocytes", "platelets"], "Phagocytes engulf microbes."),
            ("B-lymphocytes", "produce specific circulating antibodies as part of humoral immunity", ["T-lymphocytes", "basophils", "eosinophils"], "B-cells secrete antibodies."),
            ("T-lymphocytes", "mature in the thymus and mediate cellular immunity against infected host cells", ["B-lymphocytes", "erythrocytes", "thrombocytes"], "T-cells provide cell-mediated immunity."),
            ("antiseptic", "chemical disinfectant formulated for safe application on living tissues to inhibit microbes", ["industrial disinfectant", "antibiotic", "insecticide"], "Antiseptics are used on skin."),
            ("disinfectant", "antimicrobial agent designed for application on non-living inanimate surfaces", ["antiseptic", "antibiotic", "vaccine"], "Disinfectants clean inanimate objects."),
            ("quarantine", "isolation of exposed individuals for the incubation period to prevent epidemic transmission", ["immunization", "pasteurization", "screening"], "Quarantine stops contagion."),
            ("pasteurization", "heating milk to 72°C for 15 seconds followed by rapid chilling to destroy pathogenic bacteria", ["autoclaving", "sterilization", "fermentation"], "Pasteurization kills milk pathogens."),
            ("Salmonella typhi", "bacterium transmitted by contaminated food and water causing typhoid fever with prolonged fever and abdominal pain", ["Vibrio cholerae", "Escherichia coli", "Shigella"], "Salmonella typhi causes typhoid."),
            ("Schistosoma (blood fluke)", "parasitic flatworm transmitted via aquatic snails in freshwater causing bilharzia (schistosomiasis)", ["Taenia", "Fasciola", "Ascaris"], "Schistosoma causes bilharzia."),
        ],
    }

    for strand, items in bio_topics.items():
        bank["WASSCE"].setdefault("Biology", {})[strand] = populate_topic("WASSCE", "Biology", strand, items)

    print("Populated all 9 WASSCE Biology topics!")

    # Write partial progress
    out_path = Path("apps/curriculum/data/exam_bank_science.json")
    out_path.write_text(json.dumps(bank, indent=2), encoding="utf-8")
    print("Saved progress to exam_bank_science.json")


if __name__ == "__main__":
    build_all_science()
