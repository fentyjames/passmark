"""`{% print_brand %}`: the PassMark logo + institution logo header for
printed pages (receipts, reports, lesson plans, class cards).

    {% load al_print %}
    {% print_brand %}                       print-only, viewer's institution
    {% print_brand screen=True %}           also shown on screen
    {% print_brand institution=False %}     PassMark only (platform documents)
    {% print_brand org=some_org %}          a specific institution
    {% print_brand as_template=True %}      inside <template id="al-print-brand">
                                            for documents built in JS (print iframes)

URLs are absolute so they also load inside a print iframe. Same sources as
the PDFs (apps/core/pdf_branding.py): the configured platform logo else the
built-in "A" mark; `Organization.logo` when its file exists.
"""
from django import template
from django.templatetags.static import static

register = template.Library()


def _abs(request, url):
    if not url:
        return ''
    try:
        return request.build_absolute_uri(url) if request is not None else url
    except Exception:
        return url


@register.inclusion_tag('partials/print_brand.html', takes_context=True)
def print_brand(context, org=None, institution=True, screen=False, as_template=False):
    from apps.core.pdf_branding import institution_logo_path

    request = context.get('request')
    if org is None and institution and request is not None:
        user = getattr(request, 'user', None)
        if user is not None and getattr(user, 'is_authenticated', False):
            org = getattr(user, 'organization', None)
    if not institution:
        org = None

    inst_logo = ''
    if org is not None and institution_logo_path(org):
        try:
            inst_logo = org.logo.url
        except Exception:
            inst_logo = ''
    from apps.core.branding import logo_url
    return {
        'passmark_logo': _abs(request, logo_url() or static('icons/icon-512.png')),
        'institution_logo': _abs(request, inst_logo),
        'institution_name': getattr(org, 'name', '') if org is not None else '',
        'screen': screen,
        'as_template': as_template,
    }
