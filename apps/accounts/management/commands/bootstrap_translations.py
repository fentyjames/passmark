"""
bootstrap_translations — machine-translate the gettext catalogs with local Ollama.

PassMark ships English source strings marked with {% trans %} (templates) and
gettext() (JS). This command fills the per-language .po catalogs with a first
pass from the local Ollama model, flags every machine translation as **fuzzy**
(so human translators know to review it), and compiles the .po → .mo with polib.

Why polib for everything instead of Django's makemessages/compilemessages:
  * The django.po catalogs are produced by `manage.py makemessages` (xgettext
    parses the {% trans %} tags).
  * The JS catalog (djangojs.po) CANNOT be produced here — the installed GnuWin32
    xgettext (v0.14) is too old to know the JavaScript language. Instead we build
    djangojs.po from static/js/i18n.js, which deliberately lists every JS msgid.
  * compilemessages needs msgfmt, which is unreliable on this host, so we compile
    with polib (pure Python).

Usage:
  python manage.py bootstrap_translations                 # all langs, both domains
  python manage.py bootstrap_translations --lang fr,ar    # only French + Arabic
  python manage.py bootstrap_translations --compile-only   # just .po → .mo
  python manage.py bootstrap_translations --model qwen3.5:latest
"""
import os
import re
import copy
import json
import urllib.request
from pathlib import Path

import polib
from django.conf import settings
from django.core.management.base import BaseCommand

# Languages we can machine-translate (English is the untranslated source).
DEFAULT_LANGS = ["fr", "kri"]
DOMAINS = ["django", "djangojs"]

# Full English names + gettext Plural-Forms expressions for the .po headers.
LANG_META = {
    "fr":  {"name": "French",  "plural": "nplurals=2; plural=(n > 1);"},
    "ar":  {"name": "Arabic",  "plural": ("nplurals=6; plural=(n==0 ? 0 : n==1 ? 1 : n==2 ? 2 : "
                                          "n%100>=3 && n%100<=10 ? 3 : n%100>=11 ? 4 : 5);")},
    "kri": {"name": "Krio (Sierra Leone Creole)", "plural": "nplurals=2; plural=(n != 1);"},
    "en":  {"name": "English", "plural": "nplurals=2; plural=(n != 1);"},
    "xx":  {"name": "Pseudolocale", "plural": "nplurals=2; plural=(n != 1);"},
}

# Pseudolocale character map — keeps ASCII readable while making every glyph
# visibly "not English", so un-wrapped strings stand out on screen.
_PSEUDO_MAP = str.maketrans(
    "aAbBcCdDeEfFgGhHiIjJkKlLnNoOpPrRsStTuUvVwWxXyYzZ",
    "áÁƀɃćĆđĐéÉƒƑǵǴħĦíÍĵĴķĶłŁńŃóÓṕṔŕŔśŚŧŦúÚʋƲẃẂẋẊýÝźŹ",
)


def _pseudo(text):
    """Accent letters and pad ~40% so text-expansion overflow is visible.
    Placeholders (%s, %(name)s, {var}) and HTML tags are left intact."""
    parts = re.split(r"(%\([^)]+\)[sd]|%[sd]|\{[^}]+\}|<[^>]+>)", text)
    mangled = "".join(
        p if (i % 2) else p.translate(_PSEUDO_MAP)
        for i, p in enumerate(parts)
    )
    pad = "·" * max(1, round(len(text) * 0.4))
    return f"[{mangled} {pad}]"

OLLAMA_URL = getattr(settings, "OLLAMA_BASE_URL", os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434"))


class Command(BaseCommand):
    help = "Machine-translate gettext .po catalogs via local Ollama (fuzzy) and compile to .mo."

    def add_arguments(self, parser):
        parser.add_argument("--lang", default=",".join(DEFAULT_LANGS),
                            help="Comma-separated language codes (default: fr,kri,ar).")
        parser.add_argument("--domain", default=",".join(DOMAINS),
                            help="Comma-separated domains: django,djangojs (default: both).")
        parser.add_argument("--model", default=os.environ.get("OLLAMA_DEFAULT_MODEL", "qwen3.5:latest"),
                            help="Ollama model to translate with.")
        parser.add_argument("--compile-only", action="store_true",
                            help="Skip translation; only compile existing .po to .mo.")
        parser.add_argument("--no-compile", action="store_true",
                            help="Translate but do not compile to .mo.")
        parser.add_argument("--force", action="store_true",
                            help="Re-translate entries that already have a translation.")
        parser.add_argument("--pseudo", action="store_true",
                            help="Generate the 'xx' pseudolocale (accented + padded, no Ollama). "
                                 "Overrides --lang. DEBUG-only locale for i18n QA.")

    # ── entry point ──────────────────────────────────────────────────────────
    def handle(self, *args, **opts):
        self.pseudo = opts["pseudo"]
        langs = ["xx"] if self.pseudo else [l.strip() for l in opts["lang"].split(",") if l.strip()]
        domains = [d.strip() for d in opts["domain"].split(",") if d.strip()]
        self.model = opts["model"]
        self.force = opts["force"] or self.pseudo
        locale_root = Path(settings.LOCALE_PATHS[0])

        if "djangojs" in domains and not opts["compile_only"]:
            self._sync_js_catalogs(locale_root, langs)

        if self.pseudo:
            # 'xx' catalogs won't exist yet — seed them from the English source
            # catalogs (django.po / djangojs.po under the first other language).
            self._seed_pseudo_catalogs(locale_root, domains)

        for lang in langs:
            for domain in domains:
                po_path = locale_root / lang / "LC_MESSAGES" / f"{domain}.po"
                if not po_path.exists():
                    self.stderr.write(self.style.WARNING(f"skip (no catalog): {po_path}"))
                    continue
                po = polib.pofile(str(po_path))
                self._set_headers(po, lang)
                if not opts["compile_only"]:
                    self._translate_po(po, lang, po_path)
                if not opts["no_compile"]:
                    self._compile(po, po_path.with_suffix(".mo"))

    def _compile(self, po, mo_path):
        # polib (like msgfmt) drops fuzzy entries from the .mo. Our machine
        # translations are intentionally fuzzy (flagged for human review) but we
        # still want them to DISPLAY now — so compile from a copy with the fuzzy
        # flags stripped, leaving the source .po's fuzzy markers untouched.
        mo_src = copy.deepcopy(po)
        for entry in mo_src:
            if "fuzzy" in entry.flags:
                entry.flags.remove("fuzzy")
        mo_src.save_as_mofile(str(mo_path))
        self.stdout.write(self.style.SUCCESS(f"compiled {mo_path}"))

    # ── djangojs catalog is built from static/js/i18n.js (xgettext can't do JS) ─
    def _sync_js_catalogs(self, locale_root, langs):
        anchors = Path(settings.BASE_DIR) / "static" / "js" / "i18n.js"
        if not anchors.exists():
            self.stderr.write(self.style.WARNING(f"no JS anchor file at {anchors}; skipping djangojs sync"))
            return
        src = anchors.read_text(encoding="utf-8")
        # gettext('x') / gettext("x")
        singles = re.findall(r"gettext\(\s*(['\"])(.*?)\1\s*\)", src)
        # ngettext('one', 'many', n)
        plurals = re.findall(r"ngettext\(\s*(['\"])(.*?)\1\s*,\s*(['\"])(.*?)\3", src)
        for lang in langs:
            po_path = locale_root / lang / "LC_MESSAGES" / "djangojs.po"
            po_path.parent.mkdir(parents=True, exist_ok=True)
            po = polib.pofile(str(po_path)) if po_path.exists() else polib.POFile()
            self._set_headers(po, lang)
            existing = {(e.msgid, e.msgid_plural) for e in po}
            for _q, msgid in singles:
                if (msgid, "") not in existing:
                    po.append(polib.POEntry(msgid=msgid, msgstr=""))
                    existing.add((msgid, ""))
            for _q1, m1, _q2, m2 in plurals:
                if (m1, m2) not in existing:
                    po.append(polib.POEntry(msgid=m1, msgid_plural=m2, msgstr_plural={0: "", 1: ""}))
                    existing.add((m1, m2))
            po.save(str(po_path))
            self.stdout.write(f"synced JS catalog: {po_path} ({len(po)} entries)")

    def _set_headers(self, po, lang):
        meta = LANG_META.get(lang, LANG_META["en"])
        po.metadata.setdefault("Project-Id-Version", "PassMark Online")
        po.metadata["Language"] = lang
        po.metadata["Content-Type"] = "text/plain; charset=UTF-8"
        po.metadata["Plural-Forms"] = meta["plural"]

    # ── pseudolocale ────────────────────────────────────────────────────────
    def _seed_pseudo_catalogs(self, locale_root, domains):
        """Create locale/xx/LC_MESSAGES/<domain>.po as a copy of an existing
        source catalog (msgstr cleared) so _translate_po has entries to mangle."""
        for domain in domains:
            xx_path = locale_root / "xx" / "LC_MESSAGES" / f"{domain}.po"
            xx_path.parent.mkdir(parents=True, exist_ok=True)
            # Prefer the richest existing catalog as the msgid source.
            candidates = [locale_root / l / "LC_MESSAGES" / f"{domain}.po"
                          for l in ("fr", "ar", "kri")]
            src = next((c for c in candidates if c.exists()), None)
            if src is None:
                self.stderr.write(self.style.WARNING(f"no source catalog for '{domain}'; skipping pseudo"))
                continue
            po = polib.pofile(str(src))
            for entry in po:
                entry.msgstr = ""
                entry.msgstr_plural = {k: "" for k in (entry.msgstr_plural or {})}
                entry.flags = [f for f in entry.flags if f != "fuzzy"]
            self._set_headers(po, "xx")
            po.save(str(xx_path))
            self.stdout.write(f"seeded pseudo catalog: {xx_path} ({len(po)} entries)")

    # ── translation ──────────────────────────────────────────────────────────
    def _translate_po(self, po, lang, po_path):
        meta = LANG_META.get(lang, LANG_META["en"])
        todo = [e for e in po if not e.obsolete and self._needs_translation(e)]
        if not todo:
            self.stdout.write(f"{po_path.name} [{lang}]: nothing to translate")
            return
        if self.pseudo:
            for entry in todo:
                if entry.msgid_plural:
                    nplurals = int(re.search(r"nplurals=(\d+)", meta["plural"]).group(1))
                    one, many = _pseudo(entry.msgid), _pseudo(entry.msgid_plural)
                    entry.msgstr_plural = {i: (one if i == 0 else many) for i in range(nplurals)}
                else:
                    entry.msgstr = _pseudo(entry.msgid)
            po.save(str(po_path))
            self.stdout.write(self.style.SUCCESS(f"  pseudo-mangled {len(todo)} entries ({po_path})"))
            return
        self.stdout.write(f"{po_path.name} [{lang}]: translating {len(todo)} entries with {self.model}…")
        done = 0
        for entry in todo:
            try:
                if entry.msgid_plural:
                    one = self._ask(entry.msgid, meta["name"])
                    many = self._ask(entry.msgid_plural, meta["name"])
                    nplurals = int(re.search(r"nplurals=(\d+)", meta["plural"]).group(1))
                    entry.msgstr_plural = {i: (one if i == 0 else many) for i in range(nplurals)}
                else:
                    entry.msgstr = self._ask(entry.msgid, meta["name"])
                if "fuzzy" not in entry.flags:
                    entry.flags.append("fuzzy")  # machine output — needs human review
                done += 1
            except Exception as exc:  # never let one bad string abort the batch
                self.stderr.write(self.style.WARNING(f"  · failed '{entry.msgid[:40]}': {exc}"))
            if done and done % 10 == 0:
                po.save(str(po_path))  # checkpoint
        po.save(str(po_path))
        self.stdout.write(self.style.SUCCESS(f"  translated {done}/{len(todo)} (saved {po_path})"))

    def _needs_translation(self, entry):
        if self.force:
            return True
        if entry.msgid_plural:
            return not any((entry.msgstr_plural or {}).values())
        return not entry.msgstr

    def _ask(self, text, language_name):
        prompt = (
            f"You are a professional UI localizer. Translate the following user-interface "
            f"string from English into {language_name}.\n"
            f"Rules: return ONLY the translation with no quotes, no notes, no English. "
            f"Keep it concise (it is a button/label/short message). "
            f"Preserve any placeholders such as %s, %(name)s and HTML exactly as given.\n\n"
            f"String: {text}"
        )
        payload = json.dumps({
            "model": self.model,
            "prompt": prompt,
            "stream": False,
            "options": {"temperature": 0.2},
        }).encode("utf-8")
        req = urllib.request.Request(f"{OLLAMA_URL}/api/generate", data=payload,
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=120) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        out = (data.get("response") or "").strip()
        # Strip stray wrapping quotes and any <think> blocks some models emit.
        out = re.sub(r"<think>.*?</think>", "", out, flags=re.DOTALL).strip()
        if len(out) >= 2 and out[0] in "\"'" and out[-1] == out[0]:
            out = out[1:-1].strip()
        return out
