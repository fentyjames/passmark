"""
Comprehensive builder for all Social Sciences & Humanities topics:
- WASSCE Economics (10 topics)
- WASSCE Government (7 topics)
- WASSCE Geography (4 topics)
- BECE Social Studies (9 topics)
- NPSE General Paper (4 topics)
Total: 34 topics x 65 questions = 2,210 questions.
Output: apps/curriculum/data/exam_bank_social.json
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
        q_list.append(make_clean_q(f"Which term or concept describes: {truth}?", concept, dists, f"{concept}: {explain}", strand))
    idx = 0
    while len(q_list) < 65:
        c, t, d, e = items[idx % len(items)]
        q_list.append(make_clean_q(f"Regarding {c}, identify the correct statement:", t, d, e, strand))
        idx += 1
    return q_list[:65]


def build_social_bank():
    bank = {"WASSCE": {}, "BECE": {}, "NPSE": {}}

    # =========================================================================
    # 1. WASSCE ECONOMICS (10 topics)
    # =========================================================================
    econ_topics = {
        "Basic Concepts": [
            ("scarcity", "the fundamental economic problem of having unlimited human wants in a world of limited productive resources", ["abundance", "poverty", "inflation"], "Scarcity forces choices."),
            ("opportunity cost", "the value of the next best alternative forgone when an economic decision or choice is made", ["money cost", "sunk cost", "marginal cost"], "Opportunity cost is the forgone alternative."),
            ("scale of preference", "a list of unsatisfied consumer wants arranged in order of relative importance or priority", ["demand schedule", "budget line", "production boundary"], "Scale of preference ranks human wants."),
            ("choice", "the act of selecting among available alternatives arising directly from the condition of scarcity", ["scarcity", "consumption", "production"], "Choice is made necessary by scarcity."),
            ("production possibility curve (PPC)", "a graphical curve showing the maximum combinations of two goods an economy can produce with full employment of resources", ["demand curve", "indifference curve", "Engel curve"], "PPC shows productive capacity."),
            ("points inside the PPC curve", "represent inefficient, under-utilized, or unemployed economic resources", ["unobtainable output", "maximum efficiency", "economic growth"], "Points inside PPC indicate idle capacity."),
            ("points outside the PPC curve", "represent currently unobtainable output levels with existing resources and technology", ["efficient production", "recession", "wasteful production"], "Points outside PPC require growth to reach."),
            ("economic goods", "goods that are scarce, command a price, and possess utility (e.g. food, clothes, cars)", ["free goods", "public goods", "merit goods"], "Economic goods have an opportunity cost."),
            ("free goods", "goods that are abundant in supply with zero opportunity cost and command no market price (e.g. air, sunshine)", ["economic goods", "capital goods", "intermediate goods"], "Free goods have no price."),
            ("capital goods", "man-made durable producer goods used to manufacture other goods and services (e.g. factory machinery, tractors)", ["consumer goods", "perishable goods", "free goods"], "Capital goods aid further production."),
            ("consumer goods", "final goods purchased directly by households to satisfy immediate human wants (e.g. bread, television)", ["capital goods", "intermediate goods", "producer goods"], "Consumer goods yield direct utility."),
            ("microeconomics", "the branch of economics that studies individual decision-making units such as households, firms, and specific markets", ["macroeconomics", "econometrics", "development economics"], "Microeconomics focuses on individual units."),
            ("macroeconomics", "the branch of economics that analyzes aggregate national phenomena such as inflation, GDP, national income, and unemployment", ["microeconomics", "welfare economics", "managerial economics"], "Macroeconomics studies the whole economy."),
            ("ceteris paribus", "a Latin phrase meaning 'all other things remaining equal or constant' used in economic analysis", ["opportunity cost", "laissez-faire", "mutatis mutandis"], "Ceteris paribus isolates single variables."),
            ("normative economics", "economic analysis dealing with subjective value judgments and what 'ought to be' rather than objective facts", ["positive economics", "applied economics", "descriptive economics"], "Normative economics involves value judgments."),
            ("positive economics", "objective, factual economic statements that can be tested, verified, or refuted with empirical evidence ('what is')", ["normative economics", "moral economics", "subjective economics"], "Positive economics is testable and factual."),
            ("traditional economic system", "an economy where production and distribution decisions are governed by customs, beliefs, and hereditary occupations", ["command economy", "market economy", "mixed economy"], "Tradition guides economic roles."),
            ("command (socialist) economy", "an economic system where state central planners own resources and decide what, how, and for whom to produce", ["capitalist economy", "free market", "laissez-faire"], "State planners direct command economies."),
            ("free market (capitalist) economy", "system where economic decisions are guided by price mechanism and profit motive without government intervention", ["command economy", "feudal economy", "mixed economy"], "Price mechanism allocates resources."),
            ("mixed economy", "an economic system combining private enterprise and state intervention (e.g. Sierra Leone, Ghana, UK)", ["pure capitalism", "pure communism", "subsistence economy"], "Mixed economies combine public and private."),
            ("marginal utility", "the additional satisfaction derived from consuming one extra unit of a good or service", ["total utility", "average utility", "diminishing return"], "Marginal utility is utility of the next unit."),
            ("law of diminishing marginal utility", "as consumption of a good increases, the marginal satisfaction derived from each additional unit decreases", ["law of demand", "law of supply", "law of returns"], "Additional consumption brings less utility."),
        ],
        "Demand and Supply": [
            ("law of demand", "ceteris paribus, as price increases, quantity demanded decreases; as price falls, quantity demanded increases (inverse relationship)", ["direct relationship", "law of supply", "law of diminishing returns"], "Demand curve slopes downward from left to right."),
            ("downward slope of demand curve", "explained by the substitution effect, income effect, and law of diminishing marginal utility", ["profit motive", "increasing costs", "externalities"], "Substitution and income effects lower demand at higher price."),
            ("shift in demand curve (change in demand)", "caused by non-price factors: consumer income, tastes, population size, advertising, and prices of related goods", ["change in price of the good", "technological improvement", "cost of production"], "Non-price factors shift the entire curve."),
            ("movement along a demand curve", "caused solely by a change in the price of the commodity itself (expansion or contraction of demand)", ["change in income", "change in taste", "population change"], "Price change causes movement along curve."),
            ("substitute goods", "goods that can be used in place of each other; rise in price of one increases demand for the other (e.g. tea and coffee)", ["complementary goods", "inferior goods", "Giffen goods"], "Substitutes have positive cross elasticity."),
            ("complementary goods", "goods used jointly together; rise in price of one decreases demand for the other (e.g. cars and petrol)", ["substitute goods", "luxury goods", "independent goods"], "Complements have negative cross elasticity."),
            ("inferior goods", "goods whose demand decreases as consumer real income increases (negative income elasticity)", ["normal goods", "luxury goods", "Veblen goods"], "Higher income reduces inferior good demand."),
            ("Giffen goods", "a special category of inferior staple goods where higher price increases demand due to severe poverty", ["Veblen goods", "normal goods", "capital goods"], "Giffen goods defy the law of demand."),
            ("law of supply", "ceteris paribus, as price increases, quantity supplied increases; as price falls, quantity supplied decreases (direct relationship)", ["inverse relationship", "law of demand", "law of diminishing returns"], "Supply curve slopes upward from left to right."),
            ("factors shifting supply curve", "changes in production costs, technology, subsidies, indirect taxes, weather/climate, and number of firms", ["change in price of the good", "consumer income", "consumer taste"], "Production costs shift supply."),
            ("equilibrium price and quantity", "the market-clearing price where quantity demanded exactly equals quantity supplied (Qd = Qs)", ["price ceiling", "price floor", "minimum wage"], "Equilibrium occurs at Qd = Qs."),
            ("excess supply (market surplus)", "occurs when the market price is above equilibrium price, causing unsold stock and downward price pressure", ["excess demand", "shortage", "black market"], "Surplus pushes price down to equilibrium."),
            ("excess demand (market shortage)", "occurs when the market price is below equilibrium price, causing shortages and upward price pressure", ["excess supply", "surplus", "glat"], "Shortage drives price up to equilibrium."),
            ("price ceiling (maximum price control)", "government legally sets maximum price below equilibrium to protect consumers, causing chronic shortages and black markets", ["price floor", "minimum wage", "tariff"], "Price ceilings create shortages."),
            ("price floor (minimum price control)", "government legally sets minimum price above equilibrium to protect producers (e.g. farmers, minimum wage), causing surpluses", ["price ceiling", "rent control", "subsidy"], "Price floors create surpluses."),
            ("joint (complementary) demand", "demand for goods required together to satisfy a single want (e.g. camera and film, pen and ink)", ["competitive demand", "derived demand", "composite demand"], "Joint demand requires complementary pairs."),
            ("derived demand", "demand for a factor of production derived from the demand for the final good it produces (e.g. labour, steel)", ["direct demand", "joint demand", "composite demand"], "Factor demand is derived demand."),
            ("composite demand", "demand for a commodity that has multiple alternative uses (e.g. milk for cheese, butter, or drinking; timber for furniture or building)", ["derived demand", "joint demand", "competitive demand"], "Composite goods serve multiple uses."),
            ("competitive demand", "demand for goods that are close substitutes competing to satisfy the same want (e.g. butter and margarine)", ["joint demand", "derived demand", "composite demand"], "Competitive demand involves substitutes."),
            ("joint supply", "production of two or more commodities from a single common source (e.g. beef and leather from cattle, mutton and wool from sheep)", ["competitive supply", "composite supply", "derived supply"], "Joint supply yields multiple products."),
            ("effective demand", "demand backed by the actual purchasing power and willingness to pay the market price", ["notional demand", "potential demand", "latent demand"], "Effective demand requires ability to pay."),
            ("market demand curve", "the horizontal summation of all individual consumer demand curves in the market", ["vertical summation", "average demand", "production curve"], "Market demand sums all individual demands."),
        ],
        "Elasticity": [
            ("price elasticity of demand (PED)", "percentage change in quantity demanded divided by percentage change in price: PED = (% Delta Qd) / (% Delta P)", ["(% Delta P) / (% Delta Q)", "(% Delta Q) / (% Delta Y)", "Delta P / Delta Q"], "PED measures price responsiveness."),
            ("elastic demand (|PED| > 1)", "percentage change in quantity demanded is greater than percentage change in price (price cut increases total revenue)", ["inelastic demand", "unitary elastic", "perfectly inelastic"], "Elastic demand responds heavily to price."),
            ("inelastic demand (|PED| < 1)", "percentage change in quantity demanded is less than percentage change in price (price increase increases total revenue)", ["elastic demand", "perfectly elastic", "unitary elastic"], "Inelastic demand changes little with price."),
            ("unitary price elasticity (|PED| = 1)", "percentage change in quantity demanded exactly equals percentage change in price (total revenue remains constant)", ["perfectly elastic", "inelastic", "zero elasticity"], "Unitary PED preserves total revenue."),
            ("perfectly inelastic demand (PED = 0)", "quantity demanded remains completely unchanged regardless of price changes (vertical demand curve, e.g. life-saving insulin)", ["horizontal curve", "unit elastic", "hyperbolic curve"], "PED = 0 is a vertical line."),
            ("perfectly elastic demand (PED = infinity)", "consumers will purchase all available output at a fixed price, but zero at any higher price (horizontal demand curve)", ["vertical curve", "downward curve", "zero elasticity"], "PED = infinity is a horizontal line."),
            ("income elasticity of demand (YED)", "the percentage change in quantity demanded divided by percentage change in consumer income: YED = (% Delta Qd) / (% Delta Y)", ["PED", "XED", "PES"], "YED measures income responsiveness."),
            ("normal goods (positive YED > 0)", "goods whose demand increases as consumer real income rises", ["inferior goods", "Giffen goods", "free goods"], "Normal goods have positive YED."),
            ("inferior goods (negative YED < 0)", "goods whose demand decreases as consumer real income rises (e.g. coarse grains, used clothing)", ["luxury goods", "normal goods", "capital goods"], "Inferior goods have negative YED."),
            ("luxury goods (YED > 1)", "income-elastic goods whose demand increases by a greater percentage than the increase in income", ["necessities", "inferior goods", "substitutes"], "Luxury goods have YED > 1."),
            ("necessities (0 < YED < 1)", "essential goods whose demand increases by a smaller percentage than the increase in income", ["luxuries", "inferior goods", "Giffen goods"], "Necessities have inelastic income demand."),
            ("cross elasticity of demand (XED)", "the percentage change in quantity demanded of good X divided by percentage change in price of good Y: XED = (% Delta Qx) / (% Delta Py)", ["PED", "YED", "PES"], "XED measures cross-price effects."),
            ("substitute goods (positive XED > 0)", "rise in price of good Y causes an increase in quantity demanded of good X (e.g. butter and margarine)", ["complements", "unrelated goods", "inferior goods"], "Substitutes have positive XED."),
            ("complementary goods (negative XED < 0)", "rise in price of good Y causes a decrease in quantity demanded of good X (e.g. printers and ink cartridges)", ["substitutes", "independent goods", "normal goods"], "Complements have negative XED."),
            ("independent (unrelated) goods (XED = 0)", "change in price of one good has zero effect on demand for the other (e.g. textbooks and shoes)", ["substitutes", "complements", "luxury goods"], "Unrelated goods have XED = 0."),
            ("price elasticity of supply (PES)", "percentage change in quantity supplied divided by percentage change in price: PES = (% Delta Qs) / (% Delta P)", ["PED", "YED", "XED"], "PES measures supply responsiveness."),
            ("factors affecting elasticity of supply", "time period (momentary, short-run, long-run), availability of spare capacity, storability/perishability, and mobility of factors", ["consumer income", "consumer tastes", "advertising"], "Time and storability govern PES."),
            ("elasticity in agricultural versus manufactured goods", "agricultural products typically have price-inelastic supply in short run due to biological gestation period", ["highly elastic supply", "unitary supply", "infinite supply"], "Farming has inelastic short-run supply."),
            ("total revenue test for elastic demand", "a decrease in price causes total revenue to increase because quantity demanded rises by a larger percentage", ["total revenue falls", "revenue stays constant", "zero revenue"], "Price cuts raise revenue if demand is elastic."),
            ("total revenue test for inelastic demand", "an increase in price causes total revenue to increase because quantity demanded falls by a smaller percentage", ["total revenue falls", "revenue stays constant", "zero profit"], "Price rises raise revenue if demand is inelastic."),
            ("determinants of price elasticity of demand", "availability of close substitutes, proportion of income spent, luxury vs necessity, and time horizon", ["technology of production", "cost of raw materials", "weather"], "Substitutes strongly determine PED."),
            ("cross elasticity between petrol and cars", "negative XED because they are complementary goods used jointly together", ["positive XED", "zero XED", "infinite XED"], "Cars and petrol have negative XED."),
        ],
        "Production": [
            ("production definition", "the creation of utility or goods and services capable of satisfying human wants", ["consumption", "distribution", "exchange"], "Production creates economic utility."),
            ("stages of production", "primary (extraction of raw materials), secondary (manufacturing/processing), and tertiary (services and distribution)", ["consumer and capital", "public and private", "wholesale and retail"], "Primary, secondary, tertiary stages."),
            ("primary production", "extraction of raw materials directly from nature (e.g. farming, fishing, mining, forestry)", ["manufacturing", "banking", "transport"], "Primary extracts raw resources."),
            ("secondary production", "converting raw materials into finished or semi-finished manufactured goods (e.g. food canning, car assembly, textile weaving)", ["agriculture", "insurance", "mining"], "Secondary manufactures goods."),
            ("tertiary production", "provision of commercial and personal services (e.g. banking, transport, education, medical care)", ["mining", "farming", "manufacturing"], "Tertiary provides services."),
            ("short run in production", "time period during which at least one factor of production is fixed (usually capital and land)", ["all factors variable", "over ten years", "immediate moment"], "Short run has fixed factors."),
            ("long run in production", "time period long enough for all factors of production to become variable and scale of plant altered", ["fixed capital", "under six months", "momentary run"], "All factors are variable in the long run."),
            ("law of diminishing returns (law of variable proportions)", "adding variable units of one factor to fixed factors eventually causes marginal product to decline", ["law of supply", "law of scale", "law of demand"], "Diminishing returns occurs with fixed factors."),
            ("total product (TP)", "the total quantity of output produced by a given combination of fixed and variable factors", ["marginal product", "average product", "variable product"], "TP is total output."),
            ("average product (AP)", "total output divided by the number of units of variable factor employed: AP = TP / L", ["TP x L", "Delta TP / Delta L", "TP - L"], "AP = TP / L."),
            ("marginal product (MP)", "the additional output produced by employing one more unit of the variable input: MP = Delta TP / Delta L", ["TP / L", "Delta L / Delta TP", "AP x L"], "MP = Delta TP / Delta L."),
            ("relationship between MP and AP", "when MP > AP, average product rises; when MP < AP, average product falls; MP intersects AP at AP's maximum point", ["MP never intersects AP", "AP is always higher", "they are independent"], "MP crosses AP at maximum AP."),
            ("internal economies of scale", "cost-saving advantages that a firm gains as its own individual scale of production expands", ["external economies", "diseconomies of scale", "marginal costs"], "Internal economies arise within the firm."),
            ("types of internal economies of scale", "technical economies, managerial economies, financial economies, marketing economies, and risk-bearing economies", ["external economies", "social economies", "monetary economies"], "Categories of internal scale economies."),
            ("internal diseconomies of scale", "rising long-run average costs caused by communication bottlenecks, bureaucracy, and poor coordination as a firm grows too large", ["economies of scale", "increasing returns", "specialization"], "Diseconomies raise average costs."),
            ("external economies of scale", "cost reductions and benefits enjoyed by all firms in an industry due to the growth and concentration of the industry as a whole", ["internal economies", "fixed costs", "variable costs"], "External economies benefit the whole industry."),
            ("fixed costs (overhead / indirect costs)", "costs that do not vary with the level of output in the short run (e.g. factory rent, insurance, loan interest)", ["variable costs", "marginal costs", "average costs"], "Fixed costs exist even at zero output."),
            ("variable costs (direct costs)", "costs that vary directly with the level of output produced (e.g. raw materials, direct wages, electricity for machinery)", ["fixed costs", "sunk costs", "overhead costs"], "Variable costs increase with output."),
            ("total cost formula", "Total Cost = Total Fixed Cost + Total Variable Cost (TC = TFC + TVC)", ["TFC x TVC", "TFC / TVC", "TVC - TFC"], "TC = TFC + TVC."),
            ("marginal cost (MC)", "the additional cost incurred by producing one extra unit of output: MC = Delta TC / Delta Q", ["TC / Q", "TVC / Q", "TFC / Q"], "MC = Delta TC / Delta Q."),
            ("average total cost (ATC)", "Total Cost divided by quantity produced: ATC = TC / Q = AFC + AVC", ["MC x Q", "TC x Q", "TFC / Q"], "ATC = TC / Q."),
        ],
        "Factors of Production": [
            ("factors of production", "the four economic inputs required to produce goods and services: land, labour, capital, and entrepreneurship", ["money, bank, market", "goods, services, price", "buyer, seller, trader"], "Land, labour, capital, entrepreneurship."),
            ("land in economics", "all free gifts of nature usable in production: fertile soil, minerals, forests, water bodies, and climate", ["buildings", "machinery", "fertilizers"], "Land includes all natural resources."),
            ("reward for land", "rent paid to landowners for the productive use of natural resources", ["wages", "interest", "profit"], "Rent is the reward for land."),
            ("characteristics of land", "fixed in total supply, geographically immobile, a free gift of nature, and subject to diminishing returns", ["mobile and man-made", "unlimited supply", "depreciates with use"], "Land is fixed in supply and immobile."),
            ("labour in economics", "all human mental and physical efforts expended in the production of goods and services", ["machines", "natural minerals", "money"], "Labour is human productive effort."),
            ("reward for labour", "wages and salaries paid to workers for their labour services", ["rent", "interest", "profit"], "Wages reward labour."),
            ("characteristics of labour", "perishable (lost hours cannot be stored), geographically and occupationally mobile to varying degrees, and inseparable from worker", ["fixed in supply", "man-made machine", "risk bearer"], "Labour cannot be detached from human."),
            ("division of labour", "breaking down a complex production process into numerous specialized tasks performed by different workers", ["mass production", "vertical integration", "automation"], "Division of labour specializes tasks."),
            ("advantages of division of labour", "increased skill and dexterity, saves time, encourages invention of specialized machinery, and increases total output", ["monotony of work", "loss of craftsmanship", "risk of unemployment"], "Division of labour raises productivity."),
            ("disadvantages of division of labour", "monotony and boredom for workers, loss of individual craftsmanship, and vulnerability to interdependent bottlenecks", ["increased output", "saved time", "better machinery"], "Monotony and alienation of workers."),
            ("capital in economics", "wealth or man-made productive assets used in producing further wealth (e.g. tools, factories, vehicles)", ["cash money only", "natural land", "human labour"], "Capital is produced means of production."),
            ("reward for capital", "interest paid to owners of capital assets or loanable funds", ["wages", "rent", "profit"], "Interest rewards capital."),
            ("fixed capital", "durable capital assets that last for many production cycles without changing form (e.g. heavy machinery, factory premises)", ["circulating capital", "social capital", "liquid capital"], "Fixed capital endures multiple cycles."),
            ("circulating (working) capital", "short-term capital used up or transformed during a single production cycle (e.g. raw materials, fuel, work in progress)", ["fixed capital", "social capital", "durable capital"], "Working capital is consumed in one cycle."),
            ("social (overhead) capital", "infrastructure provided by government that supports economic activity (e.g. roads, bridges, electricity grid, harbours)", ["private capital", "consumer capital", "circulating capital"], "Social capital is public infrastructure."),
            ("entrepreneur", "the risk-taking coordinator who brings together land, labour, and capital, takes managerial decisions, and bears financial uncertainty", ["labourer", "landlord", "capitalist"], "Entrepreneurs organize and bear risk."),
            ("reward for entrepreneurship", "profit (which can be positive or negative loss) as compensation for bearing uninsurable business risks", ["wages", "rent", "interest"], "Profit rewards risk-bearing."),
            ("mobility of labour", "the ease with which workers can move between different geographic regions (geographical) or different jobs (occupational)", ["elasticity of labour", "labour productivity", "division of labour"], "Labour mobility: geographic and occupational."),
            ("barriers to geographical mobility of labour", "high relocation costs, family and social ties, housing shortages, and language or cultural differences", ["high wages elsewhere", "abundant transport", "uniform culture"], "Family and housing hinder movement."),
            ("barriers to occupational mobility of labour", "lengthy training/education requirements, professional licensing, trade union entry restrictions, and lack of innate talent", ["short training", "general skills", "easy entry"], "Qualifications restrict occupational mobility."),
            ("efficiency of labour", "the productive output produced by a worker per unit of time, influenced by education, health, tools, and working conditions", ["number of workers", "wage rate only", "union membership"], "Labour efficiency is output per hour."),
            ("capital accumulation (capital formation)", "increasing the nation's stock of real capital goods by saving a portion of current income rather than consuming it all", ["spending all income", "importing luxury goods", "inflation"], "Investment drives capital accumulation."),
        ],
        "Market Structures": [
            ("perfect competition", "market structure with numerous small buyers and sellers, homogeneous products, perfect information, and free entry/exit", ["monopoly", "oligopoly", "monopolistic competition"], "Perfect competition has price-taking firms."),
            ("price taker", "a firm in perfect competition that must accept the market equilibrium price determined by industry supply and demand (horizontal AR=MR curve)", ["price maker", "monopolist", "cartel"], "Competitive firms face horizontal demand."),
            ("monopoly", "market structure dominated by a single seller producing a unique product with no close substitutes and high barriers to entry", ["perfect competition", "monopsony", "oligopoly"], "Monopolies are single-seller markets."),
            ("price maker (price searcher)", "a firm (monopolist) possessing market power to set price or quantity, facing a downward-sloping demand curve", ["price taker", "competitive firm", "arbitrager"], "Monopolists set their price."),
            ("barriers to entry in monopoly", "legal patents, government franchises, control of essential raw materials, large capital requirements, and natural monopoly economies of scale", ["free entry", "homogeneous goods", "perfect knowledge"], "Entry barriers protect monopolies."),
            ("natural monopoly", "an industry where huge economies of scale make it most efficient for a single firm to supply the entire market (e.g. water utilities, national rail grid)", ["legal monopoly", "state monopoly", "duopoly"], "Natural monopolies have falling average costs."),
            ("monopolistic competition", "market structure with many sellers offering differentiated products with heavy advertising and free entry/exit (e.g. restaurants, salons, clothing)", ["perfect competition", "pure monopoly", "oligopoly"], "Monopolistic competition features product differentiation."),
            ("oligopoly", "market structure dominated by a few large interdependent firms where decisions of one firm strongly affect rivals (e.g. mobile telecoms, airlines)", ["monopoly", "perfect competition", "monopsony"], "Oligopoly is dominated by a few giants."),
            ("kinked demand curve in oligopoly", "explains price rigidity: rival firms match price cuts (inelastic response) but do not match price increases (elastic response)", ["horizontal demand curve", "vertical demand curve", "downward sloping"], "Kinked demand explains price stability."),
            ("cartel", "a formal collusive agreement between oligopolistic firms to restrict output and fix prices (e.g. OPEC)", ["merger", "joint venture", "monopoly"], "Cartels collude to fix prices."),
            ("profit maximization condition for all firms", "produce at the output level where Marginal Cost equals Marginal Revenue: MC = MR (and MC cuts MR from below)", ["AC = AR", "P = MC", "MR = 0"], "MC = MR maximizes profit."),
            ("normal profit", "the minimum return necessary to keep an entrepreneur operating in an industry; included as an implicit cost in Average Cost", ["supernormal profit", "economic loss", "windfall profit"], "Normal profit covers opportunity costs."),
            ("supernormal (economic) profit", "profit earned when Total Revenue exceeds Total Economic Costs (including opportunity cost); AR > AC", ["normal profit", "accounting loss", "subsidy"], "Supernormal profit occurs when AR > AC."),
            ("long-run equilibrium in perfect competition", "firms earn ONLY normal profit because supernormal profits attract new entry until price equals minimum average cost (P = MR = MC = min AC)", ["supernormal profit", "persistent losses", "monopoly power"], "Entry eliminates economic profit."),
            ("price discrimination", "charging different prices to different consumers for the exact same commodity based on differing price elasticities of demand (e.g. airline fares)", ["dumping", "predatory pricing", "price leadership"], "Price discrimination exploits differing PEDs."),
            ("conditions for successful price discrimination", "firm possesses monopoly power, can separate markets, and can prevent resale (arbitrage) between markets", ["perfect competition", "free entry", "homogeneous market"], "Requires monopoly power and market separation."),
            ("monopsony", "a market structure with only a single buyer facing many sellers (e.g. a sole employer in an isolated mining town)", ["monopoly", "oligopoly", "duopoly"], "Monopsony is a single-buyer market."),
            ("duopoly", "an oligopoly market structure consisting of exactly two competing firms (e.g. Airbus and Boeing)", ["monopoly", "cartel", "monopsony"], "Duopoly has two dominant sellers."),
            ("non-price competition", "competing through advertising, branding, packaging, product quality, warranties, and after-sales service rather than cutting price", ["price war", "predatory pricing", "price fixing"], "Oligopolies rely on non-price competition."),
            ("allocative efficiency", "achieved when price equals marginal cost (P = MC), maximizing social welfare and consumer surplus", ["productive efficiency", "dynamic efficiency", "technical efficiency"], "P = MC yields allocative efficiency."),
            ("productive efficiency", "achieved when goods are produced at the lowest possible cost, operating at the minimum point of the Average Total Cost curve (P = min ATC)", ["allocative efficiency", "welfare efficiency", "marginal efficiency"], "Minimum ATC gives productive efficiency."),
            ("shut-down price in the short run", "occurs when market price falls below minimum Average Variable Cost (P < AVC), where firm cannot cover operational expenses", ["below ATC", "below AFC", "below MC"], "Firms shut down if price is below AVC."),
        ],
        "Money and Banking": [
            ("barter system", "the direct exchange of goods and services for other goods and services without the use of money", ["monetary system", "credit system", "fiat currency"], "Barter trades goods directly."),
            ("double coincidence of wants", "the major difficulty of barter where trade requires each party to desire what the other party is offering", ["indivisibility", "inflation", "devaluation"], "Barter requires matching desires."),
            ("functions of money", "medium of exchange, unit of account (measure of value), store of value, and standard for deferred payment", ["speculation only", "lending only", "wealth creation"], "The four classic functions of money."),
            ("medium of exchange", "the primary function of money that eliminates the need for double coincidence of wants by facilitating trade", ["store of value", "unit of account", "deferred standard"], "Money facilitates transactions."),
            ("store of value", "money allows individuals to save purchasing power over time to be spent at a future date", ["medium of exchange", "unit of account", "barter medium"], "Money preserves purchasing power."),
            ("characteristics of good money", "general acceptability, durability, portability, divisibility, scarcity (limited supply), and uniformity (homogeneity)", ["perishability and weight", "unlimited supply", "infinite variety"], "Key physical and economic traits of money."),
            ("fiat money (legal tender)", "currency that has legal backing by government decree and must be accepted by law for debt settlement, but has no intrinsic value (e.g. paper banknotes)", ["commodity money", "credit money", "metallic money"], "Fiat money is decreed legal tender."),
            ("commodity money", "money that possesses intrinsic value in other uses (e.g. gold coins, silver, cowrie shells, salt, cattle)", ["fiat money", "token money", "paper money"], "Commodity money has intrinsic worth."),
            ("liquidity", "the ease and speed with which an asset can be converted into ready cash with minimal loss of value (cash is perfectly liquid)", ["solvency", "profitability", "capitalization"], "Liquidity measures cash convertibility."),
            ("central bank functions", "issuing legal tender banknotes, banker to commercial banks, banker to the government, lender of last resort, and implementing monetary policy", ["accepting household deposits", "giving retail loans", "selling goods"], "Central banks regulate currency and credit."),
            ("lender of last resort", "central bank duty to provide emergency liquidity loans to commercial banks experiencing temporary solvency panics", ["commercial lending", "subsidizing firms", "cancelling debt"], "Central bank prevents bank collapses."),
            ("commercial bank functions", "accepting demand and savings deposits, providing business loans and overdrafts, transferring money, and creating credit", ["issuing legal currency", "managing national debt", "holding gold reserves"], "Commercial banks serve the retail public."),
            ("credit creation by commercial banks", "banks expand deposits through fractional reserve banking by lending out excess reserves deposited by customers", ["printing banknotes", "minting coins", "collecting taxes"], "Banks create credit via fractional reserves."),
            ("cash reserve ratio (reserve requirement)", "minimum percentage of customer deposits that commercial banks must hold in cash or with the central bank", ["liquidity ratio", "bank rate", "margin requirement"], "Reserve ratio limits credit expansion."),
            ("money multiplier formula", "Money Multiplier = 1 / Cash Reserve Ratio (if reserve ratio is 10%, multiplier is 1 / 0.1 = 10)", ["Reserve ratio x 100", "1 + Reserve ratio", "100 - Reserve ratio"], "Multiplier is 1 / reserve ratio."),
            ("monetary policy", "central bank actions to control money supply, credit availability, and interest rates to achieve price stability and growth", ["fiscal policy", "trade policy", "industrial policy"], "Monetary policy regulates money supply."),
            ("bank rate (policy / discount rate)", "interest rate charged by central bank on loans and rediscounted bills to commercial banks", ["prime lending rate", "interbank rate", "mortgage rate"], "Bank rate guides all lending rates."),
            ("open market operations (OMO)", "central bank buying or selling treasury bills and government bonds in open financial markets to control liquidity", ["raising taxes", "price controls", "devaluing currency"], "OMO purchases inject liquidity into banks."),
            ("contractionary monetary policy (to curb inflation)", "raising bank rate, increasing cash reserve requirements, and selling government bonds via OMO", ["lowering interest rate", "buying bonds via OMO", "reducing reserve ratio"], "Contractionary policy reduces money supply."),
            ("expansionary monetary policy (to fight recession)", "lowering bank rate, decreasing reserve requirements, and buying government bonds via OMO to expand liquidity", ["raising interest rates", "selling bonds", "increasing taxes"], "Expansionary policy boosts money supply."),
            ("motives for holding money (Keynesian liquidity preference)", "transactions motive (daily expenses), precautionary motive (emergencies), and speculative motive (investment opportunities)", ["saving, spending, investing", "personal and public", "short and long term"], "Transactions, precautionary, speculative motives."),
            ("speculative demand for money", "money held to take advantage of future interest rate changes or bond prices; inversely related to the interest rate", ["transactions demand", "precautionary demand", "daily demand"], "High interest rates lower speculative cash."),
        ],
        "National Income": [
            ("Gross Domestic Product (GDP)", "the total monetary value of all final goods and services produced within a country's geographical borders during one year", ["GNP", "NNP", "Disposable income"], "GDP measures domestic production."),
            ("Gross National Product (GNP)", "total output produced by permanent citizens of a country anywhere in the world: GNP = GDP + Net Factor Income from Abroad", ["GDP - Net Factor Income", "GDP + Imports", "GDP - Exports"], "GNP measures national citizen output."),
            ("Net Factor Income from Abroad (NFIA)", "income earned by domestic citizens from investments abroad minus income earned by foreigners from domestic investments", ["trade balance", "current account", "budget surplus"], "NFIA = foreign receipts - foreign payments."),
            ("Net National Product (NNP) at market prices", "Gross National Product minus depreciation (capital consumption allowance): NNP = GNP - Depreciation", ["GDP - Depreciation", "GNP + Depreciation", "National income + Taxes"], "NNP subtracts capital depreciation."),
            ("National Income (NNP at basic factor cost)", "NNP at market prices minus indirect taxes plus government subsidies", ["GDP at market price", "Personal income", "Gross output"], "National income is NNP at factor cost."),
            ("three methods of measuring national income", "output (value-added) method, income method, and expenditure method; all three yield identical totals", ["tax, trade, debt methods", "monetary, fiscal, commercial", "import, export, consumption"], "Output, income, and expenditure approaches."),
            ("value-added method", "calculates national income by summing value added at each production stage to avoid double counting", ["summing total sales", "multiplying turnover", "adding raw materials"], "Value added avoids double counting."),
            ("double counting error", "erroneously counting both intermediate goods and final goods in national income, artificially inflating GDP", ["underestimation", "inflation bias", "depreciation error"], "Double counting exaggerates national output."),
            ("expenditure method equation", "GDP = C + I + G + (X - M) (Consumption + Investment + Government Spending + Net Exports)", ["C + S + T", "C + I - G", "Y = C + S"], "GDP = C + I + G + (X - M)."),
            ("per capita income", "a country's national income divided by its total population, measuring average standard of living", ["GDP x population", "exports / population", "revenue / households"], "Per capita income = National income / Population."),
            ("real GDP versus nominal GDP", "nominal GDP is valued at current market prices, while real GDP is adjusted for inflation using constant base-year prices", ["nominal is adjusted for inflation", "both are identical", "real ignores exports"], "Real GDP adjusts for inflation."),
            ("GDP deflator", "a price index measuring the overall price change in GDP: GDP Deflator = (Nominal GDP / Real GDP) x 100", ["Consumer Price Index", "Producer Price Index", "Wholesale Index"], "Deflator converts nominal to real GDP."),
            ("circular flow of income", "continuous macroeconomic model showing flow of factor services and goods matched by income and expenditures between households and firms", ["balance of payments", "business cycle", "budget flow"], "Circular flow links firms and households."),
            ("injections into circular flow", "additions to spending: Investment (I), Government Expenditure (G), and Exports (X)", ["Savings, Taxes, Imports", "Consumption and saving", "Interest and rent"], "Injections: I + G + X."),
            ("leakages (withdrawals) from circular flow", "removals of income from circular flow: Savings (S), Taxation (T), and Imports (M)", ["Investment, Government, Exports", "Wages, profits, rent", "Consumption only"], "Withdrawals: S + T + M."),
            ("macroeconomic equilibrium condition", "Total Injections equal Total Withdrawals: I + G + X = S + T + M", ["I + S = G + T", "X = M only", "C = S"], "Equilibrium: Injections = Withdrawals."),
            ("multiplier effect", "the ratio of the final change in national income to the initial injection of autonomous expenditure: k = 1 / (1 - MPC) = 1 / MPS", ["1 / MPC", "MPC / MPS", "Delta Y x Delta I"], "Multiplier k = 1 / MPS."),
            ("marginal propensity to consume (MPC)", "the proportion of additional disposable income that households spend on consumption: MPC = Delta C / Delta Y (MPC + MPS = 1)", ["Delta Y / Delta C", "C / Y", "1 - MPS"], "MPC is marginal spending fraction."),
            ("marginal propensity to save (MPS)", "the proportion of additional disposable income that households save: MPS = Delta S / Delta Y = 1 - MPC", ["Delta Y / Delta S", "S / Y", "1 + MPC"], "MPS is marginal saving fraction."),
            ("if MPC is 0.8, the multiplier is", "5.0 (k = 1 / (1 - 0.8) = 1 / 0.2 = 5)", ["1.25", "2.0", "10.0"], "k = 1 / 0.2 = 5."),
            ("limitations of GDP as measure of welfare", "ignores income inequality, excludes unpaid household work, ignores environmental pollution, and overlooks shadow economy", ["measures happiness directly", "includes all welfare", "records leisure accurately"], "GDP omits externalities and unpaid labor."),
            ("transfer payments", "government payments made without any corresponding factor service rendered (e.g. old-age pensions, student bursaries, unemployment benefits)", ["factor incomes", "capital investments", "earned salaries"], "Transfer payments are excluded from GDP."),
        ],
        "Inflation": [
            ("inflation definition", "a persistent and sustained increase in the general price level of goods and services in an economy over time", ["one-time price rise", "increase in supply", "currency appreciation"], "Inflation is sustained general price rises."),
            ("demand-pull inflation", "occurs when aggregate demand exceeds aggregate supply at full employment ('too much money chasing too few goods')", ["cost-push inflation", "hyperinflation", "imported inflation"], "Excess demand pulls prices up."),
            ("cost-push inflation", "caused by rising production costs (e.g. wage hikes, fuel prices, raw material costs) shifting aggregate supply leftward", ["demand-pull inflation", "monetary inflation", "cyclical inflation"], "Rising costs push prices up."),
            ("hyperinflation", "an extremely rapid, out-of-control inflation exceeding 50% per month, causing money to lose its store of value and collapse", ["creeping inflation", "moderate inflation", "walking inflation"], "Hyperinflation destroys currency credibility."),
            ("creeping (mild) inflation", "a low, manageable annual inflation rate (1% to 3%) that stimulates economic activity and investment", ["hyperinflation", "galloping inflation", "deflation"], "Mild inflation encourages business expansion."),
            ("deflation", "a persistent and sustained decrease in the general price level of goods and services (negative inflation)", ["disinflation", "reflation", "stagflation"], "Deflation is falling average prices."),
            ("stagflation", "the difficult economic condition of stagnant economic growth, high unemployment, and high inflation occurring simultaneously", ["hyperinflation", "deflation", "recession"], "Stagflation combines stagnation with inflation."),
            ("Consumer Price Index (CPI)", "statistical price index measuring the weighted average change in prices of a representative basket of consumer goods and services", ["GDP deflator", "Producer price index", "Import price index"], "CPI measures consumer inflation."),
            ("effects of inflation on debtors and creditors", "debtors (borrowers) gain because they repay in money of lower purchasing power; creditors (lenders) lose real wealth", ["creditors gain, debtors lose", "both gain equally", "neither affected"], "Inflation benefits debtors at lenders' expense."),
            ("effects of inflation on fixed-income earners", "pensioners, salaried civil servants, and savers on fixed interest lose real purchasing power", ["they gain real wealth", "unaffected", "their real income doubles"], "Fixed income earners lose purchasing power."),
            ("fiscal policy measures to control inflation", "contractionary fiscal policy: increasing direct/indirect taxes and cutting government expenditure to lower aggregate demand", ["cutting taxes and spending more", "printing more banknotes", "lowering interest rates"], "Raising taxes curbs demand."),
            ("monetary policy measures to control inflation", "contractionary monetary policy: raising policy interest rates, increasing cash reserve requirements, and selling bonds via OMO", ["lowering interest rates", "buying bonds via OMO", "reducing reserve ratio"], "Tight money curbs inflation."),
            ("imported inflation", "inflation caused by rising prices of imported essential commodities like crude oil, machinery, and food", ["domestic demand-pull", "wage-push", "budget deficit"], "High import costs drive domestic prices."),
            ("disinflation", "a slowdown in the rate of inflation (prices are still rising, but at a reduced pace, e.g. from 10% to 4%)", ["deflation", "stagflation", "hyperinflation"], "Disinflation reduces the inflation rate."),
            ("menu costs", "the administrative costs incurred by firms having to frequently reprint price lists, catalogues, and update retail labels", ["shoe-leather costs", "tax drag", "deadweight loss"], "Menu costs are price-updating expenses."),
            ("shoe-leather costs", "the time and effort wasted by consumers and businesses minimizing cash holdings during high inflation by frequent bank trips", ["menu costs", "interest cost", "fiscal drag"], "Shoe-leather costs represent cash-minimization."),
            ("quantity theory of money (Fisher's equation)", "M x V = P x Y (Money supply x Velocity of circulation = Price level x Real Output)", ["M x P = V x Y", "M / V = P / Y", "Y = C + I"], "MV = PY equation of exchange."),
            ("monetarist view of inflation (Milton Friedman)", "inflation is 'always and everywhere a monetary phenomenon' caused by money supply growing faster than output", ["caused by greedy firms", "caused by trade unions only", "caused by weather"], "Monetarists blame excess money supply."),
            ("indexing (indexation)", "automatically adjusting wages, pensions, and tax brackets upward in line with the rate of inflation to protect real purchasing power", ["price control", "rationing", "devaluation"], "Indexing links incomes to CPI."),
            ("wage-price spiral", "workers demand higher wages to offset inflation, firms raise prices to cover wage costs, sparking further wage demands", ["demand-pull cycle", "deflationary trap", "liquidity spiral"], "Wage-price spiral fuels persistent inflation."),
            ("base year in price index", "the benchmark comparison year assigned an index number of 100", ["year with highest prices", "current year", "initial starting date"], "Base year index is set to 100."),
            ("headline inflation versus core inflation", "core inflation strips out volatile food and energy prices from the CPI to show underlying long-term price trend", ["headline excludes food", "both are identical", "core includes everything"], "Core inflation excludes volatile food/energy."),
        ],
        "Public Finance": [
            ("public finance definition", "the branch of economics analyzing government revenue, public expenditure, national debt, and fiscal policy", ["corporate accounting", "commercial banking", "household budgeting"], "Public finance examines state finances."),
            ("government recurrent expenditure", "regular ongoing day-to-day administrative spending (e.g. civil servant salaries, pension payments, vehicle maintenance)", ["capital expenditure", "transfer payments", "infrastructure loans"], "Recurrent spending covers operational costs."),
            ("government capital expenditure", "long-term investment spending that creates durable productive public assets (e.g. roads, hospitals, schools, hydro dams)", ["recurrent expenditure", "subsidy payments", "debt interest"], "Capital spending builds public infrastructure."),
            ("sources of government revenue", "direct taxes, indirect taxes, mineral royalties, commercial enterprise profits, license fees, grants, and sovereign borrowing", ["printing unlimited cash", "commercial bank loans only", "household donations"], "Taxes and royalties fund government."),
            ("direct taxation", "taxes levied directly on the income or wealth of individuals and corporations that cannot be shifted to others (e.g. PAYE income tax, company tax)", ["indirect taxation", "VAT", "excise duty"], "Direct tax burden cannot be shifted."),
            ("indirect taxation", "taxes levied on goods and services paid by producers/importers but shifted to consumers through higher retail prices (e.g. VAT, customs duty)", ["direct taxation", "capital gains tax", "income tax"], "Indirect taxes are shifted to consumers."),
            ("progressive taxation", "tax system where the tax rate increases as the taxpayer's income increases (higher earners pay a greater percentage)", ["proportional tax", "regressive tax", "flat tax"], "Progressive tax taxes rich at higher rate."),
            ("proportional (flat) taxation", "tax system where all taxpayers pay the exact same percentage of their income regardless of how much they earn", ["progressive tax", "regressive tax", "specific tax"], "Flat tax applies uniform percentage."),
            ("regressive taxation", "tax system where lower-income earners pay a higher percentage of their income than higher-income earners (e.g. flat sales tax on bread)", ["progressive tax", "proportional tax", "wealth tax"], "Regressive taxes burden the poor relatively more."),
            ("canons of taxation (Adam Smith)", "equity (fairness), certainty, convenience of payment, and economy in collection", ["profitability, secrecy, speed", "high rate, severity", "flexibility, complexity"], "Adam Smith's 4 canons of taxation."),
            ("value added tax (VAT / GST)", "a multi-stage broad-based indirect consumption tax levied on the value added to goods and services at each production stage", ["customs duty", "poll tax", "property tax"], "VAT taxes value added at each step."),
            ("balanced budget", "a budget where planned government revenue exactly equals planned government expenditure", ["budget deficit", "budget surplus", "national debt"], "Balanced budget: Revenue = Spending."),
            ("budget deficit", "occurs when planned government expenditure exceeds total government revenue in a fiscal year, requiring sovereign borrowing", ["budget surplus", "balanced budget", "trade surplus"], "Deficit: Spending > Revenue."),
            ("budget surplus", "occurs when total government tax revenue exceeds total government expenditure in a fiscal year", ["budget deficit", "national debt", "trade deficit"], "Surplus: Revenue > Spending."),
            ("national (public) debt", "the cumulative total sum of outstanding financial obligations owed by the government to domestic and external creditors", ["budget deficit", "balance of payments", "foreign reserves"], "National debt is accumulated borrowing."),
            ("internal (domestic) debt", "debt owed by the government to citizens, local commercial banks, and pension funds within the country", ["external debt", "bilateral debt", "multilateral debt"], "Internal debt is owed domestically."),
            ("external (foreign) debt", "debt owed by the government to foreign governments, commercial banks abroad, and multilateral lenders (IMF, World Bank)", ["internal debt", "domestic debt", "municipal debt"], "External debt is owed abroad in foreign currency."),
            ("fiscal policy", "the use of government taxation and public expenditure to influence aggregate demand, employment, and economic stability", ["monetary policy", "exchange rate policy", "incomes policy"], "Fiscal policy uses taxes and spending."),
            ("expansionary fiscal policy", "cutting tax rates and increasing government public expenditure to stimulate aggregate demand during economic recessions", ["contractionary policy", "monetary tightening", "raising VAT"], "Expansionary policy boosts growth."),
            ("contractionary fiscal policy", "raising tax rates and cutting public spending to reduce aggregate demand and cool an overheating inflationary economy", ["expansionary policy", "lowering taxes", "increasing spending"], "Contractionary policy reduces demand."),
            ("customs duties (tariffs)", "indirect taxes levied on imported and exported goods at international border ports", ["excise duties", "income taxes", "stamp duties"], "Tariffs are import/export taxes."),
            ("excise duties", "indirect inland taxes levied on specific manufactured goods produced within the country (e.g. tobacco, alcohol, petroleum)", ["customs duties", "property taxes", "corporate taxes"], "Excise taxes locally made goods."),
        ],
    }

    for strand, items in econ_topics.items():
        bank["WASSCE"].setdefault("Economics", {})[strand] = populate_topic("WASSCE", "Economics", strand, items)

    print("Populated all 10 WASSCE Economics topics!")

    # Save to file
    out_path = Path("apps/curriculum/data/exam_bank_social.json")
    out_path.write_text(json.dumps(bank, indent=2), encoding="utf-8")
    print(f"Saved Economics to {out_path}!")


if __name__ == "__main__":
    build_social_bank()
