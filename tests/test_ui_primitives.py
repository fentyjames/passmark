"""Slice 2 — button/form primitives live in base.html; guard their shape."""
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
BASE_HTML = (ROOT / "templates" / "base.html").read_text(encoding="utf-8")


def test_al_btn_base_and_variants_defined():
    for cls in (".al-btn", ".al-btn-primary", ".al-btn-secondary",
                ".al-btn-ghost", ".al-btn-danger", ".al-btn-block", ".al-btn-sm"):
        assert re.search(re.escape(cls) + r"\s*[,{]", BASE_HTML), f"{cls} not defined in base.html"


def test_al_btn_primary_follows_theme_and_danger_stays_literal():
    # Primary fills like a selected .al-seg segment (theme accent); danger is semantic.
    m_p = re.search(r"\.al-btn-primary\s*\{([^}]*)\}", BASE_HTML)
    m_d = re.search(r"\.al-btn-danger\s*\{([^}]*)\}", BASE_HTML)
    m_s = re.search(r"\.al-seg > \.al-seg__radio:checked \+ label\s*\{([^}]*)\}", BASE_HTML)
    assert m_p and "var(--t-primary)" in m_p.group(1) and "#1d4ed8" not in m_p.group(1)
    assert m_s and "var(--t-primary)" in m_s.group(1)
    assert m_d and "#b91c1c" in m_d.group(1) and "--t-error" not in m_d.group(1)
    # contrast's primary is a light blue: black text, never white
    assert '[data-theme="contrast"] .al-btn-primary { color: #000; }' in BASE_HTML


def _contrast(a, b):
    def lum(h):
        c = [int(h[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        c = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in c]
        return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]
    hi, lo = sorted((lum(a), lum(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def test_white_text_passes_aa_on_every_non_contrast_theme_primary():
    prims = re.findall(r"--t-primary:\s*(#[0-9a-fA-F]{6})", BASE_HTML)
    assert len(prims) >= 11, prims  # light, dark, contrast, children + 6 presets, elderly
    for hexv in prims:
        if hexv.lower() == "#93c5fd":   # contrast theme -> black text
            assert _contrast(hexv, "#000000") >= 4.5
            continue
        assert _contrast(hexv, "#ffffff") >= 4.5, hexv


def test_al_btn_heights_match_fields_and_segments():
    m = re.search(r"^\s*\.al-btn\s*\{([^}]*)\}", BASE_HTML, re.M)
    sm = re.search(r"^\s*\.al-btn-sm\s*\{([^}]*)\}", BASE_HTML, re.M)
    assert m and "min-height: 40px" in m.group(1)
    assert sm and "min-height: 32px" in sm.group(1)
    assert "padding: 8px 14px; min-height: 40px; }" in BASE_HTML      # .al-seg--md
    assert "padding: 6px 14px; min-height: 32px; }" in BASE_HTML      # .al-seg--text


def test_al_switch_is_shared_and_themed():
    m = re.search(r'\.al-switch\[aria-checked="true"\] \.al-switch__track\s*\{([^}]*)\}', BASE_HTML)
    assert m and "var(--t-primary)" in m.group(1)
    sec = (ROOT / "templates" / "admin_tools" / "security.html").read_text(encoding="utf-8")
    assert ".al-switch__track {" not in sec  # no page-local copy


def test_al_btn_secondary_and_ghost_are_tokenised():
    m_s = re.search(r"\.al-btn-secondary\s*\{([^}]*)\}", BASE_HTML)
    m_g = re.search(r"\.al-btn-ghost\s*\{([^}]*)\}", BASE_HTML)
    assert m_s and "var(--t-" in m_s.group(1)
    assert m_g and "var(--t-" in m_g.group(1)


def test_al_btn_has_no_box_shadow():
    block = re.search(r"\.al-btn\s*\{([^}]*)\}", BASE_HTML)
    assert block and "box-shadow" not in block.group(1)


def test_design_system_documents_al_btn():
    ds = (ROOT / "DESIGN_SYSTEM.md").read_text(encoding="utf-8")
    assert ".al-btn" in ds
    assert "#b91c1c" in ds and "literal" in ds.lower()  # §10 exception rationale (danger)
    assert ".al-switch" in ds and ".al-nav-group" in ds


from django.template.loader import render_to_string  # noqa: E402
from django.test import Client  # noqa: E402

# Form controls in a rendered page, attributes intact ('>' inside a quoted
# Alpine expression must not end the match).
_TAG_RE = r"""<(input|select|textarea)\b((?:"[^"]*"|'[^']*'|[^>"'])*)>"""


def _strip_inline_blocks(html):
    """Drop <style>/<script> bodies so CSS/JS prose is not mistaken for markup."""
    return re.sub(r"<(style|script)\b[^>]*>.*?</\1>", "", html, flags=re.S | re.I)


def test_al_field_classes_defined():
    for cls in (".al-field", ".al-field__label", ".al-field__req",
                ".al-field__control", ".al-field__hint", ".al-field__error"):
        assert re.search(re.escape(cls) + r"\s*[,{:]", BASE_HTML), f"{cls} missing"


def test_field_invalid_and_error_text_are_tokenised():
    inv = re.search(r"\.field-invalid\s*\{([^}]*)\}", BASE_HTML).group(1)
    err = re.search(r"\.form-error-text\s*\{([^}]*)\}", BASE_HTML).group(1)
    assert "var(--t-error)" in inv and "#b91c1c" not in inv
    assert "var(--t-error)" in err and "#b91c1c" not in err
    assert "[data-theme=\"dark\"] .form-error-text" not in BASE_HTML


def test_form_field_partial_wires_label_to_input():
    html = render_to_string("partials/form_field.html", {
        "id": "x-email", "label": "Email address", "type": "email",
        "required": True, "autocomplete": "email", "xmodel": "email",
    })
    assert 'for="x-email"' in html
    assert 'id="x-email"' in html
    assert 'type="email"' in html
    assert "required" in html and 'aria-required="true"' in html
    assert "al-field__req" in html                 # required marker rendered
    assert 'x-model="email"' in html


def test_form_field_partial_optional_parts_absent_by_default():
    html = render_to_string("partials/form_field.html", {"id": "x-name", "label": "Name"})
    assert 'type="text"' in html                   # default type
    assert "aria-required" not in html
    assert "al-field__hint" not in html
    assert "al-field__error" not in html


AUTH_BASE = (ROOT / "templates" / "accounts" / "auth_base.html").read_text(encoding="utf-8")
LOGIN = (ROOT / "templates" / "accounts" / "login.html").read_text(encoding="utf-8")
REGISTER = (ROOT / "templates" / "accounts" / "register.html").read_text(encoding="utf-8")


def test_auth_base_is_off_the_cdn():
    assert "cdn.tailwindcss.com" not in AUTH_BASE
    assert "tailwind.config" not in AUTH_BASE
    assert "/static/css/tailwind.css?v=" in AUTH_BASE


def test_auth_base_has_five_theme_token_blocks():
    for sel in ('[data-theme="dark"]', '[data-theme="contrast"]',
                '[data-theme="children"]', '[data-theme="elderly"]'):
        assert sel in AUTH_BASE and "--t-surface" in AUTH_BASE
    # divergent auth-only green is gone (the Children "emerald" preset shares
    # that hex as its themed accent, so look outside that one block)
    preset = re.search(r'\[data-theme="children"\]\[data-child-preset="emerald"\] \{.*?\}', AUTH_BASE, re.S)
    assert preset, "emerald preset block missing from auth_base.html"
    assert "#047857" not in AUTH_BASE.replace(preset.group(0), "")


@pytest.mark.django_db  # the rendered pass below goes through the real request stack
def test_login_register_use_primitives_and_no_focus_defeat():
    for src in (LOGIN, REGISTER):
        assert "al-field__control" in src or "form_field.html" in src
        assert "al-btn-primary" in src
        assert "focus:outline-none" not in src
        assert "shadow-lg shadow-sky" not in src
    # every input has an id and a matching label for=
    for m in re.finditer(r'<input\b[^>]*\bid="([^"]+)"', LOGIN + REGISTER):
        assert f'for="{m.group(1)}"' in (LOGIN + REGISTER)

    # The static scan above only sees literal <input> tags, so it misses every
    # control that form_field.html renders and the role <select>. Repeat the
    # checks over the real rendered DOM.
    client = Client()
    for url in ("/login/", "/register/"):
        html = client.get(url).content.decode("utf-8")
        markup = _strip_inline_blocks(html)   # CSS/JS text is not a class attribute
        assert "focus:outline-none" not in markup, f"focus defeat still rendered on {url}"
        labelled_by = set(re.findall(r'<label\b[^>]*\bfor="([^"]+)"', markup))
        for tag, attrs in re.findall(_TAG_RE, markup):
            a = dict(re.findall(r'([\w:-]+)\s*=\s*"([^"]*)"', attrs))
            if a.get("type", "").lower() in ("hidden", "checkbox", "radio", "file"):
                continue
            named = a.get("aria-label") or a.get("aria-labelledby") \
                or (a.get("id") and a["id"] in labelled_by)
            assert named, f"unlabelled <{tag}> on {url}: {attrs.strip()[:120]}"


def test_auth_base_duplicated_blocks_match_base_html():
    """auth_base.html is standalone and carries verbatim copies of base.html's
    --t-* token blocks and .al-btn*/.al-field* components. Keep them identical."""
    def block(src, start, end):
        i = src.index(start)
        return src[i:src.index(end, i) + len(end)]

    tok_a, tok_b = ':root, [data-theme="light"] {', '--t-sidebar-bg-workspace:#e8e2d6;'
    assert block(BASE_HTML, tok_a, tok_b) == block(AUTH_BASE, tok_a, tok_b), \
        "auth_base.html --t-* token block has drifted from base.html"

    cmp_a = "/* Button hierarchy — DESIGN_SYSTEM.md §5."
    cmp_b = '.al-field__control[aria-invalid="true"], .al-field__control.field-invalid'
    assert block(BASE_HTML, cmp_a, cmp_b) == block(AUTH_BASE, cmp_a, cmp_b), \
        "auth_base.html .al-btn*/.al-field* copy has drifted from base.html"


SWEEP_A = {
    "templates/quizzes/take.html": ["Submit"],
    "templates/billing/pricing.html": ["Pay"],
    "templates/billing/checkout_status.html": ["Submit Payment Proof"],
}


def test_sweep_a_primary_buttons_have_no_semantic_fill_or_shadow():
    for rel in SWEEP_A:
        src = (ROOT / rel).read_text(encoding="utf-8")
        # the primary action buttons no longer carry green/amber fills or sky shadows
        assert "bg-green/15" not in src, rel
        assert "bg-amber text-white" not in src, rel
        assert "shadow-lg shadow-amber" not in src, rel
        assert "shadow-lg shadow-sky" not in src, rel


def test_dashboard_header_actions_use_btn_hierarchy():
    src = (ROOT / "templates/dashboard/index.html").read_text(encoding="utf-8")
    assert "al-btn-primary" in src and "al-btn-secondary" in src


def test_landing_nav_has_no_second_primary():
    hdr = (ROOT / "templates/partials/public_header.html").read_text(encoding="utf-8")
    # the landing nav's Sign in link is not a second primary next to "Start Free"
    login = hdr[hdr.index('<a href="/login/"'):]
    login = login[:login.index('</a>')]
    assert 'al-btn-primary' not in login and 'btn-primary' not in login


FORM_SWEEP = [
    "templates/dashboard/_dash_auditor.html",
    "templates/billing/pricing.html",
    "templates/billing/my_billing.html",
    "templates/billing/checkout_status.html",
    "templates/quizzes/list.html",
    "templates/quizzes/take.html",
    "templates/teach/quizzes.html",
    "templates/admin_tools/billing.html",
    "templates/admin_tools/billing_gateways.html",
]

_INPUT_RE = re.compile(r"<(input|select|textarea)\b[^>]*>", re.I)


def test_form_sweep_inputs_have_no_focus_outline_none_and_are_labelled():
    problems = []
    for rel in FORM_SWEEP:
        src = (ROOT / rel).read_text(encoding="utf-8")
        for tag in _INPUT_RE.finditer(src):
            frag = tag.group(0)
            t = re.search(r'type="([^"]+)"', frag)
            if t and t.group(1) in ("hidden", "checkbox", "radio", "file", "range"):
                continue
            if "focus:outline-none" in frag or re.search(r'\boutline-none\b', frag):
                problems.append(f"{rel}: focus-defeat on {frag[:70]}")
            has_id = re.search(r'\bid="([^"]+)"', frag)
            has_aria = 'aria-label' in frag or 'aria-labelledby' in frag
            if not has_aria and not (has_id and f'for="{has_id.group(1)}"' in src):
                problems.append(f"{rel}: unlabelled {frag[:70]}")
    assert not problems, "\n".join(problems)
