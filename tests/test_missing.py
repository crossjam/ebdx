"""Tests for marking files that have gone missing.

A missing file is often one on a drive that is not connected, so its book is
kept, marked, and unmarked as soon as the file is found again.
"""

import csv
import io
import json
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
    mark_missing_files,
    plan_mode,
    save_book,
    search_books,
)
from ebdx.scanner import plan_index, scan_and_index


def _index(root, db_path):
    """Index a directory, checking first that a dry run predicts the counts."""
    planned = plan_index(root, get_database(db_path, read_only=True))
    actual = scan_and_index(root, get_database(db_path))
    assert planned == actual
    return {name: count for name, count in actual.items() if count and name != "total"}


def _marks(db_path):
    """The name and mark of every stored file."""
    files = stored_files(get_database(db_path))
    return {Path(file["path"]).name: file["missing_since"] for file in files}


def _missing(db_path):
    return {name for name, since in _marks(db_path).items() if since is not None}


@pytest.fixture
def library(tmp_path, make_epub):
    """An indexed library of two books, and its database."""
    make_epub("library/a.epub", title="Alpha")
    make_epub("library/b.epub", title="Beta")
    db_path = tmp_path / "ebdx.db"
    get_database(db_path).conn.close()
    assert _index(tmp_path / "library", db_path) == {"indexed": 2}
    return tmp_path / "library", db_path


# --- the store ---------------------------------------------------------------


def test_marking_and_clearing_change_nothing_else(tmp_path):
    db = get_database(tmp_path / "a.db")
    for path in ("/a.epub", "/b.epub"):
        save_book(db, {"path": path, "title": "Dune", "file_size": 3, "indexed_at": "then"})
    before = stored_files(db)
    assert [file["missing_since"] for file in before] == [None, None]

    assert mark_missing_files(db, ["/a.epub"], [], "first") == (1, 0)
    assert mark_missing_files(db, ["/a.epub"], ["/b.epub"], "second") == (0, 0)
    assert stored_files(db) == [{**before[0], "missing_since": "first"}, before[1]]
    assert count_search_books(db, "Dune") == 2

    assert mark_missing_files(db, [], ["/a.epub"], "third") == (0, 1)
    assert stored_files(db) == before


def test_an_upgrade_from_version_5_adds_the_field_unset(library, tmp_path):
    _, db_path = library
    before = stored_files(get_database(db_path))
    downgrade_database(get_database(db_path), 5)
    assert plan_mode(get_database(db_path, read_only=True)).mode == "compare"

    db = get_database(db_path)

    assert db.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
    assert stored_files(db) == before
    fresh = get_database(tmp_path / "fresh.db")
    assert db["book_files"].columns == fresh["book_files"].columns


@pytest.mark.parametrize(("version", "column"), [(5, "fingerprint"), (6, "missing_since")])
def test_a_files_table_missing_a_column_of_its_own_version_is_unusable(library, version, column):
    _, db_path = library
    if version == 5:
        downgrade_database(get_database(db_path), 5)
    conn = sqlite3.connect(db_path)
    conn.execute("DROP INDEX idx_book_files_fingerprint")
    conn.execute(f"ALTER TABLE book_files DROP COLUMN {column}")
    conn.commit()
    conn.close()

    predicted = plan_mode(get_database(db_path, read_only=True))
    assert predicted.mode == "unusable"
    assert column in predicted.reason


def test_search_prefers_a_path_that_is_not_missing(tmp_path):
    db = get_database(tmp_path / "a.db")
    paths = ["/a.epub", "/b.epub", "/c.epub"]
    for path in paths:
        save_book(db, {"path": path, "title": "Dune", "fingerprint": "x"})

    def shown():
        (hit,) = search_books(db, "Dune")
        assert hit["paths"] == paths
        return hit["path"], hit["missing"], hit["missing_paths"]

    assert shown() == ("/a.epub", False, [])
    mark_missing_files(db, ["/a.epub"], [], "now")
    assert shown() == ("/b.epub", False, ["/a.epub"])
    mark_missing_files(db, ["/b.epub", "/c.epub"], [], "now")
    assert shown() == ("/a.epub", True, paths)


def test_a_version_5_database_can_be_searched_without_upgrading(library):
    _, db_path = library
    downgrade_database(get_database(db_path), 5)

    (hit,) = search_books(get_database(db_path, read_only=True), "Alpha")
    assert (hit["missing"], hit["missing_paths"]) == (False, [])
    result = CliRunner().invoke(cli, ["--dry-run", "search", "Alpha", "-d", str(db_path)])
    assert result.exit_code == 0, result.output
    assert "Search Results (1 found)" in result.output


# --- indexing ----------------------------------------------------------------


def test_a_deleted_file_is_marked_once_and_cleared_when_it_returns(library, tmp_path, monkeypatch):
    root, db_path = library
    before = stored_files(get_database(db_path))
    away = (root / "a.epub").rename(tmp_path / "away")

    assert _index(root, db_path) == {"skipped": 1, "missing": 1}
    since = _marks(db_path)["a.epub"]
    assert since is not None
    assert stored_files(get_database(db_path)) == [{**before[0], "missing_since": since}, before[1]]

    assert _index(root, db_path) == {"skipped": 1}
    assert _marks(db_path)["a.epub"] == since, "the time it was first missing changed"

    away.rename(root / "a.epub")
    monkeypatch.setattr(scanner, "get_file_stats", None)  # unchanged, so never opened
    assert _index(root, db_path) == {"skipped": 2, "restored": 1}
    assert stored_files(get_database(db_path)) == before


def test_a_file_that_returns_changed_is_updated_and_cleared(library, make_epub):
    root, db_path = library
    (root / "a.epub").unlink()
    _index(root, db_path)
    make_epub("library/a.epub", title="Gamma")

    assert _index(root, db_path) == {"skipped": 1, "updated": 1, "restored": 1}
    assert _missing(db_path) == set()
    assert [hit["title"] for hit in search_books(get_database(db_path), "Gamma")] == ["Gamma"]


def test_a_file_that_returns_unreadable_is_not_missing(library):
    root, db_path = library
    (root / "a.epub").unlink()
    _index(root, db_path)
    (root / "a.epub").write_text("not an epub")

    assert _index(root, db_path) == {"skipped": 1, "failed": 1, "restored": 1}
    assert _missing(db_path) == set()


def test_only_the_indexed_directory_is_judged(tmp_path, make_epub):
    """The name of one directory begins with that of the other."""
    db_path = tmp_path / "ebdx.db"
    get_database(db_path).conn.close()
    sci, scifi = tmp_path / "sci", tmp_path / "scifi"
    kept = {}
    for root in (sci, scifi):
        kept[root] = make_epub(f"{root.name}/{root.name}.epub", title=root.name)
        _index(root, db_path)
        kept[root].rename(tmp_path / f"{root.name}.away")

    assert _index(sci, db_path) == {"missing": 1}
    assert _missing(db_path) == {"sci.epub"}

    # Nor does a run elsewhere clear a mark, even though the file is back.
    (tmp_path / "sci.away").rename(kept[sci])
    assert _index(scifi, db_path) == {"missing": 1}
    assert _missing(db_path) == {"sci.epub", "scifi.epub"}


def test_a_root_given_as_a_symlink_covers_what_it_leads_to(library, tmp_path):
    root, db_path = library
    link = tmp_path / "link"
    link.symlink_to(root, target_is_directory=True)
    (root / "a.epub").unlink()

    assert _index(link, db_path) == {"skipped": 1, "missing": 1}


def test_an_empty_directory_marks_everything_and_removes_nothing(library, tmp_path):
    """As when a share is not mounted."""
    root, db_path = library
    root.rename(tmp_path / "unmounted")
    root.mkdir()

    assert _index(root, db_path) == {"missing": 2}
    db = get_database(db_path)
    assert (db["books"].count, db["book_files"].count) == (2, 2)

    root.rmdir()
    (tmp_path / "unmounted").rename(root)
    assert _index(root, db_path) == {"skipped": 2, "restored": 2}


def test_a_file_that_cannot_be_examined_is_not_marked(library, monkeypatch):
    root, db_path = library
    path = root / "a.epub"
    path.unlink()
    stat = Path.stat

    def denied(self, **options):
        if self == path:
            raise PermissionError("no access")
        return stat(self, **options)

    monkeypatch.setattr(Path, "stat", denied)
    assert _index(root, db_path) == {"skipped": 1}
    assert _missing(db_path) == set()


def test_a_file_in_a_directory_that_cannot_be_read_is_not_marked(library, make_epub, monkeypatch):
    """The walk passes over it without a word, but the file is still there."""
    root, db_path = library
    make_epub("library/sub/c.epub", title="Gamma")
    _index(root, db_path)
    walk = scanner.iter_epub_files
    monkeypatch.setattr(
        scanner, "iter_epub_files", lambda r: (p for p in walk(r) if p.parent.name != "sub")
    )

    assert _index(root, db_path) == {"skipped": 2}
    assert _missing(db_path) == set()


def test_a_moved_file_is_not_missing_but_a_deleted_copy_is(library):
    root, db_path = library
    (root / "a.epub").rename(root / "z.epub")
    shutil.copy(root / "b.epub", root / "copy.epub")
    assert _index(root, db_path) == {"skipped": 1, "updated": 2}
    assert _missing(db_path) == set()

    (root / "copy.epub").unlink()
    assert _index(root, db_path) == {"skipped": 2, "missing": 1}
    assert _missing(db_path) == {"copy.epub"}


def test_a_missing_file_found_elsewhere_is_replaced(library, tmp_path):
    root, db_path = library
    away = (root / "a.epub").rename(tmp_path / "away")
    _index(root, db_path)
    away.rename(root / "z.epub")

    assert _index(root, db_path) == {"skipped": 1, "updated": 1}
    assert _marks(db_path) == {"b.epub": None, "z.epub": None}


def test_an_interrupted_run_marks_nothing(library, monkeypatch):
    root, db_path = library
    (root / "a.epub").unlink()

    def interrupted(*args, **options):
        raise KeyboardInterrupt

    monkeypatch.setattr(scanner, "_read_file", interrupted)
    with pytest.raises(KeyboardInterrupt):
        scan_and_index(root, get_database(db_path))
    assert _missing(db_path) == set()


def test_a_failure_to_store_marks_is_an_error_with_zero_counts(library, monkeypatch):
    from loguru import logger

    import ebdx.db as ebdx_db

    root, db_path = library
    (root / "a.epub").unlink()

    def failing(*args):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(ebdx_db, "mark_missing_files", failing)
    records = []
    handler_id = logger.add(lambda m: records.append(m.record), level="WARNING")
    try:
        stats = scan_and_index(root, get_database(db_path))
    finally:
        logger.remove(handler_id)

    assert (stats["skipped"], stats["missing"], stats["restored"]) == (1, 0, 0)
    assert [(r["level"].name, "locked" in r["message"]) for r in records] == [("ERROR", True)]


def test_an_unchanged_library_is_not_written_to(library):
    root, db_path = library
    (root / "a.epub").unlink()
    _index(root, db_path)
    db = get_database(db_path)
    before = db.conn.total_changes
    contents = db_path.read_bytes()

    scan_and_index(root, db)

    assert db.conn.total_changes == before
    assert db_path.read_bytes() == contents


# --- output ------------------------------------------------------------------


def _run(fmt, *args):
    result = CliRunner().invoke(cli, ["--format", fmt, *map(str, args)], env={"COLUMNS": "400"})
    assert result.exit_code == 0, result.output
    if fmt == "csv":
        return list(csv.DictReader(io.StringIO(result.stdout)))
    if fmt == "jsonl":
        return [json.loads(line) for line in result.stdout.splitlines()]
    return json.loads(result.stdout) if fmt == "json" else result.stdout


def test_index_reports_missing_and_restored_files(library, tmp_path):
    root, db_path = library
    away = (root / "a.epub").rename(tmp_path / "away")

    planned = CliRunner().invoke(cli, ["--dry-run", "index", str(root), "-d", str(db_path)])
    assert "│ Would mark missing │     1 │" in planned.stdout
    assert "│ Would restore      │     0 │" in planned.stdout
    assert _missing(db_path) == set()
    assert "│ Newly missing │     1 │" in _run("table", "index", root, "-d", db_path)

    away.rename(root / "a.epub")
    record = _run("json", "index", root, "-d", db_path)
    assert (record["missing"], record["restored"], record["skipped"]) == (0, 1, 2)
    assert "│ Restored      │     0 │" in _run("table", "index", root, "-d", db_path)


@pytest.mark.parametrize("fmt", ["table", "json", "jsonl", "csv"])
def test_search_output_marks_missing_books(library, fmt):
    root, db_path = library
    for name in ("c.epub", "d.epub"):
        shutil.copy(root / "b.epub", root / name)
    _index(root, db_path)
    (root / "a.epub").unlink()
    (root / "b.epub").unlink()
    _index(root, db_path)

    alpha = _run(fmt, "search", "Alpha", "-d", db_path)
    beta = _run(fmt, "search", "Beta", "-d", db_path)

    if fmt == "table":
        assert "a.epub (missing)" in alpha
        assert "c.epub (+2 more, 1 missing)" in beta
        return
    (alpha,), (beta,) = alpha, beta
    paths = [alpha["missing_paths"], beta["missing_paths"]]
    if fmt == "csv":
        paths = [json.loads(text) for text in paths]
        assert (alpha["missing"], beta["missing"]) == ("True", "False")
    else:
        assert (alpha["missing"], beta["missing"]) == (True, False)
    assert paths == [[str(root / "a.epub")], [str(root / "b.epub")]]
    assert beta["path"] == str(root / "c.epub")
