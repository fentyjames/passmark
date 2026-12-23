"""Icons from the shared sprite + dashboard shortcut tiles.

    {% load al_icons %}
    {% al_icon "teach" %}                      -> 16px icon, aria-hidden
    {% al_icon "warning" "al-i--lg" %}         -> extra classes
    {% quick_links "teach" as links %}{% include "partials/quick_links.html" %}

The sprite (static/icons/al-icons.svg) is one cached file, so an icon costs a
~100-byte <svg><use> in the page and no extra request after the first.
Bump ICON_SPRITE_VERSION when the sprite changes.
"""
from django import template
from django.templatetags.static import static
from django.utils.html import format_html

from apps.core.quick_links import links_for

register = template.Library()

ICON_SPRITE_VERSION = 3


@register.simple_tag
def al_icon_sprite():
    return f"{static('icons/al-icons.svg')}?v={ICON_SPRITE_VERSION}"


@register.simple_tag
def al_icon(name, extra_class=''):
    cls = 'al-i' + (f' {extra_class}' if extra_class else '')
    return format_html(
        '<svg class="{}" width="16" height="16" aria-hidden="true" focusable="false">'
        '<use href="{}#i-{}"></use></svg>', cls, al_icon_sprite(), name)


@register.simple_tag(takes_context=True)
def quick_links(context, name):
    request = context.get('request')
    return links_for(name, getattr(request, 'user', None))
