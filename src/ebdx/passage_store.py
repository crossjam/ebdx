"""Persistence and refresh policy for extracted EPUB passages."""

import hashlib
import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

import sqlite_utils
from loguru import logger

from ebdx.chunking import CHUNKER_VERSION, DEFAULT_CHUNK_SIZE_CHARS, DEFAULT_OVERLAP_CHARS
from ebdx.extractor import EpubSection, extract_sections

EXTRACTION_VERSION = 1


def _timestamp() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def chunk_settings_fingerprint(chunk_size_chars: int, overlap_chars: int) -> str:
    """Fingerprint all settings that affect saved passage boundaries or text."""
    value = {
        "extraction_version": EXTRACTION_VERSION,
        "chunker_version": CHUNKER_VERSION,
        "chunk_size_chars": chunk_size_chars,
        "overlap_chars": overlap_chars,
    }
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()


def _stable_file_version(path: Path) -> tuple[int, int, int] | None:
    try:
        stat = path.stat()
    except OSError:
        return None
    return stat.st_size, stat.st_mtime_ns, stat.st_ino


def _replace_book_passages(
    db: sqlite_utils.Database,
    book_id: int,
    sections: list[EpubSection],
    *,
    settings_fingerprint: str,
    file_fingerprint: str,
    chunk_size_chars: int,
    overlap_chars: int,
) -> int:
    """Atomically replace one book's passages and record extraction state."""
    from ebdx.chunking import chunk_sections

    passages = chunk_sections(
        sections,
        chunk_size_chars=chunk_size_chars,
        overlap_chars=overlap_chars,
    )
    with db.atomic():
        if "passage_vectors" in db.table_names():
            db.execute(
                "DELETE FROM passage_vectors WHERE passage_id IN "
                "(SELECT id FROM passages WHERE book_id = ?)",
                (book_id,),
            )
        db.execute(
            "DELETE FROM passage_embeddings WHERE passage_id IN "
            "(SELECT id FROM passages WHERE book_id = ?)",
            (book_id,),
        )
        db.execute("DELETE FROM passages WHERE book_id = ?", (book_id,))
        db.execute("DELETE FROM passage_state WHERE book_id = ?", (book_id,))
        for passage in passages:
            db.execute(
                "INSERT INTO passages(book_id, position, source, chapter_title, text) "
                "VALUES (?, ?, ?, ?, ?)",
                (book_id, passage.position, passage.source, passage.chapter_title, passage.text),
            )
        db.execute(
            "INSERT INTO passage_state "
            "(book_id, extraction_version, chunker_version, chunk_settings_fingerprint, "
            "file_fingerprint, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
            (
                book_id,
                EXTRACTION_VERSION,
                CHUNKER_VERSION,
                settings_fingerprint,
                file_fingerprint,
                _timestamp(),
            ),
        )
    return len(passages)


def index_passages(
    root: Path,
    db: sqlite_utils.Database,
    *,
    chunk_size_chars: int = DEFAULT_CHUNK_SIZE_CHARS,
    overlap_chars: int = DEFAULT_OVERLAP_CHARS,
) -> dict[str, int]:
    """Refresh stale passage text for books held by EPUBs under ``root``."""
    if not {"passages", "passage_state", "book_files"}.issubset(db.table_names()):
        return {"passages_updated": 0, "passages_skipped": 0, "passages_failed": 0}
    settings_fingerprint = chunk_settings_fingerprint(chunk_size_chars, overlap_chars)
    current: dict[int, tuple[int, int, str, str]] = {
        book_id: (version, chunker, settings_fingerprint, file_fingerprint)
        for book_id, version, chunker, settings_fingerprint, file_fingerprint in db.execute(
            "SELECT book_id, extraction_version, chunker_version, chunk_settings_fingerprint, "
            "file_fingerprint "
            "FROM passage_state"
        )
    }
    files = db.execute(
        "SELECT path, book_id, fingerprint, content_hash FROM book_files "
        "WHERE missing_since IS NULL ORDER BY path"
    ).fetchall()
    root = root.resolve()
    visited: set[int] = set()
    stats = {"passages_updated": 0, "passages_skipped": 0, "passages_failed": 0}

    for saved_path, book_id, file_fingerprint, content_hash in files:
        path = Path(saved_path)
        try:
            beneath_root = path.resolve().is_relative_to(root)
        except OSError:
            beneath_root = False
        if not beneath_root or book_id in visited:
            continue
        passage_state = current.get(book_id)
        source_fingerprint = content_hash or file_fingerprint or ""
        if passage_state == (
            EXTRACTION_VERSION,
            CHUNKER_VERSION,
            settings_fingerprint,
            source_fingerprint,
        ):
            stats["passages_skipped"] += 1
            visited.add(book_id)
            continue

        before = _stable_file_version(path)
        sections = extract_sections(path)
        after = _stable_file_version(path)
        if sections is None or before is None or before != after:
            stats["passages_failed"] += 1
            if before != after:
                logger.warning(f"File changed while extracting EPUB text: {path}")
            continue

        try:
            count = _replace_book_passages(
                db,
                book_id,
                sections,
                settings_fingerprint=settings_fingerprint,
                file_fingerprint=source_fingerprint,
                chunk_size_chars=chunk_size_chars,
                overlap_chars=overlap_chars,
            )
        except sqlite3.Error as error:
            stats["passages_failed"] += 1
            logger.error(f"Failed to store EPUB passages from {path}: {error}")
        else:
            stats["passages_updated"] += 1
            visited.add(book_id)
            logger.debug(f"Stored {count} passage(s) for {path.name}")

    return stats
