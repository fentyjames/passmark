"""Core UI scripts are self-hosted: on a LAN server with no internet, a
device that has never been online must still get a working app. With
Alpine on a CDN it got a dead page under a stuck grey overlay."""
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
TEMPLATES = ROOT / "templates"
CDN = re.compile(r'(?:src|href)="https://(?:cdn\.jsdelivr\.net|unpkg\.com|cdnjs\.cloudflare\.com)[^"]*"')


@pytest.mark.parametrize("name", ["base.html", "accounts/auth_base.html"])
def test_page_loads_no_cdn_script_or_style(name):
    assert CDN.findall((TEMPLATES / name).read_text(encoding="utf-8")) == []


def test_no_floating_cdn_versions_anywhere():
    hits = []
    for path in list(TEMPLATES.rglob("*.html")) + list(TEMPLATES.rglob("*.js")) + list((ROOT / "static" / "js").rglob("*.js")):
        if "vendor" in path.parts:
            continue
        for m in re.finditer(r"https://(?:cdn\.jsdelivr\.net|unpkg\.com)/npm/([\w.-]+)(@[^/\"'`]+)?/", path.read_text(encoding="utf-8", errors="ignore")):
            ver = m.group(2) or ""
            if not ver or "x" in ver or not re.fullmatch(r"@\d+\.\d+\.\d+|@\$\{\w+\}", ver):
                hits.append(f"{path.relative_to(ROOT)}: {m.group(0)}")
    assert hits == [], hits


def test_vendored_files_exist():
    # sw.js no longer precaches anything (PassMark Online is online-first).
    for rel in re.findall(r"/static/vendor/[\w./-]+", (TEMPLATES / "base.html").read_text(encoding="utf-8")):
        assert (ROOT / rel.lstrip("/")).is_file(), rel


def test_no_cdn_host_in_any_page_or_script():
    # Includes the lazy-loaded lesson viewers (pdf.js, epub.js, docx-preview,
    # pptx-preview, xlsx, jszip): on a never-online device those lessons
    # failed to render when they came from a CDN.
    host = re.compile(r"https://(?:cdn\.jsdelivr\.net|unpkg\.com|cdnjs\.cloudflare\.com)/")
    hits = []
    for path in list(TEMPLATES.rglob("*.html")) + list(TEMPLATES.rglob("*.js")) + list((ROOT / "static" / "js").rglob("*.js")):
        if "vendor" in path.parts:
            continue
        for n, line in enumerate(path.read_text(encoding="utf-8", errors="ignore").splitlines(), 1):
            if host.search(line):
                hits.append(f"{path.relative_to(ROOT)}:{n}")
    assert hits == [], hits


def test_every_referenced_vendor_file_exists():
    ref = re.compile(r"/static/vendor/([\w.${}/-]+?\.(?:js|css))")
    missing = []
    for path in list(TEMPLATES.rglob("*.html")) + list(TEMPLATES.rglob("*.js")) + list((ROOT / "static" / "js").rglob("*.js")):
        if "vendor" in path.parts:
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        consts = dict(re.findall(r"const (\w+_VER)\s*=\s*'([^']+)'", text))
        for rel in ref.findall(text):
            rel = re.sub(r"\$\{(\w+)\}", lambda m: consts.get(m.group(1), m.group(0)), rel)
            if not (ROOT / "static" / "vendor" / rel).is_file():
                missing.append(f"{path.relative_to(ROOT)}: {rel}")
    assert missing == [], missing
