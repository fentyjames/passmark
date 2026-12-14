"""PassMark Online CBT Practice & Mock Simulator Service (self-contained in apps.exambank)."""
import logging
import json
import random
from pathlib import Path
from typing import Any, Dict, List, Optional

from django.db.models import Q
from django.utils.text import slugify

from .generators import _get_topic_banks, generate, has_generators

logger = logging.getLogger(__name__)

WAEC_GRADING_SCALE = [
    (75.0, "A1", "Excellent", "bg-emerald-100 text-emerald-800 border-emerald-300"),
    (70.0, "B2", "Very Good", "bg-emerald-50 text-emerald-700 border-emerald-200"),
    (65.0, "B3", "Good", "bg-blue-100 text-blue-800 border-blue-300"),
    (60.0, "C4", "Credit", "bg-blue-50 text-blue-700 border-blue-200"),
    (55.0, "C5", "Credit", "bg-indigo-50 text-indigo-700 border-indigo-200"),
    (50.0, "C6", "Credit", "bg-indigo-100 text-indigo-800 border-indigo-300"),
    (45.0, "D7", "Pass", "bg-amber-50 text-amber-700 border-amber-200"),
    (40.0, "E8", "Pass", "bg-amber-100 text-amber-800 border-amber-300"),
    (0.0, "F9", "Fail", "bg-rose-100 text-rose-800 border-rose-300"),
]


def calculate_waec_grade(percentage: float) -> Dict[str, Any]:
    pct = round(float(percentage), 1)
    for threshold, grade, remark, badge_class in WAEC_GRADING_SCALE:
        if pct >= threshold:
            return {
                "grade": grade,
                "remark": remark,
                "badge_class": badge_class,
                "percentage": pct,
            }
    return {
        "grade": "F9",
        "remark": "Fail",
        "badge_class": "bg-rose-100 text-rose-800 border-rose-300",
        "percentage": pct,
    }


TIERS = ("WASSCE", "BECE", "NPSE", "JAMB", "NECO", "CUSTOM")
SECONDS_PER_QUESTION = {
    "WASSCE": 72,
    "BECE": 60,
    "NPSE": 60,
    "JAMB": 45,
    "NECO": 60,
    "CUSTOM": 60,
}
COUNT_CHOICES = (10, 20, 30, 40, 60)
MAX_COUNT = max(COUNT_CHOICES)

_DATA_FILE = Path(__file__).resolve().parent.parent / "data" / "national_exam_questions.json"


def _load_builtin() -> Dict[str, Dict[str, List[Dict[str, Any]]]]:
    if not _DATA_FILE.exists():
        return {}
    raw = json.loads(_DATA_FILE.read_text(encoding="utf-8"))
    bank: Dict[str, Dict[str, List[Dict[str, Any]]]] = {}
    for tier, subjects in raw.items():
        if tier.startswith("_"):
            continue
        bank[tier] = {}
        for subject, items in subjects.items():
            bank[tier][subject] = [
                {
                    "question": it["q"],
                    "options": [{"text": t, "is_correct": i == it["a"]} for i, t in enumerate(it["o"])],
                    "explanation": it.get("e", ""),
                    "strand": it.get("s", "General"),
                }
                for it in items
            ]
    if "WASSCE" in bank:
        bank.setdefault("JAMB", bank["WASSCE"])
        bank.setdefault("NECO", bank["WASSCE"])
    return bank


BUILTIN_NATIONAL_QUESTIONS = _load_builtin()


def _bank_question_qs(tier: str, user, subject: Optional[str] = None, country: str = ""):
    """Active standalone QuestionBank questions in scope (from apps.quizzes)."""
    if not user or not getattr(user, "is_authenticated", False):
        return None
    from apps.quizzes.models import Question

    scope = Q(bank__created_by=user)
    if getattr(user, "organization_id", None):
        scope |= Q(bank__organization_id=user.organization_id, bank__is_public=True)
    qs = Question.objects.filter(
        scope,
        is_active=True,
        bank__isnull=False,
        quiz__isnull=True,
        question_type__in=[Question.TYPE_MULTIPLE_CHOICE, Question.TYPE_TRUE_FALSE],
    )
    if hasattr(Question._meta.get_field("bank").related_model, "exam_type"):
        qs = qs.filter(Q(bank__exam_type__in=[tier, "CUSTOM", ""]) | Q(bank__title__icontains=tier))
    if country and hasattr(Question._meta.get_field("bank").related_model, "country"):
        qs = qs.filter(bank__country__in=[country.upper(), "WA", ""])
    if subject:
        if hasattr(Question._meta.get_field("bank").related_model, "subject"):
            qs = qs.filter(Q(bank__subject__iexact=subject) | Q(bank__title__icontains=subject))
        else:
            qs = qs.filter(bank__title__icontains=subject)
    return qs


def available_subjects(tier: str, user=None, country: str = "") -> List[str]:
    """Built-in subjects for the tier, plus subjects of the past-question bank
    and of the school question banks in the viewer's scope."""
    subjects = list(BUILTIN_NATIONAL_QUESTIONS.get(tier, {}).keys())
    try:
        from .practice import bank_subjects
        for name in bank_subjects(user, tier, country=country):
            if name and not any(name.lower() == s.lower() for s in subjects):
                subjects.append(name)
    except Exception:
        logger.exception("Could not list exam-bank subjects")
    qs = _bank_question_qs(tier, user, country=country)
    if qs is not None:
        try:
            for name in qs.exclude(bank__subject="").values_list("bank__subject", flat=True).distinct()[:50]:
                if name and not any(name.lower() == s.lower() for s in subjects):
                    subjects.append(name)
        except Exception:
            logger.exception("Could not list school question-bank subjects")
    return subjects


def _db_item(q) -> Optional[Dict[str, Any]]:
    from apps.quizzes.models import Question

    opts = q.options if isinstance(q.options, list) else []
    if q.question_type == Question.TYPE_TRUE_FALSE and len(opts) < 2:
        answer = (q.correct_answer or "").strip().lower()
        if answer not in ("true", "false"):
            return None
        opts = [
            {"text": "True", "is_correct": answer == "true"},
            {"text": "False", "is_correct": answer == "false"},
        ]
    opts = [
        {"text": str(o.get("text", "")).strip(), "is_correct": bool(o.get("is_correct"))}
        for o in opts
        if isinstance(o, dict) and str(o.get("text", "")).strip()
    ]
    if len(opts) < 2 or sum(o["is_correct"] for o in opts) != 1:
        return None
    strand = getattr(q.bank, "topic", "") or "General"
    return {
        "id": str(q.id),
        "question": q.question_text,
        "options": opts,
        "explanation": q.explanation or "",
        "strand": strand,
        "points": float(q.points or 1.0),
        "source": "school",
        "shuffle": q.question_type != Question.TYPE_TRUE_FALSE,
    }


def question_pool_size(tier: str, subject: str, user=None, country: str = "") -> Dict[str, Any]:
    from ..models import ExamQuestion
    from .practice import published_qs

    bank = published_qs(user, tier, subject, country=country)
    past = bank.filter(origin__in=ExamQuestion.AUTHENTIC_ORIGINS).count()
    ai = bank.filter(origin=ExamQuestion.ORIGIN_AI).count()
    school = 0
    qs = _bank_question_qs(tier, user, subject, country=country)
    if qs is not None:
        try:
            school = qs.count()
        except Exception:
            school = 0
    tb = _get_topic_banks().get(tier, {}).get(subject, {})
    tb_count = sum(len(qs_list) for qs_list in tb.values())
    national = len(BUILTIN_NATIONAL_QUESTIONS.get(tier, {}).get(subject, [])) + tb_count
    return {
        "school": school,
        "national": national,
        "generated": has_generators(tier, subject),
        "past": past,
        "ai": ai,
    }


def get_simulator_questions(
    exam_tier: str = "WASSCE",
    subject: str = None,
    count: int = 10,
    seed: Optional[int] = None,
    user=None,
    topic: str = "",
    year: Optional[int] = None,
    difficulty: str = "",
    source: str = "all",
    include_past: bool = True,
    country: str = "",
) -> List[Dict[str, Any]]:
    tier = (exam_tier or "WASSCE").strip().upper()
    if tier not in TIERS:
        tier = "WASSCE"
    count = max(1, min(int(count or 10), MAX_COUNT))
    rng = random.Random(seed if seed is not None else random.randrange(1 << 30))
    tier_bank = BUILTIN_NATIONAL_QUESTIONS.get(tier, {})
    if subject not in tier_bank and not subject:
        subject = next(iter(tier_bank), "Mathematics")

    source = source if source in ("all", "past", "ai") else "all"
    topic = (topic or "").strip()
    country = (country or "").strip().upper()
    only_bank = source != "all" or bool(year)
    pool: List[Dict[str, Any]] = []

    from .practice import bank_items

    pool.extend(
        bank_items(
            user,
            tier,
            subject,
            topic=topic,
            year=year,
            difficulty=difficulty,
            source=source,
            rng=rng,
            exclude_authentic=not include_past,
            country=country,
        )
    )

    qs = None if only_bank else _bank_question_qs(tier, user, subject, country=country)
    if qs is not None and difficulty:
        qs = qs.filter(difficulty=difficulty)
    if qs is not None:
        try:
            from apps.quizzes.models import Question
            ids = list(qs.order_by("id").values_list("id", flat=True)[:1000])
            rng.shuffle(ids)
            rows = Question.objects.filter(id__in=ids[:200]).select_related("bank")
            by_id = {r.id: r for r in rows}
            for qid in ids[:200]:
                item = _db_item(by_id[qid]) if qid in by_id else None
                if item and (not topic or item["strand"].lower() == topic.lower()):
                    pool.append(item)
        except Exception:
            pass

    for idx, item in enumerate([] if (only_bank or difficulty) else tier_bank.get(subject, [])):
        if topic and item["strand"].lower() != topic.lower():
            continue
        pool.append({
            "id": f"nat-{tier.lower()}-{slugify(subject or 'general')}-{idx}",
            "question": item["question"],
            "options": [dict(o) for o in item["options"]],
            "explanation": item["explanation"],
            "strand": item["strand"],
            "points": 1.0,
            "source": "national",
        })

    rng.shuffle(pool)
    results = pool[:count]

    if len(results) < count and has_generators(tier, subject, topic=topic) and not (only_bank or difficulty):
        seen = {q["question"] for q in results}
        needed = count - len(results)
        for i, item in enumerate(generate(tier, rng, needed * 2, subject=subject, topic=topic)):
            if len(results) >= count:
                break
            if item["question"] in seen:
                continue
            seen.add(item["question"])
            item["id"] = f"gen-{tier.lower()}-{slugify(subject or 'general')}-{i}-{rng.randrange(1 << 30):x}"
            results.append(item)
        rng.shuffle(results)

    for q in results:
        if q.pop("shuffle", True):
            rng.shuffle(q["options"])
        q.setdefault("source", "national")
    return results
