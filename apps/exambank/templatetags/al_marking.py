"""{% load al_marking %}{% can_mark_written user as can_mark %}: whether the
user may open the written-paper marking queue (services/written_marking.py
marker_tier), so the nav link shows only to real markers."""
from django import template

register = template.Library()


@register.simple_tag
def can_mark_written(user) -> bool:
    from ..services.written_marking import marker_tier
    try:
        return marker_tier(user)[0] is not None
    except Exception:   # never break the page shell over a nav link
        return False
