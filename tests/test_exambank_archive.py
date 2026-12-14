import io
import zipfile
import pytest
from apps.exambank.services.archive import ArchiveError, UnpackedFile, unpack_zip


def _make_zip(files: dict[str, bytes], compress: bool = False) -> io.BytesIO:
    """Helper to build an in-memory zip file from a dict of {name: content}."""
    buf = io.BytesIO()
    compress_type = zipfile.ZIP_DEFLATED if compress else zipfile.ZIP_STORED
    with zipfile.ZipFile(buf, "w", compression=compress_type) as zf:
        for name, data in files.items():
            zf.writestr(name, data)
    buf.seek(0)
    return buf


def test_unpack_valid_zip_in_memory():
    """Valid ZIP with multiple files in-memory unpacks cleanly."""
    files = {
        "math_exam.pdf": b"%PDF-1.4 sample pdf content",
        "notes.txt": b"General instructions for the exam",
        "data.json": b'{"questions": 50}',
    }
    zip_buf = _make_zip(files)
    unpacked = unpack_zip(zip_buf)

    assert len(unpacked) == 3
    filenames = {f.filename for f in unpacked}
    assert filenames == {"math_exam.pdf", "notes.txt", "data.json"}

    pdf_entry = next(f for f in unpacked if f.filename == "math_exam.pdf")
    assert pdf_entry.data == b"%PDF-1.4 sample pdf content"
    assert pdf_entry.ext == "pdf"
    assert pdf_entry.size == len(b"%PDF-1.4 sample pdf content")


def test_unpack_valid_zip_from_file_path(tmp_path):
    """unpack_zip works when passed a filesystem path or Path object."""
    files = {"paper.docx": b"docx mock data"}
    zip_path = tmp_path / "test.zip"
    with open(zip_path, "wb") as f:
        f.write(_make_zip(files).getvalue())

    unpacked = unpack_zip(str(zip_path))
    assert len(unpacked) == 1
    assert unpacked[0].filename == "paper.docx"
    assert unpacked[0].ext == "docx"
    assert unpacked[0].data == b"docx mock data"


def test_unpack_corrupt_zip():
    """Non-zip or corrupted bytes raise ArchiveError with code 'corrupt_zip'."""
    corrupt_buf = io.BytesIO(b"This is completely invalid zip content")
    with pytest.raises(ArchiveError) as exc_info:
        unpack_zip(corrupt_buf)
    assert exc_info.value.code == "corrupt_zip"


def test_unpack_truncated_zip():
    """Truncated zip archive raises ArchiveError with code 'corrupt_zip'."""
    valid_buf = _make_zip({"test.txt": b"hello" * 100})
    truncated_buf = io.BytesIO(valid_buf.getvalue()[:25])
    with pytest.raises(ArchiveError) as exc_info:
        unpack_zip(truncated_buf)
    assert exc_info.value.code == "corrupt_zip"


def test_unpack_empty_zip():
    """Completely empty ZIP raises ArchiveError with code 'empty_archive'."""
    empty_buf = _make_zip({})
    with pytest.raises(ArchiveError) as exc_info:
        unpack_zip(empty_buf)
    assert exc_info.value.code == "empty_archive"


def test_unpack_zip_with_only_ignored_entries():
    """ZIP containing only directories and ignored metadata raises 'empty_archive'."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(".DS_Store", b"apple desktop services store")
        zf.writestr("Thumbs.db", b"windows thumbnail cache")
        zf.writestr("__MACOSX/._sample.pdf", b"resource fork")
        zf.writestr("empty_folder/", b"")
    buf.seek(0)

    with pytest.raises(ArchiveError) as exc_info:
        unpack_zip(buf)
    assert exc_info.value.code == "empty_archive"


def test_unpack_too_many_files():
    """ZIP exceeding max_files limit raises ArchiveError with code 'too_many_files'."""
    files = {f"file_{i}.txt": b"content" for i in range(10)}
    zip_buf = _make_zip(files)

    with pytest.raises(ArchiveError) as exc_info:
        unpack_zip(zip_buf, max_files=5)
    assert exc_info.value.code == "too_many_files"


def test_unpack_zip_bomb_extreme_ratio():
    """File with >1MB uncompressed size and compression ratio > 100 raises 'zip_bomb_detected'."""
    # 2MB of zeroes compresses to ~2KB (ratio > 1000:1)
    huge_data = b"\x00" * (2 * 1024 * 1024)
    zip_buf = _make_zip({"huge.txt": huge_data}, compress=True)

    with pytest.raises(ArchiveError) as exc_info:
        unpack_zip(zip_buf)
    assert exc_info.value.code == "zip_bomb_detected"


def test_unpack_zip_bomb_exceeding_max_cumulative_bytes():
    """Cumulative uncompressed size exceeding limit raises 'zip_bomb_detected'."""
    # 3 files of 400 bytes = 1200 bytes cumulative
    files = {
        "file1.txt": b"a" * 400,
        "file2.txt": b"b" * 400,
        "file3.txt": b"c" * 400,
    }
    zip_buf = _make_zip(files)

    with pytest.raises(ArchiveError) as exc_info:
        unpack_zip(zip_buf, max_uncompressed_bytes=1000)
    assert exc_info.value.code == "zip_bomb_detected"


def test_unpack_sanitizes_path_traversal():
    """Path traversal sequences (e.g. ../../) are stripped to safe basenames."""
    files = {
        "../../secret.txt": b"secret content",
        "nested/sub/exam.pdf": b"pdf content",
        "/etc/shadow.txt": b"shadow content",
        "..\\..\\windows_traversal.docx": b"docx content",
    }
    zip_buf = _make_zip(files)
    unpacked = unpack_zip(zip_buf)

    filenames = {f.filename for f in unpacked}
    assert filenames == {"secret.txt", "exam.pdf", "shadow.txt", "windows_traversal.docx"}
    for f in unpacked:
        assert "/" not in f.filename
        assert "\\" not in f.filename
        assert not f.filename.startswith(".")


def test_unpack_ignores_macosx_and_metadata():
    """Ignores __MACOSX/, .DS_Store, Thumbs.db, and directory entries."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("docs/", b"")
        zf.writestr(".DS_Store", b"junk")
        zf.writestr("Thumbs.db", b"junk")
        zf.writestr("__MACOSX/._paper.pdf", b"mac metadata")
        zf.writestr("docs/paper.pdf", b"real paper")
    buf.seek(0)

    unpacked = unpack_zip(buf)
    assert len(unpacked) == 1
    assert unpacked[0].filename == "paper.pdf"
    assert unpacked[0].data == b"real paper"


def test_unpack_allowed_extensions_filtering():
    """Filters files by allowed_extensions (case-insensitive) and ignores other extensions."""
    files = {
        "math.PDF": b"pdf content",
        "notes.DOCX": b"docx content",
        "script.exe": b"executable payload",
        "image.PNG": b"png data",
    }
    zip_buf = _make_zip(files)
    unpacked = unpack_zip(zip_buf, allowed_extensions=["pdf", "docx"])

    filenames = {f.filename for f in unpacked}
    assert filenames == {"math.PDF", "notes.DOCX"}
    for f in unpacked:
        assert f.ext in ["pdf", "docx"]


def test_unpack_allowed_extensions_no_match_raises_empty():
    """If allowed_extensions filters out all files, raises 'empty_archive'."""
    files = {
        "script.sh": b"#!/bin/bash",
        "payload.exe": b"binary",
    }
    zip_buf = _make_zip(files)
    with pytest.raises(ArchiveError) as exc_info:
        unpack_zip(zip_buf, allowed_extensions=["pdf", "docx"])
    assert exc_info.value.code == "empty_archive"
