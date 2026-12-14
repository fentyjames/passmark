"""
Safe ZIP archive unpacking service with security guards.

Enforces constraints to protect against:
- ZIP bombs (decompression bombs via high compression ratio or huge cumulative size)
- Path traversal (stripping directory traversal patterns to safe basenames)
- Resource exhaustion (maximum entry count limits)
- Dangerous or junk files (ignoring __MACOSX, hidden files, Thumbs.db)
- Corrupted or invalid archives
"""

import io
import os
import struct
import zlib
import zipfile
from dataclasses import dataclass
from typing import BinaryIO, Iterable, Sequence

try:
    from django.conf import settings
except ImportError:
    settings = None


class ArchiveError(Exception):
    """Raised when an archive fails validation, extraction, or security checks."""

    def __init__(self, code: str, message: str | None = None):
        self.code = code
        self.message = message or code
        super().__init__(self.message)


@dataclass
class UnpackedFile:
    filename: str
    data: bytes
    ext: str
    size: int


def _is_ratio_exceeded(uncompressed: int, compressed: int, max_ratio: float) -> bool:
    """Return True if uncompressed exceeds 1MB and ratio > max_ratio."""
    if uncompressed <= 1024 * 1024:
        return False
    if compressed <= 0:
        return True
    return (uncompressed / compressed) > max_ratio


def unpack_zip(
    file_obj_or_path: str | os.PathLike | BinaryIO | bytes,
    allowed_extensions: Sequence[str] | Iterable[str] | None = None,
    max_uncompressed_bytes: int | None = None,
    max_files: int | None = None,
) -> list[UnpackedFile]:
    """
    Safely unpack a ZIP archive from a path, file-like object, or bytes.

    Applies decompression bomb defenses, entry count limits, extension filtering,
    and path traversal neutralization.

    Returns:
        List of UnpackedFile instances.

    Raises:
        ArchiveError: If the archive is corrupted, empty, exceeds limits, or triggers security guards.
    """
    if max_uncompressed_bytes is None:
        max_mb = getattr(settings, 'EXAMBANK_ZIP_MAX_UNCOMPRESSED_MB', 100) if settings else 100
        max_uncompressed_bytes = max_mb * 1024 * 1024

    if max_files is None:
        max_files = getattr(settings, 'EXAMBANK_ZIP_MAX_FILES', 100) if settings else 100

    max_ratio = getattr(settings, 'EXAMBANK_ZIP_MAX_RATIO', 100) if settings else 100

    allowed_set = None
    if allowed_extensions is not None:
        allowed_set = {ext.lower().lstrip('.') for ext in allowed_extensions}

    if isinstance(file_obj_or_path, (bytes, bytearray)):
        file_obj = io.BytesIO(file_obj_or_path)
    elif hasattr(file_obj_or_path, 'read'):
        file_obj = file_obj_or_path
        if hasattr(file_obj, 'seek'):
            try:
                file_obj.seek(0)
            except Exception:
                pass
    else:
        file_obj = file_obj_or_path

    try:
        zf = zipfile.ZipFile(file_obj, 'r')
    except (zipfile.BadZipFile, zipfile.LargeZipFile, EOFError, struct.error, zlib.error, ValueError) as err:
        raise ArchiveError('corrupt_zip', f"Invalid or corrupted ZIP archive: {err}")

    with zf:
        try:
            members = zf.infolist()
        except Exception as err:
            raise ArchiveError('corrupt_zip', f"Failed reading ZIP directory: {err}")

        # Check total archive entry count limit
        if len(members) > max_files:
            raise ArchiveError(
                'too_many_files',
                f"Archive contains {len(members)} entries, exceeding limit of {max_files}."
            )

        # Pre-scan headers for zip bomb signatures
        cumulative_header_size = 0
        for member in members:
            if member.file_size > 0:
                if _is_ratio_exceeded(member.file_size, member.compress_size, max_ratio):
                    raise ArchiveError('zip_bomb_detected', f"Compression ratio exceeds safe threshold for {member.filename}")
                cumulative_header_size += member.file_size
                if cumulative_header_size > max_uncompressed_bytes:
                    raise ArchiveError('zip_bomb_detected', "Cumulative uncompressed size exceeds limit.")

        unpacked_files: list[UnpackedFile] = []
        cumulative_uncompressed = 0

        for member in members:
            # Skip directories
            if member.is_dir() or member.filename.endswith('/') or member.filename.endswith('\\'):
                continue

            clean_path = member.filename.replace('\\', '/')
            parts = [p for p in clean_path.split('/') if p]

            # Skip macOS resource forks
            if any(p == '__MACOSX' for p in parts) or clean_path.startswith('__MACOSX/'):
                continue

            basename = parts[-1] if parts else ''
            if not basename or basename in ('.', '..'):
                continue

            # Skip hidden files
            if basename.startswith('.'):
                continue

            # Skip Windows thumbnail cache
            if basename.lower() == 'thumbs.db':
                continue

            # Check allowed extensions
            ext = basename.rsplit('.', 1)[-1].lower() if '.' in basename else ''
            if allowed_set is not None and ext not in allowed_set:
                continue

            # Safely decompress member content with streaming size checks
            chunks = []
            file_uncompressed = 0
            try:
                with zf.open(member, 'r') as member_file:
                    while True:
                        chunk = member_file.read(65536)
                        if not chunk:
                            break
                        chunks.append(chunk)
                        chunk_len = len(chunk)
                        file_uncompressed += chunk_len
                        cumulative_uncompressed += chunk_len

                        if cumulative_uncompressed > max_uncompressed_bytes:
                            raise ArchiveError('zip_bomb_detected', "Cumulative uncompressed size exceeds limit.")

                        if _is_ratio_exceeded(file_uncompressed, member.compress_size, max_ratio):
                            raise ArchiveError(
                                'zip_bomb_detected',
                                f"Compression ratio exceeds safe threshold for {member.filename}"
                            )
            except (zipfile.BadZipFile, zlib.error, EOFError, struct.error) as err:
                raise ArchiveError('corrupt_zip', f"Corrupted data in {member.filename}: {err}")

            data = b''.join(chunks)
            unpacked_files.append(
                UnpackedFile(
                    filename=basename,
                    data=data,
                    ext=ext,
                    size=len(data)
                )
            )

        if not unpacked_files:
            raise ArchiveError('empty_archive', "Archive contains no valid files.")

        return unpacked_files
