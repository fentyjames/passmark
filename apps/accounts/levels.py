"""Student age and class level, and what they unlock.

A student's class level decides which national exam papers (NPSE / BECE /
WASSCE) and which level-restricted quizzes they are offered. The level comes
from, in order:

1. the school's roster -- a ``curriculum.ClassArmStudent`` row with status
   ``enrolled`` (current academic year first); staff set this, so it wins;
2. the class the student chose on their profile (``User.class_level``);
3. an estimate from the date of birth (Sierra Leone: Class 1 at age 6).

College / polytechnic and university are levels too ("tertiary"): they are
only ever set on the profile or by staff, never guessed from age, and sit
above SSS 3, so they may practise every national exam paper.

No level (adults, no DOB) means no restriction, which is also the rule for
every non-student role.
"""
from datetime import date
from typing import Dict, Optional

from django.utils import timezone
from django.utils.translation import gettext_lazy as _

# Codes match curriculum.GradeLevel.code (seed_mbsse_curriculum).
CLASS_LEVEL_CHOICES = [
    ('P1', _('Class 1 (Primary 1)')),
    ('P2', _('Class 2 (Primary 2)')),
    ('P3', _('Class 3 (Primary 3)')),
    ('P4', _('Class 4 (Primary 4)')),
    ('P5', _('Class 5 (Primary 5)')),
    ('P6', _('Class 6 (Primary 6)')),
    ('JSS1', _('JSS 1')),
    ('JSS2', _('JSS 2')),
    ('JSS3', _('JSS 3')),
    ('SSS1', _('SSS 1')),
    ('SSS2', _('SSS 2')),
    ('SSS3', _('SSS 3')),
    ('COLLEGE', _('College / polytechnic')),
    ('UNI', _('University')),
]
# Same codes grouped for <optgroup> pickers: (group label, [codes]).
CLASS_LEVEL_GROUPS = [
    (_('Primary'), ['P1', 'P2', 'P3', 'P4', 'P5', 'P6']),
    (_('Junior secondary'), ['JSS1', 'JSS2', 'JSS3']),
    (_('Senior secondary'), ['SSS1', 'SSS2', 'SSS3']),
    (_('College & university'), ['COLLEGE', 'UNI']),
]
TERTIARY_LEVELS = ('COLLEGE', 'UNI')
# The age estimate only covers school classes (Class 1 .. SSS 3).
SCHOOL_LEVELS = [c for c, _label in CLASS_LEVEL_CHOICES if c not in TERTIARY_LEVELS]
CLASS_LEVELS = [c for c, _label in CLASS_LEVEL_CHOICES]
RANK = {c: i for i, c in enumerate(CLASS_LEVELS)}

# The national exam each stage sits, and the ones below it (allowed for revision).
EXAM_FOR_STAGE = {'primary': 'NPSE', 'jss': 'BECE', 'sss': 'WASSCE', 'tertiary': 'WASSCE'}
ALLOWED_EXAMS = {
    'primary': ('NPSE', 'CUSTOM'),
    'jss': ('BECE', 'NPSE', 'CUSTOM'),
    'sss': ('WASSCE', 'JAMB', 'NECO', 'BECE', 'NPSE', 'CUSTOM'),
    'tertiary': ('WASSCE', 'JAMB', 'NECO', 'BECE', 'NPSE', 'CUSTOM'),
}
ALL_EXAMS = ('WASSCE', 'BECE', 'NPSE', 'JAMB', 'NECO', 'CUSTOM')

MIN_AGE, MAX_AGE = 3, 100
RESTRICTED_ROLES = ('student', 'guest')

SOURCE_SCHOOL, SOURCE_PROFILE, SOURCE_AGE = 'school', 'profile', 'age'


def level_label(code: str) -> str:
    return str(dict(CLASS_LEVEL_CHOICES).get(code, code or ''))


def stage(code: str) -> str:
    if not code:
        return ''
    if code in TERTIARY_LEVELS:
        return 'tertiary'
    if code.startswith('P'):
        return 'primary'
    return 'jss' if code.startswith('JSS') else 'sss'


def age_on(dob: Optional[date], today: Optional[date] = None) -> Optional[int]:
    if not dob:
        return None
    today = today or timezone.localdate()
    return today.year - dob.year - ((today.month, today.day) < (dob.month, dob.day))


def level_for_age(age: Optional[int]) -> str:
    """Usual class for an age; '' for adults or unknown."""
    if age is None or age >= 18:
        return ''
    return SCHOOL_LEVELS[max(0, min(age - 6, len(SCHOOL_LEVELS) - 1))]


def school_levels(user_ids) -> Dict:
    """School roster override hook (empty in online-first PassMark mode; profile class_level applies)."""
    return {}


def school_level(user) -> str:
    return school_levels([user.pk]).get(user.pk, '')


def effective_level(user, school_code: Optional[str] = None) -> Dict:
    """{'code', 'label', 'source', 'age', 'restricted'} for this user.
    Pass ``school_code`` (from ``school_levels``) to skip the roster query."""
    age = age_on(getattr(user, 'date_of_birth', None))
    code, source = '', ''
    if school_code is None and getattr(user, 'pk', None):
        school_code = school_level(user)
    if school_code:
        code, source = school_code, SOURCE_SCHOOL
    if not code and getattr(user, 'class_level', '') in RANK:
        code, source = user.class_level, SOURCE_PROFILE
    if not code:
        code = level_for_age(age)
        source = SOURCE_AGE if code else ''
    restricted = bool(code) and getattr(user, 'role', '') in RESTRICTED_ROLES
    return {'code': code, 'label': level_label(code), 'source': source, 'age': age,
            'restricted': restricted}


def allowed_exam_types(user, level: Optional[Dict] = None):
    level = level or effective_level(user)
    if not level['restricted']:
        return ALL_EXAMS
    return ALLOWED_EXAMS[stage(level['code'])]


def default_exam_type(user, level: Optional[Dict] = None) -> str:
    level = level or effective_level(user)
    return EXAM_FOR_STAGE.get(stage(level['code']), 'WASSCE')


def level_range_q(user, level: Optional[Dict] = None, prefix: str = ''):
    """Q over rows with ``<prefix>min_level`` / ``<prefix>max_level`` (blank =
    open) that match the user's level; None = no restriction."""
    from django.db.models import Q
    level = level or effective_level(user)
    if not level['restricted']:
        return None
    r = RANK[level['code']]
    at_or_below = [c for c in CLASS_LEVELS if RANK[c] <= r]
    at_or_above = [c for c in CLASS_LEVELS if RANK[c] >= r]
    lo, hi = f'{prefix}min_level', f'{prefix}max_level'
    return ((Q(**{lo: ''}) | Q(**{f'{lo}__in': at_or_below}))
            & (Q(**{hi: ''}) | Q(**{f'{hi}__in': at_or_above})))


def quiz_level_q(user, level: Optional[Dict] = None):
    """Q over Quiz rows matching the user's level; None = no restriction."""
    return level_range_q(user, level)


def in_level_range(code: str, lo: str, hi: str) -> bool:
    """Whether level ``code`` lies in [lo, hi]; blank bounds are open and a
    blank (unknown) code is always in range."""
    if not code or code not in RANK:
        return True
    if lo in RANK and RANK[code] < RANK[lo]:
        return False
    if hi in RANK and RANK[code] > RANK[hi]:
        return False
    return True


def level_range_label(lo: str, hi: str) -> str:
    """'For P4 – JSS2' style text for a class range; '' when it is open."""
    from django.utils.translation import gettext
    lo = lo if lo in RANK else ''
    hi = hi if hi in RANK else ''
    if lo and hi:
        if lo == hi:
            return gettext('For %(lo)s') % {'lo': level_label(lo)}
        return gettext('For %(lo)s – %(hi)s') % {'lo': level_label(lo), 'hi': level_label(hi)}
    if lo:
        return gettext('For %(lo)s and up') % {'lo': level_label(lo)}
    if hi:
        return gettext('Up to %(hi)s') % {'hi': level_label(hi)}
    return ''


def course_eligibility(user, course, level: Optional[Dict] = None) -> Dict:
    """{'eligible', 'label', 'your_level'} for ``user`` and a course's class
    range. Only restricted users (student/guest with a known level) can be
    ineligible; ``your_level`` is filled only then. Targeting, not access
    control: it gates self-enrolment, never visibility or lessons."""
    lo, hi = getattr(course, 'min_level', ''), getattr(course, 'max_level', '')
    out = {'eligible': True, 'label': level_range_label(lo, hi), 'your_level': ''}
    if not (lo or hi) or not getattr(user, 'is_authenticated', False):
        return out
    level = level or effective_level(user)
    if level['restricted'] and not in_level_range(level['code'], lo, hi):
        out['eligible'] = False
        out['your_level'] = str(level['label'])
    return out


def mask_identifier(value: str, keep_ratio: float = 0.5, mask_char: str = '*') -> str:
    """Hide the end of an ID number: 'SL1234567' -> 'SL12*****'.

    At least 4 characters (or all of a short value) are masked, at most half
    are shown, so the full number never leaves in a report. Spaces and dashes
    keep their place.
    """
    value = (value or '').strip()
    if not value:
        return ''
    chars = [i for i, ch in enumerate(value) if ch.isalnum()]
    n = len(chars)
    if n == 0:
        return value
    hide = n if n <= 4 else max(4, n - int(n * keep_ratio))
    hidden = set(chars[n - hide:])
    return ''.join(mask_char if i in hidden else ch for i, ch in enumerate(value))
