"""/family/ — parents link to their children; students approve or remove them.

Every change goes through the guardian-links API (apps/accounts/views.py
GuardianLinkViewSet); this page only renders the current state.
"""
from django.contrib.auth.decorators import login_required
from django.shortcuts import render

from . import guardians
from .models import GuardianLink


@login_required
def family_page(request):
    user = request.user
    is_guardian = guardians.is_guardian_role(user)
    ctx = {'is_guardian': is_guardian}
    if is_guardian:
        links = list(GuardianLink.objects.filter(guardian=user).select_related('student')
                     .order_by('status', '-created_at'))
        ctx['my_links'] = [{
            'id': str(lnk.pk),
            'status': lnk.status,
            'status_label': lnk.get_status_display(),
            # Until approved the guardian sees only what they typed (masked),
            # never whether -- or which -- account it matched.
            'name': ((lnk.student.get_full_name() or lnk.student.display_identifier)
                     if lnk.status == GuardianLink.STATUS_APPROVED and lnk.student_id else lnk.requested_hint),
            'child_id': str(lnk.student_id) if lnk.status == GuardianLink.STATUS_APPROVED else '',
            'created_at': lnk.created_at,
        } for lnk in links]
    else:
        ctx['guardian_requests'] = list(
            GuardianLink.objects.filter(student=user, status=GuardianLink.STATUS_PENDING)
            .select_related('guardian').order_by('-created_at'))
        ctx['my_guardians'] = list(
            GuardianLink.objects.filter(student=user, status=GuardianLink.STATUS_APPROVED)
            .select_related('guardian').order_by('-approved_at'))
    return render(request, 'accounts/family.html', ctx)
