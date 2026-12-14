"""Scanning upload handlers. Django's MultiPartParser (forms, admin,
request.FILES in plain views) and DRF's MultiPartParser (POST/PUT/PATCH) both
build uploaded files through settings.FILE_UPLOAD_HANDLERS, so scanning here
covers every upload path. See docs/superpowers/specs/2026-10-20-clamav-
upload-scanning-design.md §5."""
import asyncio
import concurrent.futures
import logging
import time

from django.core.exceptions import SynchronousOnlyOperation
from django.core.files.uploadhandler import MemoryFileUploadHandler, TemporaryFileUploadHandler
from django.utils.translation import gettext
from rest_framework.exceptions import APIException

from .scanning import INFECTED, scan_file

logger = logging.getLogger(__name__)

_NAME_MAX = 100
_UNAVAILABLE_LOG_EVERY = 60
_last_unavailable_log = 0.0


class UploadRejected(APIException):
    """400 for an infected file, 503 when scanning is unavailable."""

    def __init__(self, verdict, filename):
        name = (filename or '')[:_NAME_MAX]
        self.verdict = verdict
        if verdict.status == INFECTED:
            self.status_code = 400
            self.error_type = 'UploadBlocked'
            detail = gettext('"%(name)s" was blocked because it contains malware (%(signature)s).') % {
                'name': name, 'signature': verdict.signature}
        else:
            self.status_code = 503
            self.error_type = 'ScanUnavailable'
            detail = gettext('File scanning is unavailable, so uploads are paused. Please try again later.')
        super().__init__(detail=detail, code=self.error_type)


def _record_block(request, filename, verdict, size):
    """One AuditLog row per blocked file: names and sizes only, never content.
    Safe in both synchronous and async/ASGI contexts."""
    try:
        from apps.accounts.models import AuditLog
        user = getattr(request, 'user', None)
        user_val = user if getattr(user, 'is_authenticated', False) else None
        method_val = (getattr(request, 'method', '') or '')[:10]
        path_val = (getattr(request, 'path', '') or '')[:500]
        req_data = {'filename': (filename or '')[:_NAME_MAX],
                    'signature': verdict.signature, 'size': size}

        def _do_write():
            AuditLog.objects.create(
                user=user_val,
                action='UPLOAD_BLOCKED', resource_type='upload',
                method=method_val, path=path_val, status_code=400,
                request_data=req_data,
            )

        try:
            loop = asyncio.get_running_loop()
            is_async = loop is not None and loop.is_running()
        except RuntimeError:
            is_async = False

        if is_async:
            from django.db import connections
            def _in_thread():
                try:
                    _do_write()
                finally:
                    connections.close_all()
            with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
                executor.submit(_in_thread).result()
        else:
            try:
                _do_write()
            except SynchronousOnlyOperation:
                from django.db import connections
                def _in_thread():
                    try:
                        _do_write()
                    finally:
                        connections.close_all()
                with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
                    executor.submit(_in_thread).result()
    except Exception:
        logger.exception('Could not write the UPLOAD_BLOCKED audit row')


def _log_unavailable(reason):
    global _last_unavailable_log
    now = time.monotonic()
    if now - _last_unavailable_log >= _UNAVAILABLE_LOG_EVERY:
        _last_unavailable_log = now
        logger.error('Upload scanning unavailable: %s', reason)


class _ScanMixin:
    def file_complete(self, file_size):
        f = super().file_complete(file_size)
        if f is None:
            return None
        verdict = scan_file(f)
        if verdict.clean:
            return f
        name = getattr(f, 'name', '') or ''
        try:
            f.close()   # a TemporaryUploadedFile deletes its temp file on close
        except Exception:
            pass
        if verdict.status == INFECTED:
            logger.warning('Upload blocked: %s (%s)', verdict.signature, getattr(self.request, 'path', ''))
            _record_block(self.request, name, verdict, file_size)
        else:
            _log_unavailable(verdict.reason)
        raise UploadRejected(verdict, name)


class ScanningMemoryFileUploadHandler(_ScanMixin, MemoryFileUploadHandler):
    pass


class ScanningTemporaryFileUploadHandler(_ScanMixin, TemporaryFileUploadHandler):
    pass
