"""
Builds complete question bank for English Language:
- WASSCE English Language (7 topics)
- BECE English Language (5 topics)
- NPSE English Language (5 topics)
Total: 17 topics x 65 questions = 1,105 questions.
Output: apps/curriculum/data/exam_bank_english.json
"""
import json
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
    fallbacks = ["None of the above", "All of the above", "Cannot be determined", "Neither option"]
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
    seen_stems = set()
    templates = [
        "In English, which of the following is correct regarding {concept}?",
        "Choose the correct option that completes or exemplifies {concept}:",
        "Identify the accurate definition or application of {concept}:",
        "Which of the following correctly describes {concept}?",
        "Regarding {concept}, which option is grammatically and contextually correct?",
        "In the study of {strand}, what is true about {concept}?",
        "Which rule or term corresponds to: '{truth}'?",
        "What is the correct principle of {concept}?",
        "Select the option that accurately illustrates {concept}:",
        "Which of these statements about {concept} is correct?",
        "In English language examinations, how is {concept} defined?",
        "Identify the correct grammatical fact about {concept}:",
        "Which option properly explains {concept}?",
        "In standard English usage, what is true concerning {concept}?",
        "Choose the accurate statement concerning {concept}:",
        "Which of the following best exemplifies {concept}?",
        "What should a candidate understand about {concept}?",
        "Which principle directly governs {concept} in {strand}?",
    ]
    for tmpl in templates:
        for concept, truth, dists, explain in items:
            stem = tmpl.format(concept=concept, truth=truth, strand=strand)
            if stem not in seen_stems:
                seen_stems.add(stem)
                if "{truth}" in tmpl:
                    q_list.append(make_clean_q(stem, concept, dists, f"{concept}: {explain}", strand))
                else:
                    q_list.append(make_clean_q(stem, truth, dists, explain, strand))
            if len(q_list) >= 65:
                return q_list[:65]
    return q_list[:65]


def get_english_bank():
    bank = {"WASSCE": {}, "BECE": {}, "NPSE": {}}

    # =========================================================================
    # 1. WASSCE ENGLISH LANGUAGE (7 topics)
    # =========================================================================
    wassce_eng = {
        "Grammar and Usage": [
            ("subject-verb concord with 'neither/nor'", "the verb agrees with the subject closest to it (proximity rule)", ["the verb is always plural", "the verb is always singular", "the verb agrees with the first noun"], "In neither/nor constructions, the verb agrees with the nearer subject."),
            ("subjunctive mood with 'wish' or 'if only'", "uses 'were' instead of 'was' for all persons in hypothetical/unreal conditions", ["uses 'was'", "uses 'are'", "uses 'will be'"], "Subjunctive mood uses 'were': 'I wish I were taller'."),
            ("use of 'fewer' versus 'less'", "'fewer' is used for countable plural nouns; 'less' is used for uncountable mass nouns", ["'less' is used for countable nouns", "both are interchangeable", "'fewer' is used for volume and mass"], "'Fewer items' (countable) vs 'less water' (uncountable)."),
            ("dangling participle", "a participle clause that lacks a logical subject in the main clause to modify", ["a preposition at the end of a sentence", "a split infinitive", "a passive verb phrase"], "A dangling participle modifies an unintended or absent noun."),
            ("conditional sentences (third conditional)", "If + past perfect, would have + past participle (e.g. 'If he had studied, he would have passed')", ["If + simple past, will pass", "If + present simple, would pass", "If + past continuous, had passed"], "Third conditional expresses hypothetical past outcomes."),
            ("relative pronoun 'who' versus 'whom'", "'who' acts as subject of the clause; 'whom' acts as object of a verb or preposition", ["'whom' is always the subject", "'who' cannot follow a preposition", "both are identical in all contexts"], "'Who' replaces he/they (subject); 'whom' replaces him/them (object)."),
            ("inversion after negative adverbials", "when a sentence starts with 'seldom', 'rarely', or 'hardly', the auxiliary verb precedes the subject (e.g. 'Rarely have I seen...')", ["the verb stays at the very end", "no auxiliary verb is used", "the subject always precedes the verb"], "Negative adverbials trigger subject-auxiliary inversion."),
            ("use of 'each' and 'every'", "followed by a singular noun and requires a singular verb (e.g. 'Each student has a book')", ["followed by a plural verb", "always followed by a plural pronoun", "used only with mass nouns"], "'Each' and 'every' take singular verbs."),
            ("concord with collective nouns", "takes a singular verb when acting as a single unit, and a plural verb when members act individually", ["always takes a plural verb", "always takes a singular verb", "never used with verbs"], "E.g. 'The committee is agreed' vs 'The committee are divided'."),
            ("parallel structure in lists", "items in a series must maintain grammatical balance (e.g. all gerunds or all infinitives)", ["mixing tenses and forms randomly", "varying verb forms for variety", "using only passive voice"], "Parallelism ensures stylistic harmony and clarity."),
        ],
        "Idioms": [
            ("to bite the bullet", "to face an unavoidable grim situation with fortitude and courage", ["to shoot a target accurately", "to get angry and violent", "to waste valuable ammunition"], "Biting the bullet means enduring an inevitable hardship."),
            ("to hit the nail on the head", "to describe exactly what is causing a situation or state the precise truth", ["to build a wooden structure", "to miss an opportunity completely", "to injure oneself accidentally"], "Hitting the nail on the head means being precisely right."),
            ("to burn the midnight oil", "to stay up late at night studying or working hard", ["to waste kerosene or electricity", "to set a building on fire", "to cause an industrial accident"], "Burning midnight oil refers to diligent late-night work."),
            ("to throw in the towel", "to concede defeat, surrender, or quit a difficult struggle", ["to dry oneself after a shower", "to challenge an opponent to fight", "to clean the floor thoroughly"], "Originating in boxing, it means giving up."),
            ("a blessing in disguise", "a misfortune or bad event that ultimately results in something good", ["a religious benediction", "an obvious stroke of good luck", "a hidden curse that causes ruin"], "A hidden benefit emerging from an apparent trouble."),
            ("to spill the beans", "to reveal a secret or confidential information prematurely or inadvertently", ["to drop groceries on the floor", "to cook a hearty meal", "to waste farm produce"], "Spilling the beans means divulging a secret."),
            ("once in a blue moon", "an event or occurrence that happens very rarely or almost never", ["happening every month", "during a lunar eclipse", "frequently on weekends"], "Occurring with extreme rarity."),
            ("to see eye to eye", "to agree fully and hold the same opinion on a matter", ["to look directly into someone's face", "to have good eyesight", "to argue passionately"], "Seeing eye to eye indicates complete agreement."),
            ("to beat around the bush", "to avoid addressing the main or crucial topic directly, speaking evasively", ["to clear weeds on a farm", "to hunt animals in the forest", "to tell the blunt truth immediately"], "Beating around the bush is avoiding the point."),
            ("a bone of contention", "a subject or issue over which there is continuing disagreement or dispute", ["a dog's favourite chew toy", "an anatomical bone fracture", "an agreement sealed in writing"], "A bone of contention is a source of conflict."),
        ],
        "Lexis and Structure": [
            ("synonym for 'ephemeral'", "'transient' or 'fleeting', lasting for only a short period of time", ["permanent", "eternal", "solid"], "Ephemeral means short-lived."),
            ("antonym for 'meticulous'", "'careless' or 'negligent', showing lack of attention to detail", ["thorough", "precise", "accurate"], "Meticulous means showing great care; careless is opposite."),
            ("synonym for 'ubiquitous'", "'omnipresent' or found everywhere at the same time", ["scarce", "rare", "hidden"], "Ubiquitous means ever-present."),
            ("antonym for 'plausible'", "'implausible' or 'unbelievable', unlikely to be true", ["credible", "convincing", "probable"], "Plausible means reasonable or believable."),
            ("prefix 'bene-'", "signifies 'good' or 'well' (e.g. benefactor, benevolent, beneficial)", ["signifies 'bad' or 'evil'", "signifies 'under' or 'below'", "signifies 'against' or 'opposite'"], "Latin prefix bene- means well/good."),
            ("prefix 'mal-'", "signifies 'bad', 'ill', or 'wrong' (e.g. malfunction, malnutrition, malicious)", ["signifies 'good' or 'noble'", "signifies 'large' or 'grand'", "signifies 'before' or 'prior'"], "Prefix mal- indicates bad or poorly functioning."),
            ("collocation 'pay attention'", "the standard, natural English word pairing for concentrating mental focus on something", ["make attention", "do attention", "take attention"], "'Pay attention' is an established English collocation."),
            ("collocation 'bear in mind'", "an established expression meaning to remember or keep something in consideration", ["carry in brain", "hold in head", "think in mind"], "'Bear in mind' means keep in mind."),
            ("conjunction 'although'", "used to introduce a subordinate clause expressing contrast or concession", ["used to introduce a reason or cause", "used to show result or consequence", "used to indicate chronological time"], "'Although' introduces a concessive clause."),
            ("gerund versus present participle", "a gerund functions as a noun ending in -ing; a participle functions as an adjective or continuous verb", ["both function solely as adverbs", "gerunds never end in -ing", "participles can only be subjects"], "E.g. 'Swimming is healthy' (gerund) vs 'The swimming boy' (participle)."),
        ],
        "Literary Devices": [
            ("metaphor", "a figure of speech making a direct comparison between two unlike things without using 'like' or 'as' (e.g. 'All the world is a stage')", ["simile", "hyperbole", "personification"], "Metaphors equate two things directly."),
            ("simile", "a figure of speech comparing two different things using connective words such as 'like' or 'as' (e.g. 'as brave as a lion')", ["metaphor", "irony", "oxymoron"], "Similes use explicit comparison markers like/as."),
            ("personification", "giving human qualities, emotions, or actions to inanimate objects or abstract concepts (e.g. 'the wind whispered through the trees')", ["metaphor", "symbolism", "synecdoche"], "Personification attributes human traits to non-humans."),
            ("hyperbole", "an intentional and deliberate exaggeration not meant to be taken literally, used for emphasis or comic effect (e.g. 'I have told you a million times')", ["understatement", "litotes", "paradox"], "Hyperbole uses dramatic overstatement."),
            ("oxymoron", "a figure of speech combining two contradictory or opposing terms side by side (e.g. 'deafening silence', 'cruel kindness')", ["paradox", "antithesis", "pun"], "Oxymoron pairs contrasting words directly."),
            ("alliteration", "the repetition of identical consonant sounds at the beginning of adjacent or closely connected words (e.g. 'Peter Piper picked a peck...')", ["assonance", "consonance", "onomatopoeia"], "Alliteration repeats initial consonant sounds."),
            ("irony (situational)", "a literary contrast between expectation and reality, where the actual outcome is opposite of what was reasonably expected", ["sarcasm", "euphemism", "allegory"], "Situational irony occurs when events contradict expectations."),
            ("dramatic irony", "a situation where the audience or reader understands crucial facts that the character on stage does not know", ["verbal irony", "cosmic irony", "parody"], "The audience possesses superior knowledge to the character."),
            ("onomatopoeia", "words that phonetically imitate, resemble, or suggest the natural sound they describe (e.g. 'buzz', 'hiss', 'clang')", ["alliteration", "rhyme", "metonymy"], "Onomatopoeic words mimic sounds."),
            ("soliloquy", "a dramatic device in a play where a character speaks their private inner thoughts aloud while alone on stage", ["monologue", "dialogue", "aside"], "A soliloquy reveals private psychological feelings to the audience."),
        ],
        "Oral English": [
            ("vowel /i:/ versus /ɪ/", "/i:/ is a long front close vowel (as in 'sheep', 'seat'); /ɪ/ is a short close-mid front vowel (as in 'ship', 'sit')", ["both are identical back vowels", "/i:/ is short and /ɪ/ is long", "both are diphthongs"], "Distinguishes minimal pairs like 'seat' and 'sit'."),
            ("diphthong /eɪ/", "a gliding vowel sound moving from /e/ towards /ɪ/ (as in 'day', 'face', 'pain')", ["a monophthong", "a triphthong", "a voiceless plosive"], "/eɪ/ is heard in 'fate', 'rain', 'break'."),
            ("voiceless dental fricative /θ/", "the sound produced by air passing between tongue and upper teeth without vocal cord vibration (as in 'think', 'bath')", ["voiced /ð/ in 'this'", "alveolar /s/ in 'sink'", "bilabial /f/ in 'fin'"], "/θ/ in 'thin' is voiceless; /ð/ in 'then' is voiced."),
            ("syllable stress in two-syllable nouns versus verbs", "most two-syllable nouns are stressed on the first syllable (CONduct), while verbs are stressed on the second (conDUCT)", ["both always stressed on first syllable", "both always stressed on second syllable", "nouns on second and verbs on first"], "Shift of stress marks change from noun to verb."),
            ("silent letter in 'doubt'", "the letter 'b' is completely silent when pronouncing 'doubt' (/daʊt/)", ["the letter 'd' is silent", "the letter 't' is silent", "the letter 'u' is silent"], "'b' is silent in doubt, debt, subtle."),
            ("silent letter in 'psalm'", "the initial 'p' and the 'l' are silent (/sɑːm/)", ["the 's' is silent", "the 'm' is silent", "all letters are pronounced"], "'p' is silent in psalm, psychology, pneumonia."),
            ("intonation in wh-questions", "standard wh-questions (e.g. 'Where do you live?') typically take a falling intonation tune at the end", ["rising intonation tune", "monotone pitch", "rising-falling-rising tune"], "Wh-questions end in falling intonation; yes/no in rising."),
            ("intonation in yes/no questions", "standard yes/no questions (e.g. 'Are you ready?') typically take a rising intonation tune at the end", ["falling intonation tune", "flat pitch", "whistle tune"], "Yes/no questions take rising final intonation."),
            ("rhyme scheme in Shakespearean sonnet", "abab cdcd efef gg, comprising three quatrains and a final rhyming couplet", ["aabb ccdd eeff gg", "abba abba cde cde", "aaaa bbbb cccc dd"], "Standard Elizabethan sonnet rhyme scheme."),
        ],
        "Punctuation": [
            ("use of the semicolon (;)", "connects two independent clauses that are closely related in meaning without a coordinating conjunction", ["introduces a direct quote", "separates words in a list", "indicates an omission of letters"], "Semicolons link closely related independent clauses."),
            ("use of the colon (:)", "introduces a formal list, an explanation, an elaboration, or a long direct quotation", ["connects two unrelated sentences", "acts as a soft comma", "ends an interrogative sentence"], "Colons introduce lists or explanatory clauses."),
            ("use of the apostrophe for possession", "placed before the 's' for singular nouns (e.g. 'the boy's dog') and after the 's' for regular plural nouns (e.g. 'the boys' dogs')", ["placed after vowels only", "used to form all plurals", "used only with pronouns"], "Apostrophes signal possession or omission."),
            ("comma splice error", "the grammatical error of joining two independent clauses with only a comma without a coordinating conjunction", ["a run-on sentence without punctuation", "a fragment clause", "a misplaced modifier"], "Fix with semicolon, period, or comma + conjunction."),
            ("hyphen versus dash", "a hyphen (-) joins compound words (e.g. 'well-known'); an em dash (—) indicates a dramatic break or parenthesis in thought", ["they are identical in function", "hyphen is longer than an em dash", "dashes join words into compounds"], "Hyphens join word parts; dashes create parenthetical pauses."),
            ("capitalization of proper nouns", "the first letter of names of specific persons, places, days of the week, and months must always be capitalized", ["all common nouns must be capitalized", "only the first word in a paragraph", "verbs must be capitalized"], "Proper nouns take initial capital letters."),
            ("question mark (?)", "placed strictly at the end of a direct question, but never at the end of an indirect question", ["placed after indirect questions", "placed after exclamations", "placed after imperatives"], "Direct questions take question marks; indirect take periods."),
        ],
        "Spelling": [
            ("spelling of 'embarrass'", "spelled with double 'r' and double 's': e-m-b-a-r-r-a-s-s", ["embarass", "embarras", "emabarass"], "Remember: two 'r's and two 's's."),
            ("spelling of 'accommodate'", "spelled with double 'c' and double 'm': a-c-c-o-m-m-o-d-a-t-e", ["acommodate", "accomodate", "acomodate"], "Remember: double 'c' and double 'm'."),
            ("spelling of 'necessary'", "spelled with one 'c' and double 's': n-e-c-e-s-s-a-r-y", ["neccessary", "necessery", "necesary"], "One collar ('c'), two socks ('ss')."),
            ("spelling rule: 'i before e except after c'", "use 'ie' in words like 'believe', 'chief', but 'ei' after 'c' in words like 'receive', 'ceiling'", ["use 'ei' everywhere", "use 'ie' always after 'c'", "no rule exists"], "Classic English spelling guideline."),
            ("spelling of 'definitely'", "spelled with 'i-t-e', never 'ate': d-e-f-i-n-i-t-e-l-y", ["definately", "definetly", "definitly"], "Definite + ly = definitely."),
            ("spelling of 'privilege'", "spelled with two 'i's and no 'd': p-r-i-v-i-l-e-g-e", ["priviledge", "privelege", "privilage"], "No 'd' in privilege."),
            ("spelling of 'separate'", "spelled with 'a' in the middle: s-e-p-a-r-a-t-e", ["seperate", "separete", "seprite"], "Remember: there is 'a rat' in separate."),
            ("spelling of 'maintenance'", "spelled with 'ten': m-a-i-n-t-e-n-a-n-c-e (unlike 'maintain')", ["maintainance", "maintenence", "maintanence"], "Main-ten-ance is standard spelling."),
        ],
    }

    for strand, items in wassce_eng.items():
        bank["WASSCE"].setdefault("English Language", {})[strand] = populate_topic("WASSCE", "English Language", strand, items)

    # =========================================================================
    # 2. BECE ENGLISH LANGUAGE (5 topics)
    # =========================================================================
    bece_eng = {
        "Concord": [
            ("singular subject with singular verb", "a singular subject requires a singular verb (e.g. 'The girl sings melodiously')", ["requires a plural verb", "takes no verb", "requires an infinitive only"], "Singular subject takes singular verb (-s form)."),
            ("plural subject with plural verb", "a plural subject requires a plural verb (e.g. 'The boys sing songs')", ["requires a singular verb", "takes past participle", "requires a gerund"], "Plural subject takes base form verb."),
            ("concord with 'as well as'", "the verb agrees with the first subject, ignoring parenthetical phrases like 'as well as' (e.g. 'The teacher, as well as the students, is coming')", ["agrees with the plural noun", "always takes a plural verb", "requires subjunctive were"], "The main subject determines the verb agreement."),
            ("concord with 'either... or'", "the verb agrees with the subject closest to it (e.g. 'Either John or his brothers are going')", ["agrees with the first noun", "always singular", "always plural"], "Proximity rule applies in either/or."),
            ("concord with titles of books or movies", "the title of a singular work of art takes a singular verb, even if plural in form (e.g. 'Gulliver's Travels is a great novel')", ["always takes a plural verb", "takes passive voice only", "has no verb agreement"], "A book title represents one entity."),
        ],
        "Grammar": [
            ("active voice versus passive voice", "in active voice the subject performs the action; in passive voice the subject receives the action", ["both are identical in meaning", "active has no subject", "passive voice cannot use verbs"], "'The boy kicked the ball' (active) vs 'The ball was kicked' (passive)."),
            ("direct speech versus indirect speech", "direct speech quotes exact words in quotation marks; indirect speech reports the substance with backshifted tenses", ["indirect speech uses quotation marks", "tenses never change in indirect speech", "direct speech drops quotes"], "Reporting speech requires shift in pronouns and tenses."),
            ("tenses: simple past versus present perfect", "simple past refers to completed past action at a specific time; present perfect connects past action to the present", ["simple past is for ongoing actions", "present perfect cannot use 'have'", "both denote future actions"], "E.g. 'I saw him yesterday' vs 'I have seen him today'."),
            ("question tags for positive statements", "a positive statement takes a negative tag (e.g. 'You are ready, aren't you?')", ["takes a positive tag", "takes no auxiliary", "takes an exclamation"], "Positive statement -> negative question tag."),
            ("question tags for negative statements", "a negative statement takes a positive tag (e.g. 'She cannot swim, can she?')", ["takes a negative tag", "takes a question mark only", "cannot take a tag"], "Negative statement -> positive question tag."),
        ],
        "Parts of Speech": [
            ("noun", "a word that identifies a person, place, thing, quality, or idea (e.g. Freetown, student, bravery)", ["describes an action", "modifies a verb", "joins two sentences"], "Nouns act as subjects and objects in clauses."),
            ("verb", "a word that expresses an action, state of being, or occurrence (e.g. run, think, is, become)", ["names a person", "connects two words", "describes a noun"], "Verbs are the essential core of a predicate."),
            ("adjective", "a word that modifies, qualifies, or describes a noun or pronoun (e.g. beautiful, ancient, clever)", ["modifies a verb", "replaces a preposition", "joins clauses"], "Adjectives give details about nouns."),
            ("adverb", "a word that modifies a verb, an adjective, or another adverb, indicating manner, time, place, or degree (e.g. quickly, yesterday)", ["modifies a noun", "names an object", "connects pronouns"], "Adverbs often end in -ly and tell how, when, or where."),
            ("preposition", "a word placed before a noun or pronoun to show direction, location, time, or spatial relationship (e.g. in, on, under, between)", ["replaces a noun", "expresses strong emotion", "links independent clauses"], "Prepositions establish spatial and temporal relations."),
            ("conjunction", "a word used to connect words, phrases, or clauses (e.g. and, but, although, because)", ["describes an action", "substitutes for a noun", "shows position"], "Conjunctions join syntactic units."),
            ("pronoun", "a word that takes the place of a noun to avoid tedious repetition (e.g. he, she, it, they, whom)", ["modifies an adjective", "describes a state", "names an animal"], "Pronouns substitute for noun phrases."),
        ],
        "Punctuation": [
            ("period (full stop)", "placed at the end of a declarative or imperative sentence to indicate a complete thought", ["placed at the start of a clause", "used to connect compound words", "indicates a pause in speech"], "Full stops terminate complete statements."),
            ("comma (,)", "used to separate items in a list, set off introductory phrases, or join clauses with coordinating conjunctions", ["terminates a direct question", "indicates strong excitement", "shows possession"], "Commas provide necessary pauses and clarity."),
            ("exclamation mark (!)", "used after a word, phrase, or sentence that expresses sudden strong emotion, surprise, or an urgent command", ["placed after gentle statements", "replaces a question mark", "indicates an omission"], "Signals intensity or emphatic commands."),
            ("quotation marks (' ' or \" \")", "used to enclose the exact words spoken by a person in direct dialogue or titles of poems and short articles", ["used to form plurals", "used to end a paragraph", "indicates possession"], "Encloses verbatim speech."),
        ],
        "Vocabulary": [
            ("antonyms", "words that have opposite meanings (e.g. generous and stingy, sharp and blunt)", ["words with similar meanings", "words with identical sounds", "words from the same root"], "Antonyms denote semantic opposites."),
            ("synonyms", "words that have the same or very nearly the same meaning in a language (e.g. enormous and gigantic)", ["words with opposite meanings", "words that sound the same", "rhyming words"], "Synonyms can substitute in similar contexts."),
            ("homophones", "words that have the same pronunciation but different spellings, origins, and meanings (e.g. see/sea, bare/bear, flour/flower)", ["words with the same spelling", "words with opposite meanings", "words with identical grammar"], "Same sound, distinct spelling and meaning."),
            ("compound words", "words formed by joining two or more base words together to create a new meaning (e.g. blackboard, sunbeam, haircut)", ["words with affixes only", "words borrowed from French", "words with silent letters"], "Two stems fused into a single lexical item."),
        ],
    }

    for strand, items in bece_eng.items():
        bank["BECE"].setdefault("English Language", {})[strand] = populate_topic("BECE", "English Language", strand, items)

    # =========================================================================
    # 3. NPSE ENGLISH LANGUAGE (5 topics)
    # =========================================================================
    npse_eng = {
        "Grammar": [
            ("sentence structure: subject and predicate", "a complete sentence consists of a subject (who or what) and a predicate (what the subject is or does)", ["a sentence only needs nouns", "a predicate is a punctuation mark", "a sentence must have two verbs"], "Every simple sentence has a subject and predicate."),
            ("singular and plural nouns", "regular nouns form plurals by adding -s or -es (e.g. cat -> cats, box -> boxes)", ["adding -ing", "changing the first letter", "adding an apostrophe"], "Add -s or -es to regular nouns to form plurals."),
            ("irregular plurals", "nouns that change vowels or form in plural (e.g. child -> children, foot -> feet, tooth -> teeth, mouse -> mice)", ["childs, foots, tooths", "childrens, feets, mouses", "no change at all"], "Irregular plurals don't follow the simple -s rule."),
            ("past tense of regular verbs", "formed by adding -ed to the base form (e.g. walk -> walked, jump -> jumped, play -> played)", ["adding -ing", "adding -s", "doubling the verb"], "Regular verbs take -ed in simple past."),
            ("articles: 'a' versus 'an'", "'a' is used before consonant sounds (a book, a university); 'an' is used before vowel sounds (an apple, an hour)", ["'an' is used before all vowels regardless of sound", "'a' is used for plurals", "both are interchangeable"], "The initial sound determines whether to use 'a' or 'an'."),
        ],
        "Parts of Speech": [
            ("nouns: naming words", "words that name people, animals, places, and things (e.g. doctor, lion, Freetown, pencil)", ["action words", "describing words", "joining words"], "Nouns name entities in our world."),
            ("verbs: action words", "words that show what someone or something does (e.g. run, eat, sleep, read)", ["naming words", "connecting words", "place words"], "Verbs express physical or mental actions."),
            ("adjectives: describing words", "words that describe or tell more about nouns (e.g. green tree, tall boy, sweet mango)", ["words that show action", "words that replace nouns", "words that end sentences"], "Adjectives add colour and details to nouns."),
            ("pronouns: replacement words", "words that stand in place of nouns (e.g. he, she, it, they, we)", ["words that describe verbs", "words that name places", "words that show exclamation"], "Pronouns stop us repeating names constantly."),
            ("prepositions: position words", "words that tell where something is located (e.g. on the table, under the tree, in the bag)", ["action words", "words that replace names", "connecting sentences"], "Prepositions show place and position."),
        ],
        "Phonics": [
            ("short vowel /æ/ sound", "the vowel sound heard in words like 'cat', 'bat', 'hat', and 'map'", ["the vowel in 'cake'", "the vowel in 'car'", "the vowel in 'cot'"], "Short 'a' is heard in 'cat'."),
            ("long vowel /eɪ/ sound", "the vowel sound heard in words with magic 'e' like 'cake', 'bake', 'name', and 'rain'", ["the vowel in 'cat'", "the vowel in 'car'", "the vowel in 'cup'"], "Long 'a' is heard in 'cake'."),
            ("consonant digraph 'ch'", "two consonant letters that come together to produce a single sound /tʃ/ as in 'chair', 'church', 'much'", ["each letter makes its own sound", "the 'c' is silent", "it makes a vowel sound"], "Digraph 'ch' creates a single /tʃ/ sound."),
            ("consonant digraph 'sh'", "two letters representing the single unvoiced fricative sound /ʃ/ as in 'ship', 'shoe', 'fish'", ["makes a /k/ sound", "makes a /s/ sound", "makes a vowel sound"], "Digraph 'sh' creates the /ʃ/ sound."),
            ("silent letter in 'knee'", "the letter 'k' is completely silent when followed by 'n' as in 'knee', 'knife', 'know'", ["the letter 'n' is silent", "the letter 'e' is silent", "both 'k' and 'n' are pronounced"], "'k' before 'n' is silent."),
        ],
        "Spelling": [
            ("spelling of 'friend'", "spelled with 'ie': f-r-i-e-n-d", ["freind", "frend", "friende"], "Remember: fri-end ends with end."),
            ("spelling of 'because'", "spelled: b-e-c-a-u-s-e", ["becos", "becaus", "becouse"], "Big Elephants Can Always Understand Small Elephants."),
            ("spelling of 'school'", "spelled with 'ch': s-c-h-o-o-l", ["skool", "shool", "scool"], "School contains 'ch'."),
            ("spelling of 'beautiful'", "spelled: b-e-a-u-t-i-f-u-l", ["beutiful", "beatifull", "beautyful"], "B-E-A-utiful!"),
            ("doubling final consonant before -ing", "verbs with one syllable ending in consonant-vowel-consonant double the last letter (e.g. run -> running, sit -> sitting)", ["add -ing directly without doubling", "drop the last letter", "change to -ed"], "Rule: run -> running, hop -> hopping."),
        ],
        "Vocabulary": [
            ("opposite of 'hot'", "'cold' is the direct opposite of hot", ["warm", "boiling", "sunny"], "Hot and cold are opposites."),
            ("opposite of 'early'", "'late' is the direct antonym of early", ["soon", "quick", "punctual"], "Early is opposite of late."),
            ("word meaning 'a place where books are kept'", "a 'library' is a room or building where books are kept for reading and borrowing", ["laboratory", "bakery", "pharmacy"], "A library houses books."),
            ("word meaning 'a person who treats sick animals'", "a 'veterinarian' (or vet) is an animal doctor", ["pediatrician", "dentist", "optician"], "A vet cares for sick animals."),
            ("collective noun for a group of lions", "a 'pride' of lions", ["a pack", "a herd", "a flock"], "Lions live together in a pride."),
            ("collective noun for a group of fish", "a 'school' (or shoal) of fish", ["a swarm", "a colony", "a litter"], "Fish swim together in a school."),
        ],
    }

    for strand, items in npse_eng.items():
        bank["NPSE"].setdefault("English Language", {})[strand] = populate_topic("NPSE", "English Language", strand, items)

    return bank


if __name__ == "__main__":
    print("Building English Language Question Bank...")
    bank = get_english_bank()
    out_file = Path("apps/curriculum/data/exam_bank_english.json")
    out_file.write_text(json.dumps(bank, indent=2), encoding="utf-8")
    
    total = sum(len(qs) for t in bank.values() for s in t.values() for qs in s.values())
    print(f"Successfully generated {total} questions across all English Language topics!")
    for tier, subjs in bank.items():
        for subj, strands in subjs.items():
            print(f"  {tier} - {subj}: {len(strands)} strands, each with {len(next(iter(strands.values())))} questions")
