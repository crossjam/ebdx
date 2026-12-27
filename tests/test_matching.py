"""Tests for identifying books by their contents.

A book is what a file holds rather than where it is, so moving, copying, and
swapping files must neither add books nor lose them.
"""

import json
import os
import random
import shutil
import sqlite3
from pathlib import Path

import pytest
from click.testing import CliRunner
from conftest import downgrade_database, stored_files

from ebdx import scanner
from ebdx.cli import cli
from ebdx.db import (
    SCHEMA_VERSION,
    count_search_books,
    get_database,
    plan_mode,
    remove_books_without_files,
    save_book,
    save_file,
    search_books,
    unrecognised_structure,
)
from ebdx.scanner import plan_index, scan_and_index
from ebdx.utils.file_stats import FileStats


def _counts(**counts):
    found = {"indexed": 0, "updated": 0, "skipped": 0, "failed": 0}
    counts = {**found, "missing": 0, "restored": 0, **counts}
    return {"total": sum(counts[name] for name in found), **counts}


def _index(library, db_path, *, jobs=1, full=False):
    """Index a library, checking first that a dry run predicts the result."""
    planned = plan_index(library, get_database(db_path, read_only=True), jobs=jobs, full=full)
    db = get_database(db_path)
    actual = scan_and_index(library, db, jobs=jobs, full=full)
    assert planned == actual
    return actual


def _layout(db_path):
    """Map each path to the id and title of the book it holds."""
    return {
        file["path"]: (file["book_id"], file["title"])
        for file in stored_files(get_database(db_path))
    }


@pytest.fixture
def library(tmp_path, make_epub):
    """An indexed library of two books, and its database."""
    make_epub("library/a.epub", title="Alpha")
    make_epub("library/b.epub", title="Beta")
    db_path = tmp_path / "ebdx.db"
    get_database(db_path).conn.close()
    assert _index(tmp_path / "library", db_path, full=True) == _counts(indexed=2)
    return tmp_path / "library", db_path


@pytest.fixture
def no_extraction(monkeypatch):
    import ebdx.extractor as extractor

    def unexpected(path):
        raise AssertionError(f"{path} was extracted")

    monkeypatch.setattr(extractor, "extract_metadata", unexpected)


# --- the store ---------------------------------------------------------------


def _facts(fingerprint, mtime="t"):
    return {
        "file_size": 1,
        "file_mtime": mtime,
        "content_hash": f"hash {fingerprint}",
        "fingerprint": fingerprint,
    }


def _save(db, path, fingerprint, title=None, **more):
    title = title or f"Book {fingerprint}"
    book = {"path": path, "title": title, "author": "A", **_facts(fingerprint)}
    return save_book(db, book, **more)


def test_identical_files_are_one_book_that_keeps_facts_for_each(tmp_path):
    db = get_database(tmp_path / "a.db")
    first = _save(db, "/a.epub", "x")
    second = save_book(db, {"path": "/b.epub", "title": "Book x", **_facts("x", mtime="later")})

    assert (second.id, second.created) == (first.id, False)
    assert db["books"].count == 1
    assert [(f["path"], f["file_mtime"]) for f in stored_files(db)] == [
        ("/a.epub", "t"),
        ("/b.epub", "later"),
    ]


def test_changed_contents_replace_a_book_only_if_it_has_no_other_file(tmp_path):
    db = get_database(tmp_path / "a.db")
    book = _save(db, "/a.epub", "x")
    assert _save(db, "/a.epub", "y") == (book.id, False)

    _save(db, "/b.epub", "y")
    split = _save(db, "/b.epub", "z")

    assert split.id != book.id
    assert not split.created, "the path was already known"
    assert [(f["path"], f["title"]) for f in stored_files(db)] == [
        ("/a.epub", "Book y"),
        ("/b.epub", "Book z"),
    ]


def test_files_without_a_fingerprint_are_never_matched(tmp_path):
    db = get_database(tmp_path / "a.db")
    assert _save(db, "/a.epub", None).id != _save(db, "/b.epub", None).id


def test_a_file_that_takes_another_books_contents_joins_it(tmp_path):
    db = get_database(tmp_path / "a.db")
    abandoned, joined = _save(db, "/a.epub", "x"), _save(db, "/b.epub", "y")

    assert _save(db, "/a.epub", "y").id == joined.id

    assert db["books"].count == 2
    assert search_books(db, "Book x") == [], "a book without a file was returned"
    assert count_search_books(db, "Book x") == 0
    assert remove_books_without_files(db) == 1
    assert [row["id"] for row in db["books"].rows] == [joined.id]
    assert db["book_authors"].count == 1
    assert abandoned.id != joined.id
    assert remove_books_without_files(db) == 0


def test_a_file_cannot_be_recorded_for_a_book_that_is_gone(tmp_path):
    db = get_database(tmp_path / "a.db")
    with pytest.raises(LookupError):
        save_file(db, "/a.epub", 7, FileStats(1, "t", None, "x"))
    assert db["book_files"].count == 0


def test_search_returns_a_book_once_with_every_path(tmp_path):
    db = get_database(tmp_path / "a.db")
    for path in ("/c.epub", "/a.epub", "/b.epub"):
        _save(db, path, "x")
    _save(db, "/d.epub", "y")

    hits = search_books(db, "Book", limit=0)

    assert count_search_books(db, "Book") == len(hits) == 2
    by_path = {hit["path"]: hit["paths"] for hit in hits}
    assert by_path == {
        "/a.epub": ["/a.epub", "/b.epub", "/c.epub"],
        "/d.epub": ["/d.epub"],
    }
    assert len(search_books(db, "Book", limit=1)) == 1


# --- upgrading ---------------------------------------------------------------


def _version_4(tmp_path):
    """A version 4 database: three records of one file, one other, two unknown."""
    db_path = tmp_path / "v4.db"
    db = get_database(db_path)
    for path in ("/c.epub", "/a.epub", "/b.epub"):
        _save(db, path, "x")
    _save(db, "/d.epub", "y")
    _save(db, "/e.epub", None, title="Unknown")
    _save(db, "/f.epub", None, title="Unknown")
    downgrade_database(db, 4)
    return db_path


def _old_books(db_path):
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        return {row["path"]: dict(row) for row in conn.execute("SELECT * FROM books")}
    finally:
        conn.close()


def test_an_upgrade_merges_the_records_of_identical_files(tmp_path):
    db_path = _version_4(tmp_path)
    before = _old_books(db_path)
    assert len(before) == 6

    db = get_database(db_path)

    files = stored_files(db)
    assert db["books"].count == 4
    kept = min(before[path]["id"] for path in ("/a.epub", "/b.epub", "/c.epub"))
    for file in files:
        old = before[file["path"]]
        expected_id = kept if file["fingerprint"] == "x" else old["id"]
        assert file == {**old, "id": expected_id, "book_id": expected_id, "missing_since": None}
    assert db["book_authors"].count == 4
    assert [hit["paths"] for hit in search_books(db, "x")] == [["/a.epub", "/b.epub", "/c.epub"]]
    assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
    assert db.execute("PRAGMA foreign_key_check").fetchall() == []


def test_an_upgrade_keeps_the_record_with_the_newest_metadata(tmp_path):
    db_path = _version_4(tmp_path)
    newest = max(row["id"] for row in _old_books(db_path).values() if row["fingerprint"] == "x")
    conn = sqlite3.connect(db_path)
    conn.execute("UPDATE books SET metadata_version = 1, title = 'Newest' WHERE id = ?", [newest])
    conn.commit()
    conn.close()

    db = get_database(db_path)

    assert db["books"].get(newest)["title"] == "Newest"
    assert {f["book_id"] for f in stored_files(db) if f["fingerprint"] == "x"} == {newest}


def test_a_failed_upgrade_leaves_the_old_database(tmp_path):
    db_path = _version_4(tmp_path)
    conn = sqlite3.connect(db_path)
    conn.execute("CREATE INDEX mine ON books (file_size)")  # blocks dropping the column
    before = list(conn.iterdump())
    conn.close()

    with pytest.raises(sqlite3.OperationalError):
        get_database(db_path)

    conn = sqlite3.connect(db_path)
    assert conn.execute("PRAGMA user_version").fetchone() == (4,)
    assert list(conn.iterdump()) == before
    conn.execute("DROP INDEX mine")
    conn.close()
    assert get_database(db_path)["books"].count == 4


@pytest.mark.parametrize("version", [2, 3, 4, 5])
def test_every_earlier_version_is_recognised_and_planned_exactly(library, version):
    root, db_path = library
    shutil.copy2(root / "a.epub", root / "copy.epub")
    assert _index(root, db_path) == _counts(updated=1, skipped=2)
    downgrade_database(get_database(db_path), version)

    old = get_database(db_path, read_only=True)
    assert unrecognised_structure(old) is None
    assert plan_mode(old).mode == "compare"

    stats = _index(root, db_path)
    if version >= 4:
        assert stats == _counts(skipped=3)
    else:
        assert stats["updated"] >= 2 and not stats["indexed"]
    layout = _layout(db_path)
    assert [title for _, title in layout.values()] == ["Alpha", "Beta", "Alpha"]
    assert get_database(db_path)["books"].count == 2
    assert _index(root, db_path) == _counts(skipped=3)


def test_an_upgraded_and_current_library_is_not_opened(library, monkeypatch):
    root, db_path = library
    downgrade_database(get_database(db_path), 4)
    monkeypatch.setattr(scanner, "get_file_stats", None)

    assert _index(root, db_path) == _counts(skipped=2)
    version = get_database(db_path).execute("PRAGMA user_version").fetchone()[0]
    assert version == SCHEMA_VERSION


# --- moving and copying ------------------------------------------------------


@pytest.mark.parametrize("move_database", [False, True])
def test_a_moved_library_keeps_its_books(library, no_extraction, tmp_path, move_database):
    root, db_path = library
    before = _layout(db_path)
    hashes = [file["content_hash"] for file in stored_files(get_database(db_path))]
    moved = root.rename(tmp_path / "elsewhere")
    if move_database:
        db_path = Path(shutil.move(db_path, moved / "moved.db"))

    assert _index(moved, db_path) == _counts(updated=2)

    assert _layout(db_path) == {str(moved / Path(p).name): book for p, book in before.items()}
    files = stored_files(get_database(db_path))
    assert [file["content_hash"] for file in files] == hashes
    assert None not in hashes
    assert _index(moved, db_path) == _counts(skipped=2)


def test_a_renamed_file_keeps_its_book(library, no_extraction):
    root, db_path = library
    book = _layout(db_path)[str(root / "a.epub")]
    (root / "a.epub").rename(root / "z.epub")

    assert _index(root, db_path) == _counts(updated=1, skipped=1)
    assert _layout(db_path)[str(root / "z.epub")] == book
    assert len(_layout(db_path)) == 2


def test_an_added_copy_joins_its_book(library, no_extraction):
    root, db_path = library
    shutil.copy(root / "a.epub", root / "copy.epub")

    assert _index(root, db_path) == _counts(updated=1, skipped=2)
    layout = _layout(db_path)
    assert layout[str(root / "copy.epub")] == layout[str(root / "a.epub")]
    # The copy was not checked in full, so it does not borrow the other's hash.
    assert stored_files(get_database(db_path))[2]["content_hash"] is None


def test_a_file_that_cannot_be_examined_is_not_taken_to_be_gone(library, monkeypatch):
    root, db_path = library
    old, new = root / "a.epub", root / "z.epub"
    old.rename(new)
    stat = Path.stat

    def denied(path, **options):
        if path == old:
            raise PermissionError("no access")
        return stat(path, **options)

    monkeypatch.setattr(Path, "stat", denied)
    assert _index(root, db_path) == _counts(updated=1, skipped=1)
    layout = _layout(db_path)
    assert layout[str(old)] == layout[str(new)]


def test_damage_during_a_move_is_found_by_a_full_run(library, no_extraction):
    root, db_path = library
    contents = bytearray((root / "a.epub").read_bytes())
    contents[contents.index(b"PK\x01\x02") - 1] ^= 1  # the last member's data
    (root / "a.epub").unlink()
    (root / "z.epub").write_bytes(contents)

    assert _index(root, db_path) == _counts(updated=1, skipped=1)
    # Extraction is refused here, so noticing the damage counts as a failure.
    assert _index(root, db_path, full=True) == _counts(failed=1, skipped=1)


def test_swapped_files_keep_their_books(library, no_extraction):
    root, db_path = library
    before = _layout(db_path)
    a, b = root / "a.epub", root / "b.epub"
    a.rename(root / "t")
    b.rename(a)
    (root / "t").rename(b)
    os.utime(a, (1, 1))
    os.utime(b, (2, 2))

    assert _index(root, db_path) == _counts(updated=2)
    assert _layout(db_path) == {str(a): before[str(b)], str(b): before[str(a)]}


def test_a_book_overwritten_by_another_is_removed(library, no_extraction):
    root, db_path = library
    beta = _layout(db_path)[str(root / "b.epub")]
    shutil.copy(root / "b.epub", root / "a.epub")

    assert _index(root, db_path) == _counts(updated=1, skipped=1)
    assert set(_layout(db_path).values()) == {beta}
    assert get_database(db_path)["books"].count == 1


def test_a_book_left_without_a_file_by_an_interruption_is_removed_later(library, monkeypatch):
    root, db_path = library
    shutil.copy(root / "b.epub", root / "a.epub")
    monkeypatch.setattr(scanner, "_BATCH_SIZE", 1)
    read_file = scanner._read_file

    def interrupted(path, known, *, full):
        if path.name == "b.epub":
            raise KeyboardInterrupt
        return read_file(path, known, full=full)

    with monkeypatch.context() as patch:
        patch.setattr(scanner, "_read_file", interrupted)
        with pytest.raises(KeyboardInterrupt):
            scan_and_index(root, get_database(db_path))

    db = get_database(db_path)
    assert db["books"].count == 2
    assert search_books(db, "Alpha") == []
    assert _index(root, db_path) == _counts(skipped=2)
    assert db["books"].count == 1


def test_a_book_whose_file_changes_as_a_copy_appears_is_kept_with_the_copy(library, make_epub):
    root, db_path = library
    book = _layout(db_path)[str(root / "b.epub")]
    shutil.copy(root / "b.epub", root / "aa.epub")  # read before b.epub
    make_epub("library/b.epub", title="Gamma")

    assert _index(root, db_path) == _counts(updated=2, skipped=1)
    layout = _layout(db_path)
    assert layout[str(root / "aa.epub")] == book
    assert layout[str(root / "b.epub")][1] == "Gamma"


@pytest.mark.parametrize("batch_size", [1, 100])
@pytest.mark.parametrize("jobs", [1, 4])
def test_a_damaged_copy_counts_the_same_however_it_is_read(
    tmp_path, make_epub, monkeypatch, jobs, batch_size
):
    """Its metadata is not needed once the good copy is stored."""
    monkeypatch.setattr(scanner, "_BATCH_SIZE", batch_size)
    good = make_epub("library/a.epub", title="Alpha")
    damaged = bytearray(good.read_bytes())
    opf = damaged.index(b"content.opf", damaged.index(b"container.xml") + 50)
    damaged[opf + 20] ^= 0xFF
    copy = tmp_path / "library" / "b.epub"
    copy.write_bytes(damaged)
    alone = scanner._read_file(copy, scanner.KnownBooks(), full=False)
    assert alone.problem and alone.facts.fingerprint
    db_path = tmp_path / "ebdx.db"
    get_database(db_path).conn.close()

    assert _index(tmp_path / "library", db_path, jobs=jobs) == _counts(indexed=1, updated=1)


def test_a_failed_write_does_not_lose_the_copies_that_follow_it(tmp_path, make_epub, monkeypatch):
    """A copy read while its book was thought to be stored has to be read again."""
    import ebdx.db as ebdx_db

    shutil.copy(make_epub("library/a.epub", title="Alpha"), tmp_path / "library" / "b.epub")
    save = ebdx_db.save_book
    failures = iter([sqlite3.OperationalError("injected")])

    def fails_once(db, book, **options):
        saved = save(db, book, **options)
        for failure in failures:
            raise failure
        return saved

    monkeypatch.setattr(ebdx_db, "save_book", fails_once)
    db = get_database(tmp_path / "ebdx.db")
    assert scan_and_index(tmp_path / "library", db) == _counts(failed=1, indexed=1)
    assert [file["path"][-6:] for file in stored_files(db)] == ["b.epub"]


@pytest.mark.parametrize("batch_size", [1, 100])
@pytest.mark.parametrize("jobs", [1, 4])
def test_old_contents_found_after_their_book_was_replaced_are_a_new_book(
    library, make_epub, monkeypatch, jobs, batch_size
):
    """They are first seen as known, and must be read once they no longer are."""
    monkeypatch.setattr(scanner, "_BATCH_SIZE", batch_size)
    root, db_path = library
    book = _layout(db_path)[str(root / "a.epub")]
    (root / "a.epub").rename(root / "z.epub")
    make_epub("library/a.epub", title="Gamma")

    assert _index(root, db_path, jobs=jobs) == _counts(indexed=1, updated=1, skipped=1)
    layout = _layout(db_path)
    assert layout[str(root / "a.epub")] == (book[0], "Gamma")
    assert layout[str(root / "z.epub")][1] == "Alpha"


def test_a_moved_book_with_old_metadata_is_refreshed(library):
    root, db_path = library
    db = get_database(db_path)
    db.execute("UPDATE books SET metadata_version = 0, title = 'Old'")
    db.conn.commit()
    (root / "a.epub").rename(root / "z.epub")

    assert _index(root, db_path) == _counts(updated=2)
    assert [title for _, title in _layout(db_path).values()] == ["Beta", "Alpha"]


def test_copies_of_a_book_lost_with_its_batch_are_stored(tmp_path, make_epub, monkeypatch):
    """A full disk can undo a book that was already matched against."""
    import ebdx.db as ebdx_db

    first = make_epub("library/a.epub", title="Alpha")
    make_epub("library/b.epub", title="Beta")
    shutil.copy(first, tmp_path / "library" / "c.epub")
    save = ebdx_db.save_book

    def failing(db, book, **options):
        if book["title"] == "Beta":
            db.conn.rollback()
            raise sqlite3.OperationalError("disk full")
        return save(db, book, **options)

    monkeypatch.setattr(ebdx_db, "save_book", failing)
    monkeypatch.setattr(scanner, "_BATCH_SIZE", 2)
    db = get_database(tmp_path / "ebdx.db")
    assert scan_and_index(tmp_path / "library", db) == _counts(failed=2, indexed=1)
    assert [file["title"] for file in stored_files(db)] == ["Alpha"]


CHANGES = ["move", "copy", "overwrite", "swap", "edit", "touch", "delete", "delete", "restore"]


@pytest.mark.parametrize("seed", range(6))
def test_random_changes_give_one_result_however_they_are_indexed(
    tmp_path, make_epub, monkeypatch, seed
):
    """Dry and real runs, thread counts, and batch sizes must all agree."""
    rng = random.Random(seed)
    trash = tmp_path / "trash"
    trash.mkdir()
    root = tmp_path / "library"
    for i in range(6):
        make_epub(f"library/{i}.epub", title=f"Title {i}")
    variants = [(1, 100), (3, 100), (1, 1), (3, 2)]
    databases = [tmp_path / f"{i}.db" for i in range(len(variants))]
    for db_path in databases:
        get_database(db_path).conn.close()

    for step in range(6):
        for change in range(rng.randrange(1, 5)):
            files = sorted(root.iterdir())
            one, two = rng.sample(files, 2)
            new = root / f"{rng.randrange(100)}-{step}{change}.epub"
            match rng.choice(CHANGES):
                case "move":
                    one.rename(new)
                case "copy":
                    shutil.copy2(one, new)
                case "overwrite":
                    shutil.copy(one, two)
                case "swap":
                    one.rename(root / "t")
                    two.rename(one)
                    (root / "t").rename(two)
                case "edit":
                    make_epub(f"library/{one.name}", title=f"Title {seed} {step} {change}")
                case "touch":
                    os.utime(one, (step + 1, change + 1))
                case "delete" if len(files) > 3:
                    one.rename(trash / one.name)
                case "restore" if any(trash.iterdir()):
                    back = rng.choice(sorted(trash.iterdir()))
                    back.rename(root / back.name)

        results = []
        for db_path, (jobs, batch_size) in zip(databases, variants, strict=True):
            monkeypatch.setattr(scanner, "_BATCH_SIZE", batch_size)
            stats = _index(root, db_path, jobs=jobs, full=step == 3)
            files = [
                {
                    **{key: value for key, value in file.items() if key != "indexed_at"},
                    "missing_since": file["missing_since"] is not None,
                }
                for file in stored_files(get_database(db_path))
            ]
            results.append((stats, files))
            assert _index(root, db_path) == _counts(skipped=stats["total"])
        assert all(result == results[0] for result in results)

        _, files = results[0]
        import ebdx.extractor as extractor

        for file in files:
            assert file["missing_since"] == (not Path(file["path"]).exists())
        titles = {file["path"]: file["title"] for file in files}
        for path in root.iterdir():
            assert titles[str(path)] == (extractor.extract_metadata(path) or {})["title"]
        books = {(file["fingerprint"], file["book_id"]) for file in files}
        assert len(books) == len({b for _, b in books}) == len({f for f, _ in books})
        assert get_database(databases[0])["books"].count == len(books)


# --- output ------------------------------------------------------------------


@pytest.mark.parametrize("fmt", ["table", "json", "jsonl", "csv"])
def test_search_output_names_every_file_of_a_book(library, fmt):
    import csv
    import io

    root, db_path = library
    for name in ("c.epub", "d.epub"):
        shutil.copy(root / "a.epub", root / name)
    _index(root, db_path)
    paths = [str(root / name) for name in ("a.epub", "c.epub", "d.epub")]

    result = CliRunner().invoke(
        cli, ["--format", fmt, "search", "Alpha", "-d", str(db_path)], env={"COLUMNS": "400"}
    )

    assert result.exit_code == 0, result.output
    if fmt == "table":
        assert "(+2 more)" in result.output
        assert "1 found" in result.output
        return
    if fmt == "csv":
        (record,) = csv.DictReader(io.StringIO(result.stdout))
        record["paths"] = json.loads(record["paths"])
    else:
        loaded = json.loads(result.stdout)
        record = loaded[0] if fmt == "json" else loaded
    assert (record["path"], record["paths"]) == (paths[0], paths)
