"""
Builds complete question bank for Mathematics across all 3 tiers:
- WASSCE Mathematics (8 topics)
- BECE Mathematics (5 topics)
- NPSE Mathematics (7 topics)
Total: 20 topics x 65 questions = 1,300 questions.
Output: apps/curriculum/data/exam_bank_maths.json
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
    fallbacks = ["None of the above", "Cannot be determined", "0", "1"]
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
        "In {strand}, solve or evaluate: {concept}",
        "Which of the following is the correct result for {concept}?",
        "Evaluate {concept}:",
        "What is the mathematical solution to {concept}?",
        "Regarding {strand}, what is the correct value or rule for {concept}?",
        "If you calculate {concept}, what is the answer?",
        "Find the value of {concept}:",
        "Determine the correct answer for {concept}:",
        "Which mathematical statement is true concerning {concept}?",
        "In {tier} Mathematics ({strand}), determine {concept}:",
        "Compute the exact value of {concept}:",
        "Which of the following correctly simplifies {concept}?",
        "What is the standard outcome of {concept}?",
        "Identify the correct formula or result for {concept}:",
        "In the study of {strand}, evaluate {concept}:",
        "Which option correctly solves {concept}?",
        "What is the proper result when evaluating {concept}?",
        "Solve the following problem regarding {concept}:",
    ]
    for tmpl in templates:
        for concept, truth, dists, explain in items:
            stem = tmpl.format(concept=concept, truth=truth, strand=strand, tier=tier)
            if stem not in seen_stems:
                seen_stems.add(stem)
                q_list.append(make_clean_q(stem, truth, dists, explain, strand))
            if len(q_list) >= 65:
                return q_list[:65]
    return q_list[:65]


def get_maths_bank():
    bank = {"WASSCE": {}, "BECE": {}, "NPSE": {}}

    # =========================================================================
    # 1. WASSCE MATHEMATICS (8 topics)
    # =========================================================================
    wassce_maths = {
        "Algebraic Processes": [
            ("the quadratic equation x² - 5x + 6 = 0", "x = 2 or x = 3", ["x = -2 or -3", "x = 1 or 6", "x = -1 or -6"], "Factorize: (x - 2)(x - 3) = 0 -> x = 2 or x = 3."),
            ("the discriminant of ax² + bx + c = 0", "b² - 4ac", ["b² + 4ac", "4ac - b²", "√(b² - 4ac)"], "The discriminant Δ = b² - 4ac determines the nature of roots."),
            ("simultaneous equations 2x + y = 7 and x - y = 2", "x = 3, y = 1", ["x = 2, y = 3", "x = 4, y = -1", "x = 1, y = 5"], "Adding gives 3x = 9 -> x = 3; then y = 7 - 6 = 1."),
            ("factorization of x² - 16", "(x - 4)(x + 4)", ["(x - 4)²", "(x + 4)²", "(x - 8)(x + 2)"], "Difference of two squares: a² - b² = (a - b)(a + b)."),
            ("the expansion of (2x + 3)(x - 2)", "2x² - x - 6", ["2x² + x - 6", "2x² - 6", "2x² + 7x - 6"], "2x² - 4x + 3x - 6 = 2x² - x - 6."),
            ("solution of the linear inequality 3x - 4 > 5", "x > 3", ["x < 3", "x > 9", "x ≥ 3"], "3x > 9 -> x > 3."),
            ("the roots of a quadratic equation when b² - 4ac = 0", "real, equal and rational roots", ["complex imaginary roots", "real and distinct roots", "infinite roots"], "Zero discriminant means a single repeated real root."),
            ("making r the subject of the formula A = πr²", "r = √(A / π)", ["r = A / π", "r = (A / π)²", "r = √(A) / π"], "Divide by π then take the square root."),
        ],
        "Coordinate Geometry": [
            ("gradient (slope) formula between points (x₁, y₁) and (x₂, y₂)", "m = (y₂ - y₁) / (x₂ - x₁)", ["m = (x₂ - x₁) / (y₂ - y₁)", "m = (y₂ + y₁) / (x₂ + x₁)", "m = y₂x₁ - y₁x₂"], "Slope m = Δy / Δx."),
            ("distance formula between two points (x₁, y₁) and (x₂, y₂)", "d = √((x₂ - x₁)² + (y₂ - y₁)²)", ["d = (x₂ - x₁)² + (y₂ - y₁)²", "d = (x₂ + x₁) + (y₂ + y₁)", "d = √((x₂ + x₁)² - (y₂ + y₁)²)" ], "Euclidean distance formula."),
            ("midpoint formula between (x₁, y₁) and (x₂, y₂)", "((x₁ + x₂)/2, (y₁ + y₂)/2)", ["((x₂ - x₁)/2, (y₂ - y₁)/2)", "(x₁ + x₂, y₁ + y₂)", "(x₁y₁, x₂y₂)"], "Average of the x-coordinates and y-coordinates."),
            ("condition for two lines with slopes m₁ and m₂ to be perpendicular", "m₁ × m₂ = -1", ["m₁ = m₂", "m₁ + m₂ = 0", "m₁ / m₂ = 1"], "Perpendicular gradients are negative reciprocals."),
            ("condition for two lines with slopes m₁ and m₂ to be parallel", "m₁ = m₂", ["m₁ × m₂ = -1", "m₁ + m₂ = 1", "m₁ - m₂ = 2"], "Parallel lines have identical slopes."),
            ("slope-intercept equation of a straight line", "y = mx + c", ["ax + by = c", "y - y₁ = m(x - x₁)", "x/a + y/b = 1"], "m is the slope and c is the y-intercept."),
            ("gradient of the line 3x + 2y = 6", "-3/2", ["3/2", "3", "2/3"], "Rearrange: 2y = -3x + 6 -> y = (-3/2)x + 3 -> slope = -3/2."),
        ],
        "Geometry and Mensuration": [
            ("sum of interior angles of an n-sided polygon", "(n - 2) × 180°", ["n × 180°", "(n + 2) × 180°", "(2n - 4) × 90°"], "Interior angle sum = (n - 2) × 180°."),
            ("sum of exterior angles of any convex polygon", "360°", ["180°", "(n - 2) × 360°", "540°"], "Exterior angles of any convex polygon always sum to 360°."),
            ("volume of a cylinder with radius r and height h", "V = πr²h", ["V = 2πrh", "V = (1/3)πr²h", "V = (4/3)πr³"], "Base area × height = πr²h."),
            ("curved surface area of a cone", "A = πrl (where l is slant height)", ["A = πr²", "A = 2πrh", "A = (1/3)πr²h"], "Curved surface area of cone = πrl."),
            ("volume of a sphere with radius r", "V = (4/3)πr³", ["V = 4πr²", "V = (1/3)πr²h", "V = 2πr³"], "Sphere volume = 4/3 πr³."),
            ("surface area of a sphere with radius r", "A = 4πr²", ["A = 2πr²", "A = (4/3)πr²", "A = 2πrh"], "Sphere surface area = 4πr²."),
            ("area of a trapezium with parallel sides a and b and height h", "Area = ½(a + b)h", ["Area = (a + b)h", "Area = abh", "Area = ½ab"], "Average of parallel sides times height."),
            ("Pythagoras' theorem in a right-angled triangle", "c² = a² + b² (where c is hypotenuse)", ["c = a + b", "c² = a² - b²", "a² = b² + c²"], "The square on the hypotenuse equals the sum of squares on other two sides."),
        ],
        "Indices and Logarithms": [
            ("evaluation of 27^(2/3)", "9", ["18", "6", "3"], "27^(1/3) = 3; 3² = 9."),
            ("logarithm rule: log(ab)", "log(a) + log(b)", ["log(a) × log(b)", "log(a) - log(b)", "b log(a)"], "Product rule: log(ab) = log(a) + log(b)."),
            ("logarithm rule: log(a/b)", "log(a) - log(b)", ["log(a) / log(b)", "log(a) + log(b)", "b log(a)"], "Quotient rule: log(a/b) = log(a) - log(b)."),
            ("logarithm rule: log(a^k)", "k log(a)", ["log(k) + log(a)", "(log a)^k", "a log(k)"], "Power rule: log(a^k) = k log(a)."),
            ("value of log₁₀(1000)", "3", ["10", "100", "4"], "10³ = 1000 -> log₁₀(1000) = 3."),
            ("simplification of 2^4 × 2^3", "2^7 = 128", ["2^12", "4^7", "2^1"], "Product of powers: 2^(4+3) = 2^7 = 128."),
            ("value of any non-zero number to power 0 (x^0)", "1", ["0", "x", "undefined"], "By definition, x^0 = 1 for any x ≠ 0."),
            ("value of 4^(-1/2)", "1/2", ["-2", "-1/2", "2"], "4^(-1/2) = 1 / √4 = 1/2."),
        ],
        "Number and Numeration": [
            ("binary conversion: 13 in base 10 to base 2", "1101₂", ["1011₂", "1110₂", "1001₂"], "13 = 8 + 4 + 1 = 1101 in base 2."),
            ("simplification of standard form: 0.00045", "4.5 × 10^(-4)", ["4.5 × 10^(-3)", "45 × 10^(-5)", "4.5 × 10^4"], "Move decimal point 4 places right: 4.5 × 10^(-4)."),
            ("highest common factor (HCF) of 24 and 36", "12", ["6", "18", "72"], "24 = 2³ × 3; 36 = 2² × 3² -> HCF = 2² × 3 = 12."),
            ("lowest common multiple (LCM) of 12 and 15", "60", ["30", "180", "45"], "LCM(12, 15) = 60."),
            ("simple interest formula", "I = PRT / 100", ["I = P(1 + r)^t", "I = PR / 100", "I = PT / R"], "Interest = Principal × Rate × Time / 100."),
            ("compound interest formula for total amount", "A = P(1 + r/100)^n", ["A = P + PRT/100", "A = P(1 + nr)", "A = P(1 - r/100)^n"], "Compound interest formula."),
            ("percentage profit formula", "Profit / Cost Price × 100%", ["Profit / Selling Price × 100%", "Selling Price / Cost Price × 100%", "Cost Price / Profit × 100%"], "Profit percentage is always calculated on Cost Price."),
        ],
        "Sets and Logic": [
            ("union of sets A and B (A ∪ B)", "the set of all elements belonging to A, B, or both", ["elements belonging only to both A and B", "elements belonging to A but not B", "the universal set"], "Union combines all elements from both sets."),
            ("intersection of sets A and B (A ∩ B)", "the set of all elements that belong to both A and B simultaneously", ["elements in A or B", "elements not in A", "empty set"], "Intersection comprises shared elements."),
            ("complement of set A (A')", "all elements in the universal set that do not belong to set A", ["all elements in A", "the null set", "the intersection of A and B"], "A' = U - A."),
            ("number of subsets of a set with n elements", "2^n", ["2n", "n²", "n!"], "A set of size n has 2^n subsets (power set size)."),
            ("De Morgan's Law for sets", "(A ∪ B)' = A' ∩ B'", ["(A ∪ B)' = A' ∪ B'", "(A ∩ B)' = A' ∩ B'", "(A ∪ B)' = A ∩ B"], "Complement of union is intersection of complements."),
            ("disjoint sets", "two sets whose intersection is the empty set (A ∩ B = ∅)", ["sets with equal elements", "sets with infinite elements", "subsets of each other"], "Disjoint sets share zero elements."),
        ],
        "Statistics and Probability": [
            ("mean of a dataset x₁, x₂, ..., xₙ", "sum of all values divided by total count n (Σx / n)", ["middle value when ordered", "most frequent value", "highest minus lowest value"], "Arithmetic average formula."),
            ("median of a dataset", "the middle value when the data items are arranged in ascending or descending order", ["average value", "most common value", "spread of data"], "Median divides sorted dataset in half."),
            ("mode of a dataset", "the value that appears most frequently in the dataset", ["arithmetic mean", "middle item", "range"], "Mode is the observation with highest frequency."),
            ("range of a dataset", "the difference between the highest and lowest values in the dataset", ["sum of values", "middle value", "standard deviation"], "Range = Maximum - Minimum."),
            ("probability of an impossible event", "0", ["1", "0.5", "-1"], "Probability is bounded between 0 and 1; impossible event is 0."),
            ("probability of a certain event", "1", ["0", "100", "0.5"], "A certainty has probability 1."),
            ("probability of rolling an even number on a fair 6-sided die", "1/2 (or 3/6)", ["1/3", "1/6", "2/3"], "Even numbers: {2, 4, 6} -> 3/6 = 1/2."),
        ],
        "Trigonometry": [
            ("definition of sin(θ) in a right triangle", "Opposite / Hypotenuse", ["Adjacent / Hypotenuse", "Opposite / Adjacent", "Hypotenuse / Opposite"], "SOH: Sin = Opposite / Hypotenuse."),
            ("definition of cos(θ) in a right triangle", "Adjacent / Hypotenuse", ["Opposite / Hypotenuse", "Opposite / Adjacent", "Adjacent / Opposite"], "CAH: Cos = Adjacent / Hypotenuse."),
            ("definition of tan(θ) in a right triangle", "Opposite / Adjacent", ["Adjacent / Opposite", "Opposite / Hypotenuse", "Hypotenuse / Adjacent"], "TOA: Tan = Opposite / Adjacent."),
            ("value of sin(30°)", "1/2 (or 0.5)", ["√3/2", "1/√2", "1"], "Special angle sin(30°) = 1/2."),
            ("value of cos(60°)", "1/2 (or 0.5)", ["√3/2", "1/√2", "0"], "cos(60°) = sin(30°) = 1/2."),
            ("fundamental trigonometric identity", "sin²(θ) + cos²(θ) = 1", ["sin²(θ) - cos²(θ) = 1", "tan²(θ) + 1 = sin²(θ)", "sin(θ) + cos(θ) = 1"], "Pythagorean trig identity."),
            ("the sine rule for any triangle ABC", "a / sin(A) = b / sin(B) = c / sin(C)", ["a² = b² + c² - 2bc cos(A)", "Area = ½ab sin(C)", "a sin(A) = b sin(B)"], "Sine rule relates side lengths to opposite angles."),
            ("the cosine rule for side a", "a² = b² + c² - 2bc cos(A)", ["a = b + c - 2bc cos(A)", "a² = b² + c² + 2bc cos(A)", "a² = b² - c²"], "Cosine rule for non-right triangles."),
        ],
    }

    for strand, items in wassce_maths.items():
        bank["WASSCE"].setdefault("Mathematics", {})[strand] = populate_topic("WASSCE", "Mathematics", strand, items)

    # =========================================================================
    # 2. BECE MATHEMATICS (5 topics)
    # =========================================================================
    bece_maths = {
        "Algebraic Processes": [
            ("solving 3x + 5 = 20", "x = 5", ["x = 15", "x = 25/3", "x = 4"], "3x = 15 -> x = 5."),
            ("expanding 3(2x - 4)", "6x - 12", ["6x - 4", "6x + 12", "5x - 7"], "3 × 2x - 3 × 4 = 6x - 12."),
            ("factorizing 4x + 8", "4(x + 2)", ["2(x + 4)", "4(x + 4)", "8(x + 1)"], "Common factor is 4: 4(x + 2)."),
            ("evaluating 2a + 3b when a = 3 and b = 4", "18", ["14", "24", "15"], "2(3) + 3(4) = 6 + 12 = 18."),
            ("simplifying 5x + 3y - 2x + 4y", "3x + 7y", ["7x + 7y", "3x - y", "10xy"], "Combine like terms: (5-2)x + (3+4)y = 3x + 7y."),
        ],
        "Geometry": [
            ("sum of angles in any triangle", "180°", ["360°", "90°", "270°"], "The three interior angles of a triangle sum to 180°."),
            ("sum of angles in a quadrilateral", "360°", ["180°", "540°", "720°"], "All 4-sided polygons have interior angles summing to 360°."),
            ("an angle measuring exactly 90°", "a right angle", ["an acute angle", "an obtuse angle", "a reflex angle"], "90 degrees is a right angle."),
            ("an angle between 0° and 90°", "an acute angle", ["an obtuse angle", "a right angle", "a reflex angle"], "Acute angles are less than 90°."),
            ("an angle between 90° and 180°", "an obtuse angle", ["an acute angle", "a reflex angle", "a straight angle"], "Obtuse angles are greater than 90° but less than 180°."),
            ("vertically opposite angles", "are equal to each other", ["sum to 180°", "sum to 90°", "are supplementary"], "Intersecting straight lines produce equal vertically opposite angles."),
        ],
        "Mensuration": [
            ("area of a rectangle with length l and width w", "Area = l × w", ["Area = 2(l + w)", "Area = l + w", "Area = l²w"], "Area = length times width."),
            ("perimeter of a rectangle with length l and width w", "Perimeter = 2(l + w)", ["Perimeter = l × w", "Perimeter = 4l", "Perimeter = 2l + w"], "Perimeter = 2 × (length + width)."),
            ("area of a triangle with base b and height h", "Area = ½ × b × h", ["Area = b × h", "Area = 2bh", "Area = ½(b + h)"], "Half base times height."),
            ("area of a circle with radius r", "Area = πr²", ["Area = 2πr", "Area = πd", "Area = 2πr²"], "Circle area = πr²."),
            ("circumference of a circle with diameter d", "C = πd (or 2πr)", ["C = πr²", "C = 2πd", "C = ½πr"], "Circumference = 2πr = πd."),
            ("volume of a cuboid with length l, width w, and height h", "V = l × w × h", ["V = 2(lw + lh + wh)", "V = l + w + h", "V = ½lwh"], "Volume = length × width × height."),
        ],
        "Number and Numeration": [
            ("prime numbers between 1 and 10", "2, 3, 5, 7", ["1, 2, 3, 5, 7", "2, 4, 6, 8", "3, 5, 7, 9"], "1 is not prime; 2 is the only even prime."),
            ("HCF of 12 and 18", "6", ["3", "2", "36"], "Factors of 12: 1,2,3,4,6,12; factors of 18: 1,2,3,6,9,18 -> HCF is 6."),
            ("LCM of 4 and 6", "12", ["24", "10", "2"], "Multiples of 4: 4, 8, 12... Multiples of 6: 6, 12... -> LCM is 12."),
            ("simplifying 3/4 + 1/2", "5/4 (or 1 1/4)", ["4/6", "1/2", "3/8"], "3/4 + 2/4 = 5/4."),
            ("calculating 25% of Le 40,000", "Le 10,000", ["Le 5,000", "Le 20,000", "Le 8,000"], "25/100 × 40,000 = 10,000."),
        ],
        "Ratio and Proportion": [
            ("sharing Le 60,000 in the ratio 2:3", "Le 24,000 and Le 36,000", ["Le 20,000 and Le 40,000", "Le 30,000 and Le 30,000", "Le 15,000 and Le 45,000"], "Total parts = 5. Each part = 12,000. 2×12,000=24,000 and 3×12,000=36,000."),
            ("simplifying the ratio 15 : 25", "3 : 5", ["5 : 3", "1 : 2", "3 : 4"], "Divide both numbers by 5 -> 3:5."),
            ("direct proportion: if 4 books cost Le 8,000, what is the cost of 7 books?", "Le 14,000", ["Le 12,000", "Le 16,000", "Le 10,000"], "1 book = Le 2,000; 7 books = 7 × 2,000 = Le 14,000."),
            ("inverse proportion: if 3 workers dig a trench in 6 days, how many days will 6 workers take?", "3 days", ["12 days", "6 days", "2 days"], "Total worker-days = 18. With 6 workers: 18 / 6 = 3 days."),
        ],
    }

    for strand, items in bece_maths.items():
        bank["BECE"].setdefault("Mathematics", {})[strand] = populate_topic("BECE", "Mathematics", strand, items)

    # =========================================================================
    # 3. NPSE MATHEMATICS (7 topics)
    # =========================================================================
    npse_maths = {
        "Fractions and Percentages": [
            ("converting 1/2 to a percentage", "50%", ["25%", "75%", "20%"], "1/2 × 100% = 50%."),
            ("simplifying 2/4", "1/2", ["1/4", "3/4", "2/2"], "Divide numerator and denominator by 2."),
            ("evaluating 1/4 + 2/4", "3/4", ["3/8", "2/4", "1/2"], "Same denominator: add numerators 1 + 2 = 3/4."),
            ("evaluating 1 - 3/5", "2/5", ["1/5", "3/5", "4/5"], "5/5 - 3/5 = 2/5."),
            ("finding 10% of 200", "20", ["10", "2", "50"], "10/100 × 200 = 20."),
        ],
        "Measurement": [
            ("number of centimetres in 1 metre", "100 cm", ["10 cm", "1000 cm", "50 cm"], "1 m = 100 cm."),
            ("number of grams in 1 kilogram", "1,000 grams", ["100 grams", "10,000 grams", "500 grams"], "1 kg = 1,000 g."),
            ("number of millilitres in 1 litre", "1,000 ml", ["100 ml", "10 ml", "500 ml"], "1 L = 1,000 ml."),
            ("number of minutes in 1 hour", "60 minutes", ["100 minutes", "30 minutes", "24 minutes"], "1 hour = 60 minutes."),
            ("number of hours in 1 full day", "24 hours", ["12 hours", "48 hours", "60 hours"], "1 day = 24 hours."),
        ],
        "Money": [
            ("buying two pens at Le 500 each, total cost", "Le 1,000", ["Le 750", "Le 1,500", "Le 500"], "2 × 500 = Le 1,000."),
            ("paying Le 5,000 for an item costing Le 3,200, the change received", "Le 1,800", ["Le 2,800", "Le 1,200", "Le 800"], "5,000 - 3,200 = Le 1,800."),
            ("cost of 5 oranges at Le 200 each", "Le 1,000", ["Le 800", "Le 500", "Le 1,200"], "5 × 200 = 1,000."),
            ("profit made when buying for Le 2,000 and selling for Le 2,500", "Le 500", ["Le 4,500", "Le 200", "Le 1,000"], "Selling price - Cost price = 2,500 - 2,000 = Le 500."),
        ],
        "Number": [
            ("even numbers", "numbers that can be divided by 2 without a remainder (e.g. 2, 4, 6, 8)", ["odd numbers", "prime numbers only", "negative numbers"], "Even numbers end in 0, 2, 4, 6, or 8."),
            ("odd numbers", "numbers that leave a remainder of 1 when divided by 2 (e.g. 1, 3, 5, 7)", ["even numbers", "multiples of 4", "decimal numbers"], "Odd numbers end in 1, 3, 5, 7, or 9."),
            ("evaluating 12 × 11", "132", ["121", "144", "122"], "12 × 11 = 132."),
            ("evaluating 144 ÷ 12", "12", ["14", "10", "11"], "12 × 12 = 144."),
            ("evaluating 75 + 48", "123", ["113", "125", "133"], "75 + 48 = 123."),
            ("evaluating 100 - 37", "63", ["73", "53", "67"], "100 - 37 = 63."),
        ],
        "Patterns": [
            ("the next number in the pattern: 2, 4, 6, 8, ___", "10", ["9", "12", "11"], "Rule: add 2 each time. 8 + 2 = 10."),
            ("the next number in the pattern: 5, 10, 15, 20, ___", "25", ["30", "22", "24"], "Rule: add 5 each time. 20 + 5 = 25."),
            ("the next number in the pattern: 1, 4, 9, 16, ___", "25", ["20", "24", "36"], "Square numbers: 1², 2², 3², 4², 5² = 25."),
            ("the next number in the pattern: 100, 90, 80, 70, ___", "60", ["50", "65", "75"], "Rule: subtract 10 each time. 70 - 10 = 60."),
        ],
        "Place Value": [
            ("the place value of 7 in the number 3,745", "Hundreds (700)", ["Tens", "Thousands", "Units"], "In 3,745: 3 is Thousands, 7 is Hundreds, 4 is Tens, 5 is Units."),
            ("the place value of 4 in the number 42,150", "Ten Thousands (40,000)", ["Thousands", "Hundreds", "Millions"], "4 is in the Ten Thousands place."),
            ("writing 'five thousand and twenty-three' in numerals", "5,023", ["5,230", "50,023", "523"], "5 thousands, 0 hundreds, 2 tens, 3 units = 5,023."),
            ("the largest 3-digit number", "999", ["1,000", "900", "990"], "999 is the largest number before 1,000."),
            ("the smallest 4-digit number", "1,000", ["9,999", "1,001", "1,111"], "1,000 is the first 4-digit number."),
        ],
        "Shapes": [
            ("a shape with 3 straight sides and 3 angles", "a triangle", ["a square", "a circle", "a rectangle"], "Triangles have 3 sides."),
            ("a shape with 4 equal sides and 4 right angles", "a square", ["a rectangle", "a rhombus", "a triangle"], "Squares have 4 equal sides and 90° corners."),
            ("a shape with 4 sides where opposite sides are equal and all angles are 90°", "a rectangle", ["a square", "a parallelogram", "a trapezoid"], "Rectangles have opposite sides equal and 90° angles."),
            ("a round 2D shape with no straight edges or corners", "a circle", ["an oval only", "a sphere", "a polygon"], "A circle has constant radius from centre."),
            ("number of faces on a cube", "6 faces", ["4 faces", "8 faces", "12 faces"], "A cube has 6 square faces."),
            ("number of corners (vertices) on a cube", "8 vertices", ["6 vertices", "12 vertices", "4 vertices"], "A cube has 8 vertices."),
            ("number of edges on a cube", "12 edges", ["6 edges", "8 edges", "10 edges"], "A cube has 12 edges."),
        ],
    }

    for strand, items in npse_maths.items():
        bank["NPSE"].setdefault("Mathematics", {})[strand] = populate_topic("NPSE", "Mathematics", strand, items)

    return bank


if __name__ == "__main__":
    print("Building Mathematics Question Bank...")
    bank = get_maths_bank()
    out_file = Path("apps/curriculum/data/exam_bank_maths.json")
    out_file.write_text(json.dumps(bank, indent=2), encoding="utf-8")
    
    total = sum(len(qs) for t in bank.values() for s in t.values() for qs in s.values())
    print(f"Successfully generated {total} questions across all Mathematics topics!")
    for tier, subjs in bank.items():
        for subj, strands in subjs.items():
            print(f"  {tier} - {subj}: {len(strands)} strands, each with {len(next(iter(strands.values())))} questions")
