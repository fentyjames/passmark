"""Alpine 3 calls a component's init() by itself. An x-init that calls
init() again ran every such component twice: listeners registered twice
and each page's data fetched twice (40 duplicate API requests across 14
pages, measured), plus a flaky "Preview unavailable" in the media viewer.
Set i18n etc. in x-data instead: x-data="Object.assign(fn(), { i18n: ... })"."""
import re
from pathlib import Path

TEMPLATES = Path(__file__).resolve().parent.parent / "templates"


def test_no_x_init_calls_init():
    hits = []
    for path in TEMPLATES.rglob("*.html"):
        for m in re.finditer(r'x-init="([^"]*)"', path.read_text(encoding="utf-8")):
            if re.search(r"(?<![\w.$])init\(", m.group(1)):
                hits.append(f"{path.relative_to(TEMPLATES)}: {m.group(0)[:90]}")
    assert hits == [], hits
