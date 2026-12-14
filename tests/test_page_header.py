"""Render tests for partials/page_header.html (UI Slice 1)."""
from django.template.loader import render_to_string


def test_title_only():
    html = render_to_string("partials/page_header.html", {"title": "Analytics"})
    assert html.count("<h1") == 1
    assert "al-page-head__title" in html
    assert "Analytics" in html
    assert "al-page-head__desc" not in html


def test_with_description():
    html = render_to_string(
        "partials/page_header.html",
        {"title": "Certificates", "description": "Your earned certificates."},
    )
    assert "al-page-head__desc" in html
    assert "Your earned certificates." in html


def test_missing_title_is_visible_not_crash():
    # title is required; absent -> renders an empty <h1>, does not raise
    html = render_to_string("partials/page_header.html", {})
    assert "<h1" in html
