"""File statistics utilities for ebdx."""

import hashlib
from contextlib import suppress
from datetime import UTC, datetime
from pathlib import Path
from typing import NamedTuple


class FileStats(NamedTuple):
    """File statistics for a single file."""

    size: int | None
    mtime: str | None
    content_hash: str | None


def get_file_stats(file_path: Path, *, hash_contents: bool = True) -> FileStats:
    """Get file statistics including size, modification time, and content hash.

    Args:
        file_path: Path to the file to stat.
        hash_contents: Whether to read the file and hash it. Without it,
            ``content_hash`` is ``None`` and the file is never opened.

    Returns:
        FileStats with size, mtime (ISO-8601 UTC), and content hash (SHA-256).
        Any field may be None if the operation fails.
    """
    size = None
    mtime = None
    content_hash = None

    try:
        # Get file size and modification time
        stat_result = file_path.stat()
        size = stat_result.st_size
        mtime = (
            datetime.fromtimestamp(stat_result.st_mtime, tz=UTC).isoformat().replace("+00:00", "Z")
        )
    except OSError:
        # File access failed, leave size and mtime as None
        pass

    if hash_contents:
        with suppress(OSError):
            content_hash = _compute_sha256(file_path)

    return FileStats(size=size, mtime=mtime, content_hash=content_hash)


def _compute_sha256(file_path: Path) -> str:
    """Compute the SHA-256 hash of a file, as a lowercase hexadecimal string."""
    with file_path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()
