"""{% load al_levels %}{% class_level_choices as levels %} -> [(code, label), ...]"""
from django import template

from apps.accounts.levels import CLASS_LEVEL_CHOICES

register = template.Library()


@register.simple_tag
def class_level_choices():
    return [(code, str(label)) for code, label in CLASS_LEVEL_CHOICES]


@register.simple_tag
def class_level_groups():
    """[(group label, [(code, label), ...]), ...] for <optgroup> pickers."""
    from apps.accounts.levels import CLASS_LEVEL_GROUPS, level_label
    return [(str(group), [(code, level_label(code)) for code in codes])
            for group, codes in CLASS_LEVEL_GROUPS]
