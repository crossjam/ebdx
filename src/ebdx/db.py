"""
SQLite database operations for ebdx.

Provides database connection management and query functions
for indexing and searching EPUB metadata using sqlite_utils.
"""

import json
import sqlite3
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING, NamedTuple

from loguru import logger

if TYPE_CHECKING:
    from sqlite_utils import Database

    from ebdx.utils.file_stats import FileStats


class InvalidQueryError(ValueError):
    """Raised when a search query cannot be parsed by SQLite FTS5.

    Carries the underlying SQLite message so the CLI can show it without
    leaking a traceback.
    """


class AddedColumn(NamedTuple):
    """Complete definition for a column that a migration adds or removes."""

    column_type: type
    not_null: bool = False
    default: str | int | float | bool | None = None


class Migration(NamedTuple):
    """One atomic schema upgrade, from the preceding version to ``target``.

    ``apply`` must use raw ``db.execute`` statements only. Helpers such as
    sqlite-utils' ``add_column`` or ``Table.transform`` may commit the enclosing
    transaction and break atomicity. ``ensure_schema`` must idempotently create
    any migration-owned tables or indexes not covered by the core schema; it
    runs on fresh databases as well as existing ones. It must also use raw SQL
    because it may run inside the atomic FTS repair transaction. A step that
    changes what the full-text index reads must drop it with :func:`_drop_fts`
    and set ``rebuilds_search=True``, so the next schema setup recreates and
    refills it. ``removes`` names the columns the step drops, so that the
    layouts of earlier versions are still recognised.
    """

    target: int
    description: str
    apply: Callable[["Database"], None]
    adds: Mapping[str, Mapping[str, AddedColumn]]
    ensure_schema: Callable[["Database"], None]
    rebuilds_search: bool = False
    removes: Mapping[str, Mapping[str, AddedColumn]] = MappingProxyType({})


# Version 1 is the first layout with path-keyed book identity. Older databases
# cannot be migrated safely because they do not have a stable file path.
_BASE_VERSION = 1
_MIGRATIONS: tuple[Migration, ...] = ()


def _validate_migrations() -> None:
    expected = _BASE_VERSION + 1
    for migration in _MIGRATIONS:
        if migration.target != expected:
            raise ValueError(
                f"migration targets must be contiguous: expected {expected}, got {migration.target}"
            )
        expected += 1


SCHEMA_VERSION = _BASE_VERSION + len(_MIGRATIONS)

_FTS_TRIGGERS = ("books_ai", "books_ad", "books_au")

# Searchable columns of ``books_fts``, in order. Single source of truth: the
# table is created from this list, and the query validator below builds its
# scratch table from the same list so column filters resolve identically.
# These are plain identifiers written here, never caller input.
_FTS_COLUMNS = ("title", "author", "series", "tags", "description", "publisher")

# Searched only by an expression that names them. Words such as "press" would
# otherwise match every book of some publishers.
_NAMED_ONLY_COLUMNS = ("publisher",)

# The authors table as this build writes it. `name` is read by the FTS triggers
# and written by save_book's author lookup.
_AUTHORS_COLUMNS = {"id": int, "name": str}

# The books table as this build writes it. Single source of truth: the table is
# created from this, and plan_mode checks an existing table against it, so a
# layout missing any of these is recognised as one this build cannot write to.
_BOOKS_COLUMNS = {
    "id": int,
    "title": str,
    "author_id": int,
    "series": str,
    "series_index": float,
    "publisher": str,
    "published": str,
    "isbn": str,
    "language": str,
    "tags": str,
}

# Where the files of each book are, and the facts that tell whether one has
# changed. Created by a migration step, for new databases too.
_BOOK_FILES_COLUMNS: dict[str, type] = {
    "path": str,
    "book_id": int,
    "file_size": int,
    "file_mtime": str,
    "content_hash": str,
    "fingerprint": str,
    "missing_since": str,
}


def _validate_migration_columns() -> None:
    """Ensure core added-column metadata matches the layout each step produces."""
    for migration in _MIGRATIONS:
        produced = _expected_columns_at_version(migration.target)
        for table, columns in migration.adds.items():
            if table not in produced:
                continue
            for name, definition in columns.items():
                if produced[table].get(name) is not definition.column_type:
                    raise ValueError(
                        f"migration {migration.target} adds {table}.{name}, but the "
                        "schema column map does not have its declared type"
                    )


def _parse_error(query: str, columns: Iterable[str]) -> str | None:
    """Return why FTS5 cannot parse ``query`` for these columns, or None if it can.

    The query is parsed against a scratch in-memory FTS5 table. That table is
    built here and is known good, so any error it raises is the query's fault
    -- there is no locked file, corrupt index, or schema drift in play to
    confuse the verdict.
    """
    probe = sqlite3.connect(":memory:")
    try:
        probe.execute(f"CREATE VIRTUAL TABLE probe USING fts5({', '.join(columns)})")
        probe.execute("SELECT rowid FROM probe WHERE probe MATCH ?", (query,)).fetchall()
    except sqlite3.OperationalError as e:
        return str(e)
    finally:
        probe.close()
    return None


def _validate_fts_query(query: str) -> None:
    """Raise :class:`InvalidQueryError` if FTS5 cannot parse ``query``.

    Deciding it on a scratch table, rather than by inspecting SQLite's error
    strings after the real query fails, is what keeps a bad query apart from a
    broken database: SQLite reports both through the same exception type and
    overlapping messages (``no such column: badcol`` for a mistyped column
    filter, ``no such column: books_fts`` for a corrupted index), so no amount
    of message matching can reliably tell them apart. With the query proven
    parseable here, every error from the real query is unambiguously a
    database fault and is left to propagate.
    """
    error = _parse_error(query, _FTS_COLUMNS)
    if error is not None:
        raise InvalidQueryError(error)


def _limit_columns(db: "Database", query: str, *, fts: bool) -> str:
    """Keep a resolved query from matching columns that it does not name.

    A column filter around the whole query does that, and leaves any filters
    inside it in force. It would also stop an expression that does name such a
    column from matching anything, so that is run as written. FTS5 itself
    tells which it is: without those columns, it cannot parse the expression.
    """

    def unnamed(columns: Iterable[str]) -> list[str]:
        return [column for column in columns if column not in _NAMED_ONLY_COLUMNS]

    if fts and _parse_error(query, unnamed(_FTS_COLUMNS)) is not None:
        return query
    # A dry run may search an index from before some columns were added. If
    # there is no index, the search itself reports that.
    columns = unnamed(db["books_fts"].columns_dict or _FTS_COLUMNS)
    return f"{{{' '.join(columns)}}} : ({query})"


def _as_term_query(query: str) -> str:
    """Quote each word of ``query`` as its own FTS5 string literal.

    Per word rather than one phrase over the whole query: the requirement is a
    search for *those words*, so "Ender's Game" should find a book holding both
    terms, not only one where they sit adjacent.

    Quoting is what makes any text searchable. Inside an FTS5 string literal
    every character but ``"`` is ordinary, so a comma, a full stop, a leading
    hyphen, a colon or an underscore is simply part of the term, and an
    embedded quote survives as a doubled one. A query holding no words at all
    yields the empty string, which is not an expression FTS5 accepts -- see
    :func:`search_books`, which treats it as a search with nothing to match.
    """
    return " ".join('"' + word.replace('"', '""') + '"' for word in query.split())


def resolve_query(query: str, *, fts: bool = False) -> str:
    """Return the FTS5 expression to execute for ``query``.

    By default ``query`` is literal text: each of its words is quoted as an
    FTS5 string literal and the words are ANDed, so any text whatsoever is
    searchable and no ordinary title can be reported as a malformed query.
    Under ``fts`` the query is an expression and is passed through as written,
    giving a caller who asked for it the engine's own syntax -- column filters,
    boolean operators, prefixes, proximity and phrases.

    Nothing here infers which of the two the user meant. The caller says which,
    because the alternative is a second copy of FTS5's lexer that drifts from
    the original and turns a missed corner into a silent wrong answer.

    Args:
        query: The search text.
        fts: Read ``query`` as an FTS5 expression rather than as literal text.

    Raises:
        InvalidQueryError: under ``fts`` only, when FTS5 cannot parse ``query``.
    """
    if not fts:
        return _as_term_query(query)
    _validate_fts_query(query)
    return query


def validate_query(query: str, *, fts: bool = False) -> None:
    """Raise :class:`InvalidQueryError` if ``query`` cannot be searched for.

    Public entry point for callers that must settle whether a query is usable
    before deciding what else to do -- a dry run has to report a bad query as a
    bad query, whatever it would otherwise have said about the database. It
    accepts exactly what :func:`search_books` accepts, so the two cannot
    disagree about which queries are searchable.

    Literal text cannot be malformed, so this is a no-op unless ``fts`` is set.
    """
    resolve_query(query, fts=fts)


def get_database(db_path: str | Path, *, read_only: bool = False) -> "Database":
    """Get a database connection, creating the schema if needed.

    Args:
        db_path: Path to the SQLite database file.
        read_only: When true, open the file through SQLite's ``mode=ro`` URI and
            skip the schema check entirely. Both halves matter. Skipping
            :func:`_ensure_schema` is what makes the open non-mutating --
            it otherwise creates missing tables, stamps ``PRAGMA user_version``,
            and rebuilds a damaged ``books_fts``. Opening read-only is what makes
            that guarantee enforceable: SQLite refuses any write, so a write path
            added later fails loudly instead of quietly mutating a database the
            caller promised not to touch.

    Returns:
        A sqlite_utils.Database instance.

    Raises:
        sqlite3.OperationalError: if ``read_only`` is set and the file does not
            exist. A read-only connection cannot create one, so callers that
            want a friendly "no database yet" message must check for the file
            before calling.
    """
    import sqlite_utils

    db_path = Path(db_path)
    logger.info(f"Opening database{' read-only' if read_only else ''}: {db_path}")

    if read_only:
        # as_uri() percent-escapes the path. Interpolating it raw would let a
        # filename containing "?", "#" or "%" be parsed as URI syntax -- a "?"
        # in particular truncates the path and drops mode=ro, silently handing
        # back a writable connection to a different file.
        conn = sqlite3.connect(f"{db_path.resolve().as_uri()}?mode=ro", uri=True)
        return sqlite_utils.Database(conn)

    db = sqlite_utils.Database(str(db_path))
    try:
        _ensure_schema(db)
    except BaseException:
        db.conn.close()
        raise
    return db


def _ensure_schema(db: "Database") -> None:
    """Create, migrate, or repair the database schema as needed.

    Layout versions are recorded in ``PRAGMA user_version``. Databases older
    than path-keyed identity are rebuilt because their rows cannot be matched
    safely to files. Known layouts at or above :data:`_BASE_VERSION` migrate
    one step at a time; each step commits its schema changes and version stamp
    atomically. A database at a newer version than this build understands is
    left untouched.

    A missing or damaged full-text index is derived data: it is recreated and
    refilled from ``books`` without discarding book rows. Migrations that
    change the indexed content drop the index in their own transaction, so
    this same repair path rebuilds it after the last pending step.
    """
    version = db.execute("PRAGMA user_version").fetchone()[0]

    if version > SCHEMA_VERSION:
        logger.warning(
            f"Database schema version {version} is newer than this build "
            f"expects ({SCHEMA_VERSION}); leaving it untouched"
        )
        return

    rebuilds_search = any(m.target > version and m.rebuilds_search for m in _MIGRATIONS)
    tables = db.table_names()
    if version < _BASE_VERSION and "books" in tables:
        logger.info(
            f"Rebuilding database schema: on-disk version {version} predates "
            f"migratable version {_BASE_VERSION}"
        )
        _drop_schema(db)
    elif _BASE_VERSION <= version < SCHEMA_VERSION:
        if "books" not in tables:
            # A partially initialized but versioned database still needs the
            # prior version's core tables before its migrations can run. This
            # preserves any existing authors while avoiding current columns
            # that the pending steps need to add.
            expected = _expected_columns_at_version(version)
            _create_core_tables(db, expected["books"], expected["authors"])
        _apply_migrations(db, version)

    version = db.execute("PRAGMA user_version").fetchone()[0]
    if version > SCHEMA_VERSION:
        logger.warning(
            f"Database schema version {version} is newer than this build "
            f"expects ({SCHEMA_VERSION}); leaving it untouched"
        )
        return

    needs_version_stamp = version < SCHEMA_VERSION
    if _fts_index_is_intact(db):
        if needs_version_stamp:
            _create_schema_and_stamp_atomically(db)
        else:
            _create_schema(db)
    else:
        # Warn only when there are books whose index is being rebuilt; on a
        # new database the index is simply absent and nothing was lost, and a
        # migration that changes the index drops it on purpose.
        if _stored_book_count(db) and not rebuilds_search:
            logger.warning(
                "The books_fts search index is missing or is not an FTS5 "
                "table; rebuilding it from the stored books"
            )
        _repair_search_index_atomically(
            db, target_version=SCHEMA_VERSION if needs_version_stamp else None
        )

    if not _passage_fts_is_intact(db):
        _repair_passage_fts_atomically(db)


def _create_schema_and_stamp_atomically(db: "Database") -> None:
    """Create a fresh or incomplete schema and its version stamp atomically."""
    db.execute("BEGIN IMMEDIATE")
    try:
        _create_schema(db)
        db.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        db.execute("COMMIT")
    except BaseException:
        if db.conn.in_transaction:
            db.execute("ROLLBACK")
        raise


def _repair_search_index_atomically(db: "Database", *, target_version: int | None = None) -> None:
    """Recreate and refill the FTS index in one recoverable transaction.

    A migration may have committed after dropping ``books_fts``. Keeping the
    drop, create, trigger installation, and refill in one transaction means
    an interruption leaves the index absent (and detectable on the next open)
    rather than present but empty.
    """
    db.execute("BEGIN IMMEDIATE")
    try:
        _drop_fts(db)
        _create_schema(db)
        _repopulate_fts(db)
        if target_version is not None:
            db.execute(f"PRAGMA user_version = {target_version}")
        db.execute("COMMIT")
    except BaseException:
        if db.conn.in_transaction:
            db.execute("ROLLBACK")
        raise


def _apply_migrations(db: "Database", version: int) -> None:
    """Apply steps after ``version``, atomically skipping steps committed by peers."""
    for migration in _MIGRATIONS:
        if migration.target <= version:
            continue

        # BEGIN IMMEDIATE serializes schema writers before the first DDL change;
        # the locked version check below prevents a waiting opener from repeating it.
        db.execute("BEGIN IMMEDIATE")
        try:
            # Another opener may have completed this step while this connection
            # waited for the write lock. Re-read under the lock before applying.
            locked_version = db.execute("PRAGMA user_version").fetchone()[0]
            if migration.target <= locked_version:
                db.execute("COMMIT")
                continue
            if migration.target != locked_version + 1:
                raise sqlite3.DatabaseError(
                    f"cannot apply migration {migration.target} from schema version "
                    f"{locked_version}"
                )
            migration.apply(db)
            db.execute(f"PRAGMA user_version = {migration.target}")
            db.execute("COMMIT")
        except BaseException:
            if db.conn.in_transaction:
                db.execute("ROLLBACK")
            raise


class UnindexableDatabaseError(RuntimeError):
    """Raised when a database cannot be indexed as it stands.

    Carries the reason so a caller can report it. Planning raises this rather
    than returning counts, because any count would describe a run that cannot
    start.
    """


class PlanMode(NamedTuple):
    """How an index run would treat a database, and why."""

    mode: str  # "compare" | "insert-all" | "unusable"
    reason: str


def plan_mode(db: "Database") -> PlanMode:
    """Predict how a real index run would treat ``db``, without touching it.

    Three outcomes, and deliberately no more:

    - ``compare``: the current layout, or a known earlier layout that will be
      migrated in place, so existing rows say which files would be updated.
    - ``insert-all``: a real open rebuilds a pre-path database or creates a
      missing ``books`` table, so every readable file ends up inserted.
    - ``unusable``: the layout is not one this build recognises. No counts are
      predicted for it.

    The last case is a deliberate limit. Predicting what a damaged or foreign
    layout would do means reproducing every branch of :func:`_ensure_schema`
    and :func:`save_book` here, and any corner missed is a dry run that
    promises a run which cannot happen -- which is worse than declining to
    guess. Since a damaged library is cheap to rebuild by re-indexing, the
    useful answer is to say so rather than to model the failure.
    """
    tables = db.table_names()
    version = db.execute("PRAGMA user_version").fetchone()[0]

    # Only versions predating path-keyed identity must be rebuilt. Their shape
    # is irrelevant because no stored row can be safely carried forward.
    if "books" in tables and version < _BASE_VERSION:
        return PlanMode(
            "insert-all",
            f"the schema would be rebuilt from scratch (on-disk version {version})",
        )

    missing = _missing_schema_columns(db, version)
    if missing:
        described = " and ".join(
            f"the {table} table is missing {', '.join(repr(c) for c in columns)}"
            for table, columns in missing.items()
        )
        return PlanMode("unusable", f"{described} at schema version {version}")

    problem = _path_problem(db)
    if problem:
        return PlanMode("unusable", problem)

    if "books" not in tables:
        # Created whole by a real open, so every readable file is an insert.
        return PlanMode("insert-all", "the books table would be created")

    if version > SCHEMA_VERSION:
        return PlanMode(
            "unusable",
            f"the on-disk schema version {version} is newer than this build "
            f"expects ({SCHEMA_VERSION})",
        )

    return PlanMode("compare", "")


def _path_problem(db: "Database") -> str | None:
    """Why paths cannot identify files in this database, or None if they can.

    Paths are unique in ``book_files``. Before that table existed they were
    unique in ``books``, and duplicates there make the upgrade fail.
    """
    tables = db.table_names()
    if "book_files" in tables:
        table = db["book_files"]
        if table.pks == ["path"] or _has_unique_path_index(db, "book_files"):
            return None
        return "paths in the book_files table are not unique"
    if "books" not in tables or "path" not in db["books"].columns_dict:
        return None  # nothing stored yet, or already rejected as unusable
    if _has_unique_path_index(db, "books"):
        return None
    row = db.execute("SELECT 1 FROM books GROUP BY path HAVING count(*) > 1 LIMIT 1").fetchone()
    return None if row is None else "books.path holds duplicates, so the upgrade would fail"


def _has_unique_path_index(db: "Database", table: str) -> bool:
    """Whether a unique index covers exactly the ``path`` of a table."""
    return any(ix.unique and ix.columns == ["path"] for ix in db[table].indexes)


def _missing_triggers(db: "Database") -> list[str]:
    """FTS triggers a real open would recreate."""
    existing = {
        row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type = 'trigger'")
    }
    return [name for name in _FTS_TRIGGERS if name not in existing]


def _expected_columns_at_version(version: int) -> dict[str, dict[str, type]]:
    """Return the managed tables' columns as defined by an on-disk version.

    A table that did not exist yet has none.

    Later steps are undone newest first, so a column that one step added and
    another removed is present only between the two.
    """
    expected: dict[str, dict[str, type]] = {
        "books": dict(_BOOKS_COLUMNS),
        "authors": dict(_AUTHORS_COLUMNS),
        "book_files": dict(_BOOK_FILES_COLUMNS),
    }
    for migration in reversed(_MIGRATIONS):
        if migration.target <= version:
            break
        for table, columns in migration.removes.items():
            if table in expected:
                for name, definition in columns.items():
                    expected[table][name] = definition.column_type
        for table, columns in migration.adds.items():
            if table in expected:
                for column in columns:
                    expected[table].pop(column, None)
    return expected


def _missing_schema_columns(db: "Database", version: int | None = None) -> dict[str, list[str]]:
    """Columns expected at ``version`` but absent, by table.

    An absent table is not missing columns: a real open creates it whole. When
    ``version`` is omitted, inspect the version recorded in the database.
    """
    if version is None:
        version = db.execute("PRAGMA user_version").fetchone()[0]
    missing = {}
    for table, expected in _expected_columns_at_version(version).items():
        if table not in db.table_names():
            continue
        present = set(db[table].columns_dict)
        absent = [name for name in expected if name not in present]
        if absent:
            missing[table] = absent
    return missing


def unrecognised_structure(db: "Database") -> str | None:
    """Why this database's structure is not the one this build writes, or None.

    Structure only -- the tables, their columns, and that paths are unique.
    Deliberately not the recorded version: a database at a
    newer version with the expected structure is left alone by a real open and
    still reads correctly, so reading commands may use it.
    """
    version = db.execute("PRAGMA user_version").fetchone()[0]
    if version < _BASE_VERSION and "books" in db.table_names():
        return None  # a real open rebuilds this known pre-path layout

    missing = _missing_schema_columns(db, version)
    if missing:
        described = " and ".join(
            f"the {table} table is missing {', '.join(repr(c) for c in columns)}"
            for table, columns in missing.items()
        )
        return f"{described} at schema version {version}"
    return _path_problem(db)


def would_fail_to_open(db: "Database") -> bool:
    """Whether a real open would fail on this database.

    Reuses the layout recognition rather than modelling failures: an
    unrecognised layout at or below the current version is one the open tries
    to build its schema objects over, and fails. Above the current version the
    open leaves everything alone and returns early, so even an unrecognised
    layout opens cleanly there -- it is the writes that suffer.
    """
    version = db.execute("PRAGMA user_version").fetchone()[0]
    if version > SCHEMA_VERSION:
        return False
    return plan_mode(db).mode == "unusable"


def would_discard_existing_rows(db: "Database") -> bool:
    """Whether a real open rebuilds a pre-path schema and drops its rows.

    Migratable older versions retain their rows, so a dry-run search can read
    them even while it reports the pending migrations.
    """
    version = db.execute("PRAGMA user_version").fetchone()[0]
    return version < _BASE_VERSION and "books" in db.table_names()


def would_repair_search(db: "Database") -> bool:
    """Whether a real open would make a currently failing search work.

    Not merely "something is pending": a dry run may report work that repairs
    nothing a query needs. This is the narrower question of whether the open
    creates or rebuilds one of the objects the search reads, which is what
    makes a failed query an expected report rather than an error.
    """
    version = db.execute("PRAGMA user_version").fetchone()[0]
    if version > SCHEMA_VERSION:
        return False  # the layout is left untouched, so nothing is repaired
    tables = db.table_names()
    if "books" not in tables:
        return True  # the whole schema, index included, is created
    if version < _BASE_VERSION:
        return True  # rebuilt from scratch
    if any(migration.target > version and migration.rebuilds_search for migration in _MIGRATIONS):
        return True  # a pending migration rebuilds the index definition
    if "authors" not in tables:
        return True  # created on open
    if "book_files" not in tables:
        return True  # created on open; the search reads it
    return not _fts_index_is_intact(db)


def describe_pending_schema_work(db: "Database") -> list[str]:
    """Say what :func:`_ensure_schema` would do to ``db``, without doing it.

    Used by dry runs to report the repairs an ordinary open would have
    performed silently. Mirrors the branching in :func:`_ensure_schema`, so the
    two must be changed together.
    """
    version = db.execute("PRAGMA user_version").fetchone()[0]
    if version > SCHEMA_VERSION:
        return [f"leave the schema untouched (on-disk version {version} is newer)"]
    if version < _BASE_VERSION and "books" in db.table_names():
        return [
            f"rebuild the schema from scratch (on-disk version {version}, "
            f"current version {SCHEMA_VERSION}), discarding existing rows"
        ]
    tables = db.table_names()
    if "books" not in tables:
        work = ["create the books, authors, and full-text schema"]
        if version >= _BASE_VERSION:
            work.extend(
                f"apply migration to version {migration.target}: {migration.description}"
                for migration in _MIGRATIONS
                if migration.target > version
            )
        return work

    work = [
        f"apply migration to version {migration.target}: {migration.description}"
        for migration in _MIGRATIONS
        if migration.target > version
    ]
    if "authors" not in tables:
        # Created on open like any other managed table; the search join needs it.
        work.append("create the authors table")
    if "book_files" not in tables and version >= _BOOK_FILES_VERSION:
        work.append("create the book_files table")
    if not _fts_index_is_intact(db):
        # Rebuilding the index drops and recreates its triggers too, so they
        # are not listed separately here.
        work.append(
            "rebuild the books_fts search index and refill it from "
            f"{_stored_book_count(db)} stored book(s)"
        )
    else:
        absent = _missing_triggers(db)
        if absent:
            work.append(f"recreate the search index triggers {', '.join(absent)}")

    return work


def _fts_index_is_intact(db: "Database") -> bool:
    """True only when ``books_fts`` exists and is an FTS5 table.

    Both failures are repairable and both must be caught. An object of that
    name which is not FTS5 makes every read and write against it fail, and
    ``CREATE VIRTUAL TABLE IF NOT EXISTS`` would step over it forever. A
    missing one is quieter and worse: the create would put back an empty
    external-content table, and searches would then report no matches for
    books that are still sitting in ``books``.
    """
    row = db.execute("SELECT sql FROM sqlite_master WHERE name = 'books_fts'").fetchone()
    if row is None:
        return False
    return "fts5" in (row[0] or "").lower()


def _stored_book_count(db: "Database") -> int:
    """Number of rows in ``books``, or 0 if the table is not there yet."""
    if "books" not in db.table_names():
        return 0
    return db.execute("SELECT count(*) FROM books").fetchone()[0]


def _quote_identifier(identifier: str) -> str:
    """Quote an internal SQL identifier."""
    return '"' + identifier.replace('"', '""') + '"'


def _fts_value(column: str, row: str) -> str:
    """Expression supplying one FTS value from an aliased book row.

    Every indexed value is a column of ``books``. Removing an entry from the
    index means supplying the values it was indexed with, which a trigger can
    only be sure of when they come from the row that is changing.
    """
    return f"{row}.{_quote_identifier(column)}"


def _fts_column_list() -> str:
    return ", ".join(_quote_identifier(column) for column in _FTS_COLUMNS)


def _repopulate_fts(db: "Database") -> None:
    """Refill ``books_fts`` from ``books`` after the index was rebuilt.

    FTS5's own ``'rebuild'`` command is not usable here: it reads the
    ``content=`` table directly, and so could not index a value that is not a
    plain column. The same value expressions as the triggers are selected here
    for every existing row.
    """
    values = ", ".join(_fts_value(column, "b") for column in _FTS_COLUMNS)
    db.execute(
        f"""
        INSERT INTO books_fts (rowid, {_fts_column_list()})
        SELECT b.id, {values}
        FROM books b
        """
    )


def _drop_fts(db: "Database") -> None:
    """Drop the FTS index and its triggers, leaving book data untouched."""
    for trigger in _FTS_TRIGGERS:
        db.execute(f"DROP TRIGGER IF EXISTS {trigger}")
    db.execute("DROP TABLE IF EXISTS books_fts")


def _drop_schema(db: "Database") -> None:
    """Drop every ebdx-managed trigger, table, and index."""
    _drop_fts(db)
    db["book_files"].drop(ignore=True)
    db["book_authors"].drop(ignore=True)
    db["books"].drop(ignore=True)
    db["authors"].drop(ignore=True)


def _core_column_options(
    table: str, columns: Mapping[str, type], base_not_null: list[str]
) -> tuple[list[str], dict[str, str | int | float | bool]]:
    """Return nullability/default options declared by migration-added columns."""
    not_null = list(base_not_null)
    defaults = {}
    for migration in _MIGRATIONS:
        for name, definition in migration.adds.get(table, {}).items():
            if name not in columns:
                continue  # this older layout predates the added column
            if columns[name] is not definition.column_type:
                raise ValueError(f"current {table}.{name} type disagrees with migration metadata")
            if definition.not_null and name not in not_null:
                not_null.append(name)
            if definition.default is not None:
                defaults[name] = definition.default
    return not_null, defaults


def _create_core_tables(
    db: "Database",
    books_columns: Mapping[str, type],
    authors_columns: Mapping[str, type],
) -> None:
    """Create the core tables for a specified layout version."""
    has_path = "path" in books_columns  # before files had a table of their own
    authors_not_null, authors_defaults = _core_column_options("authors", authors_columns, ["name"])
    books_not_null, books_defaults = _core_column_options(
        "books", books_columns, ["title", "path"] if has_path else ["title"]
    )
    db["authors"].create(
        dict(authors_columns),
        pk="id",
        not_null=authors_not_null,
        defaults=authors_defaults,
        if_not_exists=True,
    )
    db["books"].create(
        dict(books_columns),
        pk="id",
        not_null=books_not_null,
        defaults=books_defaults,
        foreign_keys=["author_id"],
        if_not_exists=True,
    )
    if has_path:
        db["books"].create_index(["path"], unique=True, if_not_exists=True)


def _create_schema(db: "Database") -> None:
    """Create the books, authors, and FTS5 objects if they are absent.

    Safe to call on every open: an up-to-date database is left untouched.
    """
    _create_core_tables(db, _BOOKS_COLUMNS, _AUTHORS_COLUMNS)

    # FTS5 full-text search index
    db.execute(
        f"""
        CREATE VIRTUAL TABLE IF NOT EXISTS books_fts USING fts5(
            {", ".join(_FTS_COLUMNS)},
            content="books",
            content_rowid="id"
        )
        """
    )

    # Triggers to keep FTS5 in sync. Values are generated from the same column
    # list as the table and the refill query, so a migration can extend the
    # indexed columns without leaving any of those paths out of step.
    columns = _fts_column_list()
    new_values = ", ".join(_fts_value(column, "new") for column in _FTS_COLUMNS)
    old_values = ", ".join(_fts_value(column, "old") for column in _FTS_COLUMNS)

    db.execute(
        f"""
        CREATE TRIGGER IF NOT EXISTS books_ai AFTER INSERT ON books BEGIN
            INSERT INTO books_fts (rowid, {columns})
            SELECT new.id, {new_values};
        END
        """
    )

    db.execute(
        f"""
        CREATE TRIGGER IF NOT EXISTS books_ad AFTER DELETE ON books BEGIN
            INSERT INTO books_fts (books_fts, rowid, {columns})
            VALUES ('delete', old.id, {old_values});
        END
        """
    )

    db.execute(
        f"""
        CREATE TRIGGER IF NOT EXISTS books_au AFTER UPDATE ON books BEGIN
            INSERT INTO books_fts (books_fts, rowid, {columns})
            VALUES ('delete', old.id, {old_values});
            INSERT INTO books_fts (rowid, {columns})
            SELECT new.id, {new_values};
        END
        """
    )

    # Migrations may own additional managed tables or indexes that are not
    # represented by the core column maps above. Their idempotent schema
    # callbacks make those objects part of both fresh and upgraded databases.
    for migration in _MIGRATIONS:
        migration.ensure_schema(db)


_PASSAGE_FTS_TRIGGERS = ("passages_ai", "passages_ad", "passages_au")


def _passage_fts_is_intact(db: "Database") -> bool:
    """Whether the passage FTS5 table and its maintenance triggers exist."""
    table = db.execute("SELECT sql FROM sqlite_master WHERE name = 'passages_fts'").fetchone()
    if not table or "using fts5" not in (table[0] or "").lower():
        return False
    triggers = {
        row[0]
        for row in db.execute(
            "SELECT name FROM sqlite_master WHERE type = 'trigger' AND name IN (?, ?, ?)",
            _PASSAGE_FTS_TRIGGERS,
        )
    }
    return triggers == set(_PASSAGE_FTS_TRIGGERS)


def _repair_passage_fts_atomically(db: "Database") -> None:
    """Recreate passage FTS5 and refill it from stored passages."""
    db.execute("BEGIN IMMEDIATE")
    try:
        for trigger in _PASSAGE_FTS_TRIGGERS:
            db.execute(f"DROP TRIGGER IF EXISTS {trigger}")
        if "passages_fts" in db.table_names():
            db.execute("DROP TABLE passages_fts")
        _create_passage_fts(db)
        _create_passage_fts_triggers(db)
        db.execute("INSERT INTO passages_fts(passages_fts) VALUES ('rebuild')")
        db.execute("COMMIT")
    except BaseException:
        if db.conn.in_transaction:
            db.execute("ROLLBACK")
        raise


def _create_passage_fts(db: "Database") -> None:
    db.execute(
        """
        CREATE VIRTUAL TABLE IF NOT EXISTS passages_fts USING fts5(
            text, chapter_title, content='passages', content_rowid='id'
        )
        """
    )


def _create_passage_fts_triggers(db: "Database") -> None:
    db.execute(
        """
        CREATE TRIGGER IF NOT EXISTS passages_ai AFTER INSERT ON passages BEGIN
            INSERT INTO passages_fts(rowid, text, chapter_title)
            VALUES (new.id, new.text, new.chapter_title);
        END
        """
    )
    db.execute(
        """
        CREATE TRIGGER IF NOT EXISTS passages_ad AFTER DELETE ON passages BEGIN
            INSERT INTO passages_fts(passages_fts, rowid, text, chapter_title)
            VALUES ('delete', old.id, old.text, old.chapter_title);
        END
        """
    )
    db.execute(
        """
        CREATE TRIGGER IF NOT EXISTS passages_au AFTER UPDATE ON passages BEGIN
            INSERT INTO passages_fts(passages_fts, rowid, text, chapter_title)
            VALUES ('delete', old.id, old.text, old.chapter_title);
            INSERT INTO passages_fts(rowid, text, chapter_title)
            VALUES (new.id, new.text, new.chapter_title);
        END
        """
    )


class SavedBook(NamedTuple):
    """Outcome of :func:`save_book`."""

    id: int
    created: bool  # True when neither the path nor the contents were known


def _find_book(db: "Database", path: str, fingerprint: str | None) -> int | None:
    """Return the book that a file with these contents belongs to, if any.

    That is the book holding the same contents. Failing that, contents not
    seen before replace those of the book at this path, unless the book has
    other files, which still hold what it describes.
    """
    if fingerprint is not None:
        match = db.execute(
            "SELECT book_id FROM book_files WHERE fingerprint = ? LIMIT 1", [fingerprint]
        ).fetchone()
        if match:
            return match[0]
    match = db.execute(
        """
        SELECT book_id FROM book_files f WHERE path = ? AND NOT EXISTS (
            SELECT 1 FROM book_files other WHERE other.book_id = f.book_id AND other.path <> f.path
        )
        """,
        [path],
    ).fetchone()
    return match[0] if match else None


def save_book(db: "Database", book_data: dict, *, book_id: int | None = None) -> SavedBook:
    """Insert or update one book and the file it was read from.

    Files with the same ``book_data["fingerprint"]`` are one book. A file whose
    contents are new updates the book at its path if that is the book's only
    file, and otherwise becomes a new book. The author is looked up or created
    by name.

    The path is resolved to an absolute path before it is stored or looked
    up, so a caller passing a relative path cannot create a second record for
    a file that is already indexed under its absolute path, and stored paths
    never depend on the working directory a run happened to start in.

    Args:
        db: The database connection.
        book_data: Book metadata and file facts. ``path`` is required and must
            be non-empty; everything else defaults to empty. ``author`` is the
            text that is searched and shown. ``authors`` lists the ``(name,
            role)`` pairs behind it, and defaults to ``author`` alone.
        book_id: Store in this book instead of looking for the one to use.

    Returns:
        A :class:`SavedBook` with the row id and whether the book is new.

    Raises:
        ValueError: if ``book_data`` carries no non-empty ``path``.
    """
    from ebdx.utils.file_stats import FileStats

    raw_path = book_data.get("path")
    path = "" if raw_path is None else str(raw_path)
    if not path.strip():
        raise ValueError("save_book requires a non-empty 'path'")
    path = str(Path(path).resolve())
    facts = FileStats(
        book_data.get("file_size"),
        book_data.get("file_mtime"),
        book_data.get("content_hash"),
        book_data.get("fingerprint"),
    )

    author = book_data.get("author", "")
    authors = book_data.get("authors")
    if authors is None:
        authors = [(author, "")] if author else []

    # One transaction, so a book is never stored without its authors or file.
    with db.atomic():
        # lookup() is get-or-create, so an unknown name is inserted and its id
        # returned in one call. A book without an author refers to the empty name.
        links = [(db["authors"].lookup({"name": name}), role) for name, role in authors]
        author_id = links[0][0] if links else db["authors"].lookup({"name": ""})

        fields = {
            "title": book_data.get("title", ""),
            "author": author,
            "author_id": author_id,
            "series": book_data.get("series", ""),
            "series_index": book_data.get("series_index"),
            "publisher": book_data.get("publisher", ""),
            "published": book_data.get("published", ""),
            "isbn": book_data.get("isbn", ""),
            "language": book_data.get("language", ""),
            "tags": book_data.get("tags", ""),
            "description": book_data.get("description", ""),
        }
        # Keep future extracted columns flowing through the same write logic
        # once a schema migration adds them to the store.
        for column in _BOOKS_COLUMNS:
            if column not in fields and column != "id" and column in book_data:
                fields[column] = book_data[column]

        books = db["books"]
        if book_id is None:
            book_id = _find_book(db, path, facts.fingerprint)
        if book_id is None:
            known = db.execute("SELECT 1 FROM book_files WHERE path = ?", [path]).fetchone()
            books.insert(fields)
            result = SavedBook(id=books.last_pk, created=known is None)
        else:
            books.update(book_id, fields)
            result = SavedBook(id=book_id, created=False)

        db.execute("DELETE FROM book_authors WHERE book_id = ?", [result.id])
        db.conn.executemany(
            "INSERT INTO book_authors (book_id, position, author_id, role) VALUES (?, ?, ?, ?)",
            [(result.id, position, *link) for position, link in enumerate(links)],
        )
        save_file(db, path, result.id, facts)

    logger.debug(f"{'Inserted' if result.created else 'Updated'} book '{fields['title']}' ({path})")
    return result


def save_file(
    db: "Database", path: str, book_id: int, facts: "FileStats", *, replacing: Iterable[str] = ()
) -> None:
    """Record that a file holds a stored book, and the facts about that file.

    The book itself is left alone, ``indexed_at`` included, because that dates
    the metadata, which has not been read again. ``replacing`` lists the paths
    that the file is known to have moved from.
    """
    with db.atomic():
        # Another process may have removed the book since it was matched.
        added = db.execute(
            """
            INSERT INTO book_files
                (path, book_id, file_size, file_mtime, content_hash, fingerprint)
            SELECT ?, id, ?, ?, ?, ? FROM books WHERE id = ?
            ON CONFLICT (path) DO UPDATE SET
                book_id = excluded.book_id, file_size = excluded.file_size,
                file_mtime = excluded.file_mtime, content_hash = excluded.content_hash,
                fingerprint = excluded.fingerprint
            """,
            [path, *facts, book_id],
        )
        if added.rowcount != 1:
            raise LookupError(f"book {book_id} is no longer stored")
        for gone in replacing:
            db.execute("DELETE FROM book_files WHERE path = ? AND book_id = ?", [gone, book_id])


def mark_missing_files(
    db: "Database", missing: Iterable[str], returned: Iterable[str], when: str
) -> tuple[int, int]:
    """Mark files as missing since ``when``, and clear the marks of others.

    A file already marked keeps the time it was first found missing. Returns
    how many files were marked and how many were cleared.
    """
    with db.atomic():
        marked = db.conn.executemany(
            "UPDATE book_files SET missing_since = ? WHERE path = ? AND missing_since IS NULL",
            [(when, path) for path in missing],
        ).rowcount
        cleared = db.conn.executemany(
            "UPDATE book_files SET missing_since = NULL "
            "WHERE path = ? AND missing_since IS NOT NULL",
            [(path,) for path in returned],
        ).rowcount
    return max(marked, 0), max(cleared, 0)  # -1 when there was nothing to do


def remove_books_without_files(db: "Database") -> int:
    """Delete books that no file holds any longer, and return how many."""
    unused = "SELECT id FROM books WHERE id NOT IN (SELECT book_id FROM book_files)"
    if db.execute(f"{unused} LIMIT 1").fetchone() is None:
        return 0  # without taking a write lock
    with db.atomic():
        if "passage_vectors" in db.table_names():
            db.execute(
                "DELETE FROM passage_vectors WHERE passage_id IN "
                f"(SELECT id FROM passages WHERE book_id IN ({unused}))"
            )
        db.execute(
            "DELETE FROM passage_embeddings WHERE passage_id IN "
            f"(SELECT id FROM passages WHERE book_id IN ({unused}))"
        )
        db.execute(f"DELETE FROM passages WHERE book_id IN ({unused})")
        db.execute(f"DELETE FROM passage_state WHERE book_id IN ({unused})")
        db.execute(f"DELETE FROM book_authors WHERE book_id IN ({unused})")
        return db.execute(f"DELETE FROM books WHERE id IN ({unused})").rowcount


def search_books(
    db: "Database", query: str, limit: int | None = None, *, fts: bool = False
) -> list[dict]:
    """Search for books using FTS5 full-text search.

    Args:
        db: The database connection.
        query: The search query string, literal text unless ``fts`` is set.
        limit: Maximum number of results to return.
        fts: Read ``query`` as an FTS5 expression rather than as literal text.

    Returns:
        List of book dictionaries matching the query. Each book appears once,
        with every file that holds it in ``paths``, those marked as missing in
        ``missing_paths``, and the first of the others in ``path``. A book is
        ``missing`` if every file is, and ``path`` is then the first of all.

    Raises:
        InvalidQueryError: under ``fts`` only, when FTS5 cannot parse ``query``.
            Literal text is always searchable.
        sqlite3.OperationalError: if the database itself cannot serve the
            search (locked file, missing or corrupt index, schema drift).
    """
    if limit is None:
        limit = 20
    elif limit == 0:
        limit = -1  # SQLite's unlimited sentinel.
    elif limit < 0:
        raise ValueError("limit must be non-negative")

    # Settle the query before touching the real database, so the statement
    # below can only fail for database reasons. Literal text arrives here quoted
    # term by term, an expression as written; either may then be limited to
    # some columns.
    query = resolve_query(query, fts=fts)

    # A query holding no words resolves to the empty expression, which FTS5
    # rejects. There is nothing to match and nothing malformed about asking,
    # so it is an empty result rather than an error -- and answering here keeps
    # the error that would otherwise surface from reading as a database fault.
    if not query:
        return []
    query = _limit_columns(db, query, fts=fts)

    # A dry run may search a database from before files could be marked.
    marked = "missing_since" in db["book_files"].columns_dict
    missing = "missing_since IS NOT NULL" if marked else "0"
    results = db.execute(
        f"""
        SELECT b.id, b.title, b.author, b.series, b.series_index, b.description,
               (SELECT json_group_array(json_array(path, {missing}))
                FROM book_files WHERE book_id = b.id)
        FROM books_fts
        JOIN books b ON books_fts.rowid = b.id
        WHERE books_fts MATCH ? AND b.id IN (SELECT book_id FROM book_files)
        ORDER BY rank
        LIMIT ?
        """,
        (query, limit),
    ).fetchall()

    books = []
    for row in results:
        files = sorted(json.loads(row[6]))
        present = [path for path, is_missing in files if not is_missing]
        books.append(
            {
                "id": row[0],
                "path": present[0] if present else files[0][0],
                "title": row[1],
                "author": row[2],
                "series": row[3],
                "series_index": row[4],
                "description": row[5],
                "paths": [path for path, _ in files],
                "missing": not present,
                "missing_paths": [path for path, is_missing in files if is_missing],
            }
        )

    return books


def count_search_books(db: "Database", query: str, *, fts: bool = False) -> int:
    """Count matches using the same joins and query semantics as search_books."""
    query = resolve_query(query, fts=fts)
    if not query:
        return 0
    query = _limit_columns(db, query, fts=fts)
    return db.execute(
        "SELECT count(*) FROM books_fts "
        "JOIN books b ON books_fts.rowid = b.id "
        "WHERE books_fts MATCH ? AND b.id IN (SELECT book_id FROM book_files)",
        (query,),
    ).fetchone()[0]


# File-statistics migration.
def _apply_file_stats_migration(db: "Database") -> None:
    """Add nullable file-fact columns to existing book records.

    No column carries a default: the scanner writes ``indexed_at`` explicitly
    on each successful index write, so rows indexed before this version keep
    ``NULL`` facts and an unknown indexing time until they are next indexed.
    The FTS triggers read none of these columns, so the search index is
    unaffected.
    """
    for column, column_type in (
        ("file_size", "INTEGER"),
        ("file_mtime", "TEXT"),
        ("content_hash", "TEXT"),
        ("indexed_at", "TEXT"),
    ):
        db.execute(f"ALTER TABLE books ADD COLUMN {column} {column_type}")


def _ensure_file_stats_schema(db: "Database") -> None:
    """File-stat columns are part of the core books schema."""


_FILE_STATS_COLUMNS = {
    "file_size": AddedColumn(column_type=int),
    "file_mtime": AddedColumn(column_type=str),
    "content_hash": AddedColumn(column_type=str),
    "indexed_at": AddedColumn(column_type=str),
}

_FILE_STATS_MIGRATION = Migration(
    target=2,
    description="add file statistics tracking",
    apply=_apply_file_stats_migration,
    adds={"books": _FILE_STATS_COLUMNS},
    ensure_schema=_ensure_file_stats_schema,
)


# Fingerprint migration.
def _apply_fingerprint_migration(db: "Database") -> None:
    """Add the nullable fingerprint column to existing book records.

    Rows keep ``NULL`` until their file is next read. Their saved size and
    modification time are still enough to skip an unchanged file.
    """
    db.execute("ALTER TABLE books ADD COLUMN fingerprint TEXT")


def _ensure_fingerprint_schema(db: "Database") -> None:
    """The fingerprint column is part of the core books schema."""


_FINGERPRINT_MIGRATION = Migration(
    target=3,
    description="add zip fingerprints",
    apply=_apply_fingerprint_migration,
    adds={"books": {"fingerprint": AddedColumn(column_type=str)}},
    ensure_schema=_ensure_fingerprint_schema,
)


# All-authors and description migration.
_AUTHORS_AND_DESCRIPTION_COLUMNS = {
    "author": AddedColumn(column_type=str, not_null=True, default=""),
    "description": AddedColumn(column_type=str, not_null=True, default=""),
    "metadata_version": AddedColumn(column_type=int, not_null=True, default=0),
}


def _apply_authors_and_description_migration(db: "Database") -> None:
    """Let a book have several authors and a description.

    The one author each book has is carried over, so searches keep finding it.
    ``metadata_version`` starts at 0, which makes the next index run read every
    book again for the metadata this version adds.
    """
    # Dropped first: the triggers index the author from another table, and must
    # not run for the update below. The schema repair recreates the index.
    _drop_fts(db)
    db.execute("ALTER TABLE books ADD COLUMN author TEXT NOT NULL DEFAULT ''")
    db.execute("ALTER TABLE books ADD COLUMN description TEXT NOT NULL DEFAULT ''")
    db.execute("ALTER TABLE books ADD COLUMN metadata_version INTEGER NOT NULL DEFAULT 0")
    _ensure_authors_and_description_schema(db)
    if "authors" not in db.table_names():
        return
    db.execute(
        """
        UPDATE books
        SET author = coalesce((SELECT name FROM authors WHERE id = books.author_id), '')
        """
    )
    db.execute(
        """
        INSERT INTO book_authors (book_id, position, author_id)
        SELECT id, 0, author_id FROM books WHERE author <> ''
        """
    )


def _ensure_authors_and_description_schema(db: "Database") -> None:
    """Create the table linking each book to its authors, in order."""
    db.execute(
        """
        CREATE TABLE IF NOT EXISTS book_authors (
            book_id INTEGER NOT NULL REFERENCES books(id),
            position INTEGER NOT NULL,
            author_id INTEGER NOT NULL REFERENCES authors(id),
            role TEXT NOT NULL DEFAULT '',
            PRIMARY KEY (book_id, position)
        )
        """
    )
    db.execute("CREATE INDEX IF NOT EXISTS idx_book_authors_author_id ON book_authors (author_id)")


_AUTHORS_AND_DESCRIPTION_MIGRATION = Migration(
    target=4,
    description="store every author and the description",
    apply=_apply_authors_and_description_migration,
    adds={"books": _AUTHORS_AND_DESCRIPTION_COLUMNS},
    ensure_schema=_ensure_authors_and_description_schema,
    rebuilds_search=True,
)


# Identity by contents migration.
_BOOK_FILES_VERSION = 5
_MOVED_TO_BOOK_FILES = {
    "path": AddedColumn(column_type=str, not_null=True),
    "file_size": AddedColumn(column_type=int),
    "file_mtime": AddedColumn(column_type=str),
    "content_hash": AddedColumn(column_type=str),
    "fingerprint": AddedColumn(column_type=str),
}


def _apply_book_files_migration(db: "Database") -> None:
    """Identify books by their contents, and record where their files are.

    Records of identical files become one book, the one whose metadata is
    newest and then the oldest record. A record without a fingerprint cannot be
    matched, and stays a book of its own.
    """
    # Dropped first, so that its triggers do not run for each deleted book.
    _drop_fts(db)
    _ensure_authors_and_description_schema(db)
    _ensure_book_files_schema(db)
    db.execute(
        """
        INSERT INTO book_files (path, book_id, file_size, file_mtime, content_hash, fingerprint)
        SELECT path,
               CASE WHEN fingerprint IS NULL THEN id ELSE first_value(id) OVER (
                   PARTITION BY fingerprint ORDER BY metadata_version DESC, id
               ) END,
               file_size, file_mtime, content_hash, fingerprint
        FROM books
        """
    )
    for table, column in (("book_authors", "book_id"), ("books", "id")):
        db.execute(f"DELETE FROM {table} WHERE {column} NOT IN (SELECT book_id FROM book_files)")
    for index in db["books"].indexes:
        if index.unique and index.columns == ["path"]:
            db.execute(f"DROP INDEX {_quote_identifier(index.name)}")
    for column in _MOVED_TO_BOOK_FILES:
        db.execute(f"ALTER TABLE books DROP COLUMN {column}")


def _ensure_book_files_schema(db: "Database") -> None:
    """Create the table of the files that hold each book."""
    db.execute(
        """
        CREATE TABLE IF NOT EXISTS book_files (
            path TEXT PRIMARY KEY,
            book_id INTEGER NOT NULL REFERENCES books(id),
            file_size INTEGER,
            file_mtime TEXT,
            content_hash TEXT,
            fingerprint TEXT
        ) WITHOUT ROWID
        """
    )
    for column in ("book_id", "fingerprint"):
        db.execute(f"CREATE INDEX IF NOT EXISTS idx_book_files_{column} ON book_files ({column})")


_BOOK_FILES_MIGRATION = Migration(
    target=_BOOK_FILES_VERSION,
    description="identify books by their contents, merging the records of identical files",
    apply=_apply_book_files_migration,
    adds={
        "book_files": {
            **_MOVED_TO_BOOK_FILES,
            "book_id": AddedColumn(column_type=int, not_null=True),
        }
    },
    ensure_schema=_ensure_book_files_schema,
    rebuilds_search=True,
    removes={"books": _MOVED_TO_BOOK_FILES},
)


# Missing files migration.
def _ensure_missing_since_schema(db: "Database") -> None:
    """Add the time since when each file has been missing, if it is not there.

    New databases need it as well, because the step that creates the table
    describes it as it was then.
    """
    if "missing_since" not in db["book_files"].columns_dict:
        db.execute("ALTER TABLE book_files ADD COLUMN missing_since TEXT")


_MISSING_FILES_MIGRATION = Migration(
    target=6,
    description="record which files are missing",
    apply=_ensure_missing_since_schema,
    adds={"book_files": {"missing_since": AddedColumn(column_type=str)}},
    ensure_schema=_ensure_missing_since_schema,
)


# Publisher search migration.
def _ensure_publisher_search_schema(db: "Database") -> None:
    """The search index is part of the core schema."""


_PUBLISHER_SEARCH_MIGRATION = Migration(
    target=7,
    description="make the publisher searchable",
    apply=_drop_fts,  # the schema repair recreates it with every column
    adds={},
    ensure_schema=_ensure_publisher_search_schema,
    rebuilds_search=True,
)


def _ensure_passage_search_schema(db: "Database") -> None:
    """Create passage text, profile, and embedding state tables."""
    db.execute(
        """
        CREATE TABLE IF NOT EXISTS passage_state (
            book_id INTEGER PRIMARY KEY REFERENCES books(id) ON DELETE CASCADE,
            extraction_version INTEGER NOT NULL,
            chunker_version INTEGER NOT NULL,
            chunk_settings_fingerprint TEXT NOT NULL,
            file_fingerprint TEXT NOT NULL DEFAULT '',
            updated_at TEXT NOT NULL
        )
        """
    )
    state_columns = {row[1] for row in db.execute("PRAGMA table_info(passage_state)")}
    if "file_fingerprint" not in state_columns:
        db.execute("ALTER TABLE passage_state ADD COLUMN file_fingerprint TEXT NOT NULL DEFAULT ''")
    db.execute(
        """
        CREATE TABLE IF NOT EXISTS passages (
            id INTEGER PRIMARY KEY,
            book_id INTEGER NOT NULL REFERENCES books(id) ON DELETE CASCADE,
            position INTEGER NOT NULL,
            source TEXT NOT NULL,
            chapter_title TEXT NOT NULL DEFAULT '',
            text TEXT NOT NULL,
            UNIQUE(book_id, position)
        )
        """
    )
    db.execute("CREATE INDEX IF NOT EXISTS idx_passages_book_id ON passages(book_id)")
    db.execute(
        """
        CREATE TABLE IF NOT EXISTS embedding_profile (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            name TEXT NOT NULL,
            model_id TEXT NOT NULL,
            settings_json TEXT NOT NULL,
            fingerprint TEXT NOT NULL,
            dimensions INTEGER,
            updated_at TEXT NOT NULL
        )
        """
    )
    db.execute(
        """
        CREATE TABLE IF NOT EXISTS passage_embeddings (
            passage_id INTEGER NOT NULL REFERENCES passages(id) ON DELETE CASCADE,
            profile_fingerprint TEXT NOT NULL,
            status TEXT NOT NULL CHECK (status IN ('complete', 'failed')),
            vector BLOB,
            error TEXT,
            updated_at TEXT NOT NULL,
            PRIMARY KEY (passage_id, profile_fingerprint),
            CHECK ((status = 'complete' AND vector IS NOT NULL) OR
                   (status = 'failed' AND vector IS NULL))
        ) WITHOUT ROWID
        """
    )
    _create_passage_fts(db)
    _create_passage_fts_triggers(db)


_PASSAGE_SEARCH_MIGRATION = Migration(
    target=8,
    description="add searchable EPUB passages and semantic indexing state",
    apply=_ensure_passage_search_schema,
    adds={},
    ensure_schema=_ensure_passage_search_schema,
)

_MIGRATIONS = (
    _FILE_STATS_MIGRATION,
    _FINGERPRINT_MIGRATION,
    _AUTHORS_AND_DESCRIPTION_MIGRATION,
    _BOOK_FILES_MIGRATION,
    _MISSING_FILES_MIGRATION,
    _PUBLISHER_SEARCH_MIGRATION,
    _PASSAGE_SEARCH_MIGRATION,
)
_BOOKS_COLUMNS.update(
    {
        "indexed_at": str,
        "author": str,
        "description": str,
        "metadata_version": int,
    }
)
_validate_migrations()
_validate_migration_columns()
SCHEMA_VERSION = _BASE_VERSION + len(_MIGRATIONS)
