"""Shortcut tiles shown on PassMark Online dashboards and profile ("quick links")."""
from django.utils.translation import gettext_lazy as _

STAFF = ('teacher', 'admin', 'superadmin')
REVIEWERS = ('exam_reviewer', 'admin', 'superadmin')
ADMINS = ('admin', 'superadmin')
VOUCHER_STAFF = ('sales', 'admin', 'superadmin')
OVERSIGHT = ('admin', 'superadmin', 'auditor')
EVERYONE = ('student', 'parent', 'guardian', 'teacher', 'exam_reviewer', 'sales', 'admin', 'superadmin', 'auditor', 'guest')

QUICK_LINKS = {
    'teach': [
        {'href': '/teach/quizzes/', 'icon': 'grading', 'label': _('Quiz authoring & grading'), 'roles': STAFF},
        {'href': '/exams/reports/', 'icon': 'report', 'label': _('Class & cohort reports'), 'roles': STAFF},
        {'href': '/admin-tools/exam-bank/', 'icon': 'bank', 'label': _('Exam question bank'),
         'roles': REVIEWERS + ('teacher',), 'perm': 'exambank.manage_exambank', 'perm_roles': ('teacher',)},
        {'href': '/quizzes/', 'icon': 'target', 'label': _('Exam quizzes hub'), 'roles': STAFF},
        {'href': '/exams/practice/', 'icon': 'target', 'label': _('CBT exam hall'), 'roles': STAFF},
    ],
    'student': [
        {'href': '/exams/practice/', 'icon': 'target', 'label': _('CBT exam practice'), 'roles': EVERYONE},
        {'href': '/quizzes/', 'icon': 'grading', 'label': _('Exam quizzes'), 'roles': EVERYONE},
        {'href': '/reports/', 'icon': 'chart', 'label': _('Performance & reports'), 'roles': EVERYONE},
        {'href': '/pricing/', 'icon': 'wallet', 'label': _('Plans & pricing'), 'roles': EVERYONE},
        {'href': '/billing/', 'icon': 'key', 'label': _('Subscriptions & redeem code'), 'roles': EVERYONE},
        {'href': '/notifications/', 'icon': 'bell', 'label': _('Notifications'), 'roles': EVERYONE},
        {'href': '/family/', 'icon': 'users', 'label': _('Parents & guardians'), 'roles': ('student',)},
        {'href': '/install/', 'icon': 'devices', 'label': _('Install the app'), 'roles': EVERYONE},
    ],
    'parent': [
        {'href': '/family/', 'icon': 'users', 'label': _('My children'), 'roles': ('parent', 'guardian')},
        {'href': '/reports/', 'icon': 'chart', 'label': _('Performance & reports'), 'roles': ('parent', 'guardian')},
        {'href': '/pricing/', 'icon': 'wallet', 'label': _('Plans & pricing'), 'roles': ('parent', 'guardian')},
        {'href': '/billing/', 'icon': 'key', 'label': _('Subscriptions & codes'), 'roles': ('parent', 'guardian')},
        {'href': '/notifications/', 'icon': 'bell', 'label': _('Notifications'), 'roles': ('parent', 'guardian')},
        {'href': '/install/', 'icon': 'devices', 'label': _('Install the app'), 'roles': ('parent', 'guardian')},
    ],
    'admin': [
        {'href': '/admin-tools/exam-bank/', 'icon': 'bank', 'label': _('Exam question bank'), 'roles': ADMINS},
        {'href': '/admin-tools/exam-settings/', 'icon': 'settings', 'label': _('Exam settings & mocks'), 'roles': ADMINS},
        {'href': '/admin-tools/exam-access-codes/', 'icon': 'key', 'label': _('Subscription & voucher codes'), 'roles': VOUCHER_STAFF},
        {'href': '/admin-tools/exam-results/', 'icon': 'report', 'label': _('Platform exam results'), 'roles': ADMINS},
        {'href': '/admin-tools/billing/', 'icon': 'wallet', 'label': _('Billing & manual verification'), 'roles': ADMINS},
        {'href': '/admin-tools/billing/gateways/', 'icon': 'shield', 'label': _('Payment gateways'), 'roles': ('superadmin',)},
        {'href': '/exams/reports/', 'icon': 'report', 'label': _('Cohort exam reports'), 'roles': ADMINS},
        {'href': '/admin-tools/users/', 'icon': 'users', 'label': _('Users'), 'roles': ADMINS},
        {'href': '/admin-tools/institutions/', 'icon': 'building', 'label': _('Institutions & organizations'), 'roles': ('superadmin',)},
        {'href': '/admin-tools/institution/', 'icon': 'building', 'label': _('Institution dashboard'), 'roles': ADMINS},
        {'href': '/admin-tools/sessions/', 'icon': 'devices', 'label': _('Sessions & devices'), 'roles': OVERSIGHT},
        {'href': '/audit/', 'icon': 'audit', 'label': _('Audit log'), 'roles': OVERSIGHT},
        {'href': '/admin-tools/sms/', 'icon': 'sms', 'label': _('SMS delivery'), 'roles': ('superadmin',)},
        {'href': '/admin-tools/hero-images/', 'icon': 'settings', 'label': _('Homepage pictures'), 'roles': ADMINS, 'platform_only': True},
        {'href': '/admin-tools/security/', 'icon': 'shield', 'label': _('Security settings'), 'roles': ('superadmin',)},
        {'href': '/admin-tools/system-config/', 'icon': 'admin', 'label': _('System configuration'), 'roles': ('superadmin',)},
    ],
    'account': [
        {'href': '/exams/practice/', 'icon': 'target', 'label': _('CBT exam practice'), 'roles': EVERYONE},
        {'href': '/quizzes/', 'icon': 'grading', 'label': _('Exam quizzes'), 'roles': EVERYONE},
        {'href': '/reports/', 'icon': 'chart', 'label': _('My performance & reports'), 'roles': EVERYONE},
        {'href': '/billing/', 'icon': 'wallet', 'label': _('My subscriptions & receipts'), 'roles': EVERYONE},
        {'href': '/pricing/', 'icon': 'key', 'label': _('Upgrade plan or redeem code'), 'roles': EVERYONE},
        {'href': '/settings/', 'icon': 'settings', 'label': _('Display & accessibility'), 'roles': EVERYONE},
        {'href': '/settings/#sessions', 'icon': 'devices', 'label': _('Sign-in sessions'), 'roles': EVERYONE},
        {'href': '/notifications/', 'icon': 'bell', 'label': _('Notifications'), 'roles': EVERYONE},
        {'href': '/teach/quizzes/', 'icon': 'teach', 'label': _('Quiz authoring console'), 'roles': STAFF},
        {'href': '/admin-tools/exam-access-codes/', 'icon': 'key', 'label': _('Voucher generator & POS sales'), 'roles': VOUCHER_STAFF},
    ],
}


def links_for(name, user=None):
    """Return the links of set ``name`` this user may open."""
    known = bool(user is not None and getattr(user, 'is_authenticated', False))
    role = getattr(user, 'role', '') if known else ''
    out = []
    for link in QUICK_LINKS.get(name, []):
        if known:
            if role not in link['roles']:
                continue
            if link.get('platform_only') and getattr(user, 'organization_id', None) and not (
                getattr(user, 'is_superuser', False) or role == 'superadmin'
            ):
                continue
            if link.get('perm') and role in link.get('perm_roles', ()) and not user.has_perm(link['perm']):
                continue
        out.append({
            'href': link['href'],
            'icon': link['icon'],
            'label': str(link['label']),
            'roles': ' '.join(link['roles']),
            'gated': not known,
        })
    return out
