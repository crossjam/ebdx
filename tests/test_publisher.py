"""Tests for searching by publisher.

The publisher is in the search index, but matches only an expression that names
it. Every other search must behave as if it were not there.
"""

import random
import sqlite3

import pytest
from click.testing import CliRunner
from conftest import downgrade_database, stored_files

from ebdx.cli import cli
from ebdx.db import (
    SCHEMA_VERSION,
    InvalidQueryError,
    count_search_books,
    get_database,
    save_book,
    search_books,
)

BOOKS = [
    ("Kubernetes in Practice", "Ann Lee", "O'Reilly Media, Inc."),
    ("Learning Python", "Mark Reed", "O\u2019Reilly Media"),
    ("Python for Reilly", "Bo Manning", "No Starch Press"),
    ("The Printing Press", "Cy Dent", "Manning Publications"),
    ("A Publisher's Life", "Di Fox", ""),
]


@pytest.fixture
def db_path(tmp_path):
    db_path = tmp_path / "ebdx.db"
    db = get_database(db_path)
    for title, author, publisher in BOOKS:
        path = f"/{title}.epub"
        save_book(db, {"path": path, "title": title, "author": author, "publisher": publisher})
    db.conn.close()
    return db_path


def _titles(db_path, query, *, fts=True):
    db = get_database(db_path)
    hits = search_books(db, query, limit=0, fts=fts)
    assert count_search_books(db, query, fts=fts) == len(hits)
    return {hit["title"].split()[0] for hit in hits}


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("publisher:reilly", {"Kubernetes", "Learning"}),
        ("PUBLISHER : reilly", {"Kubernetes", "Learning"}),
        ('"publisher":reilly', {"Kubernetes", "Learning"}),
        ("publisher:reilly AND kubernetes", {"Kubernetes"}),
        ("publisher:reilly NOT python", {"Kubernetes"}),
        ('publisher:"no starch"', {"Python"}),
        ("publisher:rei*", {"Kubernetes", "Learning"}),
        ("{title publisher}:press", {"Python", "The"}),
        ("title:press OR publisher:press", {"Python", "The"}),
        # A word without a column is searched for in the publisher too.
        ("publisher:reilly OR manning", {"Kubernetes", "Learning", "Python", "The"}),
        ("- title : reilly AND publisher:media", {"Kubernetes", "Learning"}),
    ],
)
def test_an_expression_that_names_the_publisher_searches_it(db_path, query, expected):
    assert _titles(db_path, query) == expected


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("reilly", {"Python"}),
        ("press", {"The"}),
        ("manning", {"Python"}),
        ("media", set()),
        ("reilly OR press", {"Python", "The"}),
        ("pre*", {"The"}),
        ("- title : reilly", set()),
        ("publisher", {"A"}),
        ('"publisher"', {"A"}),
        ("title:publisher", {"A"}),
        ('"x ) publisher:" OR press', {"The"}),
    ],
)
def test_no_other_expression_matches_the_publisher(db_path, query, expected):
    assert _titles(db_path, query) == expected


@pytest.mark.parametrize(
    ("query", "expected"),
    [("press", {"The"}), ("media", set()), ("publisher:reilly", set()), ("Press The", {"The"})],
)
def test_literal_text_never_matches_the_publisher(db_path, query, expected):
    assert _titles(db_path, query, fts=False) == expected


@pytest.mark.parametrize("query", ["publisher:reilly AND", "publisher:(reilly", "publishr:reilly"])
def test_an_invalid_expression_is_still_reported(db_path, query):
    with pytest.raises(InvalidQueryError):
        search_books(get_database(db_path), query, fts=True)
    result = CliRunner().invoke(cli, ["search", "--fts", query, "-d", str(db_path)])
    assert result.exit_code != 0
    assert "Invalid search query" in result.output


@pytest.mark.parametrize("query", ["dune", "publisher:reilly"])
def test_a_damaged_index_is_not_reported_as_a_bad_query(db_path, query):
    db = get_database(db_path)
    db.execute("DROP TABLE books_fts")
    with pytest.raises(sqlite3.OperationalError):
        search_books(db, query, fts=True)


def test_the_index_follows_the_stored_publisher(db_path):
    db = get_database(db_path)
    book = {"path": "/Learning Python.epub", "title": "Learning Python"}
    saved = save_book(db, {**book, "publisher": "Packt"})
    assert _titles(db_path, "publisher:packt") == {"Learning"}
    assert _titles(db_path, "publisher:reilly") == {"Kubernetes"}

    db["books"].delete(saved.id)
    db.conn.commit()
    assert _titles(db_path, "publisher:packt") == set()


@pytest.mark.parametrize("version", [2, 3, 4, 5, 6])
def test_upgrades_index_the_publisher_and_change_nothing_else(db_path, version):
    before = stored_files(get_database(db_path))
    downgrade_database(get_database(db_path), version)
    db = get_database(db_path)

    assert db.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
    assert stored_files(db) == before
    assert _titles(db_path, "publisher:reilly") == {"Kubernetes", "Learning"}
    assert _titles(db_path, "press", fts=False) == {"The"}


def test_a_dry_run_searches_a_version_6_database_except_for_publishers(db_path):
    downgrade_database(get_database(db_path), 6)
    contents = db_path.read_bytes()

    def run(*args):
        result = CliRunner().invoke(cli, ["--dry-run", "search", *args, "-d", str(db_path)])
        assert result.exit_code == 0, result.output
        return result.output

    assert "make the publisher searchable" in run("press")
    for args in (["press"], ["--fts", "title:press"]):
        assert "Search Results (1 found)" in run(*args)
    assert "The search cannot run until that happens" in run("--fts", "publisher:reilly")
    assert db_path.read_bytes() == contents


# --- generated expressions ---------------------------------------------------

WORDS = ["press", "reilly", "python", "media", "publisher", "manning", "no", "starch"]
FIELDS = ["title", "author", "series", "tags", "description"]


def _expression(rng, depth=0):
    """A random expression that never names the publisher as a column."""
    kind = rng.randrange(10 if depth < 3 else 5)
    word = rng.choice(WORDS)
    match kind:
        case 0 | 1:
            return word
        case 2:
            return f'"{word} {rng.choice(WORDS)}"'
        case 3:
            return rng.choice([f"{word[:3]}*", f"^{word}", f"{word} + {rng.choice(WORDS)}"])
        case 4:
            return f"NEAR({word} {rng.choice(WORDS)}, {rng.randrange(1, 6)})"
        case 5 | 6:
            columns = " ".join(rng.sample(FIELDS, rng.randrange(1, 4)))
            sign = rng.choice(["", "- "])
            return f"{sign}{{{columns}}} : ({_expression(rng, depth + 1)})"
        case _:
            operator = rng.choice(["AND", "OR", "NOT"])
            return f"({_expression(rng, depth + 1)} {operator} {_expression(rng, depth + 1)})"


def test_generated_expressions_match_as_if_the_publisher_were_not_indexed(tmp_path):
    rng = random.Random(7)
    db = get_database(tmp_path / "ebdx.db")
    for i in range(150):
        text = {name: " ".join(rng.choices(WORDS, k=rng.randrange(4))) for name in FIELDS}
        publisher = " ".join(rng.choices(WORDS, k=2))
        save_book(db, {**text, "path": f"/{i}.epub", "publisher": publisher})
    columns = ", ".join(FIELDS)
    db.execute(f"CREATE VIRTUAL TABLE reference USING fts5({columns})")
    db.execute(f"INSERT INTO reference (rowid, {columns}) SELECT id, {columns} FROM books")

    sizes = set()
    affected = 0
    for _ in range(400):
        query = _expression(rng)
        expected = {
            row[0]
            for row in db.execute("SELECT rowid FROM reference WHERE reference MATCH ?", [query])
        }
        assert {hit["id"] for hit in search_books(db, query, limit=0, fts=True)} == expected, query
        unlimited = db.execute(
            "SELECT count(*) FROM books_fts WHERE books_fts MATCH ?", [query]
        ).fetchone()[0]
        affected += unlimited != len(expected)
        sizes.add(len(expected))
    # The comparison would prove little if few expressions could differ.
    assert affected > 100
    assert len(sizes) > 20
