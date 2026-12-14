"""
Parameterised maths question generators for the exam practice simulator.

Each generator takes a ``random.Random`` and returns one multiple-choice
question in the simulator's shape. Numbers are picked so the answer is exact,
and distractors come from the mistakes students actually make (adding instead
of subtracting, perimeter for area, forgetting to halve ...). The same seed
always produces the same paper, so a paper can be reloaded or shared.
"""
import math
import random
from fractions import Fraction
from pathlib import Path
from typing import Callable, Dict, List


def _num(n) -> str:
    """Format a number with thousands separators, dropping a trailing .0."""
    if isinstance(n, Fraction):
        return _frac(n)
    if isinstance(n, float) and n.is_integer():
        n = int(n)
    if isinstance(n, int):
        return f'{n:,}'
    return f'{n:,.2f}'.rstrip('0').rstrip('.')


def _frac(f: Fraction) -> str:
    return str(f.numerator) if f.denominator == 1 else f'{f.numerator}/{f.denominator}'


def _mc(rng: random.Random, question: str, correct, wrong, explanation: str, strand: str,
        fmt: Callable = _num) -> Dict:
    """Build a 4-option question. Duplicate or missing distractors are topped
    up with nearby values so there is always exactly one correct option."""
    right = fmt(correct)
    seen, options = {right}, [{'text': right, 'is_correct': True}]
    for w in wrong:
        text = fmt(w)
        if text not in seen:
            seen.add(text)
            options.append({'text': text, 'is_correct': False})
    step = 1
    while len(options) < 4:
        for cand in (correct + step, correct - step) if not isinstance(correct, str) else ():
            text = fmt(cand)
            if text not in seen and len(options) < 4:
                seen.add(text)
                options.append({'text': text, 'is_correct': False})
        step += 1
        if step > 50:
            break
    rng.shuffle(options)
    return {'question': question, 'options': options, 'explanation': explanation,
            'strand': strand, 'points': 1.0}


# ── NPSE (Primary 6) ─────────────────────────────────────────

def npse_add_sub(rng):
    a, b = rng.randint(1200, 9800), rng.randint(150, 990)
    if rng.random() < 0.5:
        return _mc(rng, f'What is {_num(a)} + {_num(b)}?', a + b, [a - b, a + b + 100, a + b - 10],
                   f'{_num(a)} + {_num(b)} = {_num(a + b)}.', 'Number')
    return _mc(rng, f'What is {_num(a)} - {_num(b)}?', a - b, [a + b, a - b + 100, a - b - 10],
               f'{_num(a)} - {_num(b)} = {_num(a - b)}.', 'Number')


def npse_multiply(rng):
    a, b = rng.randint(12, 99), rng.randint(3, 19)
    return _mc(rng, f'What is {a} × {b}?', a * b, [a + b, a * (b - 1), a * b + 10],
               f'{a} × {b} = {a * b}.', 'Number')


def npse_divide(rng):
    b, q = rng.randint(3, 12), rng.randint(6, 45)
    a = b * q
    return _mc(rng, f'What is {_num(a)} ÷ {b}?', q, [q + 1, q - 1, a - b],
               f'{b} × {q} = {_num(a)}, so {_num(a)} ÷ {b} = {q}.', 'Number')


def npse_fraction_of(rng):
    den = rng.choice([2, 3, 4, 5, 6, 8, 10])
    num = rng.randint(1, den - 1)
    whole = den * rng.randint(3, 15)
    ans = whole * num // den
    return _mc(rng, f'What is {num}/{den} of {whole}?', ans, [whole // den, whole - ans, ans + num],
               f'{whole} ÷ {den} = {whole // den}, then × {num} = {ans}.', 'Fractions and Percentages')


def npse_change(rng):
    price, qty = rng.choice([150, 200, 250, 300, 350, 450, 500]), rng.randint(2, 6)
    cost = price * qty
    paid = math.ceil(cost / 1000) * 1000 + rng.choice([0, 1000])
    if paid == cost:
        paid += 1000
    return _mc(rng, f'Fatu buys {qty} exercise books at Le {price} each and pays with Le {_num(paid)}. '
                    'How much change does she get?',
               paid - cost, [cost, paid - price, paid + cost],
               f'Cost = {qty} × {price} = Le {_num(cost)}. Change = {_num(paid)} - {_num(cost)} = '
               f'Le {_num(paid - cost)}.', 'Money', fmt=lambda v: f'Le {_num(v)}')


def npse_rectangle(rng):
    l, w = rng.randint(5, 20), rng.randint(2, 12)
    if rng.random() < 0.5:
        return _mc(rng, f'A rectangle is {l} cm long and {w} cm wide. What is its area?', l * w,
                   [2 * (l + w), l + w, l * w * 2], f'Area = length × width = {l} × {w} = {l * w} cm².',
                   'Measurement', fmt=lambda v: f'{_num(v)} cm²')
    return _mc(rng, f'A rectangle is {l} cm long and {w} cm wide. What is its perimeter?', 2 * (l + w),
               [l * w, l + w, 2 * l + w], f'Perimeter = 2 × ({l} + {w}) = {2 * (l + w)} cm.',
               'Measurement', fmt=lambda v: f'{_num(v)} cm')


def npse_sequence(rng):
    start, step = rng.randint(1, 30), rng.randint(2, 12)
    seq = [start + i * step for i in range(5)]
    nxt = start + 5 * step
    return _mc(rng, f'What is the next number: {", ".join(map(str, seq))}, ___?', nxt,
               [nxt + step, nxt - 1, seq[-1] + 1], f'The numbers go up by {step}: {seq[-1]} + {step} = {nxt}.',
               'Patterns')


def npse_time(rng):
    h, m = rng.randint(1, 5), rng.choice([10, 15, 20, 30, 45])
    total = h * 60 + m
    return _mc(rng, f'How many minutes are in {h} hour{"s" if h > 1 else ""} {m} minutes?', total,
               [h * 100 + m, h + m, total + 60], f'{h} × 60 = {h * 60}, plus {m} = {total} minutes.',
               'Measurement')


# ── BECE (JSS 3) ─────────────────────────────────────────────

def bece_linear(rng):
    x = rng.randint(-6, 12)
    a, c = rng.randint(3, 9), rng.randint(1, 2)
    b = rng.choice([i for i in range(-15, 16) if i])
    d = (a - c) * x + b
    lhs = f'{a}y {"+" if b >= 0 else "-"} {abs(b)}'
    rhs = f'{c}y {"+" if d >= 0 else "-"} {abs(d)}' if c != 1 else f'y {"+" if d >= 0 else "-"} {abs(d)}'
    return _mc(rng, f'Solve for y: {lhs} = {rhs}.', x, [-x if x else 1, x + 2, d - b],
               f'Collect terms: ({a} - {c})y = {d} - ({b}), so {a - c}y = {d - b} and y = {x}.',
               'Algebraic Processes', fmt=lambda v: f'y = {v}')


def bece_simple_interest(rng):
    p = rng.choice([20_000, 50_000, 80_000, 100_000, 120_000, 250_000])
    r, t = rng.choice([4, 5, 6, 8, 10, 12, 15]), rng.randint(2, 5)
    i = p * r * t // 100
    return _mc(rng, f'Find the simple interest on Le {_num(p)} for {t} years at {r}% per annum.', i,
               [p * r // 100, p + i, i * 2], f'I = PRT/100 = {_num(p)} × {r} × {t} ÷ 100 = Le {_num(i)}.',
               'Commercial Arithmetic', fmt=lambda v: f'Le {_num(v)}')


def bece_percentage(rng):
    pct = rng.choice([5, 10, 12, 15, 20, 25, 30, 40, 75])
    whole = rng.choice([40, 60, 80, 120, 200, 240, 300, 400, 500, 800])
    ans = Fraction(pct * whole, 100)
    return _mc(rng, f'What is {pct}% of {whole}?', ans, [ans * 10, whole - ans, Fraction(whole, pct)],
               f'{pct}/100 × {whole} = {_frac(ans)}.', 'Number and Numeration')


def bece_ratio(rng):
    a, b = rng.choice([(1, 2), (2, 3), (3, 5), (1, 4), (2, 5), (3, 4), (4, 5)])
    unit = rng.randint(20, 200) * 10
    total = (a + b) * unit
    return _mc(rng, f'Le {_num(total)} is shared between Sia and Brima in the ratio {a} : {b}. '
                    'How much does Brima get?',
               b * unit, [a * unit, total // 2, total // b],
               f'Total parts = {a + b}. One part = {_num(total)} ÷ {a + b} = {_num(unit)}. '
               f'Brima gets {b} × {_num(unit)} = Le {_num(b * unit)}.',
               'Ratio and Proportion', fmt=lambda v: f'Le {_num(v)}')


def bece_hcf_lcm(rng):
    g = rng.choice([2, 3, 4, 5, 6])
    m, n = rng.sample([2, 3, 5, 7], 2)
    a, b = g * m, g * n
    lcm = a * b // math.gcd(a, b)
    if rng.random() < 0.5:
        return _mc(rng, f'Find the HCF of {a} and {b}.', g, [lcm, g * m, 1],
                   f'{a} = {g} × {m} and {b} = {g} × {n}. The highest common factor is {g}.',
                   'Number and Numeration')
    return _mc(rng, f'Find the LCM of {a} and {b}.', lcm, [a * b, g, lcm // g if lcm // g != lcm else lcm * 2],
               f'LCM = {a} × {b} ÷ HCF({g}) = {lcm}.', 'Number and Numeration')


def bece_mean(rng):
    n = rng.randint(4, 6)
    mean = rng.randint(8, 40)
    vals = [mean + rng.randint(-7, 7) for _ in range(n - 1)]
    vals.append(mean * n - sum(vals))
    if vals[-1] <= 0:
        vals[-1], vals[0] = vals[-1] + 10, vals[0] - 10
    rng.shuffle(vals)
    total = sum(vals)
    return _mc(rng, f'Find the mean of {", ".join(map(str, vals))}.', Fraction(total, n),
               [total, Fraction(total, n - 1), sorted(vals)[n // 2]],
               f'Sum = {total}, number of values = {n}. Mean = {total} ÷ {n} = {_frac(Fraction(total, n))}.',
               'Statistics')


def bece_triangle_angle(rng):
    a, b = rng.randint(25, 85), rng.randint(25, 85)
    c = 180 - a - b
    return _mc(rng, f'Two angles of a triangle are {a}° and {b}°. Find the third angle.', c,
               [360 - a - b, a + b, 90 - c if c < 90 else c - 20],
               f'Angles in a triangle add up to 180°: 180 - {a} - {b} = {c}°.', 'Geometry',
               fmt=lambda v: f'{v}°')


def bece_circle(rng):
    r = rng.choice([7, 14, 21, 28, 35])
    if rng.random() < 0.5:
        area = 22 * r * r // 7
        return _mc(rng, f'Find the area of a circle of radius {r} cm. (Take π = 22/7)', area,
                   [44 * r // 7, 22 * r * 2 // 7 * r, 22 * r // 7],
                   f'A = πr² = 22/7 × {r} × {r} = {_num(area)} cm².', 'Mensuration',
                   fmt=lambda v: f'{_num(v)} cm²')
    circ = 44 * r // 7
    return _mc(rng, f'Find the circumference of a circle of radius {r} cm. (Take π = 22/7)', circ,
               [22 * r * r // 7, 22 * r // 7, circ * 2],
               f'C = 2πr = 2 × 22/7 × {r} = {_num(circ)} cm.', 'Mensuration',
               fmt=lambda v: f'{_num(v)} cm')


def bece_substitution(rng):
    x, y = rng.randint(-4, 6), rng.randint(-5, 5)
    a, b = rng.randint(2, 5), rng.randint(2, 6)
    val = a * x * x - b * y
    wrong = [a * x * x + b * y, (a * x) ** 2 - b * y, a * 2 * x - b * y]
    return _mc(rng, f'If x = {x} and y = {y}, evaluate {a}x² - {b}y.', val, wrong,
               f'{a}({x})² - {b}({y}) = {a * x * x} - ({b * y}) = {val}.', 'Algebraic Processes')


# ── WASSCE (SSS 3) ───────────────────────────────────────────

def wassce_quadratic(rng):
    r1, r2 = rng.sample([i for i in range(-9, 10) if i != 0], 2)
    if r1 == -r2:  # x² - k² has symmetric roots; the sign-flip distractors would collapse
        r2 = r2 + 1 if r2 != -1 else 2
    b, c = -(r1 + r2), r1 * r2
    expr = 'x²'
    if b:
        expr += f' {"+" if b > 0 else "-"} {abs(b) if abs(b) != 1 else ""}x'
    expr += f' {"+" if c > 0 else "-"} {abs(c)}'
    lo, hi = sorted((r1, r2))
    return _mc(rng, f'Solve the equation {expr} = 0.', f'x = {lo} or x = {hi}',
               [f'x = {-hi} or x = {-lo}', f'x = {lo} or x = {-hi}', f'x = {-lo} or x = {hi}'],
               f'Factorise: (x {"-" if r1 > 0 else "+"} {abs(r1)})(x {"-" if r2 > 0 else "+"} {abs(r2)}) = 0, '
               f'so x = {r1} or x = {r2}.', 'Algebraic Processes', fmt=str)


def wassce_indices(rng):
    base = rng.choice([2, 3, 5, 10])
    m, n, k = rng.randint(2, 7), rng.randint(2, 6), rng.randint(1, 5)
    e = m + n - k
    wrong_exps = [x for x in dict.fromkeys([m * n - k, m + n + k, m - n - k, e + 1, e - 1]) if x != e][:2]
    return _mc(rng, f'Simplify {base}^{m} × {base}^{n} ÷ {base}^{k}, giving your answer as a power of {base}.',
               f'{base}^{e}', [f'{base}^{x}' for x in wrong_exps] + [f'{base ** 2}^{e}'],
               f'Add the powers when multiplying and subtract when dividing: {m} + {n} - {k} = {e}.',
               'Indices and Logarithms', fmt=str)


_SUB = str.maketrans('0123456789', '₀₁₂₃₄₅₆₇₈₉')


def wassce_log(rng):
    base = rng.choice([2, 3, 5])
    lg = 'log' + str(base).translate(_SUB)
    k = rng.randint(2, 5)
    j = rng.randint(1, 3)
    val = k + j
    return _mc(rng, f'Evaluate {lg}({base ** k}) + {lg}({base ** j}).', val, [k * j, base ** val, val - 1],
               f'{lg}({base ** k}) = {k} and {lg}({base ** j}) = {j}, so the sum is {val}.',
               'Indices and Logarithms')


def wassce_compound(rng):
    p = rng.choice([10_000, 20_000, 40_000, 50_000, 100_000])
    r = rng.choice([5, 10, 20])
    amount = p * (100 + r) ** 2 // 10_000
    simple = p + p * r * 2 // 100
    return _mc(rng, f'Le {_num(p)} is invested at {r}% compound interest per annum. '
                    'What is the amount after 2 years?',
               amount, [simple, amount - p, p * (100 + r) // 100],
               f'A = P(1 + r/100)² = {_num(p)} × {1 + r / 100:g}² = Le {_num(amount)}.',
               'Commercial Arithmetic', fmt=lambda v: f'Le {_num(v)}')


def wassce_ap(rng):
    a, d, n = rng.randint(-5, 15), rng.choice([-4, -3, -2, 2, 3, 4, 5, 6]), rng.randint(8, 25)
    first = [a + i * d for i in range(3)]
    if rng.random() < 0.5:
        t = a + (n - 1) * d
        return _mc(rng, f'Find the {n}th term of the arithmetic progression {", ".join(map(str, first))}, ...',
                   t, [a + n * d, a * n, t + d],
                   f'Tₙ = a + (n - 1)d = {a} + ({n} - 1)({d}) = {t}.', 'Sequences and Series')
    s = n * (2 * a + (n - 1) * d) // 2
    return _mc(rng, f'Find the sum of the first {n} terms of the AP {", ".join(map(str, first))}, ...',
               s, [n * (a + (n - 1) * d), s + d * n, n * (2 * a + n * d) // 2],
               f'Sₙ = n/2 × (2a + (n - 1)d) = {n}/2 × ({2 * a} + {(n - 1) * d}) = {s}.',
               'Sequences and Series')


def wassce_probability(rng):
    red, blue, green = rng.randint(2, 9), rng.randint(2, 9), rng.randint(2, 6)
    total = red + blue + green
    p = Fraction(red, total)
    return _mc(rng, f'A bag contains {red} red, {blue} blue and {green} green balls. One ball is picked at random. '
                    'What is the probability that it is red?',
               p, [Fraction(red, blue + green), Fraction(blue + green, total), Fraction(1, 3)],
               f'P(red) = number of red ÷ total = {red}/{total}'
               + (f' = {_frac(p)}.' if p.denominator != total else '.'),
               'Statistics and Probability')


def wassce_pythagoras(rng):
    a, b, c = rng.choice([(3, 4, 5), (5, 12, 13), (8, 15, 17), (7, 24, 25)])
    k = rng.randint(1, 4)
    a, b, c = a * k, b * k, c * k
    return _mc(rng, f'The two shorter sides of a right-angled triangle are {a} cm and {b} cm. '
                    'Find the length of the hypotenuse.',
               c, [a + b, abs(b - a) if b != a else c + 2, c + k],
               f'c² = {a}² + {b}² = {a * a} + {b * b} = {c * c}, so c = {c} cm.',
               'Geometry and Mensuration', fmt=lambda v: f'{v} cm')


def wassce_simultaneous(rng):
    x, y = rng.randint(-5, 8), rng.randint(-5, 8)
    # b2 < 0 < b1 keeps the determinant non-zero, so there is one solution.
    a1, b1, a2, b2 = rng.randint(1, 4), rng.randint(1, 4), rng.randint(1, 4), -rng.randint(1, 4)
    c1, c2 = a1 * x + b1 * y, a2 * x + b2 * y

    def eq(a, b, c):
        return f'{a if a != 1 else ""}x {"+" if b > 0 else "-"} {abs(b) if abs(b) != 1 else ""}y = {c}'
    return _mc(rng, f'Solve the simultaneous equations: {eq(a1, b1, c1)} and {eq(a2, b2, c2)}.',
               f'x = {x}, y = {y}',
               [f'x = {px}, y = {py}' for px, py in dict.fromkeys(
                   [(y, x), (-x, y), (x, -y), (-x, -y), (x + 1, y), (x, y - 1), (x - 1, y + 1)])
                if (px, py) != (x, y)][:3],
               f'Eliminate one variable and substitute back: x = {x} and y = {y}. '
               f'Check: {a1}({x}) + {b1}({y}) = {c1}.', 'Algebraic Processes', fmt=str)


def wassce_gradient(rng):
    x1, y1 = rng.randint(-5, 5), rng.randint(-5, 5)
    x2 = x1 + rng.choice([1, 2, 3, 4, 5, 6])
    y2 = y1 + rng.randint(-8, 8)
    m = Fraction(y2 - y1, x2 - x1)
    wrong = [Fraction(x2 - x1, y2 - y1) if y2 != y1 else Fraction(1), -m if m else Fraction(1, 2), m + 1]
    return _mc(rng, f'Find the gradient of the line joining ({x1}, {y1}) and ({x2}, {y2}).', m, wrong,
               f'm = (y₂ - y₁) ÷ (x₂ - x₁) = ({y2} - ({y1})) ÷ ({x2} - ({x1})) = {_frac(m)}.',
               'Coordinate Geometry')


def wassce_median(rng):
    n = rng.choice([5, 7, 9])
    vals = [rng.randint(1, 40) for _ in range(n)]
    s = sorted(vals)
    med = s[n // 2]
    return _mc(rng, f'Find the median of {", ".join(map(str, vals))}.', med,
               [vals[n // 2], round(sum(vals) / n), s[n // 2 + 1] if s[n // 2 + 1] != med else med + 1],
               f'Arrange in order: {", ".join(map(str, s))}. The middle value is {med}.',
               'Statistics and Probability')


GENERATORS: Dict[str, List[Callable]] = {
    'NPSE': [npse_add_sub, npse_multiply, npse_divide, npse_fraction_of, npse_change,
             npse_rectangle, npse_sequence, npse_time],
    'BECE': [bece_linear, bece_simple_interest, bece_percentage, bece_ratio, bece_hcf_lcm,
             bece_mean, bece_triangle_angle, bece_circle, bece_substitution],
    'WASSCE': [wassce_quadratic, wassce_indices, wassce_log, wassce_compound, wassce_ap,
               wassce_probability, wassce_pythagoras, wassce_simultaneous, wassce_gradient,
               wassce_median, bece_simple_interest, bece_circle],
}
GENERATORS['JAMB'] = GENERATORS['WASSCE']
GENERATORS['NECO'] = GENERATORS['WASSCE']

# Subjects whose papers can be topped up with generated questions.
GENERATED_SUBJECTS = {
    'Mathematics', 'English Language', 'General Paper',
    'Integrated Science', 'Social Studies',
    'Biology', 'Chemistry', 'Physics', 'Economics', 'Government'
}

_TOPIC_BANKS = None


def _get_topic_banks() -> Dict[str, Dict[str, Dict[str, List[Dict]]]]:
    global _TOPIC_BANKS
    if _TOPIC_BANKS is None:
        p = Path(__file__).resolve().parent.parent / "data" / "exam_topic_banks.json"
        if p.exists():
            try:
                import json
                _TOPIC_BANKS = json.loads(p.read_text(encoding="utf-8"))
                if 'WASSCE' in _TOPIC_BANKS:
                    _TOPIC_BANKS.setdefault('JAMB', _TOPIC_BANKS['WASSCE'])
                    _TOPIC_BANKS.setdefault('NECO', _TOPIC_BANKS['WASSCE'])
            except Exception:
                _TOPIC_BANKS = {}
        else:
            _TOPIC_BANKS = {}
    return _TOPIC_BANKS


def has_generators(tier: str, subject: str = None, topic: str = None) -> bool:
    if not tier:
        return False
    tb = _get_topic_banks().get(tier, {})
    if subject:
        if topic:
            subj_topics = tb.get(subject, {})
            if any(t.lower() == topic.lower() for t in subj_topics):
                return True
            if subject in GENERATED_SUBJECTS and tier in GENERATORS:
                return True
            return False
        return subject in tb or (subject in GENERATED_SUBJECTS and tier in GENERATORS)
    return bool(tb) or (tier in GENERATORS)


def get_generator_topics(tier: str, subject: str) -> List[str]:
    tb = _get_topic_banks().get(tier, {}).get(subject, {})
    return sorted(list(tb.keys()))


def generate(tier: str, rng: random.Random, count: int, subject: str = None, topic: str = None) -> List[Dict]:
    """`count` generated questions.
    If `topic` is given, questions for that topic are generated/sampled without repetition.
    If `subject` is given, questions are balanced across that subject's topics.
    If neither is given, cycles through algorithmic math generators for backward compatibility."""
    if count <= 0:
        return []

    tb = _get_topic_banks().get(tier, {})
    out, seen = [], set()

    # Topic-specific generation
    if subject and topic:
        subj_data = tb.get(subject, {})
        matched_strand = next((s for s in subj_data if s.lower() == topic.lower()), None)
        topic_qs = subj_data.get(matched_strand, []) if matched_strand else []
        if topic_qs:
            indices = list(range(len(topic_qs)))
            rng.shuffle(indices)
            for idx in indices:
                if len(out) >= count:
                    break
                raw = topic_qs[idx]
                q_text = raw["q"]
                if q_text in seen:
                    continue
                seen.add(q_text)
                options = [{"text": raw["a"], "is_correct": True}] + [
                    {"text": w, "is_correct": False} for w in raw["w"]
                ]
                rng.shuffle(options)
                out.append({
                    "question": q_text,
                    "options": options,
                    "explanation": raw["e"],
                    "strand": raw.get("s", matched_strand or topic),
                    "points": 1.0,
                    "source": "generated",
                })

        # Top up with algorithmic generators matching topic if needed and subject is Mathematics
        if len(out) < count and subject == "Mathematics" and tier in GENERATORS:
            gens = GENERATORS[tier]
            attempts = 0
            while len(out) < count and attempts < 100:
                gen = rng.choice(gens)
                attempts += 1
                q = gen(rng)
                if q["strand"].lower() == topic.lower() and q["question"] not in seen:
                    seen.add(q["question"])
                    q["source"] = "generated"
                    out.append(q)

        return out[:count]

    # Subject-specific generation across all its topics
    if subject and subject in tb:
        subj_data = tb[subject]
        strands = list(subj_data.keys())
        rng.shuffle(strands)
        strand_pools = {s: list(subj_data[s]) for s in strands}
        for s in strands:
            rng.shuffle(strand_pools[s])

        strand_idx = 0
        attempts = 0
        while len(out) < count and attempts < count * 8 and strands:
            s = strands[strand_idx % len(strands)]
            strand_idx += 1
            attempts += 1
            pool_for_s = strand_pools.get(s, [])
            if not pool_for_s:
                continue
            raw = pool_for_s.pop(0)
            q_text = raw["q"]
            if q_text in seen:
                continue
            seen.add(q_text)
            options = [{"text": raw["a"], "is_correct": True}] + [
                {"text": w, "is_correct": False} for w in raw["w"]
            ]
            rng.shuffle(options)
            out.append({
                "question": q_text,
                "options": options,
                "explanation": raw["e"],
                "strand": raw.get("s", s),
                "points": 1.0,
                "source": "generated",
            })

        # Also top up from algorithmic generators if Mathematics
        if len(out) < count and subject == "Mathematics" and tier in GENERATORS:
            gens = GENERATORS[tier]
            order = []
            while len(out) < count and attempts < count * 12:
                if not order:
                    order = gens[:]
                    rng.shuffle(order)
                q = order.pop()(rng)
                attempts += 1
                if q["question"] in seen:
                    continue
                seen.add(q["question"])
                q["source"] = "generated"
                out.append(q)

        return out[:count]

    # Fallback to cycling tier's callable generators (original math generator behavior)
    gens = list(GENERATORS.get(tier, []))
    if not gens:
        return []
    order = []
    attempts = 0
    while len(out) < count and attempts < count * 6:
        if not order:
            order = gens[:]
            rng.shuffle(order)
        q = order.pop()(rng)
        attempts += 1
        if q["question"] in seen:
            continue
        seen.add(q["question"])
        q["source"] = "generated"
        out.append(q)
    return out
