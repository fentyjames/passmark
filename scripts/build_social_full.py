"""
Builds complete question bank for Social Sciences:
- WASSCE Economics (10 topics)
- WASSCE Government (7 topics)
- BECE Social Studies (9 topics)
- NPSE General Paper (4 topics)
Total: 30 topics x 65 questions = 1,950 questions.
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
    seen_stems = set()
    templates = [
        "Which of the following is true concerning {concept}?",
        "In {subj}, what is {concept}?",
        "Which term or concept describes: {truth}?",
        "Regarding {concept}, identify the correct statement:",
        "Which best defines the role or nature of {concept}?",
        "What is the primary characteristic of {concept}?",
        "Why is {concept} significant in {subj}?",
        "In the study of {strand}, what is true about {concept}?",
        "Select the option that accurately describes {concept}:",
        "Which statement correctly explains {concept}?",
        "What defines {concept} in {strand}?",
        "Identify the true statement concerning {concept}:",
        "Which fact is accurate regarding {concept}?",
        "In examination questions on {strand}, what is {concept}?",
        "Which option correctly summarizes {concept}?",
        "What should a candidate know about {concept}?",
        "Which principle directly applies to {concept}?",
        "How is {concept} properly understood in {subj}?",
        "In civic and social education, identify the accurate fact about {concept}:",
        "Which of these is the correct explanation of {concept}?",
    ]
    for tmpl in templates:
        for concept, truth, dists, explain in items:
            stem = tmpl.format(concept=concept, truth=truth, subj=subj.lower(), strand=strand)
            if stem not in seen_stems:
                seen_stems.add(stem)
                if "{truth}" in tmpl:
                    q_list.append(make_clean_q(stem, concept, dists, f"{concept}: {explain}", strand))
                else:
                    q_list.append(make_clean_q(stem, truth, dists, explain, strand))
            if len(q_list) >= 65:
                return q_list[:65]
    return q_list[:65]


def get_social_bank():
    bank = {"WASSCE": {}, "BECE": {}, "NPSE": {}}

    # =========================================================================
    # 1. WASSCE ECONOMICS (10 topics)
    # =========================================================================
    econ_topics = {
        "Basic Concepts": [
            ("scarcity", "the fundamental economic problem of having unlimited human wants in a world of limited productive resources", ["abundance of resources", "unlimited money supply", "equitable wealth distribution"], "Scarcity arises because productive resources are finite while wants are unlimited."),
            ("opportunity cost", "the value of the next best alternative forgone when making a decision", ["monetary cost of purchase", "total cost of production", "accounting profit sacrificed"], "Opportunity cost measures the sacrifice of alternative choices."),
            ("scale of preference", "a list of unsatisfied human wants arranged in order of their relative importance or priority", ["demand schedule", "budget line", "production possibility curve"], "A scale of preference helps individuals rank needs before making choices."),
            ("choice", "the act of selecting among available alternatives arising directly from resource scarcity", ["allocation of capital", "fixed consumption", "price mechanism"], "Choice is necessitated by scarcity and guided by the scale of preference."),
            ("Production Possibility Curve (PPC)", "a boundary curve showing the maximum combinations of two goods an economy can produce given current technology and fully employed resources", ["Engel curve", "indifference curve", "Lorenz curve"], "PPC shows trade-offs between two outputs at full employment."),
            ("microeconomics", "the branch of economics that studies individual economic units such as consumers, firms, and individual markets", ["macroeconomics", "econometrics", "monetary economics"], "Microeconomics focuses on individual decision-making agents."),
            ("macroeconomics", "the branch of economics that examines the economy as a whole, focusing on national income, inflation, unemployment, and economic growth", ["microeconomics", "microfinance", "behavioral finance"], "Macroeconomics studies aggregate economic performance."),
            ("positive economics", "objective statements and analysis based on facts and empirical evidence that can be tested and verified as true or false", ["normative economics", "welfare economics", "applied philosophy"], "Positive economics describes 'what is' without value judgments."),
            ("normative economics", "statements based on value judgments, personal opinions, and ethics about what the economy ought to be", ["positive economics", "quantitative analysis", "empirical observation"], "Normative economics expresses subjective opinions on 'what ought to be'."),
            ("economic goods", "goods that are scarce in supply relative to demand and therefore command a monetary price", ["free goods", "public goods", "merit goods"], "Economic goods carry opportunity costs and prices."),
            ("free goods", "goods provided abundantly by nature (such as air or sunshine) that have zero opportunity cost and no market price", ["economic goods", "capital goods", "inferior goods"], "Free goods have no scarcity and no market price."),
            ("capital goods", "durable manufactured goods used by producers to manufacture other consumer or producer goods (e.g. machinery, factories)", ["consumer goods", "perishable goods", "intermediate goods"], "Capital goods aid further production."),
            ("consumer goods", "final goods purchased directly by households to satisfy immediate human wants and needs", ["capital goods", "raw materials", "intermediate goods"], "Consumer goods satisfy immediate personal needs directly."),
            ("diminishing marginal returns", "the principle that adding more of a variable factor to fixed factors eventually yields smaller additions to total output", ["economies of scale", "law of demand", "constant returns to scale"], "Law of diminishing returns applies in the short run."),
            ("marginal utility", "the additional satisfaction or utility derived from consuming one additional unit of a good or service", ["total utility", "average utility", "marginal cost"], "Marginal utility measures incremental consumer satisfaction."),
            ("law of diminishing marginal utility", "as a consumer consumes successive units of a commodity, the satisfaction derived from each additional unit decreases", ["law of demand", "Engel's law", "Say's law"], "Diminishing marginal utility explains downward-sloping demand."),
            ("ceteris paribus", "a Latin phrase meaning 'all other factors or variables remaining constant or unchanged'", ["mutatis mutandis", "ad hoc", "ex post"], "Ceteris paribus isolates the effect of one variable at a time."),
            ("economic systems", "the institutional framework through which a society organizes the production, allocation, and distribution of scarce resources", ["political constitution", "corporate governance", "banking system"], "Economic systems answer what, how, and for whom to produce."),
        ],
        "Demand and Supply": [
            ("law of demand", "states that, ceteris paribus, as the price of a good increases, the quantity demanded decreases, and vice versa", ["law of supply", "law of substitution", "law of diminishing returns"], "Price and quantity demanded are inversely related."),
            ("demand curve", "a graphical representation showing the inverse relationship between price and quantity demanded, sloping downward from left to right", ["upward sloping curve", "horizontal line", "vertical line"], "Normal demand curves slope downward."),
            ("shift in the demand curve", "caused by non-price determinants such as changes in consumer income, tastes and preferences, population, or prices of substitutes and complements", ["change in price alone", "change in sales tax only", "movement along the curve"], "Non-price factors shift the entire demand curve."),
            ("movement along the demand curve", "caused solely by a change in the price of the commodity itself, resulting in an extension or contraction of quantity demanded", ["shift in income", "shift in tastes", "change in advertising"], "Price changes cause movement along an existing curve."),
            ("substitute goods", "goods that satisfy similar needs and can be consumed in place of one another (e.g. tea and coffee)", ["complementary goods", "Giffen goods", "Veblen goods"], "An increase in price of a substitute raises demand for the other."),
            ("complementary goods", "goods that are used together to satisfy a joint want (e.g. car and petrol, pen and ink)", ["substitute goods", "inferior goods", "independent goods"], "A price increase in one reduces demand for its complement."),
            ("normal goods", "goods whose demand increases as consumer income rises (positive income elasticity of demand)", ["inferior goods", "Giffen goods", "luxury goods"], "Normal goods have positive income elasticity."),
            ("inferior goods", "goods whose demand decreases as consumer income rises beyond a certain level (negative income elasticity)", ["normal goods", "superior goods", "prestige goods"], "Inferior goods are replaced as consumers grow wealthier."),
            ("Giffen goods", "a rare type of highly inferior staple good for which demand increases when price rises due to an overwhelming income effect", ["luxury goods", "normal goods", "Veblen goods"], "Giffen goods violate the basic law of demand."),
            ("law of supply", "states that, ceteris paribus, as the price of a commodity increases, the quantity supplied by producers increases, and vice versa", ["law of demand", "law of costs", "law of returns"], "Price and quantity supplied are directly related."),
            ("supply curve", "a graphical curve showing the direct relationship between price and quantity supplied, sloping upward from left to right", ["downward sloping curve", "rectangular hyperbola", "parabola"], "Normal supply curves slope upward."),
            ("shift in the supply curve", "caused by changes in costs of production, technology, government taxes or subsidies, and number of suppliers", ["change in the product's own price", "change in consumer income", "consumer taste shifts"], "Cost and technology changes shift the supply curve."),
            ("equilibrium price", "the market clearing price at which the quantity demanded by consumers exactly equals the quantity supplied by producers", ["floor price", "ceiling price", "shadow price"], "At equilibrium, market supply equals market demand."),
            ("excess supply (glut)", "a market condition where quantity supplied exceeds quantity demanded because the market price is above equilibrium", ["shortage", "deadweight loss", "consumer surplus"], "Excess supply exerts downward pressure on price."),
            ("excess demand (shortage)", "a market condition where quantity demanded exceeds quantity supplied because the market price is below equilibrium", ["surplus", "glut", "producer surplus"], "Excess demand exerts upward pressure on price."),
            ("price ceiling (maximum price)", "a legally established maximum price set by the government below market equilibrium to protect consumers, causing a shortage", ["price floor", "minimum wage", "target price"], "Price ceilings are set below equilibrium to keep prices down."),
            ("price floor (minimum price)", "a legally established minimum price set by the government above market equilibrium to protect producers (e.g. farmers or minimum wage)", ["price ceiling", "rationing", "import tariff"], "Price floors are set above equilibrium."),
        ],
        "Elasticity": [
            ("price elasticity of demand (PED)", "a measure of the responsiveness of quantity demanded to a percentage change in the product's own price", ["cross elasticity", "income elasticity", "supply elasticity"], "PED = % change in quantity demanded / % change in price."),
            ("inelastic demand (PED < 1)", "quantity demanded changes by a smaller percentage than the change in price (e.g. essential medicines and staple food)", ["elastic demand", "unitary elastic demand", "perfectly elastic demand"], "Inelastic demand has absolute PED value between 0 and 1."),
            ("elastic demand (PED > 1)", "quantity demanded changes by a greater percentage than the change in price (e.g. luxury cars, branded fashion)", ["inelastic demand", "perfectly inelastic demand", "unitary elasticity"], "Elastic demand has PED value greater than 1."),
            ("unitary price elasticity of demand (PED = 1)", "percentage change in quantity demanded equals exactly the percentage change in price, keeping total revenue constant", ["elastic demand", "inelastic demand", "zero elasticity"], "Unitary elasticity keeps total expenditure unchanged."),
            ("perfectly inelastic demand (PED = 0)", "quantity demanded remains completely unchanged regardless of any increase or decrease in price (vertical demand curve)", ["perfectly elastic demand", "unitary elasticity", "infinitely elastic demand"], "A vertical demand curve has PED = 0."),
            ("perfectly elastic demand (PED = infinity)", "consumers will purchase an infinite quantity at a specific price, but none at any higher price (horizontal demand curve)", ["perfectly inelastic demand", "unitary elasticity", "zero elasticity"], "A horizontal demand curve has PED = infinity."),
            ("income elasticity of demand (YED)", "measures the responsiveness of quantity demanded to a percentage change in consumer income", ["price elasticity", "cross elasticity", "point elasticity"], "YED shows whether a good is normal, luxury, or inferior."),
            ("cross elasticity of demand (XED)", "measures the responsiveness of quantity demanded of good X to a percentage change in the price of good Y", ["price elasticity", "income elasticity", "arc elasticity"], "XED is positive for substitutes and negative for complements."),
            ("price elasticity of supply (PES)", "measures the responsiveness of quantity supplied of a good to a percentage change in its market price", ["demand elasticity", "income elasticity", "cross elasticity"], "PES = % change in quantity supplied / % change in price."),
            ("determinants of price elasticity of demand", "availability of close substitutes, proportion of income spent on the good, necessity versus luxury, and time period", ["production technology only", "weather patterns", "storage capacity of sellers"], "Substitutes and necessity dictate PED."),
            ("determinants of price elasticity of supply", "spare productive capacity, ease of factor mobility, inventory levels, and production lead time", ["consumer advertising", "income distribution", "household size"], "Capacity and factor mobility determine supply responsiveness."),
        ],
        "Production": [
            ("production", "any economic activity directed towards the creation of utility or goods and services to satisfy human wants", ["consumption", "depreciation", "distribution only"], "Production adds form, place, or time utility to resources."),
            ("primary production", "the extraction of raw materials directly from nature (e.g. agriculture, fishing, forestry, and mining)", ["secondary production", "tertiary production", "quaternary production"], "Primary production extracts natural resources."),
            ("secondary production", "the manufacturing and processing of raw materials into finished or semi-finished goods (e.g. food canning, textile weaving)", ["primary production", "tertiary production", "services"], "Secondary production transforms raw materials into products."),
            ("tertiary production", "the provision of commercial and personal services to facilitate production and distribution (e.g. banking, transport, insurance)", ["primary production", "secondary production", "heavy industry"], "Tertiary production delivers services and commerce."),
            ("short run in production", "a time period in which at least one factor of production is fixed in quantity (usually land or capital)", ["long run", "very long run", "accounting year"], "In the short run, capital is fixed while labour is variable."),
            ("long run in production", "a planning period long enough for a firm to vary and adjust all factors of production", ["short run", "instantaneous period", "working capital cycle"], "In the long run, all inputs are variable."),
            ("total product (TP)", "the overall total output of goods and services produced by a given combination of variable and fixed inputs", ["average product", "marginal product", "revenue product"], "Total product is aggregate production volume."),
            ("marginal product (MP)", "the change in total output resulting from employing one additional unit of the variable input (labour)", ["average product", "total product", "revenue product"], "MP = Change in TP / Change in Variable Factor."),
            ("average product (AP)", "the total product divided by the total number of units of the variable factor employed (TP / L)", ["marginal product", "total output", "factor cost"], "AP measures productivity per unit of variable factor."),
            ("economies of scale", "cost advantages that a business obtains due to expansion in output, leading to lower long-run average costs", ["diseconomies of scale", "marginal costs", "fixed costs"], "Economies of scale reduce cost per unit as firm expands."),
            ("internal economies of scale", "cost reductions experienced by an individual firm through technical, financial, managerial, or marketing efficiencies", ["external economies", "diseconomies", "social benefits"], "Internal economies arise from the firm's own growth."),
            ("external economies of scale", "cost savings enjoyed by all firms within an industry resulting from the expansion and location of the entire industry", ["internal economies", "managerial diseconomies", "monopoly profits"], "External economies arise from industry-wide clustering."),
            ("diseconomies of scale", "disadvantages and rising average costs per unit experienced by a firm as it grows excessively large (e.g. communication breakdown)", ["economies of scale", "returns to scale", "specialization benefits"], "Diseconomies occur when growth creates inefficiencies."),
            ("division of labour", "the breaking down of a production process into distinct sequential tasks, with each worker specializing in one task", ["job enlargement", "diversification", "automation"], "Division of labour boosts worker productivity and speed."),
        ],
        "Factors of Production": [
            ("factors of production", "the economic resources used in the production of goods and services: land, labour, capital, and entrepreneurship", ["goods, services, money, and trade", "inputs, outputs, profits, and taxes", "banks, firms, markets, and states"], "The 4 factors of production are land, labour, capital, entrepreneurship."),
            ("land", "all free gifts of nature used in production, including soil, minerals, water bodies, and forests, rewarded by rent", ["labour", "capital", "enterprise"], "Land is a primary, geographically immobile natural resource rewarded with rent."),
            ("labour", "all mental and physical human effort exerted in the production process, rewarded by wages and salaries", ["land", "capital", "management"], "Labour is human productive effort rewarded with wages."),
            ("capital", "man-made durable physical assets used in further production (e.g. tools, machines, factories), rewarded by interest", ["land", "labour", "money only"], "Capital is manufactured wealth used in production, rewarded with interest."),
            ("entrepreneur", "the individual who organizes and coordinates other factors, bears financial risk, and makes strategic business decisions, rewarded by profit", ["manager", "supervisor", "shareholder"], "The entrepreneur takes business risk and earns profit."),
            ("occupational mobility of labour", "the ease with which a worker can switch between different types of jobs, professions, or industries", ["geographical mobility", "capital mobility", "industrial inertia"], "Occupational mobility depends on transferable skills and training."),
            ("geographical mobility of labour", "the willingness and ability of workers to move from one geographic region to another for employment", ["occupational mobility", "social mobility", "job tenure"], "Geographical mobility is limited by housing costs and family ties."),
            ("working capital", "capital consumed or transformed during a single production cycle (e.g. raw materials, fuel, work-in-progress)", ["fixed capital", "social capital", "authorized capital"], "Working capital covers day-to-day operational inputs."),
            ("fixed capital", "durable productive assets that remain in use over many production cycles without being used up (e.g. buildings, machinery)", ["working capital", "liquid assets", "current assets"], "Fixed capital provides productive capacity over years."),
        ],
        "Market Structures": [
            ("perfect competition", "market structure characterized by numerous buyers and sellers, homogeneous products, perfect knowledge, and free entry and exit", ["monopoly", "monopolistic competition", "oligopoly"], "Firms in perfect competition are price takers."),
            ("price taker", "a firm in perfect competition that has no power to influence market price and must sell at the prevailing market price", ["price maker", "monopolist", "cartel leader"], "Competitive firms accept the market equilibrium price."),
            ("monopoly", "a market structure where a single firm produces and supplies a unique product with no close substitutes, shielded by high entry barriers", ["perfect competition", "oligopoly", "duopoly"], "A pure monopoly has a 100% market share and acts as price maker."),
            ("natural monopoly", "an industry where one large producer can supply the entire market at a lower average cost than two or more firms (e.g. water grid, rail tracks)", ["legal monopoly", "cartel", "competitive market"], "Natural monopolies feature massive fixed network infrastructure."),
            ("monopolistic competition", "a market structure with many sellers offering differentiated products with brand names and free market entry (e.g. restaurants, salons)", ["perfect competition", "pure monopoly", "pure oligopoly"], "Firms use product differentiation and non-price competition."),
            ("oligopoly", "a market dominated by a few large interdependent firms whose strategic actions trigger reactions from competitors (e.g. telecom operators)", ["monopoly", "perfect competition", "monopsony"], "Oligopolies feature strategic interdependence and kinked demand curves."),
            ("cartel", "a formal collusion agreement between competing firms in an oligopoly to fix prices, restrict output, and divide markets (e.g. OPEC)", ["merger", "joint venture", "conglomerate"], "Cartels collude to maximize joint profits as a monopoly."),
            ("price discrimination", "the practice of charging different prices to different consumer groups for the exact same commodity, unrelated to production cost differences", ["price cutting", "dumping", "predatory pricing"], "Price discrimination requires market separation and varying PEDs."),
            ("barriers to entry", "obstacles that prevent or discourage new firms from entering an industry (e.g. patents, high initial capital, legal monopolies)", ["free entry", "low tariffs", "subsidies"], "Barriers protect incumbents from competitive entry."),
        ],
        "Money and Banking": [
            ("money", "any item or verifiable record that is generally accepted as payment for goods and services and repayment of debts", ["barter token", "credit receipt", "gold alone"], "Money serves as medium of exchange, store of value, unit of account."),
            ("functions of money", "medium of exchange, store of value, unit of account (measure of value), and standard for deferred payment", ["earning interest, paying taxes, speculation", "printing currency, borrowing, investing", "inflation protection only"], "The 4 traditional functions of money."),
            ("characteristics of good money", "durability, divisibility, portability, acceptability, uniformity, and scarcity", ["heavy weight, high cost, perishable", "unlimited supply, complexity", "changing value, fragility"], "Sound money must be durable, divisible, and scarce."),
            ("barter system", "the direct exchange of goods and services for other goods and services without the use of money", ["monetary system", "credit market", "foreign exchange"], "Barter requires a double coincidence of wants."),
            ("double coincidence of wants", "the difficult requirement under barter that each party must desire exactly what the other is willing to trade", ["coincidence of price", "market equilibrium", "mutual benefit"], "Lack of double coincidence led to the invention of money."),
            ("central bank", "the apex financial authority responsible for issuing currency, regulating commercial banks, and implementing monetary policy (e.g. Bank of Sierra Leone)", ["commercial bank", "merchant bank", "microfinance institution"], "The central bank oversees the nation's monetary and banking system."),
            ("commercial bank", "a profit-seeking financial institution that accepts public deposits, provides checking accounts, and grants loans to businesses and individuals", ["central bank", "development bank", "insurance company"], "Commercial banks create credit by lending deposits."),
            ("credit creation by commercial banks", "the process where commercial banks create new deposit money by lending out a multiple of their fractional cash reserves", ["printing banknotes", "collecting taxes", "selling treasury bills"], "Banks create deposit money through fractional reserve lending."),
            ("monetary policy tools", "open market operations (OMO), cash reserve ratio (CRR), discount rate (monetary policy rate), and moral suasion", ["income tax, value added tax, tariffs", "minimum wage laws, price caps", "government capital spending"], "Central banks use OMO, reserve ratios, and rates to control liquidity."),
        ],
        "National Income": [
            ("Gross Domestic Product (GDP)", "the total monetary value of all final goods and services produced within the geographic borders of a country in a year", ["Gross National Product", "Net National Product", "Disposable Income"], "GDP measures domestic territorial output."),
            ("Gross National Product (GNP)", "GDP plus Net Factor Income from Abroad (earned by domestic citizens abroad minus income earned by foreigners domestically)", ["GDP", "NDP", "National Wealth"], "GNP measures output produced by permanent citizens worldwide."),
            ("Net National Product (NNP)", "Gross National Product minus depreciation (capital consumption allowance)", ["Gross Domestic Product", "National Income", "Personal Income"], "NNP = GNP - Capital Depreciation."),
            ("methods of measuring national income", "output (value-added) method, income method, and expenditure method", ["profit method, debt method, trade method", "banking method, tax method, inflation method", "savings method, consumption method, deficit method"], "The 3 national income accounting approaches yield identical totals."),
            ("double counting in GDP", "the error of counting the value of intermediate goods multiple times along the production chain instead of only final goods", ["under-counting", "tax evasion", "inflation distortion"], "GDP avoids double counting by using final output or value added."),
            ("per capita income", "a country's gross national income divided by its total population, indicating average standard of living", ["median income", "minimum wage", "total GDP"], "Per capita income = National Income / Population."),
            ("circular flow of income", "a model showing the continuous movement of money, factors of production, goods, and services between households and firms", ["business cycle", "PPC curve", "multiplier effect"], "Households provide factors to firms and spend income on goods."),
            ("injections into the circular flow", "investments (I), government expenditure (G), and export revenues (X) which add spending to the economic stream", ["savings, taxes, imports", "depreciation, dividends, loans", "debt repayments, transfers, reserves"], "Injections: I + G + X expand national income."),
            ("withdrawals (leakages) from circular flow", "savings (S), taxes (T), and import expenditures (M) which remove spending from the domestic economic stream", ["investments, government spending, exports", "interest payments, wages, profits", "credit creation, subsidies, capital"], "Withdrawals: S + T + M reduce the domestic flow."),
            ("multiplier effect", "the ratio of the eventual total change in national income to the initial exogenous change in injection (spending)", ["marginal propensity to consume", "accelerator coefficient", "elasticity multiplier"], "Multiplier = 1 / (1 - MPC) or 1 / MPS."),
        ],
        "Inflation": [
            ("inflation", "a persistent and sustained increase in the general price level of goods and services in an economy over time", ["one-time price rise", "increase in supply", "currency appreciation"], "Inflation is sustained general price rises."),
            ("demand-pull inflation", "occurs when aggregate demand exceeds aggregate supply at full employment ('too much money chasing too few goods')", ["cost-push inflation", "hyperinflation", "imported inflation"], "Excess demand pulls prices up."),
            ("cost-push inflation", "caused by rising production costs (e.g. wage hikes, fuel prices, raw material costs) shifting aggregate supply leftward", ["demand-pull inflation", "monetary inflation", "cyclical inflation"], "Rising costs push prices up."),
            ("hyperinflation", "an extremely rapid, out-of-control inflation exceeding 50% per month, causing money to lose its store of value and collapse", ["creeping inflation", "moderate inflation", "walking inflation"], "Hyperinflation destroys currency credibility."),
            ("creeping inflation", "a low, manageable annual inflation rate (1% to 3%) that stimulates economic activity and investment", ["hyperinflation", "galloping inflation", "deflation"], "Mild inflation encourages business expansion."),
            ("deflation", "a persistent and sustained decrease in the general price level of goods and services (negative inflation)", ["disinflation", "reflation", "stagflation"], "Deflation is falling average prices."),
            ("stagflation", "the difficult economic condition of stagnant economic growth, high unemployment, and high inflation occurring simultaneously", ["hyperinflation", "deflation", "recession"], "Stagflation combines stagnation with inflation."),
            ("Consumer Price Index (CPI)", "statistical price index measuring the weighted average change in prices of a representative basket of consumer goods and services", ["GDP deflator", "Producer price index", "Import price index"], "CPI measures consumer inflation."),
            ("effects of inflation on debtors and creditors", "debtors (borrowers) gain because they repay in money of lower purchasing power; creditors (lenders) lose real wealth", ["creditors gain, debtors lose", "both gain equally", "neither affected"], "Inflation benefits debtors at lenders' expense."),
            ("fiscal policy measures to control inflation", "contractionary fiscal policy: increasing direct/indirect taxes and cutting government expenditure to lower aggregate demand", ["cutting taxes and spending more", "printing more banknotes", "lowering interest rates"], "Raising taxes curbs demand."),
            ("monetary policy measures to control inflation", "contractionary monetary policy: raising policy interest rates, increasing cash reserve requirements, and selling bonds via OMO", ["lowering interest rates", "buying bonds via OMO", "reducing reserve ratio"], "Tight money curbs inflation."),
        ],
        "Public Finance": [
            ("public finance", "the branch of economics analyzing government revenue, public expenditure, national debt, and fiscal policy", ["corporate accounting", "commercial banking", "household budgeting"], "Public finance examines state finances."),
            ("government recurrent expenditure", "regular ongoing day-to-day administrative spending (e.g. civil servant salaries, pension payments, vehicle maintenance)", ["capital expenditure", "transfer payments", "infrastructure loans"], "Recurrent spending covers operational costs."),
            ("government capital expenditure", "long-term investment spending that creates durable productive public assets (e.g. roads, hospitals, schools, hydro dams)", ["recurrent expenditure", "subsidy payments", "debt interest"], "Capital spending builds public infrastructure."),
            ("sources of government revenue", "direct taxes, indirect taxes, mineral royalties, commercial enterprise profits, license fees, grants, and sovereign borrowing", ["printing unlimited cash", "commercial bank loans only", "household donations"], "Taxes and royalties fund government."),
            ("direct taxation", "taxes levied directly on the income or wealth of individuals and corporations that cannot be shifted to others (e.g. PAYE income tax, company tax)", ["indirect taxation", "VAT", "excise duty"], "Direct tax burden cannot be shifted."),
            ("indirect taxation", "taxes levied on goods and services paid by producers/importers but shifted to consumers through higher retail prices (e.g. VAT, customs duty)", ["direct taxation", "capital gains tax", "income tax"], "Indirect taxes are shifted to consumers."),
            ("progressive taxation", "tax system where the tax rate increases as the taxpayer's income increases (higher earners pay a greater percentage)", ["proportional tax", "regressive tax", "flat tax"], "Progressive tax taxes rich at higher rate."),
            ("regressive taxation", "tax system where lower-income earners pay a higher percentage of their income than higher-income earners (e.g. flat sales tax on bread)", ["progressive tax", "proportional tax", "wealth tax"], "Regressive taxes burden the poor relatively more."),
            ("canons of taxation (Adam Smith)", "equity (fairness), certainty, convenience of payment, and economy in collection", ["profitability, secrecy, speed", "high rate, severity", "flexibility, complexity"], "Adam Smith's 4 canons of taxation."),
            ("balanced budget", "a budget where planned government revenue exactly equals planned government expenditure", ["budget deficit", "budget surplus", "national debt"], "Balanced budget: Revenue = Spending."),
            ("budget deficit", "occurs when planned government expenditure exceeds total government revenue in a fiscal year, requiring sovereign borrowing", ["budget surplus", "balanced budget", "trade surplus"], "Deficit: Spending > Revenue."),
            ("national (public) debt", "the cumulative total sum of outstanding financial obligations owed by the government to domestic and external creditors", ["budget deficit", "balance of payments", "foreign reserves"], "National debt is accumulated borrowing."),
            ("fiscal policy", "the use of government taxation and public expenditure to influence aggregate demand, employment, and economic stability", ["monetary policy", "exchange rate policy", "incomes policy"], "Fiscal policy uses taxes and spending."),
        ],
    }

    for strand, items in econ_topics.items():
        bank["WASSCE"].setdefault("Economics", {})[strand] = populate_topic("WASSCE", "Economics", strand, items)

    # =========================================================================
    # 2. WASSCE GOVERNMENT (7 topics)
    # =========================================================================
    gov_topics = {
        "Basic Concepts": [
            ("state", "a politically organized body of people occupying a definite territory with an organized government and sovereign authority", ["nation", "society", "political party"], "A state possesses population, territory, government, and sovereignty."),
            ("sovereignty", "the supreme, inalienable, and absolute legal power of a state to make and enforce laws without external interference", ["democracy", "federalism", "constitutionalism"], "Sovereignty denotes absolute internal supremacy and external independence."),
            ("rule of law", "the constitutional principle that all citizens and government authorities are subject to and accountable under equal law (formulated by A.V. Dicey)", ["rule of man", "martial law", "divine right of kings"], "Rule of law guarantees equality before the law and protection of rights."),
            ("constitutionalism", "the principle that government authority is strictly defined, limited, and restrained by a fundamental body of constitutional law", ["authoritarianism", "unlimited power", "autocracy"], "Constitutionalism prevents arbitrary government power."),
            ("separation of powers", "the doctrine dividing government authority into distinct executive, legislative, and judicial branches (advocated by Montesquieu)", ["checks and balances", "fusion of powers", "unitarism"], "Montesquieu proposed separation of powers to prevent tyranny."),
            ("checks and balances", "constitutional mechanisms allowing each branch of government to oversee, limit, and check the powers of the other branches", ["separation of powers", "judicial review", "parliamentary supremacy"], "Checks and balances ensure no single branch dominates."),
            ("political socialization", "the lifelong process by which individuals acquire political beliefs, values, civic culture, and attitudes", ["political participation", "electoral mobilization", "acculturation"], "Family, schools, and media serve as agents of political socialization."),
            ("legitimacy", "the widespread popular acceptance and legal recognition of a government's right to exercise authority and govern", ["sovereignty", "coercion", "dictatorship"], "Legitimacy gives rulers moral and political authority."),
            ("political culture", "the collective attitudes, values, beliefs, and emotional orientations of citizens toward their political system", ["political ideology", "public opinion", "civil society"], "Political culture shapes civic behavior and trust in institutions."),
            ("citizenship", "the legal status granting an individual full rights, duties, and membership within a sovereign state", ["nationality", "residency", "alien status"], "Citizenship confers voting rights and civic responsibilities."),
            ("fundamental human rights", "inalienable moral and legal rights inherent to all human beings, such as right to life, liberty, and fair hearing", ["privileges", "statutory benefits", "executive decrees"], "Fundamental human rights are enshrined in chapter 3 of constitutions."),
        ],
        "Systems of Government": [
            ("unitary system of government", "a system where constitutional powers are concentrated in a single central national government (e.g. Sierra Leone, Britain, France)", ["federal system", "confederal system", "feudalism"], "Unitary systems concentrate sovereignty in the central government."),
            ("federal system of government", "a system where constitutional powers are formally divided between a central federal government and autonomous regional/state governments (e.g. Nigeria, USA)", ["unitary system", "confederation", "parliamentary republic"], "Federations share power between centre and states via written constitution."),
            ("confederal system (confederation)", "a loose league or union of sovereign independent states that delegate limited powers (like common defense) to a weak central authority", ["federation", "unitary state", "unitary empire"], "In a confederation, component states retain ultimate sovereignty."),
            ("presidential system of government", "an executive system where the President is both Head of State and Head of Government, elected independently of the legislature (e.g. Sierra Leone, USA)", ["parliamentary system", "monarchy", "hybrid system"], "In presidential systems, executive and legislature are strictly separate."),
            ("parliamentary (cabinet) system", "a system where the Prime Minister is Head of Government drawn from the majority in parliament, while the President or Monarch is ceremonial Head of State", ["presidential system", "military junta", "direct democracy"], "The executive is fused with and answerable to the legislature."),
            ("monarchy", "a form of government where state leadership is inherited and exercised by a monarch (king, queen, or emperor) for life", ["republic", "oligarchy", "meritocracy"], "Monarchies can be absolute (unlimited power) or constitutional (symbolic)."),
            ("republic", "a sovereign state where the head of state is an elected or appointed president, not an inherited monarch", ["monarchy", "theocracy", "empire"], "Republics derive authority from the public through elected leaders."),
            ("totalitarianism", "an extreme authoritarian regime where the state controls virtually all aspects of public and private life, tolerating no opposition", ["liberal democracy", "confederation", "anarchism"], "Totalitarian regimes exercise total control through terror and propaganda."),
            ("military rule", "an unconstitutional government established by armed forces through a coup d'état, suspending the constitution and ruling by decrees", ["constitutional democracy", "parliamentary rule", "republic"], "Military regimes lack democratic legitimacy and suppress political dissent."),
        ],
        "Organs of Government": [
            ("legislature", "the organ of government constitutionally empowered to enact, amend, and repeal national laws and approve public spending", ["executive", "judiciary", "civil service"], "The legislature makes laws and exercises oversight over the executive."),
            ("unicameral legislature", "a legislature consisting of only one legislative chamber or parliament (e.g. Sierra Leone Parliament)", ["bicameral legislature", "house of lords", "senate"], "A unicameral parliament operates with a single chamber."),
            ("bicameral legislature", "a legislature comprising two distinct houses, typically an upper house (Senate) and a lower house (House of Representatives)", ["unicameral legislature", "assembly", "presidium"], "Bicameralism provides double deliberation and checks."),
            ("executive", "the organ of government responsible for executing, administering, and enforcing national laws and public policies", ["legislature", "judiciary", "ombudsman"], "The executive enforces laws and directs day-to-day administration."),
            ("judiciary", "the organ of government responsible for interpreting the constitution, adjudicating legal disputes, and administering justice", ["executive", "legislature", "police force"], "The judiciary resolves disputes and interprets legislation."),
            ("judicial review", "the constitutional power of the higher courts to declare laws or executive acts unconstitutional and void", ["habeas corpus", "parliamentary veto", "prerogative writ"], "Judicial review acts as a supreme check on legislative and executive overreach."),
            ("independence of the judiciary", "the doctrine ensuring judges are free from political influence, fear, or interference by the executive and legislature", ["judicial supremacy", "popular election", "cabinet control"], "Secured by security of tenure and consolidated fund salaries."),
            ("civil service", "the permanent body of professional public servants who assist the executive in formulating and executing government policy", ["political appointees", "military council", "diplomatic corps"], "Civil servants are expected to be politically neutral, anonymous, and impartial."),
            ("ombudsman (public complaints commission)", "an independent statutory official appointed to investigate citizen complaints against maladministration and abuse of office by public officials", ["chief justice", "solicitor general", "attorney general"], "The Ombudsman protects citizens against bureaucratic injustice."),
        ],
        "Elections": [
            ("election", "a formal democratic process by which eligible citizens select candidates to hold public political offices", ["referendum", "plebiscite", "inauguration"], "Elections give citizens the power to choose leaders peacefully."),
            ("electoral commission", "an independent statutory body charged with organizing, conducting, and supervising national elections (e.g. ECSL in Sierra Leone)", ["political party", "ministry of interior", "electoral tribunal"], "The electoral commission registers voters and tallies ballots."),
            ("universal adult suffrage", "the constitutional right of all adult citizens who meet the age threshold to vote without discrimination based on wealth, gender, or race", ["restricted suffrage", "property franchise", "literacy franchise"], "Universal adult suffrage grants voting rights to all adult citizens."),
            ("First-Past-The-Post (Simple Majority)", "an electoral system where the candidate who obtains the highest number of votes in a single-member constituency wins, even without 50%", ["proportional representation", "second ballot system", "alternative vote"], "The winner needs only a plurality of votes."),
            ("Proportional Representation (PR)", "an electoral system where seats in parliament are allocated to political parties strictly in proportion to the percentage of total votes received", ["first-past-the-post", "majority system", "winner-takes-all"], "PR ensures minority viewpoints gain legislative representation."),
            ("secret ballot", "a voting method where a voter's choice is cast confidentially in privacy to protect against intimidation and bribery", ["open ballot", "voice vote", "show of hands"], "The secret ballot protects voters from external coercion."),
            ("franchise", "the legal right or qualification to participate in voting at public elections", ["citizenship", "charter", "mandate"], "The franchise defines who is legally entitled to vote."),
            ("by-election", "a special election held to fill a vacant seat in parliament or local council that occurs between regular general elections", ["general election", "primary election", "local council poll"], "By-elections occur when a legislator dies, resigns, or is disqualified."),
            ("referendum", "a direct vote by the entire electorate on a specific public issue or constitutional amendment proposal", ["general election", "by-election", "straw poll"], "A referendum allows citizens to decide crucial constitutional questions directly."),
        ],
        "Political Parties and Pressure Groups": [
            ("political party", "an organized group of citizens who share similar political ideologies and seek to capture government power through elections", ["pressure group", "trade union", "cooperative society"], "Political parties contest elections to control state power."),
            ("pressure group (interest group)", "an organized association that seeks to influence government policy and legislation in favour of its specific interest without contesting elections", ["political party", "cabinet", "secretariat"], "Pressure groups influence policy through lobbying and advocacy."),
            ("functions of political parties", "mobilizing voters, educating the public, recruiting political leaders, articulating public interests, and forming government", ["passing court sentences, interpreting laws", "collecting taxes, maintaining roads", "regulating commercial banks"], "Political parties recruit leaders and provide programmatic choices."),
            ("two-party system", "a political system dominated by two major competitive political parties that alternate control of government (e.g. SLPP and APC in Sierra Leone, Democrats and Republicans in USA)", ["one-party system", "multi-party system", "non-party system"], "Two major parties dominate national electoral contests."),
            ("multi-party system", "a political system where three or more political parties have significant capacity to win parliamentary seats and form coalition governments", ["one-party state", "two-party system", "military rule"], "Multi-party systems promote diverse representation and coalition building."),
            ("lobbying", "the practice of directly communicating with and persuading legislators and public officials to pass favorable legislation or policies", ["filibustering", "gerrymandering", "canvassing"], "Lobbying is a core method used by pressure groups."),
            ("strike action", "a collective refusal by organized workers to work as a protest to compel employers or government to meet their demands", ["boycott", "picketing", "sit-in"], "Strikes are used by trade unions to exert economic leverage."),
            ("anomic pressure group", "a spontaneous, unorganized mob or gathering that erupts suddenly in response to an immediate grievance or crisis (e.g. riotous street crowd)", ["associational group", "institutional group", "non-associational group"], "Anomic groups lack formal leadership and structure."),
        ],
        "Political Development of Sierra Leone": [
            ("1961 Independence Constitution of Sierra Leone", "the constitutional instrument granting Sierra Leone sovereign independence from British colonial rule on April 27, 1961", ["1971 Republican Constitution", "1978 One-Party Constitution", "1991 Constitution"], "Sierra Leone achieved independence under Sir Milton Margai on April 27, 1961."),
            ("Sir Milton Margai", "the first Prime Minister of independent Sierra Leone and leader of the Sierra Leone People's Party (SLPP)", ["Albert Margai", "Siaka Stevens", "Bai Bureh"], "Sir Milton Margai led Sierra Leone to independence in 1961."),
            ("1971 Republican Constitution", "the constitution that declared Sierra Leone a Republic, replacing Queen Elizabeth II with an Executive President (Siaka Stevens)", ["1961 Independence Constitution", "1978 Constitution", "1991 Constitution"], "Declared Sierra Leone a sovereign republic in April 1971."),
            ("1978 One-Party Constitution", "the constitution that declared the All People's Congress (APC) as the sole legal political party, banning all opposition parties", ["1991 Constitution", "1961 Constitution", "1951 Constitution"], "Instituted one-party rule under Siaka Stevens."),
            ("1991 Constitution of Sierra Leone", "the current supreme law of the Republic of Sierra Leone, restoring multi-party democracy and establishing executive presidency", ["1978 Constitution", "1961 Constitution", "1971 Constitution"], "The 1991 Constitution restored multi-party democracy in Sierra Leone."),
            ("Hut Tax War of 1898", "an anti-colonial resistance war led by Bai Bureh in northern Sierra Leone against the British tax imposed on dwelling huts", ["Creole rebellion", "Mende war", "Ndorgborwusoi war"], "Bai Bureh resisted British imposition of hut tax in 1898."),
            ("Stevens regime in Sierra Leone", "the period of governance under Siaka Stevens from 1968 to 1985 characterized by APC rule and consolidation of one-party state", ["Margai era", "Momoh era", "Kabbah administration"], "Siaka Stevens governed from 1968 until retiring in 1985."),
            ("Truth and Reconciliation Commission (TRC)", "the statutory body established following the Lomé Peace Accord to investigate causes and human rights violations during the Sierra Leone Civil War", ["Special Court", "ECSL", "Human Rights Commission"], "The TRC produced the definitive report on the civil conflict."),
        ],
        "International Organisations": [
            ("United Nations (UN)", "an international organization founded in 1945 in San Francisco to maintain international peace and security and foster cooperation", ["League of Nations", "African Union", "Commonwealth"], "The UN works to prevent global conflict and uphold international law."),
            ("Security Council of the UN", "the primary UN organ responsible for the maintenance of international peace and security, with 5 permanent members holding veto power", ["General Assembly", "Economic and Social Council", "Secretariat"], "The 5 permanent veto members are USA, UK, France, Russia, China."),
            ("African Union (AU)", "the continental union of 55 African sovereign states founded in 2002 in Durban, South Africa, succeeding the OAU (founded 1963 in Addis Ababa)", ["ECOWAS", "SADC", "Arab League"], "The AU promotes African integration, peace, and development."),
            ("Economic Community of West African States (ECOWAS)", "a regional economic bloc of 15 West African states established on May 28, 1975, by the Treaty of Lagos to foster economic integration", ["AU", "SADC", "COMESA"], "ECOWAS promotes free trade, movement, and regional security."),
            ("ECOMOG (ECOWAS Monitoring Group)", "the regional military peacekeeping force deployed by ECOWAS to restore peace during civil wars in Liberia and Sierra Leone", ["UN Peacekeeping", "AU Standby Force", "NATO"], "ECOMOG intervened to halt conflicts in West Africa."),
            ("Commonwealth of Nations", "a voluntary association of 56 independent member countries, mostly former territories of the British Empire, led by the British Monarch", ["Francophonie", "Non-Aligned Movement", "G77"], "The Commonwealth fosters democracy, human rights, and development."),
            ("Non-Aligned Movement (NAM)", "a forum of 120 developing nations founded in 1961 in Belgrade that chose not to formally align with any major Cold War superpower bloc", ["Warsaw Pact", "NATO", "OECD"], "NAM advocated neutrality and national self-determination."),
            ("International Court of Justice (ICJ)", "the principal judicial organ of the United Nations, seated at The Hague, Netherlands, to settle legal disputes between sovereign states", ["International Criminal Court", "European Court", "African Court"], "The ICJ adjudicates disputes between sovereign nations."),
        ],
    }

    for strand, items in gov_topics.items():
        bank["WASSCE"].setdefault("Government", {})[strand] = populate_topic("WASSCE", "Government", strand, items)

    # =========================================================================
    # 3. BECE SOCIAL STUDIES (9 topics)
    # =========================================================================
    bece_soc_topics = {
        "Citizenship": [
            ("citizen", "a legal member of a country who enjoys rights and owes duties and allegiance to that country", ["tourist", "foreigner", "alien"], "A citizen has full legal and constitutional rights in a country."),
            ("ways of acquiring citizenship", "birth, descent, registration, and naturalization", ["travel, tourism, employment", "buying land, paying taxes", "speaking the local language only"], "Citizenship is acquired by birth, registration, or naturalization."),
            ("rights of a citizen", "fundamental entitlements such as right to life, freedom of speech, education, and voting", ["paying taxes, defending the country", "obeying the law, serving on juries", "committing crimes"], "Rights are freedoms guaranteed by the constitution."),
            ("duties of a citizen", "legal and moral obligations including paying taxes, obeying laws, defending the nation, and respecting public property", ["voting rights, free speech", "receiving healthcare, free schooling", "seeking asylum"], "Duties are responsibilities citizens owe to their state."),
            ("patriotism", "great love, devotion, loyalty, and willingness to sacrifice for one's nation", ["tribalism", "nepotism", "xenophobia"], "A patriotic citizen puts national interest first."),
        ],
        "Culture": [
            ("culture", "the total way of life of a group of people, including language, beliefs, customs, arts, and values", ["biology", "geography", "mineral resources"], "Culture encompasses shared customs and traditions."),
            ("material culture", "physical tangible objects created and used by people, such as clothing, tools, housing, and food", ["non-material culture", "spiritual beliefs", "music and language"], "Material culture consists of physical artifacts."),
            ("non-material culture", "intangible ideas, beliefs, values, customs, language, and moral traditions of a society", ["material culture", "pottery and baskets", "farm tools"], "Non-material culture includes values and spoken traditions."),
            ("cultural preservation", "the active protection and safeguarding of traditional heritage, languages, and artistic practices for future generations", ["cultural loss", "assimilation", "modernization alone"], "Preserving heritage maintains social identity."),
            ("cultural diversity", "the coexistence of different cultural groups with varying traditions, languages, and customs within a single society", ["monoculture", "cultural isolation", "ethnocentrism"], "Cultural diversity enriches society through varied traditions."),
        ],
        "Environment": [
            ("physical environment", "the natural surroundings of living things, including land, air, water, plants, and animals", ["cultural environment", "economic environment", "social environment"], "The natural world that surrounds us."),
            ("deforestation", "the large-scale cutting down or clearing of forests without replanting trees", ["afforestation", "reforestation", "conservation"], "Deforestation causes soil erosion and habitat destruction."),
            ("afforestation", "the planting of new trees on land that has not previously been forested", ["deforestation", "lumbering", "bush burning"], "Afforestation creates new forest cover to protect soil."),
            ("pollution", "the introduction of harmful and toxic substances or contaminants into the natural environment (air, water, land)", ["conservation", "purification", "sanitation"], "Pollution damages ecosystems and human health."),
            ("soil erosion", "the gradual washing or blowing away of topsoil by heavy rain, running water, or strong wind", ["weathering", "composting", "soil fertilization"], "Overgrazing and deforestation accelerate soil erosion."),
        ],
        "Family and Society": [
            ("nuclear family", "a basic family unit consisting of a father, mother, and their children", ["extended family", "compound family", "clan"], "The primary two-generation household unit."),
            ("extended family", "a large family network including parents, children, grandparents, uncles, aunts, cousins, and in-laws", ["nuclear family", "single-parent family", "peer group"], "Extended families share responsibilities across generations."),
            ("functions of the family", "procreation, socialization of children, economic provision, emotional support, and protection", ["passing laws, collecting national taxes", "building highways, fighting wars", "issuing passports, printing money"], "The family is the foundational social institution."),
            ("socialization", "the process through which individuals learn the norms, values, behaviors, and culture of their society", ["formal schooling only", "biological maturation", "industrialization"], "Socialization begins in the family and continues for life."),
            ("peer group", "a social group composed of individuals of approximately the same age and social status", ["nuclear family", "extended family", "tribal elders"], "Peer groups influence adolescent social behavior."),
        ],
        "Government": [
            ("government", "the organized body of persons and institutions authorized to administer and govern a country or community", ["private company", "pressure group", "charity foundation"], "Government maintains law, order, and public welfare."),
            ("three arms of government", "the legislature (law-making), executive (law enforcement), and judiciary (law interpretation)", ["army, navy, and air force", "chiefs, elders, and youth", "police, prisons, and courts"], "The trias politica dividing state authority."),
            ("local government", "the administration of local districts, towns, and chiefdoms by elected councillors and traditional leaders", ["central government", "military command", "foreign embassy"], "Local governments manage community services like sanitation and markets."),
            ("chieftaincy institution", "traditional governance system in Sierra Leone headed by Paramount Chiefs who preserve native customs and maintain local peace", ["parliament", "supreme court", "civil service"], "Paramount Chiefs head chiefdom administrations."),
            ("democracy", "a system of government where supreme power is vested in the people and exercised through periodic free elections", ["autocracy", "military junta", "oligarchy"], "Government of the people, by the people, and for the people."),
        ],
        "International Cooperation": [
            ("international cooperation", "the peaceful collaboration between independent countries to solve common problems and promote mutual development", ["isolationism", "trade warfare", "imperialism"], "Nations collaborate on security, trade, and health."),
            ("ECOWAS", "the regional economic group of West African countries formed to enhance economic integration, free movement, and peace", ["European Union", "OPEC", "NATO"], "Economic Community of West African States."),
            ("United Nations", "the global organization of nations formed in 1945 to prevent war, uphold human rights, and promote development", ["League of Nations", "Warsaw Pact", "Commonwealth"], "The UN brings together 193 sovereign states."),
            ("foreign aid", "financial, technical, or humanitarian assistance provided by one country or international body to another country", ["national taxation", "commercial loan", "tariff duty"], "Foreign aid helps in disasters and infrastructure projects."),
            ("diplomacy", "the peaceful management of international relations through dialogue, negotiations, and treaties between state ambassadors", ["armed conflict", "economic sanctions", "espionage"], "Diplomacy resolves disputes without violence."),
        ],
        "Map Reading": [
            ("map", "a drawing or representation of all or part of the earth's surface on a flat sheet of paper, drawn to scale", ["photograph", "globe", "sketch without scale"], "Maps represent geographic features using scale and symbols."),
            ("scale of a map", "the ratio between a distance measured on a map and the corresponding actual distance on the ground", ["compass rose", "contour interval", "key legend"], "Scale converts map measurements to real distances."),
            ("cardinal points", "the four main compass directions: North, South, East, and West", ["latitude and longitude", "equator and tropics", "meridians"], "The 4 primary directional reference points."),
            ("contour lines", "lines drawn on a topographical map connecting places that have the exact same elevation above sea level", ["isobars", "isotherms", "isohyets"], "Contour lines show relief, slope steepness, and elevation."),
            ("conventional symbols", "standardized signs and symbols used on maps to represent physical and human features (e.g. blue for water)", ["contour intervals", "grid references", "bearings"], "Symbols make map information clear and concise."),
        ],
        "National Identity": [
            ("national symbols", "official signs and objects that represent the identity, values, and unity of a nation (e.g. flag, anthem, coat of arms)", ["commercial trademarks", "school badges", "tribal charms"], "National symbols foster unity and pride."),
            ("Sierra Leone national flag colours", "Green (agriculture and natural wealth), White (unity and justice), and Blue (peace and natural harbour of Freetown)", ["Red, Yellow, Green", "Black, Gold, Green", "Blue, White, Red"], "Green-White-Blue represents Sierra Leone."),
            ("Sierra Leone Coat of Arms", "a national emblem featuring a lion, torches, wavy lines of the sea, and the national motto: 'Unity, Freedom, Justice'", ["Two elephants and a drum", "An eagle and shield", "A star and crescent"], "The coat of arms embodies Sierra Leone's sovereignty and motto."),
            ("national unity", "the solidarity and peaceful harmony among all ethnic, religious, and cultural groups within a country", ["ethnic division", "sectarian strife", "tribalism"], "National unity is essential for peace and social progress."),
            ("motto of Sierra Leone", "'Unity, Freedom, Justice'", ["'Peace, Work, Fatherland'", "'Liberty and Equality'", "'Order and Progress'"], "The three founding principles of the Republic."),
        ],
        "Population": [
            ("population", "the total number of people living in a defined geographic area, city, or country at a specific time", ["demography", "census", "electorate"], "Population measures human inhabitants in an area."),
            ("census", "the official periodic counting of a country's total population and collection of demographic and economic data", ["voter registration", "opinion poll", "sample survey"], "Censuses are typically conducted every 10 years."),
            ("population density", "the average number of people living per square kilometre of land area", ["population growth", "birth rate", "fertility rate"], "Population Density = Total Population / Total Land Area."),
            ("birth rate (crude birth rate)", "the annual number of live births per 1,000 people in a given population", ["death rate", "infant mortality", "fertility rate"], "Birth rate indicates fertility and population addition."),
            ("death rate (crude death rate)", "the annual number of deaths per 1,000 people in a given population", ["birth rate", "morbidity rate", "life expectancy"], "Death rate indicates mortality in a population."),
            ("rural-urban migration", "the movement of people from countryside villages to cities in search of jobs, schooling, and better amenities", ["urban-rural migration", "international migration", "emigration"], "Rural-urban migration contributes to rapid city growth."),
        ],
    }

    for strand, items in bece_soc_topics.items():
        bank["BECE"].setdefault("Social Studies", {})[strand] = populate_topic("BECE", "Social Studies", strand, items)

    # =========================================================================
    # 4. NPSE GENERAL PAPER (4 topics)
    # =========================================================================
    npse_gp_topics = {
        "Science": [
            ("living things", "things that can grow, reproduce, respire, feed, excrete, and respond to their environment (e.g. animals and plants)", ["stones and water", "metals and plastics", "sunlight and clouds"], "Living things exhibit the 7 life processes."),
            ("photosynthesis", "the process by which green plants make food using sunlight, water, and carbon dioxide, releasing oxygen", ["germination", "transpiration", "pollination"], "Photosynthesis takes place in chloroplasts."),
            ("states of matter", "solid, liquid, and gas", ["fire, earth, and air", "hot, warm, and cold", "heavy, light, and medium"], "The 3 common states of matter."),
            ("water cycle", "the continuous movement of water from the earth to the atmosphere and back through evaporation, condensation, and precipitation", ["nitrogen cycle", "carbon cycle", "rock cycle"], "Evaporation forms clouds which fall as rain."),
            ("mammals", "warm-blooded vertebrate animals that give birth to live young and feed them with mother's milk", ["reptiles", "birds", "amphibians"], "Mammals have hair or fur and mammary glands."),
            ("pollination", "the transfer of pollen grains from the anther to the stigma of a flower", ["fertilization", "germination", "seed dispersal"], "Pollination can occur via wind, insects, or birds."),
            ("solar system", "the sun together with the eight planets, moons, asteroids, and comets orbiting around it", ["galaxy", "constellation", "milky way only"], "The 8 planets revolve around the sun."),
            ("friction", "a contact force that opposes the motion of one surface sliding over another", ["gravity", "magnetism", "tension"], "Friction produces heat and wears out soles and tires."),
            ("gravity", "the force of attraction that pulls objects down towards the centre of the earth", ["friction", "magnetism", "upthrust"], "Gravity keeps objects grounded on earth."),
        ],
        "Health and Nutrition": [
            ("balanced diet", "a meal containing all the essential food nutrients (carbohydrates, proteins, fats, vitamins, minerals, water) in correct proportions", ["carbohydrates only", "fast food and soda", "fruits and sweets only"], "A balanced diet provides proper energy and growth nutrients."),
            ("proteins", "food nutrients needed for body growth, tissue repair, and muscle building (e.g. fish, meat, eggs, beans)", ["carbohydrates", "fats and oils", "dietary fiber"], "Proteins build and repair body cells."),
            ("carbohydrates", "food nutrients that serve as the body's primary source of energy (e.g. rice, cassava, yam, bread)", ["vitamins", "proteins", "minerals"], "Carbohydrates provide fuel for daily activity."),
            ("vitamins and minerals", "protective food nutrients that help protect the body against sickness and diseases (e.g. fruits, vegetables)", ["energy-giving foods", "growth foods", "fats only"], "Vitamins like Vitamin C boost immunity."),
            ("malaria", "a mosquito-borne infectious disease caused by Plasmodium parasite transmitted through bites of female Anopheles mosquitoes", ["cholera", "typhoid", "influenza"], "Sleeping under treated nets prevents malaria."),
            ("personal hygiene", "practices such as washing hands, bathing daily, brushing teeth, and keeping nails clean to stay healthy", ["cooking meals", "exercising", "sleeping"], "Good hygiene stops germs from spreading."),
            ("water purification", "boiling, filtering, or chlorinating water to make it clean, germ-free, and safe for drinking", ["stirring and cooling", "adding salt", "freezing only"], "Boiling kills harmful water-borne bacteria."),
            ("deficiency disease", "a health condition caused by the persistent lack of a specific nutrient in one's diet (e.g. kwashiorkor from lack of protein)", ["infectious disease", "genetic disease", "airborne disease"], "Kwashiorkor, scurvy, and rickets are deficiency diseases."),
        ],
        "Social Studies": [
            ("primary social group", "the family, which is the first and closest social group a child belongs to", ["sports club", "political party", "school union"], "The family provides primary care and initial values."),
            ("community leaders", "chiefs, religious heads, elders, and school principals who guide, unite, and serve the community", ["foreign tourists", "strangers", "merchants only"], "Leaders resolve community disputes and organize communal work."),
            ("respect for national flag", "standing at attention with hands by one's side whenever the national flag is being raised or lowered", ["sitting down", "clapping hands", "running past"], "Standing respectfully honours the nation."),
            ("Sierra Leone capital city", "Freetown, which is the seat of national government and the largest city in Sierra Leone", ["Bo", "Kenema", "Makeni"], "Freetown is the capital and administrative hub."),
            ("rules and regulations", "laws established in schools and communities to ensure peace, safety, order, and mutual respect", ["punishments only", "customs for elders", "examination tips"], "Rules prevent chaos and ensure fairness."),
            ("protecting public property", "taking good care of school desks, textbooks, roads, and government buildings rather than vandalizing them", ["selling them", "painting graffiti", "leaving them outside"], "Public property belongs to all citizens."),
        ],
        "General Knowledge": [
            ("Sierra Leone independence date", "April 27, 1961, when Sierra Leone officially became a free sovereign nation", ["October 1, 1960", "March 6, 1957", "July 4, 1776"], "Sierra Leone celebrates independence on April 27."),
            ("first President of Sierra Leone", "Christopher Okoro Cole (acting) followed by Siaka Stevens in 1971 when the country became a Republic", ["Milton Margai", "Joseph Momoh", "Ahmad Tejan Kabbah"], "Siaka Stevens served as first executive President."),
            ("largest natural harbour in Africa", "Queen Elizabeth II Quay in Freetown, Sierra Leone", ["Lagos port", "Dakar port", "Mombasa port"], "Freetown harbour is famous for its natural deep-water anchorage."),
            ("highest mountain in Sierra Leone", "Mount Bintumani (Loma Mansa) in the Loma Mountains, rising to 1,945 metres", ["Mount Tingi", "Mount Aureol", "Sugar Loaf"], "Mount Bintumani is the highest peak in Sierra Leone."),
            ("official language of Sierra Leone", "English, which is used in government administration, law courts, and education", ["Krio", "Mende", "Temne"], "English is the official language for government and schools."),
            ("currency of Sierra Leone", "the Leone (SLL / SLE)", ["Naira", "Cedi", "Dollar"], "The Leone is the legal tender currency."),
        ],
    }

    for strand, items in npse_gp_topics.items():
        bank["NPSE"].setdefault("General Paper", {})[strand] = populate_topic("NPSE", "General Paper", strand, items)

    return bank


if __name__ == "__main__":
    print("Building Social Sciences Question Bank...")
    bank = get_social_bank()
    out_file = Path("apps/curriculum/data/exam_bank_social.json")
    out_file.write_text(json.dumps(bank, indent=2), encoding="utf-8")
    
    total = sum(len(qs) for t in bank.values() for s in t.values() for qs in s.values())
    print(f"Successfully generated {total} questions across all Social Science topics!")
    for tier, subjs in bank.items():
        for subj, strands in subjs.items():
            print(f"  {tier} - {subj}: {len(strands)} strands, each with {len(next(iter(strands.values())))} questions")
