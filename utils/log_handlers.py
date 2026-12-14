"""A size-rotating log handler that is safe on Windows.

The stock RotatingFileHandler renames django.log -> django.log.1 when the
file is full. On Windows that rename fails while another process still has
the file open (runserver's reloader pair, a management command, the Celery
worker...): PermissionError [WinError 32], logged as a traceback on *every*
record from then on. That is why development and lan_sqlite used a plain
FileHandler, and why logs/django.log grew without limit.

SafeRotatingFileHandler rotates the same way but, when the rename is refused,
keeps appending to the current file and tries again after RETRY_SECONDS --
no traceback storm, no lost records. The process that holds the file last
(or the next restart) completes the rotation.
"""
import logging.handlers
import os
import time

RETRY_SECONDS = 300


class SafeRotatingFileHandler(logging.handlers.RotatingFileHandler):
    def __init__(self, filename, *args, **kwargs):
        os.makedirs(os.path.dirname(os.fspath(filename)) or '.', exist_ok=True)
        super().__init__(filename, *args, **kwargs)
        self._retry_at = 0.0

    def shouldRollover(self, record):
        if time.monotonic() < self._retry_at:
            return False
        try:
            return super().shouldRollover(record)
        except OSError:
            return False

    def doRollover(self):
        try:
            super().doRollover()
        except OSError:   # another process has the file open (Windows)
            self._retry_at = time.monotonic() + RETRY_SECONDS
            if self.stream is None or self.stream.closed:
                self.stream = self._open()
