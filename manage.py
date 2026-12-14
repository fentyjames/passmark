#!/usr/bin/env python
"""Django's command-line utility for administrative tasks."""
import os
from pathlib import Path
import signal
import subprocess
import sys


def _ensure_project_venv():
    """Re-exec into ./venv when invoked from system Python (e.g. stale terminal PATH)."""
    if sys.prefix != sys.base_prefix or os.environ.get('PASSMARK_NO_VENV_REEXEC'):
        return
    base_dir = Path(__file__).resolve().parent
    venv_dir = base_dir / 'venv'
    venv_python = (
        venv_dir / 'Scripts' / 'python.exe'
        if os.name == 'nt'
        else venv_dir / 'bin' / 'python'
    )
    if not venv_python.is_file():
        return
    env = os.environ.copy()
    env['PASSMARK_NO_VENV_REEXEC'] = '1'
    env['VIRTUAL_ENV'] = str(venv_dir)
    env['PATH'] = str(venv_python.parent) + os.pathsep + env.get('PATH', '')
    if os.name != 'nt':
        os.execve(str(venv_python), [str(venv_python), *sys.argv], env)
    proc = subprocess.Popen([str(venv_python), *sys.argv], env=env)
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    try:
        raise SystemExit(proc.wait())
    except KeyboardInterrupt:
        raise SystemExit(proc.wait())


def main():
    """Run administrative tasks."""
    _ensure_project_venv()
    os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings.development')
    try:
        from django.core.management import execute_from_command_line
    except ImportError as exc:
        raise ImportError(
            "Couldn't import Django. Are you sure it's installed and "
            "available on your PYTHONPATH environment variable? Did you "
            "forget to activate a virtual environment?"
        ) from exc
    execute_from_command_line(sys.argv)


if __name__ == '__main__':
    main()
