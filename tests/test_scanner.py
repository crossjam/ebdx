"""Integration tests for the scan -> extract -> store pipeline.

These exercise ``scan_and_index`` against generated EPUBs and the real
database layer, covering the path the ``ebdx index`` command takes.
"""

import contextlib
import io
import os
import sqlite3
import threading
import zipfile
from types import SimpleNamespace

import pytest
from conftest import downgrade_database, stored_files, terminal_frames
from loguru import logger
from rich.console import Console

from ebdx import progress, scanner
from ebdx.db import (
    SCHEMA_VERSION,
    UnindexableDatabaseError,
    get_database,
    search_books,
)
from ebdx.extractor import METADATA_VERSION
from ebdx.progress import log_sink
from ebdx.scanner import iter_epub_files, iter_files, plan_index, scan_and_index

# The counts of a run in which no file has disappeared or returned.
UNMOVED = {"missing": 0, "restored": 0}


def test_scan_and_index_stores_an_extracted_epub(tmp_path, make_epub):
    library = tmp_path / "library"
    epub_path = make_epub(
        "library/dune.epub",
        title="Dune",
        author="Frank Herbert",
        subjects=["Science Fiction"],
    )
    db = get_database(str(tmp_path / "ebdx.db"))

    stats = scan_and_index(library, db)

    assert stats["total"] == 1
    assert stats["indexed"] == 1
    assert stats["failed"] == 0

    rows = stored_files(db)
    assert len(rows) == 1
    assert rows[0]["title"] == "Dune"
    assert rows[0]["path"] == str(epub_path.resolve())
    assert rows[0]["file_size"] == epub_path.stat().st_size
    assert rows[0]["file_mtime"] is not None
    assert rows[0]["fingerprint"] is not None
    # Hashing the whole file is left to a full run.
    assert rows[0]["content_hash"] is None
    assert rows[0]["indexed_at"] is not None

    assert [hit["title"] for hit in search_books(db, "Dune")] == ["Dune"]


def test_scan_and_index_finds_epubs_at_depth(tmp_path, make_epub):
    library = tmp_path / "library"
    make_epub("library/a/one.epub", title="One", author="A")
    make_epub("library/a/b/two.epub", title="Two", author="B")
    db = get_database(str(tmp_path / "ebdx.db"))

    stats = scan_and_index(library, db)

    assert stats["indexed"] == 2
    assert db["books"].count == 2


def test_empty_directory_reports_zero(tmp_path):
    library = tmp_path / "empty"
    library.mkdir()
    db = get_database(str(tmp_path / "ebdx.db"))

    assert scan_and_index(library, db) == {
        "total": 0,
        "indexed": 0,
        "updated": 0,
        "skipped": 0,
        "failed": 0,
        **UNMOVED,
    }


def test_second_run_skips_files_with_matching_complete_facts(tmp_path, make_epub, monkeypatch):
    library = tmp_path / "library"
    make_epub("library/a.epub", title="A", author="AA")
    make_epub("library/b.epub", title="B", author="BB")
    db = get_database(str(tmp_path / "ebdx.db"))

    first = scan_and_index(library, db)
    assert (first["indexed"], first["updated"], first["failed"]) == (2, 0, 0)

    import ebdx.extractor as extractor

    def extraction_should_not_run(_path):
        raise AssertionError("unchanged EPUB was extracted")

    monkeypatch.setattr(extractor, "extract_metadata", extraction_should_not_run)
    second = scan_and_index(library, db)
    assert second == {"total": 2, "indexed": 0, "updated": 0, "skipped": 2, "failed": 0, **UNMOVED}
    assert db["books"].count == 2


def test_counts_distinguish_a_new_file_from_updates(tmp_path, make_epub):
    library = tmp_path / "library"
    make_epub("library/a.epub", title="A", author="AA")
    db = get_database(str(tmp_path / "ebdx.db"))
    scan_and_index(library, db)

    make_epub("library/c.epub", title="C", author="CC")
    stats = scan_and_index(library, db)

    assert stats["indexed"] == 1
    assert stats["updated"] == 0
    assert db["books"].count == 2


def test_incomplete_saved_facts_force_a_refresh(tmp_path, make_epub):
    library = tmp_path / "library"
    make_epub("library/a.epub", title="A", author="AA")
    db = get_database(str(tmp_path / "ebdx.db"))
    scan_and_index(library, db)

    db.execute("UPDATE book_files SET content_hash = NULL, fingerprint = NULL")

    stats = scan_and_index(library, db)

    assert stats == {"total": 1, "indexed": 0, "updated": 1, "skipped": 0, "failed": 0, **UNMOVED}
    assert stored_files(db)[0]["fingerprint"] is not None


def test_editing_an_epub_refreshes_its_record(tmp_path, make_epub):
    library = tmp_path / "library"
    make_epub("library/book.epub", title="First Title", author="AA")
    db = get_database(str(tmp_path / "ebdx.db"))
    scan_and_index(library, db)

    # Same path, new content.
    make_epub("library/book.epub", title="Second Title", author="AA")
    scan_and_index(library, db)

    rows = list(db["books"].rows)
    assert len(rows) == 1
    assert rows[0]["title"] == "Second Title"


def test_file_changed_during_extraction_is_deferred_until_it_is_stable(
    tmp_path, make_epub, monkeypatch
):
    """Never save metadata for one version with facts from another."""
    library = tmp_path / "library"
    epub_path = make_epub("library/book.epub", title="Before", author="AA")
    db = get_database(str(tmp_path / "ebdx.db"))

    import ebdx.extractor as extractor

    original_extract_metadata = extractor.extract_metadata
    replaced = False

    def extract_then_replace(path):
        nonlocal replaced
        metadata = original_extract_metadata(path)
        if not replaced:
            replaced = True
            make_epub("library/book.epub", title="After", author="AA")
        return metadata

    monkeypatch.setattr(extractor, "extract_metadata", extract_then_replace)

    assert scan_and_index(library, db) == {
        "total": 1,
        "indexed": 0,
        "updated": 0,
        "skipped": 0,
        "failed": 1,
        **UNMOVED,
    }
    assert db["books"].count == 0

    assert scan_and_index(library, db) == {
        "total": 1,
        "indexed": 1,
        "updated": 0,
        "skipped": 0,
        "failed": 0,
        **UNMOVED,
    }
    assert next(db["books"].rows)["title"] == "After"
    assert epub_path.exists()


def test_plan_index_predicts_deferral_of_a_file_changed_during_extraction(
    tmp_path, make_epub, monkeypatch
):
    """A dry run agrees with the real run about a file that changes mid-read."""
    library = tmp_path / "library"
    make_epub("library/book.epub", title="Before", author="AA")
    db = get_database(str(tmp_path / "ebdx.db"))

    import ebdx.extractor as extractor

    original_extract_metadata = extractor.extract_metadata

    def extract_then_replace(path):
        metadata = original_extract_metadata(path)
        make_epub("library/book.epub", title="After", author="AA")
        return metadata

    monkeypatch.setattr(extractor, "extract_metadata", extract_then_replace)

    assert plan_index(library, db) == {
        "total": 1,
        "indexed": 0,
        "updated": 0,
        "skipped": 0,
        "failed": 1,
        **UNMOVED,
    }


def test_one_bad_file_does_not_stop_the_run(tmp_path, make_epub, make_corrupt_epub):
    library = tmp_path / "library"
    make_epub("library/good-one.epub", title="Good One", author="AA")
    make_epub("library/good-two.epub", title="Good Two", author="BB")
    make_corrupt_epub("library/broken.epub")
    db = get_database(str(tmp_path / "ebdx.db"))

    stats = scan_and_index(library, db)

    assert stats["total"] == 3
    assert stats["indexed"] == 2
    assert stats["failed"] == 1
    assert sorted(r["title"] for r in db["books"].rows) == ["Good One", "Good Two"]


def test_iter_epub_files_recurses_and_filters_by_suffix(tmp_path, make_epub):
    make_epub("lib/a/one.epub", title="One")
    make_epub("lib/a/b/two.EPUB", title="Two")
    (tmp_path / "lib" / "notes.txt").write_text("nope")
    (tmp_path / "lib" / "cover.epubx").write_text("nope")

    found = {p.name for p in iter_epub_files(tmp_path / "lib")}

    assert found == {"one.epub", "two.EPUB"}


def test_iter_files_is_sorted_and_skips_non_directories(tmp_path):
    (tmp_path / "b.txt").write_text("b")
    (tmp_path / "a.txt").write_text("a")
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "c.txt").write_text("c")

    assert [p.name for p in iter_files(tmp_path)] == ["a.txt", "b.txt", "c.txt"]
    # A file (not a directory) as root yields nothing rather than raising.
    assert list(iter_files(tmp_path / "a.txt")) == []


def test_iter_files_does_not_follow_directory_symlink_loops(tmp_path):
    real = tmp_path / "real"
    real.mkdir()
    (real / "book.epub").write_text("x")
    loop = real / "loop"
    loop.symlink_to(real, target_is_directory=True)

    # Terminates (Path.walk does not descend symlinked dirs) and the symlink
    # is not reported as a file.
    names = [p.name for p in iter_files(tmp_path)]

    assert names == ["book.epub"]


def _legacy_database(db_path):
    """A pre-path database: `books` exists but has no `path` column, version 0."""
    conn = sqlite3.connect(str(db_path))
    conn.execute("CREATE TABLE authors (id INTEGER PRIMARY KEY, name TEXT NOT NULL)")
    conn.execute("CREATE TABLE books (id INTEGER PRIMARY KEY, title TEXT NOT NULL, author_id INT)")
    conn.execute("INSERT INTO books (title, author_id) VALUES ('Stale', 1)")
    conn.commit()
    conn.close()


def test_plan_index_handles_a_pre_path_database(tmp_path, make_epub):
    """A real run rebuilds that schema and inserts everything, so the plan says so."""
    library = tmp_path / "library"
    make_epub("library/a.epub", title="A", author="AA")
    make_epub("library/b.epub", title="B", author="BB")
    db_path = tmp_path / "legacy.db"
    _legacy_database(db_path)

    stats = plan_index(library, get_database(str(db_path), read_only=True))

    assert stats == {"total": 2, "indexed": 2, "updated": 0, "skipped": 0, "failed": 0, **UNMOVED}


def test_plan_index_matches_a_real_run_on_a_pre_path_database(tmp_path, make_epub):
    library = tmp_path / "library"
    make_epub("library/a.epub", title="A", author="AA")
    db_path = tmp_path / "legacy.db"
    _legacy_database(db_path)

    planned = plan_index(library, get_database(str(db_path), read_only=True))
    actual = scan_and_index(library, get_database(str(db_path)))

    assert planned == actual


def test_plan_index_without_a_database_counts_every_file_as_new(tmp_path, make_epub):
    library = tmp_path / "library"
    make_epub("library/a.epub", title="A", author="AA")

    assert plan_index(library, None) == {
        "total": 1,
        "indexed": 1,
        "updated": 0,
        "skipped": 0,
        "failed": 0,
        **UNMOVED,
    }


def _books_table(db_path, columns, version=SCHEMA_VERSION):
    conn = sqlite3.connect(str(db_path))
    conn.execute("CREATE TABLE authors (id INTEGER PRIMARY KEY, name TEXT NOT NULL)")
    conn.execute(f"CREATE TABLE books ({columns})")
    conn.execute(f"PRAGMA user_version = {version}")
    conn.commit()
    conn.close()


@pytest.mark.parametrize(
    ("columns", "version"),
    [
        # Opens cleanly but cannot be written: missing only write-only columns.
        (
            "id INTEGER PRIMARY KEY, path TEXT NOT NULL, title TEXT NOT NULL, "
            "author_id INT, series TEXT, tags TEXT",
            SCHEMA_VERSION,
        ),
        # Recorded above what this build understands.
        (
            "id INTEGER PRIMARY KEY, path TEXT NOT NULL, title TEXT NOT NULL, author_id INT",
            SCHEMA_VERSION + 1,
        ),
    ],
    ids=["missing-write-columns", "newer-version"],
)
def test_plan_index_declines_to_predict_an_unrecognised_layout(
    tmp_path, make_epub, columns, version
):
    """No counts for a layout this build does not write -- see plan_mode."""
    library = tmp_path / "library"
    make_epub("library/a.epub", title="A", author="AA")
    _books_table(tmp_path / "odd.db", columns, version=version)

    with pytest.raises(UnindexableDatabaseError):
        plan_index(library, get_database(str(tmp_path / "odd.db"), read_only=True))


def test_plan_matches_real_run_when_authors_is_malformed(tmp_path, make_epub):
    """authors.name is read by the FTS triggers and written by the author lookup."""
    library = tmp_path / "library"
    make_epub("library/a.epub", title="A", author="AA")
    books = (
        "id INTEGER PRIMARY KEY, path TEXT NOT NULL, title TEXT NOT NULL, author_id INT, "
        "series TEXT, series_index REAL, publisher TEXT, published TEXT, isbn TEXT, "
        "language TEXT, tags TEXT"
    )
    db_path = tmp_path / "authors.db"
    conn = sqlite3.connect(str(db_path))
    conn.execute("CREATE TABLE authors (id INTEGER PRIMARY KEY, fullname TEXT)")
    conn.execute(f"CREATE TABLE books ({books})")
    conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
    conn.commit()
    conn.close()

    with pytest.raises(UnindexableDatabaseError, match="authors"):
        plan_index(library, get_database(str(db_path), read_only=True))


def test_plan_index_declines_an_unrecognised_layout_even_for_an_empty_library(tmp_path):
    """An empty library must not turn an unpredictable database into a clean zero."""
    library = tmp_path / "empty"
    library.mkdir()
    _books_table(
        tmp_path / "odd.db",
        "id INTEGER PRIMARY KEY, title TEXT NOT NULL, author_id INT",
    )

    with pytest.raises(UnindexableDatabaseError):
        plan_index(library, get_database(str(tmp_path / "odd.db"), read_only=True))


def test_store_failures_are_errors_not_warnings(tmp_path, make_epub):
    """--quiet promises to show errors, so a failed write must not be a warning."""
    library = tmp_path / "library"
    make_epub("library/a.epub", title="A", author="AA")
    _books_table(
        tmp_path / "newer.db",
        "id INTEGER PRIMARY KEY, title TEXT NOT NULL, author_id INT",
        version=SCHEMA_VERSION + 1,
    )

    records = []
    handler_id = logger.add(lambda m: records.append(m.record), level="DEBUG")
    try:
        stats = scan_and_index(library, get_database(str(tmp_path / "newer.db")))
    finally:
        logger.remove(handler_id)

    assert stats["failed"] == 1
    store_failures = [r for r in records if "Failed to store" in r["message"]]
    assert store_failures, "the write failure was not reported at all"
    assert all(r["level"].name == "ERROR" for r in store_failures)


def test_unreadable_files_stay_warnings(tmp_path, make_corrupt_epub):
    """The counterpart: a bad book is a warning, which --quiet is meant to hide."""
    library = tmp_path / "library"
    make_corrupt_epub("library/broken.epub")

    records = []
    handler_id = logger.add(lambda m: records.append(m.record), level="DEBUG")
    try:
        scan_and_index(library, get_database(str(tmp_path / "ebdx.db")))
    finally:
        logger.remove(handler_id)

    reported = [r for r in records if "broken.epub" in r["message"]]
    assert reported
    assert all(r["level"].name == "WARNING" for r in reported)


def test_plan_counts_a_symlink_to_an_indexed_file_as_an_update(tmp_path, make_epub):
    """Both resolve to one path, so a real run inserts once and skips the second."""
    library = tmp_path / "library"
    make_epub("library/real.epub", title="Real", author="AA")
    (library / "link.epub").symlink_to(library / "real.epub")

    planned = plan_index(library, None)
    actual = scan_and_index(library, get_database(str(tmp_path / "ebdx.db")))

    assert planned == {"total": 2, "indexed": 1, "updated": 0, "skipped": 1, "failed": 0, **UNMOVED}
    assert planned == actual


# --- batched writes ----------------------------------------------------------


def _make_books(make_epub, count):
    for i in range(count):
        make_epub(f"library/book{i}.epub", title=f"Book {i}", author=f"Author {i}")


def _fail_to_save(monkeypatch, title, *, before_raising=lambda db: None):
    """Make storing one title fail after its row has been written."""
    import ebdx.db as ebdx_db

    save_book = ebdx_db.save_book

    def failing(db, book, **options):
        saved = save_book(db, book, **options)
        if book["title"] == title:
            before_raising(db)
            raise sqlite3.OperationalError("injected")
        return saved

    monkeypatch.setattr(ebdx_db, "save_book", failing)


def _count_hashes(monkeypatch):
    """Record the name of every file whose contents are hashed."""
    from ebdx.utils import file_stats

    compute_sha256 = file_stats._compute_sha256
    hashed = []

    def counting(path):
        hashed.append(path.name)
        return compute_sha256(path)

    monkeypatch.setattr(file_stats, "_compute_sha256", counting)
    return hashed


def _stored_titles(db_path):
    """The titles a separate connection can see, so only committed ones."""
    with contextlib.closing(sqlite3.connect(db_path)) as conn:
        return {title for (title,) in conn.execute("SELECT title FROM books")}


@pytest.mark.parametrize("count", [1, 2, 3, 5])
def test_every_book_is_stored_whatever_the_batch_boundary(tmp_path, make_epub, monkeypatch, count):
    monkeypatch.setattr(scanner, "_BATCH_SIZE", 2)
    _make_books(make_epub, count)
    db_path = tmp_path / "ebdx.db"

    stats = scan_and_index(tmp_path / "library", get_database(db_path))

    assert stats["indexed"] == count
    assert _stored_titles(db_path) == {f"Book {i}" for i in range(count)}


def test_an_old_batch_is_written_before_it_is_full(tmp_path, make_epub, monkeypatch):
    monkeypatch.setattr(scanner, "_BATCH_SECONDS", 0.0)
    _make_books(make_epub, 2)
    db_path = tmp_path / "ebdx.db"
    db = get_database(db_path)

    import ebdx.extractor as extractor

    extract_metadata = extractor.extract_metadata
    seen = []

    def extract(path):
        seen.append(len(_stored_titles(db_path)))
        return extract_metadata(path)

    monkeypatch.setattr(extractor, "extract_metadata", extract)
    scan_and_index(tmp_path / "library", db)

    assert seen == [0, 1]


def test_an_old_batch_is_written_even_if_no_more_books_join_it(
    tmp_path, make_epub, make_corrupt_epub, monkeypatch
):
    """Skipped and failed files take time too, and may follow a book for minutes."""
    make_epub("library/book0.epub", title="Book 0")
    make_corrupt_epub("library/book1.epub")
    make_epub("library/book2.epub", title="Book 2")
    db_path = tmp_path / "ebdx.db"

    import ebdx.extractor as extractor

    now = 0.0
    monkeypatch.setattr(scanner, "time", SimpleNamespace(monotonic=lambda: now))
    extract_metadata = extractor.extract_metadata
    stored_before = {}

    def extract(path):
        nonlocal now
        stored_before[path.name] = _stored_titles(db_path)
        if path.name == "book1.epub":
            now += scanner._BATCH_SECONDS
        return extract_metadata(path)

    monkeypatch.setattr(extractor, "extract_metadata", extract)
    scan_and_index(tmp_path / "library", get_database(db_path))

    assert stored_before["book1.epub"] == set()
    assert stored_before["book2.epub"] == {"Book 0"}


def test_one_failed_write_does_not_lose_the_rest_of_its_batch(tmp_path, make_epub, monkeypatch):
    _make_books(make_epub, 3)
    _fail_to_save(monkeypatch, "Book 1")
    db_path = tmp_path / "ebdx.db"

    stats = scan_and_index(tmp_path / "library", get_database(db_path))

    assert stats == {"total": 3, "indexed": 2, "updated": 0, "skipped": 0, "failed": 1, **UNMOVED}
    assert _stored_titles(db_path) == {"Book 0", "Book 2"}


def test_a_batch_sqlite_rolled_back_is_counted_as_failed(tmp_path, make_epub, monkeypatch):
    """A full disk can undo the whole transaction, including books already written."""
    _make_books(make_epub, 3)
    _fail_to_save(monkeypatch, "Book 1", before_raising=lambda db: db.conn.rollback())
    db_path = tmp_path / "ebdx.db"

    stats = scan_and_index(tmp_path / "library", get_database(db_path))

    assert stats == {"total": 3, "indexed": 0, "updated": 0, "skipped": 0, "failed": 3, **UNMOVED}
    assert _stored_titles(db_path) == set()


def test_an_interrupted_run_keeps_the_books_already_read(tmp_path, make_epub, monkeypatch):
    _make_books(make_epub, 3)
    db_path = tmp_path / "ebdx.db"

    import ebdx.extractor as extractor

    extract_metadata = extractor.extract_metadata

    def interrupted(path):
        if path.name == "book2.epub":
            raise KeyboardInterrupt
        return extract_metadata(path)

    monkeypatch.setattr(extractor, "extract_metadata", interrupted)
    with pytest.raises(KeyboardInterrupt):
        scan_and_index(tmp_path / "library", get_database(db_path))

    assert _stored_titles(db_path) == {"Book 0", "Book 1"}


def test_an_interrupt_during_a_write_keeps_that_batch(tmp_path, make_epub, monkeypatch):
    """Ctrl-C rolls the transaction back, so the batch has to be written again."""
    _make_books(make_epub, 3)
    db_path = tmp_path / "ebdx.db"

    import ebdx.db as ebdx_db

    save_book = ebdx_db.save_book
    interrupts = iter([KeyboardInterrupt])

    def interrupted_once(db, book, **options):
        if book["title"] == "Book 1":
            for interrupt in interrupts:
                raise interrupt
        return save_book(db, book, **options)

    monkeypatch.setattr(ebdx_db, "save_book", interrupted_once)
    with pytest.raises(KeyboardInterrupt):
        scan_and_index(tmp_path / "library", get_database(db_path))

    assert _stored_titles(db_path) == {"Book 0", "Book 1", "Book 2"}


# --- reading files -----------------------------------------------------------


@pytest.mark.parametrize("jobs", [1, 3])
def test_the_thread_count_does_not_change_the_result(tmp_path, make_epub, make_corrupt_epub, jobs):
    """Same counts and same storage order, and the dry run agrees with both."""
    _make_books(make_epub, 12)
    make_corrupt_epub("library/book5x.epub")
    library = tmp_path / "library"
    (library / "link.epub").symlink_to(library / "book0.epub")
    expected = {"total": 14, "indexed": 12, "updated": 0, "skipped": 1, "failed": 1, **UNMOVED}

    assert plan_index(library, None, jobs=jobs) == expected
    db = get_database(tmp_path / "ebdx.db")
    assert scan_and_index(library, db, jobs=jobs) == expected

    stored = [path for (path,) in db.execute("SELECT path FROM book_files ORDER BY book_id, path")]
    assert stored == sorted(stored)


def test_several_jobs_read_at_the_same_time(tmp_path, make_epub, monkeypatch):
    _make_books(make_epub, 2)

    import ebdx.extractor as extractor

    extract_metadata = extractor.extract_metadata
    both_reading = threading.Barrier(2, timeout=5)

    def extract(path):
        both_reading.wait()
        return extract_metadata(path)

    monkeypatch.setattr(extractor, "extract_metadata", extract)
    stats = scan_and_index(tmp_path / "library", get_database(tmp_path / "ebdx.db"), jobs=2)

    assert stats["indexed"] == 2


def test_an_interrupted_threaded_run_keeps_the_books_already_read(tmp_path, make_epub, monkeypatch):
    _make_books(make_epub, 9)
    db_path = tmp_path / "ebdx.db"

    import ebdx.extractor as extractor

    extract_metadata = extractor.extract_metadata

    def interrupted(path):
        if path.name == "book6.epub":
            raise KeyboardInterrupt
        return extract_metadata(path)

    monkeypatch.setattr(extractor, "extract_metadata", interrupted)
    with pytest.raises(KeyboardInterrupt):
        scan_and_index(tmp_path / "library", get_database(db_path), jobs=2)

    assert _stored_titles(db_path) == {f"Book {i}" for i in range(6)}


@pytest.mark.parametrize(("full", "expected"), [(False, []), (True, ["a.epub"])])
def test_a_new_file_is_hashed_once_and_only_by_a_full_run(
    tmp_path, make_epub, monkeypatch, full, expected
):
    make_epub("library/a.epub", title="A", author="AA")
    hashed = _count_hashes(monkeypatch)

    db = get_database(tmp_path / "ebdx.db")
    scan_and_index(tmp_path / "library", db, full=full)

    assert hashed == expected
    assert (stored_files(db)[0]["content_hash"] is not None) == full


def _indexed_library(tmp_path, make_epub, *, full=False):
    """A library of one book that has been indexed once."""
    path = make_epub("library/a.epub", title="A", author="AA")
    db = get_database(tmp_path / "ebdx.db")
    scan_and_index(tmp_path / "library", db, full=full)
    return path, db


def _touch(path):
    """Change a file's modification time and nothing else."""
    found = path.stat()
    os.utime(path, ns=(found.st_atime_ns, found.st_mtime_ns + 5_000_000_000))


def _change_contents_only(path):
    """Alter one byte, keeping the size and modification time."""
    found = path.stat()
    contents = bytearray(path.read_bytes())
    # Inside the last member's timestamp in the central directory, so the file
    # stays a readable EPUB.
    contents[contents.rindex(b"PK\x01\x02") + 12] ^= 1
    path.write_bytes(contents)
    os.utime(path, ns=(found.st_atime_ns, found.st_mtime_ns))


SKIPPED = {"total": 1, "indexed": 0, "updated": 0, "skipped": 1, "failed": 0, **UNMOVED}
UPDATED = {"total": 1, "indexed": 0, "updated": 1, "skipped": 0, "failed": 0, **UNMOVED}


def test_an_unchanged_file_is_skipped_without_being_read(tmp_path, make_epub, monkeypatch):
    path, db = _indexed_library(tmp_path, make_epub)
    before = stored_files(db)[0]
    hashed = _count_hashes(monkeypatch)

    assert plan_index(path.parent, db) == SKIPPED
    assert scan_and_index(path.parent, db) == SKIPPED

    assert hashed == []
    assert stored_files(db)[0] == before


def test_a_touched_file_has_its_facts_refreshed_without_extraction(
    tmp_path, make_epub, monkeypatch
):
    path, db = _indexed_library(tmp_path, make_epub, full=True)
    before = stored_files(db)[0]
    _touch(path)

    import ebdx.extractor as extractor

    def extraction_should_not_run(_path):
        raise AssertionError("a touched EPUB was extracted")

    monkeypatch.setattr(extractor, "extract_metadata", extraction_should_not_run)
    hashed = _count_hashes(monkeypatch)

    assert plan_index(path.parent, db) == SKIPPED
    assert scan_and_index(path.parent, db) == SKIPPED
    assert hashed == []

    after = stored_files(db)[0]
    assert after["file_mtime"] != before["file_mtime"]
    assert after == {**before, "file_mtime": after["file_mtime"]}

    # The refreshed facts let the next run skip it without opening it.
    monkeypatch.setattr(scanner, "get_file_stats", None)
    assert scan_and_index(path.parent, db) == SKIPPED


def test_full_mode_finds_a_change_that_size_and_mtime_hide(tmp_path, make_epub):
    path, db = _indexed_library(tmp_path, make_epub, full=True)
    before = stored_files(db)[0]
    _change_contents_only(path)

    assert scan_and_index(path.parent, db) == SKIPPED
    assert plan_index(path.parent, db, full=True) == UPDATED
    assert scan_and_index(path.parent, db, full=True) == UPDATED
    assert stored_files(db)[0]["content_hash"] != before["content_hash"]


def test_full_mode_hashes_an_unchanged_file_and_skips_it(tmp_path, make_epub, monkeypatch):
    path, db = _indexed_library(tmp_path, make_epub)
    hashed = _count_hashes(monkeypatch)

    assert scan_and_index(path.parent, db, full=True) == SKIPPED
    assert hashed == ["a.epub"]


def _damage_a_chapter(path):
    """Alter the first member's data, which the zip directory does not reveal."""
    contents = bytearray(path.read_bytes())
    with zipfile.ZipFile(path) as archive:
        chapter = next(i for i in archive.infolist() if i.filename.endswith("chapter.xhtml"))
    contents[chapter.header_offset + 30 + len(chapter.filename) + 5] ^= 1
    path.write_bytes(contents)


def test_only_a_full_run_finds_damage_behind_an_intact_directory(tmp_path, make_epub):
    path, db = _indexed_library(tmp_path, make_epub, full=True)
    before = stored_files(db)[0]
    _damage_a_chapter(path)

    assert scan_and_index(path.parent, db) == SKIPPED
    # The verified hash is kept, which is what lets the full run see the damage.
    assert stored_files(db)[0]["content_hash"] == before["content_hash"]
    assert scan_and_index(path.parent, db, full=True) == UPDATED
    after = stored_files(db)[0]
    assert after["fingerprint"] == before["fingerprint"]
    assert after["content_hash"] != before["content_hash"]


def test_a_changed_file_does_not_keep_its_old_hash(tmp_path, make_epub):
    path, db = _indexed_library(tmp_path, make_epub, full=True)
    make_epub("library/a.epub", title="A Second Edition", author="AA")

    assert scan_and_index(path.parent, db) == UPDATED
    assert stored_files(db)[0]["content_hash"] is None


def test_a_full_run_adds_the_missing_hash_without_extraction(tmp_path, make_epub):
    path, db = _indexed_library(tmp_path, make_epub)
    before = stored_files(db)[0]

    assert scan_and_index(path.parent, db, full=True) == SKIPPED
    after = stored_files(db)[0]
    assert after["content_hash"] is not None
    assert after == {**before, "content_hash": after["content_hash"]}


@pytest.mark.parametrize("previously_hashed", [True, False])
def test_a_full_run_that_cannot_hash_a_file_does_not_call_it_unchanged(
    tmp_path, make_epub, monkeypatch, previously_hashed
):
    path, db = _indexed_library(tmp_path, make_epub, full=previously_hashed)

    from ebdx.utils import file_stats

    def unreadable(_path):
        raise OSError("bad sector")

    monkeypatch.setattr(file_stats, "_compute_sha256", unreadable)
    assert plan_index(path.parent, db, full=True) == UPDATED
    assert scan_and_index(path.parent, db, full=True) == UPDATED
    assert stored_files(db)[0]["content_hash"] is None


def test_an_upgraded_library_is_read_once_more_then_skipped(tmp_path, make_epub, monkeypatch):
    """Unchanged files are opened again, because an older version read less from them."""
    make_epub(
        "library/a.epub",
        title="A",
        author="First Author",
        co_authors=["Second Author"],
        description="About deserts.",
    )
    library, db_path = tmp_path / "library", tmp_path / "ebdx.db"
    scan_and_index(library, get_database(db_path), full=True)
    before = stored_files(get_database(db_path))[0]
    downgrade_database(get_database(db_path), 3)

    assert plan_index(library, get_database(db_path, read_only=True)) == UPDATED
    db = get_database(db_path)
    assert stored_files(db)[0]["author"] == "First Author"
    assert scan_and_index(library, db) == UPDATED

    after = stored_files(db)[0]
    # Everything is back, including the hash that this run did not compute.
    assert after == {**before, "indexed_at": after["indexed_at"]}
    assert after["author"] == "First Author, Second Author"

    monkeypatch.setattr(scanner, "get_file_stats", None)
    assert plan_index(library, db) == scan_and_index(library, db) == SKIPPED


def test_a_refresh_fills_in_a_missing_fingerprint(tmp_path, make_epub):
    path, db = _indexed_library(tmp_path, make_epub, full=True)
    before = stored_files(db)[0]
    downgrade_database(db, 2)

    db = get_database(tmp_path / "ebdx.db")
    assert stored_files(db)[0]["content_hash"] == before["content_hash"]
    assert scan_and_index(path.parent, db) == UPDATED

    after = stored_files(db)[0]
    assert after == {**before, "indexed_at": after["indexed_at"]}


@pytest.mark.parametrize("full", [False, True])
def test_a_refresh_does_not_keep_the_hash_of_a_changed_file(tmp_path, make_epub, full):
    """The size and date can match while the fingerprint shows a change."""
    path, db = _indexed_library(tmp_path, make_epub, full=True)
    before = stored_files(db)[0]
    downgrade_database(db, 3)
    _change_contents_only(path)

    db = get_database(tmp_path / "ebdx.db")
    assert scan_and_index(path.parent, db, full=full) == UPDATED

    after = stored_files(db)[0]
    assert after["content_hash"] != before["content_hash"]
    assert (after["content_hash"] is not None) == full


def test_a_full_refresh_saves_the_new_hash_of_a_damaged_file(tmp_path, make_epub):
    path, db = _indexed_library(tmp_path, make_epub, full=True)
    before = stored_files(db)[0]
    downgrade_database(db, 3)
    _damage_a_chapter(path)
    found = path.stat()
    os.utime(path, ns=(found.st_atime_ns, found.st_mtime_ns))

    db = get_database(tmp_path / "ebdx.db")
    assert scan_and_index(path.parent, db, full=True) == UPDATED
    assert stored_files(db)[0]["content_hash"] not in (None, before["content_hash"])
    assert scan_and_index(path.parent, db, full=True) == SKIPPED


def test_an_interrupted_refresh_resumes_with_the_remaining_books(tmp_path, make_epub, monkeypatch):
    _make_books(make_epub, 3)
    library, db_path = tmp_path / "library", tmp_path / "ebdx.db"
    db = get_database(db_path)
    scan_and_index(library, db)
    downgrade_database(db, 3)

    import ebdx.extractor as extractor

    extract_metadata = extractor.extract_metadata

    def interrupted(path):
        if path.name == "book2.epub":
            raise KeyboardInterrupt
        return extract_metadata(path)

    with monkeypatch.context() as patch:
        patch.setattr(extractor, "extract_metadata", interrupted)
        with pytest.raises(KeyboardInterrupt):
            scan_and_index(library, get_database(db_path))

    assert scan_and_index(library, get_database(db_path)) == {
        "total": 3,
        "indexed": 0,
        "updated": 1,
        "skipped": 2,
        "failed": 0,
        **UNMOVED,
    }


def test_a_book_that_cannot_be_refreshed_keeps_its_record(tmp_path, make_epub):
    path, db = _indexed_library(tmp_path, make_epub)
    downgrade_database(db, 3)
    db = get_database(tmp_path / "ebdx.db")
    before = stored_files(db)[0]
    contents = path.read_bytes()
    path.write_text("not an epub")

    failed = {"total": 1, "indexed": 0, "updated": 0, "skipped": 0, "failed": 1, **UNMOVED}
    assert plan_index(path.parent, db) == scan_and_index(path.parent, db) == failed
    assert stored_files(db)[0] == before
    path.write_bytes(contents)
    assert scan_and_index(path.parent, db) == UPDATED


def test_a_refresh_leaves_books_outside_the_root_alone(tmp_path, make_epub):
    make_epub("fiction/a.epub", title="A")
    make_epub("other/b.epub", title="B")
    db = get_database(tmp_path / "ebdx.db")
    scan_and_index(tmp_path / "fiction", db)
    scan_and_index(tmp_path / "other", db)
    downgrade_database(db, 3)

    db = get_database(tmp_path / "ebdx.db")
    assert scan_and_index(tmp_path / "fiction", db) == UPDATED
    versions = {row["title"]: row["metadata_version"] for row in stored_files(db)}
    assert versions == {"A": METADATA_VERSION, "B": 0}


# --- progress display --------------------------------------------------------


def _result_console() -> tuple[io.StringIO, Console]:
    """A plain console for the command's own output, kept out of the terminal buffer."""
    buf = io.StringIO()
    return buf, Console(file=buf, width=100)


def test_indexing_shows_both_phases_of_progress(tmp_path, make_epub, diagnostic_terminal):
    """The walk pulses with a running count; the extraction pass reports a position."""
    library = tmp_path / "library"
    for i in range(3):
        make_epub(f"library/book{i}.epub", title=f"Book {i}", author="AA")

    results, console = _result_console()
    stats = scan_and_index(
        library, get_database(str(tmp_path / "ebdx.db")), console, show_progress=True
    )

    shown = diagnostic_terminal.getvalue()
    assert stats["indexed"] == 3
    assert "Scanning library" in shown
    assert "3 found" in shown
    assert "Extracting metadata" in shown
    assert "3/3" in shown
    # Results went to the results console, not into the display's stream.
    assert "Found 3 EPUB file(s)" in results.getvalue()
    assert "Found 3 EPUB file(s)" not in shown


def test_a_bracketed_filename_is_shown_verbatim(tmp_path, make_epub, diagnostic_terminal):
    """Rich reads square brackets as markup, so a file called `x[dim]y.epub`
    would have the bracketed part parsed as a tag and dropped from the display
    -- the name shown would not be the name on disk."""
    make_epub("library/x[dim]y.epub", title="Dim", author="A")

    _, console = _result_console()
    scan_and_index(
        tmp_path / "library",
        get_database(str(tmp_path / "ebdx.db")),
        console,
        show_progress=True,
    )

    assert "x[dim]y.epub" in diagnostic_terminal.getvalue()


def test_the_display_names_the_file_in_hand(tmp_path, make_epub, diagnostic_terminal):
    library = tmp_path / "library"
    make_epub("library/dune.epub", title="Dune", author="FH")

    _, console = _result_console()
    scan_and_index(library, get_database(str(tmp_path / "ebdx.db")), console, show_progress=True)

    assert "dune.epub" in diagnostic_terminal.getvalue()


def test_no_display_when_the_stream_is_not_a_terminal(tmp_path, make_epub, monkeypatch):
    """A redirected run emits no frames and no control sequences."""
    library = tmp_path / "library"
    make_epub("library/a.epub", title="A", author="AA")
    buf = io.StringIO()
    monkeypatch.setattr(progress, "_CONSOLE", Console(file=buf, width=100))

    stats = scan_and_index(library, get_database(str(tmp_path / "ebdx.db")), _result_console()[1])

    assert stats["indexed"] == 1
    assert buf.getvalue() == ""


def test_show_progress_false_renders_nothing(tmp_path, make_epub, diagnostic_terminal):
    """What --quiet asks for: a terminal, but no display."""
    library = tmp_path / "library"
    make_epub("library/a.epub", title="A", author="AA")

    stats = scan_and_index(
        library,
        get_database(str(tmp_path / "ebdx.db")),
        _result_console()[1],
        show_progress=False,
    )

    assert stats["indexed"] == 1
    assert diagnostic_terminal.getvalue() == ""


def test_a_warning_mid_display_stays_readable(
    tmp_path, make_epub, make_corrupt_epub, diagnostic_terminal
):
    """The interleaving case: a record and a live bar writing to one terminal.

    The sink is the one the CLI installs, on the console the display renders
    through, which is the whole of why this works.
    """
    library = tmp_path / "library"
    for i in range(3):
        make_epub(f"library/book{i}.epub", title=f"Book {i}", author="AA")
    corrupt = make_corrupt_epub("library/broken.epub")

    handler_id = logger.add(log_sink, level="WARNING", colorize=True)
    try:
        stats = scan_and_index(
            library,
            get_database(str(tmp_path / "ebdx.db")),
            _result_console()[1],
            show_progress=True,
        )
    finally:
        logger.remove(handler_id)

    shown = diagnostic_terminal.getvalue()
    assert stats["failed"] == 1
    assert stats["indexed"] == 3

    # The record is whole: one line, unwrapped, naming the file in full, with
    # no bar drawn through it.
    records = [frame for frame in terminal_frames(shown) if "WARNING" in frame]
    assert records, "the warning never reached the terminal"
    assert all(str(corrupt) in frame for frame in records), records
    assert not any("━" in frame or "Extracting metadata" in frame for frame in records)

    # And the display carried on below it.
    assert "4/4" in shown.split(records[-1])[-1]


def test_force_color_does_not_start_a_display_on_a_redirected_stream(
    tmp_path, make_epub, monkeypatch
):
    """``FORCE_COLOR`` makes Rich call a redirected stream a terminal.

    The guarantee is about the destination, not about Rich's colour policy, so
    the display has to stay silent here: a frame written now lands in whatever
    file stderr was pointed at.
    """
    library = tmp_path / "library"
    make_epub("library/a.epub", title="A", author="AA")
    monkeypatch.setenv("FORCE_COLOR", "1")
    buf = io.StringIO()
    monkeypatch.setattr(progress, "_CONSOLE", Console(file=buf, width=100))

    # Rich agrees this "is" a terminal -- that is the trap being guarded.
    assert progress.diagnostic_console().is_terminal is True

    stats = scan_and_index(
        library,
        get_database(str(tmp_path / "ebdx.db")),
        _result_console()[1],
        show_progress=True,
    )

    assert stats["indexed"] == 1
    assert buf.getvalue() == ""


def test_a_walk_that_has_found_nothing_still_reports_a_count(tmp_path, diagnostic_terminal):
    """A tree holding no EPUBs must still show ``0 found`` rather than a blank."""
    library = tmp_path / "library"
    (library / "sub").mkdir(parents=True)
    (library / "sub" / "notes.txt").write_text("no books here")

    stats = scan_and_index(
        library, get_database(str(tmp_path / "ebdx.db")), _result_console()[1], show_progress=True
    )

    assert stats["indexed"] == 0
    assert "0 found" in diagnostic_terminal.getvalue()


def test_progress_is_opt_in_for_direct_callers(tmp_path, make_epub, diagnostic_terminal):
    """A caller that has not installed the shared log sink gets no display.

    Default-on would mean loguru's own stderr handler writing through a live
    bar, which is the corruption the shared console exists to prevent.
    """
    library = tmp_path / "library"
    make_epub("library/a.epub", title="A", author="AA")

    stats = scan_and_index(library, get_database(str(tmp_path / "ebdx.db")), _result_console()[1])

    assert stats["indexed"] == 1
    assert diagnostic_terminal.getvalue() == ""


def test_plan_index_progress_is_opt_in_too(tmp_path, make_epub, diagnostic_terminal):
    library = tmp_path / "library"
    make_epub("library/a.epub", title="A", author="AA")

    stats = plan_index(library, None, _result_console()[1])

    assert stats["indexed"] == 1
    assert diagnostic_terminal.getvalue() == ""
