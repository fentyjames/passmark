"""
al_i18n — helpers for feeding translated strings into client-side code.

Django's ``makemessages`` only extracts string literals from ``{% trans %}`` /
``{% blocktrans %}`` tags and from ``gettext()`` calls in real ``.js`` files. It
does NOT look inside inline ``<script>`` blocks or Alpine ``x-text`` / ``x-data``
expressions in templates, and this host's ``xgettext`` cannot parse JavaScript at
all.

Rather than maintain a hand-written anchor list (see ``static/js/i18n.js`` for the
legacy chrome-only approach), interactive templates keep their string literals in
ordinary ``{% trans "…" as var %}`` tags — which ``makemessages`` extracts
normally — and then hand the already-translated values to their Alpine component
as a JSON object via :func:`i18n_bundle`.

Usage::

    {% load i18n al_i18n %}
    {% trans "Saving…"                as t_saving %}
    {% trans "Message failed to send" as t_failed %}
    {% trans "Retry"                  as t_retry %}

    <div x-data="chatComposer()"
         x-init="i18n = {% i18n_bundle saving=t_saving failed=t_failed retry=t_retry %}">
      <button x-text="i18n.retry"></button>
    </div>

The literals stay visible to the extractor at the ``{% trans %}`` lines; this tag
only packages the rendered results. Never pass raw English literals as kwargs to
``i18n_bundle`` — they would not be extracted and would ship untranslated.
"""
from django.template import Library
from django.utils.html import escape, format_html
from django.utils.safestring import mark_safe

import json

register = Library()


@register.simple_tag
def i18n_bundle(**kwargs):
    """Return the kwargs as a JSON object literal for an Alpine ``x-data`` /
    ``x-init`` expression, HTML-entity-escaped so it is safe inside **any**
    quoted HTML attribute — including when a translated value itself contains a
    ``"`` or ``'`` (common in French / Arabic).

    Usage (double-quoted attribute is fine)::

        x-init="i18n = {% i18n_bundle save=t_save cancel=t_cancel %}; init()"

    The browser decodes the entities before Alpine evaluates the expression, so
    Alpine sees plain JSON. ``</`` is also neutralised so the same output is
    safe inside an inline ``<script>``.
    """
    payload = json.dumps(kwargs, ensure_ascii=False, separators=(',', ':'))
    payload = payload.replace('</', '<\\/')
    return escape(payload)  # escape() returns a safe string — do not mark_safe again


@register.simple_tag
def i18n_script(element_id, **kwargs):
    """Emit a ``<script type="application/json">`` island holding the translated
    kwargs, for components that prefer ``JSON.parse`` over an inline expression::

        {% i18n_script "chat-i18n" saving=t_saving failed=t_failed %}
        <div x-data="chatComposer()"
             x-init="i18n = JSON.parse(document.getElementById('chat-i18n').textContent)">
    """
    payload = json.dumps(kwargs, ensure_ascii=False)
    payload = payload.replace('</', '<\\/')
    return format_html(
        '<script id="{}" type="application/json">{}</script>',
        element_id,
        mark_safe(payload),
    )
