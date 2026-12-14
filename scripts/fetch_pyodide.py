"""
Run-once: populate static/pyodide/ with the Pyodide 0.26.4 core plus the wheels
for the declared Code Labs environments, resolving transitive deps from
pyodide-lock.json. Keeps the repo lean vs vendoring the full ~200MB distribution.

DEPLOY OBLIGATION: static/pyodide/ is gitignored, so this MUST run on every
fresh checkout / deploy (a build step), before collectstatic. If skipped, Code
Labs degrades gracefully — the kernel reports "Connect once to download the
Python runtime." instead of executing — but no notebooks will run.

Usage:  venv/Scripts/python.exe scripts/fetch_pyodide.py
"""
import io
import json
import sys
import tarfile
import urllib.request
from pathlib import Path

PYODIDE_VERSION = "0.26.4"
RELEASE_URL = (
    f"https://github.com/pyodide/pyodide/releases/download/"
    f"{PYODIDE_VERSION}/pyodide-{PYODIDE_VERSION}.tar.bz2"
)

# Top-level packages each declared environment needs (see ENV_PACKAGES in the worker).
TOP_LEVEL = ["numpy", "pandas", "matplotlib", "scikit-learn", "regex", "nltk", "micropip"]

CORE_FILES = [
    "pyodide.js", "pyodide.asm.js", "pyodide.asm.wasm",
    "python_stdlib.zip", "pyodide-lock.json", "pyodide.mjs",
]

DEST = Path(__file__).resolve().parent.parent / "static" / "pyodide"


def resolve_deps(lock: dict, names: list[str]) -> set[str]:
    """Closure of package file_names for `names` over the lockfile depends graph."""
    pkgs = lock["packages"]
    by_name = {k.lower(): v for k, v in pkgs.items()}
    wanted, queue, files = set(), list(names), set()
    while queue:
        n = queue.pop().lower()
        if n in wanted or n not in by_name:
            continue
        wanted.add(n)
        entry = by_name[n]
        files.add(entry["file_name"])
        queue.extend(entry.get("depends", []))
    return files


def main() -> int:
    DEST.mkdir(parents=True, exist_ok=True)
    print(f"Downloading Pyodide {PYODIDE_VERSION} …")
    raw = urllib.request.urlopen(RELEASE_URL).read()
    tar = tarfile.open(fileobj=io.BytesIO(raw), mode="r:bz2")

    # The tarball root dir is "pyodide/".
    members = {m.name.split("/", 1)[-1]: m for m in tar.getmembers() if "/" in m.name}

    lock_member = members.get("pyodide-lock.json")
    lock = json.loads(tar.extractfile(lock_member).read())
    wheel_files = resolve_deps(lock, TOP_LEVEL)

    keep = set(CORE_FILES) | wheel_files
    written = 0
    for rel, member in members.items():
        if rel in keep and member.isfile():
            data = tar.extractfile(member).read()
            (DEST / rel).write_bytes(data)
            written += 1
    tar.close()
    print(f"Wrote {written} files to {DEST}")
    missing = [f for f in CORE_FILES if not (DEST / f).exists()]
    if missing:
        print(f"WARNING: missing core files: {missing}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
