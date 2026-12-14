"""Range-aware /media/ serving for the dev server.

`django.views.static.serve` ignores the HTTP `Range` header, so Chromium marks
every locally-hosted audio/video file unseekable (`el.seekable` stays [0,0])
and silently clamps `currentTime` writes to 0 — breaking transcript cue
clicks, resume-playback, and scrubbing for any lesson media under /media/.
(Static assets are unaffected: WhiteNoise serves those and supports ranges.)

This wraps static.serve — keeping its path-safety, 404 and content-type
handling — and adds single-range `bytes=` support on top.
"""
import os
import re

from django.http import FileResponse, HttpResponse
from django.views.static import serve as static_serve

_RANGE_RE = re.compile(r'^bytes=(\d*)-(\d*)$')

# Uploaded files a browser would execute if opened on our origin (chat
# attachments allow .html/.js, and /media/ needs no login). They are always
# downloaded, never rendered, and sandboxed if a browser renders them anyway.
# Keep in sync with the matching location in nginx/local.conf.
ACTIVE_CONTENT_EXTENSIONS = frozenset({
    '.html', '.htm', '.xhtml', '.xht', '.shtml', '.svg', '.svgz', '.xml', '.xsl',
    '.js', '.mjs', '.cjs', '.swf',
})


def harden_media_response(response, path):
    """Security headers for user-uploaded media (see ACTIVE_CONTENT_EXTENSIONS)."""
    response['X-Content-Type-Options'] = 'nosniff'
    if os.path.splitext(path)[1].lower() in ACTIVE_CONTENT_EXTENSIONS:
        response['Content-Disposition'] = 'attachment'
        response['Content-Security-Policy'] = "sandbox; default-src 'none'"
    return response


class _FileSlice:
    """File-like view of `count` bytes from the current position of `f`."""

    def __init__(self, f, count):
        self._f = f
        self._left = count

    def read(self, n=-1):
        if self._left <= 0:
            return b''
        if n is None or n < 0 or n > self._left:
            n = self._left
        chunk = self._f.read(n)
        self._left -= len(chunk)
        return chunk

    def close(self):
        self._f.close()


def serve_ranged(request, path, document_root=None, **kwargs):
    return harden_media_response(
        _serve_ranged(request, path, document_root=document_root, **kwargs), path)


def _serve_ranged(request, path, document_root=None, **kwargs):
    response = static_serve(request, path, document_root=document_root, **kwargs)
    if response.status_code != 200 or not hasattr(response, 'file_to_stream'):
        return response
    response['Accept-Ranges'] = 'bytes'

    m = _RANGE_RE.match(request.META.get('HTTP_RANGE', ''))
    if not m or (m.group(1) == '' and m.group(2) == ''):
        return response

    f = response.file_to_stream
    size = os.fstat(f.fileno()).st_size
    start_s, end_s = m.groups()
    if start_s == '':
        start = max(0, size - int(end_s))       # suffix range: last N bytes
        end = size - 1
    else:
        start = int(start_s)
        end = min(int(end_s), size - 1) if end_s else size - 1

    if start >= size or start > end:
        response.close()
        err = HttpResponse(status=416)
        err['Content-Range'] = 'bytes */%d' % size
        return err

    content_type = response.headers.get('Content-Type')
    last_modified = response.headers.get('Last-Modified')
    f.seek(start)
    partial = FileResponse(_FileSlice(f, end - start + 1), status=206,
                           content_type=content_type)
    partial['Content-Length'] = str(end - start + 1)
    partial['Content-Range'] = 'bytes %d-%d/%d' % (start, end, size)
    partial['Accept-Ranges'] = 'bytes'
    if last_modified:
        partial['Last-Modified'] = last_modified
    return partial
