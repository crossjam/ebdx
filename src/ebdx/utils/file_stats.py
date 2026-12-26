"""File statistics utilities for ebdx."""

import hashlib
import os
import zipfile
from contextlib import suppress
from datetime import UTC, datetime
from pathlib import Path
from typing import NamedTuple


class FileStats(NamedTuple):
    """File statistics for a single file.

    ``fingerprint`` identifies the contents from the zip directory alone, and
    ``content_hash`` from every byte. Only the first is cheap enough to compute
    on every run.
    """

    size: int | None
    mtime: str | None
    content_hash: str | None
    fingerprint: str | None = None


def get_size_and_mtime(file_path: Path) -> tuple[int | None, str | None]:
    """Get a file's size and modification time (ISO-8601 UTC) without opening it.

    Both are None if the file cannot be examined.
    """
    try:
        found = file_path.stat()
    except OSError:
        return None, None
    mtime = datetime.fromtimestamp(found.st_mtime, tz=UTC).isoformat().replace("+00:00", "Z")
    return found.st_size, mtime


def get_file_stats(file_path: Path, *, hash_contents: bool = True) -> FileStats:
    """Get a file's size, modification time, fingerprint, and content hash.

    Args:
        file_path: Path to the file to stat.
        hash_contents: Whether to read the whole file and hash it. Without it,
            ``content_hash`` is ``None``.

    Returns:
        FileStats with size, mtime (ISO-8601 UTC), content hash (SHA-256), and
        fingerprint. Any field may be None if the operation fails, and the
        fingerprint is None for a file that is not a zip archive.
    """
    size, mtime = get_size_and_mtime(file_path)

    fingerprint = None
    with suppress(OSError, zipfile.BadZipFile):
        fingerprint = _compute_fingerprint(file_path)

    content_hash = None
    if hash_contents:
        with suppress(OSError):
            content_hash = _compute_sha256(file_path)

    return FileStats(size=size, mtime=mtime, content_hash=content_hash, fingerprint=fingerprint)


def _compute_fingerprint(file_path: Path) -> str:
    """Hash a zip archive's directory and length, reading only its last few KB.

    The directory lists every member's name, sizes, offset, and CRC-32, so
    rewriting any of them changes it. Damage to a member's data does not, since
    the CRC recorded there is not checked against the data.
    """
    with file_path.open("rb") as f, zipfile.ZipFile(f) as archive:
        length = f.seek(0, os.SEEK_END)
        f.seek(archive.start_dir)
        return hashlib.sha256(b"%d\n" % length + f.read()).hexdigest()


def _compute_sha256(file_path: Path) -> str:
    """Compute the SHA-256 hash of a file, as a lowercase hexadecimal string."""
    with file_path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()
