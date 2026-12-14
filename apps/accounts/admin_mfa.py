"""Session-side MFA challenge for the Django admin."""
import time

from django import forms
from django.contrib.auth import get_user_model
from django.shortcuts import redirect, render
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.translation import gettext_lazy as _
from django.views.decorators.cache import never_cache

from . import mfa as mfa_service


class AdminMFAChallengeForm(forms.Form):
    code = forms.CharField(
        label=_('Authentication code'), max_length=20,
        widget=forms.TextInput(attrs={
            'autocomplete': 'one-time-code', 'inputmode': 'numeric', 'autofocus': True,
        }),
    )


@never_cache
def admin_mfa_challenge(request):
    user = request.user
    if not (user.is_authenticated and user.is_staff):
        return redirect('/admin/login/')
    mfa = getattr(user, 'mfa', None)
    if not (mfa and mfa.is_enabled):
        return redirect('/admin/')

    nxt = request.POST.get('next') or request.GET.get('next') or '/admin/'
    if not url_has_allowed_host_and_scheme(nxt, allowed_hosts={request.get_host()}):
        nxt = '/admin/'

    error = None
    if request.method == 'POST':
        form = AdminMFAChallengeForm(request.POST)
        if form.is_valid():
            code = form.cleaned_data['code']
            try:
                ok = mfa_service.verify_code(user, mfa, code)
            except mfa_service.MFALocked:
                ok = False
                error = _('Too many attempts. Please wait and try again.')
            if ok:
                request.session['mfa_verified_at'] = str(time.time())
                return redirect(nxt)
            if error is None:
                error = _('Invalid code. Please try again.')
    else:
        form = AdminMFAChallengeForm()

    return render(request, 'accounts/admin_mfa_challenge.html',
                  {'form': form, 'error': error, 'next': nxt})
