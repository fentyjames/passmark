"""DESIGN_SYSTEM.md must document the Slice 1 additions."""
from pathlib import Path

DOC = (Path(__file__).resolve().parent.parent / "DESIGN_SYSTEM.md").read_text(encoding="utf-8")


def test_slice1_anchors_and_keywords_present():
    required = [
        "--t-success-bg", "--t-warning-bg", "--t-error-bg",
        "--t-scrim", "--r-control", "--r-card",
        "## 2.7", "Token vocabulary map",
        "nav-active", "aria-current",
        "page_header.html", "al-page-head",
        "## 14", "data-workspace", "--t-sidebar-bg-workspace",
    ]
    missing = [s for s in required if s not in DOC]
    assert not missing, f"DESIGN_SYSTEM.md missing: {missing}"


def test_design_system_has_al_btn_and_field_and_literal_exception():
    ds = (Path(__file__).resolve().parent.parent / "DESIGN_SYSTEM.md").read_text(encoding="utf-8")
    assert ".al-btn .al-btn-primary" in ds
    assert ".al-field" in ds and "form_field.html" in ds
    assert "literal `#b91c1c`" in ds  # §10 sanctioned-exception row (danger)


def test_design_system_documents_avatars():
    ds = (Path(__file__).resolve().parent.parent / "DESIGN_SYSTEM.md").read_text(encoding="utf-8")
    assert ".al-avatar" in ds
    assert "AlAvatar.colorFor" in ds
    assert ".al-avatar--online" in ds
    assert ".al-avatar-group" in ds


def test_design_system_documents_current_font_size_mechanism():
    """The old 4-step `html[data-fontsize]` scaling mechanism was replaced by
    an 8-step, px-based `--al-font-size` custom property (accessibility &
    display preferences slice) — the doc must describe the live mechanism and
    must not still claim the retired one is current."""
    assert "html[data-fontsize]" not in DOC
    assert "--al-font-size" in DOC
    assert "setFontSize" in DOC


def test_design_system_documents_accessibility_html_attributes():
    for attr in ("data-width", "data-readability", "data-reading-assist", "data-senior"):
        assert attr in DOC, f"DESIGN_SYSTEM.md missing accessibility attribute doc: {attr}"
