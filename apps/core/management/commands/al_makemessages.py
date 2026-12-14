"""
al_makemessages — extract {% trans %}/{% blocktrans %} + gettext() strings into
the .po catalogs WITHOUT the GNU gettext binaries.

This host has no xgettext/msguniq/msgmerge and no Babel, so Django's stock
`makemessages` cannot run, and Django's `templatize` helper corrupts every
non-ASCII character on this build. This command instead:

  * scans project templates with targeted regexes for {% trans %} /
    {% translate %} / {% blocktrans %} / {% blocktranslate %} (incl. context,
    plural, trimmed, placeholder -> %(name)s), and
  * scans Python sources with `ast` for gettext/gettext_lazy/pgettext/ngettext/_
    calls with literal arguments,

then merges the union into locale/<lang>/LC_MESSAGES/django.po via polib,
preserving existing translations. `bootstrap_translations` then fills fuzzy
machine translations and compiles the .mo.

Usage:
  python manage.py al_makemessages                      # fr,kri,ar · django domain
  python manage.py al_makemessages --lang fr,ar
  python manage.py al_makemessages --prune              # delete strings no longer found
                                                        # (default: flag them obsolete)
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

import polib
from django.conf import settings
from django.core.management.base import BaseCommand

DEFAULT_LANGS = ["fr", "kri"]

GETTEXT_FUNCS = {
    "gettext", "gettext_lazy", "ugettext", "ugettext_lazy",
    "pgettext", "pgettext_lazy", "npgettext", "npgettext_lazy",
    "ngettext", "ngettext_lazy", "ungettext", "ungettext_lazy", "_",
}

# {% trans "x" %} / {% translate 'x' %}  (optional  context "c"  and/or  as var)
TRANS_RE = re.compile(
    r"""\{%\s*trans(?:late)?\s+
        (?P<q>["'])(?P<msg>(?:\\.|(?!(?P=q)).)*?)(?P=q)
        (?:\s+context\s+(?P<cq>["'])(?P<ctx>(?:\\.|(?!(?P=cq)).)*?)(?P=cq))?
        (?:\s+as\s+\w+)?
        \s*%\}""",
    re.VERBOSE | re.DOTALL,
)

# {{ _("x") }} / {{ _('x')|escapejs }}  (Django's template-variable gettext)
VAR_TRANS_RE = re.compile(
    r"""\{\{\s*_\(\s*(?P<q>["'])(?P<msg>(?:\\.|(?!(?P=q)).)*?)(?P=q)\s*\)""",
    re.DOTALL,
)

# {% blocktrans ...args... %} body [{% plural %} body2] {% endblocktrans %}
BLOCK_RE = re.compile(
    r"\{%\s*blocktrans(?:late)?(?P<args>(?:[^%]|%(?!\}))*?)%\}"
    r"(?P<body>.*?)"
    r"\{%\s*endblocktrans(?:late)?\s*%\}",
    re.DOTALL,
)
BLOCK_CTX_RE = re.compile(r"""context\s+(["'])(?P<ctx>(?:\\.|(?!\1).)*?)\1""")
PLURAL_SPLIT_RE = re.compile(r"\{%\s*plural\s*%\}")
VAR_RE = re.compile(r"\{\{\s*([a-zA-Z_][\w]*)(?:[.|][^}]*)?\s*\}\}")
WS_RE = re.compile(r"\s+")


def _unescape(s: str) -> str:
    return s.replace('\\"', '"').replace("\\'", "'").replace("\\n", "\n")


def _blocktrans_msg(body: str, trimmed: bool) -> str:
    msg = VAR_RE.sub(lambda m: f"%({m.group(1)})s", body)
    msg = msg.replace("{% templatetag openblock %}", "").strip("\n")
    if trimmed:
        msg = WS_RE.sub(" ", msg).strip()
    return msg


def _iter_template_files():
    seen: set[Path] = set()
    roots = [Path(settings.BASE_DIR) / "templates"]
    for tdir in settings.TEMPLATES[0].get("DIRS", []):
        roots.append(Path(tdir))
    roots += list(Path(settings.BASE_DIR).glob("apps/*/templates"))
    roots += list(Path(settings.BASE_DIR).glob("*/templates"))
    for root in roots:
        if not root.exists():
            continue
        for f in sorted(root.rglob("*.html")):
            if f not in seen:
                seen.add(f)
                yield f


def _iter_python_files():
    base = Path(settings.BASE_DIR)
    # .claude: agent worktrees (.claude/worktrees/*) are full repo copies, not source.
    skip = {"venv", "staticfiles", "node_modules", ".git", "__pycache__", "migrations", ".claude"}
    for f in sorted(base.rglob("*.py")):
        if skip & set(f.parts):
            continue
        yield f


class Command(BaseCommand):
    help = "Extract translation strings into .po catalogs without GNU gettext (regex + ast + polib)."

    def add_arguments(self, parser):
        parser.add_argument("--lang", default=",".join(DEFAULT_LANGS))
        parser.add_argument("--prune", action="store_true",
                            help="Delete catalog entries not found this run (default: mark obsolete).")
        parser.add_argument("--no-py", dest="scan_py", action="store_false", default=True,
                            help="Skip scanning Python sources for gettext()/_() calls.")

    def handle(self, *args, **opts):
        langs = [l.strip() for l in opts["lang"].split(",") if l.strip()]
        locale_root = Path(settings.LOCALE_PATHS[0])

        found = self._scan(scan_py=opts["scan_py"])
        self.stdout.write(self.style.SUCCESS(
            f"scanned: {found['n_html']} templates + {found['n_py']} python files -> "
            f"{len(found['singular'])} singular, {len(found['plural'])} plural, "
            f"{len(found['ctx'])} contextual"))
        for lang in langs:
            self._merge(locale_root / lang / "LC_MESSAGES" / "django.po", found, lang, opts["prune"])

    # ── scan ────────────────────────────────────────────────────────────────
    def _scan(self, scan_py: bool):
        singular: dict[str, set] = {}
        plural: dict[tuple, set] = {}
        ctx: dict[tuple, set] = {}
        n_html = n_py = 0

        def add_singular(msg, ctxt, where):
            if not msg:
                return
            if ctxt:
                ctx.setdefault((ctxt, msg), set()).add(where)
            else:
                singular.setdefault(msg, set()).add(where)

        for path in _iter_template_files():
            try:
                src = path.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                continue
            if ("{% trans" not in src and "{%trans" not in src and "{% blocktrans" not in src
                    and "_(" not in src):
                continue
            n_html += 1
            rel = str(path.relative_to(settings.BASE_DIR)).replace("\\", "/")

            for m in TRANS_RE.finditer(src):
                add_singular(_unescape(m.group("msg")), m.group("ctx"), rel)

            for m in VAR_TRANS_RE.finditer(src):
                add_singular(_unescape(m.group("msg")), None, rel)

            for m in BLOCK_RE.finditer(src):
                args = m.group("args") or ""
                trimmed = "trimmed" in args
                cm = BLOCK_CTX_RE.search(args)
                ctxt = cm.group("ctx") if cm else None
                parts = PLURAL_SPLIT_RE.split(m.group("body"))
                sing = _blocktrans_msg(parts[0], trimmed)
                if len(parts) > 1:
                    plur = _blocktrans_msg(parts[1], trimmed)
                    if sing:
                        plural.setdefault((sing, plur), set()).add(rel)
                else:
                    add_singular(sing, ctxt, rel)

        if scan_py:
            for path in _iter_python_files():
                try:
                    src = path.read_text(encoding="utf-8-sig")  # tolerate a UTF-8 BOM
                except (OSError, UnicodeDecodeError):
                    continue
                if "gettext" not in src and "pgettext" not in src and "_(" not in src:
                    continue
                try:
                    tree = ast.parse(src)
                except SyntaxError as exc:
                    self.stderr.write(self.style.WARNING(f"ast parse failed for {path.name}: {exc}"))
                    continue
                rel = str(path.relative_to(settings.BASE_DIR)).replace("\\", "/")
                hit = False
                for node in ast.walk(tree):
                    if not isinstance(node, ast.Call):
                        continue
                    fn = node.func
                    name = fn.id if isinstance(fn, ast.Name) else (fn.attr if isinstance(fn, ast.Attribute) else None)
                    if name not in GETTEXT_FUNCS:
                        continue
                    strargs = [a.value for a in node.args
                               if isinstance(a, ast.Constant) and isinstance(a.value, str)]
                    if not strargs:
                        continue
                    hit = True
                    if name.startswith(("ngettext", "ungettext", "npgettext")) and len(strargs) >= 2:
                        if name.startswith("npgettext") and len(strargs) >= 3:
                            plural.setdefault((strargs[1], strargs[2]), set()).add(rel)
                        else:
                            plural.setdefault((strargs[0], strargs[1]), set()).add(rel)
                    elif name.startswith(("pgettext",)) and len(strargs) >= 2:
                        ctx.setdefault((strargs[0], strargs[1]), set()).add(rel)
                    else:
                        singular.setdefault(strargs[0], set()).add(rel)
                if hit:
                    n_py += 1

        return {"singular": singular, "plural": plural, "ctx": ctx, "n_html": n_html, "n_py": n_py}

    # ── merge ──────────────────────────────────────────────────────────────
    def _merge(self, po_path: Path, found: dict, lang: str, prune: bool):
        po_path.parent.mkdir(parents=True, exist_ok=True)
        po = polib.pofile(str(po_path)) if po_path.exists() else polib.POFile()
        if not po.metadata:
            po.metadata = {
                "Project-Id-Version": "PassMark Online",
                "MIME-Version": "1.0",
                "Content-Type": "text/plain; charset=UTF-8",
                "Content-Transfer-Encoding": "8bit",
                "Language": lang,
            }

        by_key = {(e.msgctxt or None, e.msgid, e.msgid_plural or None): e for e in po}
        live = set()
        added = 0

        def occ(files):
            return [(f, "") for f in sorted(files)]

        for msg, files in found["singular"].items():
            key = (None, msg, None)
            live.add(key)
            e = by_key.get(key)
            if e:
                e.occurrences, e.obsolete = occ(files), False
            else:
                po.append(polib.POEntry(msgid=msg, msgstr="", occurrences=occ(files)))
                added += 1

        for (m1, m2), files in found["plural"].items():
            key = (None, m1, m2)
            live.add(key)
            e = by_key.get(key)
            if e:
                e.occurrences, e.obsolete = occ(files), False
            else:
                po.append(polib.POEntry(msgid=m1, msgid_plural=m2,
                                        msgstr_plural={0: "", 1: ""}, occurrences=occ(files)))
                added += 1

        for (ctxt, msg), files in found["ctx"].items():
            key = (ctxt, msg, None)
            live.add(key)
            e = by_key.get(key)
            if e:
                e.occurrences, e.obsolete = occ(files), False
            else:
                po.append(polib.POEntry(msgctxt=ctxt, msgid=msg, msgstr="", occurrences=occ(files)))
                added += 1

        removed = obsolete = 0
        for key, e in list(by_key.items()):
            if key in live:
                continue
            if prune:
                po.remove(e); removed += 1
            else:
                e.obsolete = True; obsolete += 1

        po.sort()
        po.save(str(po_path))
        active = len([e for e in po if not e.obsolete])
        tail = f"-{removed} pruned" if prune else f"{obsolete} obsolete"
        self.stdout.write(f"  {po_path.relative_to(settings.BASE_DIR)}: +{added} new, {tail}, {active} active")
