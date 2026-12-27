"""
Scanner module for ebdx.

Walks directories to find EPUB files and extracts their metadata
for indexing into the database.
"""

import time
from collections import deque
from collections.abc import Callable, Container, Iterator, Sequence
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import NamedTuple

import sqlite_utils
from loguru import logger
from rich.console import Console

from ebdx.progress import file_progress, short_name, walk_progress
from ebdx.utils.file_stats import FileStats, get_file_stats, get_size_and_mtime

# Books are written in batches because committing each one separately costs far
# more than storing it. A batch held for this many seconds is also flushed, once
# the file being read is done, so on a slow disk a crash loses little work.
_BATCH_SIZE = 100
_BATCH_SECONDS = 5.0

# Files queued per thread, beyond the one the scan is waiting for.
_READ_AHEAD = 8


def iter_files(root: Path) -> Iterator[Path]:
    """Yield every regular file at or below ``root``, in sorted order.

    Walks with :meth:`Path.walk` rather than a glob so callers filter on
    explicit filename checks. ``Path.walk`` does not descend into directory
    symlinks, so it cannot loop; a non-directory ``root`` yields nothing.
    """
    if not root.is_dir():
        return
    for dirpath, dirnames, filenames in root.walk():
        dirnames.sort()
        for name in sorted(filenames):
            candidate = dirpath / name
            if candidate.is_file():
                yield candidate


def iter_epub_files(root: Path) -> Iterator[Path]:
    """Yield EPUB files at or below ``root``, matching the suffix case-insensitively."""
    return (p for p in iter_files(root) if p.suffix.lower() == ".epub")


def _find_epub_files(root: Path, *, show_progress: bool) -> list[Path]:
    """Walk ``root`` for EPUBs, pulsing a display while the walk runs.

    Sorted after the walk rather than during it: the display reports files as
    they are found, which is only possible while the walk is still producing
    them.
    """
    with walk_progress(
        iter_epub_files(root),
        f"Scanning {short_name(root)}",
        enabled=show_progress,
    ) as walked:
        return sorted(walked)


def _saved_file_facts(db: sqlite_utils.Database) -> dict[str, FileStats]:
    """Return the stored file facts keyed by the canonical book path.

    A dry run reads a database that a real run would migrate first, so columns
    may be missing. A missing fact is an unknown one.
    """
    columns = db["books"].columns_dict
    if not {"file_size", "file_mtime", "content_hash"} <= set(columns):
        return {}
    fingerprint = "fingerprint" if "fingerprint" in columns else "NULL"
    return {
        path: FileStats(*facts)
        for path, *facts in db.execute(
            f"SELECT path, file_size, file_mtime, content_hash, {fingerprint} FROM books"
        )
    }


def _outdated_paths(db: sqlite_utils.Database) -> set[str]:
    """Return the paths of books whose metadata an older version extracted.

    A database that a real run would migrate first has no record of the
    version, and holds only older metadata.
    """
    from ebdx.extractor import METADATA_VERSION

    columns = db["books"].columns_dict
    if "path" not in columns:
        return set()  # not a layout with books that can be matched to files
    if "metadata_version" not in columns:
        return {path for (path,) in db.execute("SELECT path FROM books")}
    return {
        path
        for (path,) in db.execute(
            "SELECT path FROM books WHERE metadata_version < ?", [METADATA_VERSION]
        )
    }


def _facts_match(saved: FileStats | None, current: FileStats) -> bool:
    """Whether a file's record already holds exactly these facts.

    A partial read is deliberately never trusted as a change detector. It is
    still stored after a successful extraction so a later scan can retry it.
    """
    return _can_compare(saved) and saved == current


def _can_compare(facts: FileStats | None) -> bool:
    """Whether enough is known about a file to tell if it has changed."""
    return (
        facts is not None
        and facts.size is not None
        and facts.mtime is not None
        and (facts.fingerprint is not None or facts.content_hash is not None)
    )


def _same_contents(saved: FileStats, current: FileStats) -> bool:
    """Whether a file still holds what was recorded, by the best shared evidence.

    The content hash decides when both sides have one, because it sees damage
    that the fingerprint cannot.
    """
    if saved.content_hash is not None and current.content_hash is not None:
        return saved.content_hash == current.content_hash
    return saved.fingerprint is not None and saved.fingerprint == current.fingerprint


def _index_timestamp() -> str:
    """Return an explicit UTC timestamp for a successful indexing write."""
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


class _Reading(NamedTuple):
    """What reading one file found, before anything is stored or counted.

    ``problem`` says why the file cannot be indexed. Without one, ``metadata``
    is ``None`` when the stored metadata is already current, and ``facts``
    may still differ from the stored ones if the file was only touched.
    """

    path: Path
    resolved: str
    facts: FileStats
    metadata: dict | None = None
    problem: str | None = None


def _is_current(
    reading: _Reading, saved_facts: dict[str, FileStats], stored: Container[str]
) -> bool:
    """Whether a file's record needs no writing.

    Metadata is read only when a file could not be shown to be unchanged, so it
    has to be stored even if the facts happen to match: they also match when a
    full run fails to hash a file that never had a hash. The exception is a path
    this run has already ``stored``, reached again through a symlink.
    """
    if reading.metadata is not None and reading.resolved not in stored:
        return False
    return _facts_match(saved_facts.get(reading.resolved), reading.facts)


def _file_version(path: Path) -> tuple[int, int, int] | None:
    """Identify the version of a file on disk, without reading its contents."""
    try:
        found = path.stat()
    except OSError:
        return None
    return found.st_size, found.st_mtime_ns, found.st_ino


def _read_file(
    path: Path, saved_facts: dict[str, FileStats], outdated: Container[str], *, full: bool
) -> _Reading:
    """Read one file's facts and, unless its record is current, its metadata.

    A file whose size and modification time match its record is taken as
    unchanged without being opened, unless ``full`` asks for its contents to
    be checked too. The metadata of a path in ``outdated`` is read again
    whatever its facts say.

    Runs on worker threads, so it must not touch the database, and it reports
    a file it cannot read rather than raising.
    """
    from ebdx.extractor import extract_metadata

    resolved = str(path)
    facts = FileStats(None, None, None)
    try:
        resolved = str(path.resolve())
        saved = saved_facts.get(resolved)
        if not _can_compare(saved):
            saved = None
        refresh = resolved in outdated
        if saved is not None and not full and not refresh and get_size_and_mtime(path) == saved[:2]:
            return _Reading(path, resolved, saved)

        version = _file_version(path)
        facts = get_file_stats(path, hash_contents=full)
        # A full run that could not read every byte has verified nothing.
        verified = not full or facts.content_hash is not None
        unchanged = saved is not None and verified and _same_contents(saved, facts)
        # A refresh reads a file that nothing says has changed: its size and
        # date match, and so does its fingerprint if one was ever saved.
        undisturbed = (
            refresh
            and saved is not None
            and facts[:2] == saved[:2]
            and saved.fingerprint in (None, facts.fingerprint)
        )
        if facts.content_hash is None and (unchanged or undisturbed):
            # Keep the last verified hash, for a later full run to check.
            facts = facts._replace(content_hash=saved.content_hash)

        extract = refresh or not unchanged
        metadata = extract_metadata(path) if extract else None
        if metadata is None and extract:
            problem = f"No metadata found for {path}"
        elif _file_version(path) != version:
            # Metadata and facts must describe the same file version. A change
            # partway through would otherwise save one version's metadata with
            # another's facts, allowing a later scan to incorrectly skip it.
            problem = f"File changed while reading {path}; deferring indexing"
        else:
            return _Reading(path, resolved, facts, metadata)
    except Exception as e:
        problem = f"Error reading {path}: {e}"
    return _Reading(path, resolved, facts, problem=problem)


def _read_files(
    paths: Sequence[Path], read: Callable[[Path], _Reading], jobs: int
) -> Iterator[_Reading]:
    """Yield a reading for each path, in order, using ``jobs`` threads.

    Threads suffice because the time goes on hashing and on waiting for the
    disk, both of which release the GIL.
    Reading runs a little ahead of the file being yielded, so that one large
    book does not leave the other threads idle.
    """
    if jobs == 1:
        yield from map(read, paths)
        return

    ahead: deque[Future[_Reading]] = deque()
    executor = ThreadPoolExecutor(max_workers=jobs)
    try:
        for path in paths:
            ahead.append(executor.submit(read, path))
            if len(ahead) >= _READ_AHEAD * jobs:
                yield ahead.popleft().result()
        while ahead:
            yield ahead.popleft().result()
    finally:
        executor.shutdown(cancel_futures=True)


class _BookWriter:
    """Stores books in batches, keeping the run's counts and saved facts current.

    Books are held in memory and written in one short transaction, rather than
    in a transaction left open while files are read, so the database is not
    locked against other writers for the length of a scan. Nothing is counted,
    or trusted as saved, until its batch has committed.
    """

    def __init__(
        self,
        db: sqlite_utils.Database,
        stats: dict,
        saved_facts: dict[str, FileStats],
        outdated: set[str],
    ) -> None:
        self._db = db
        self._stats = stats
        self._saved_facts = saved_facts
        self._outdated = outdated
        self._pending: dict[str, _Reading] = {}
        self._oldest = 0.0
        self.stored: set[str] = set()

    def is_pending(self, resolved: str) -> bool:
        """Whether a book at this path is waiting to be stored."""
        return resolved in self._pending

    def add(self, book: _Reading) -> None:
        """Queue one book for the next batch."""
        if not self._pending:
            self._oldest = time.monotonic()
        self._pending[book.resolved] = book

    def flush_if_due(self) -> None:
        """Write the batch if it is full or has been held for long enough."""
        if self._pending and (
            len(self._pending) >= _BATCH_SIZE or time.monotonic() - self._oldest >= _BATCH_SECONDS
        ):
            self.flush()

    def flush(self) -> None:
        """Write every queued book, even if interrupted partway through."""
        batch, self._pending = self._pending, {}
        if not batch:
            return
        try:
            self._write(batch)
        except BaseException:
            # Only an interrupt gets here, and it rolled the batch back. These
            # books have been read, so store them before letting it continue.
            self._write(batch)
            raise

    def _write(self, batch: dict[str, _Reading]) -> None:
        """Store one batch, isolating each book's failure from the rest."""
        from ebdx.db import refresh_file_facts, save_book
        from ebdx.extractor import METADATA_VERSION

        def store(resolved: str, book: _Reading) -> str:
            """Write one book and return the count it belongs to."""
            if book.metadata is None:
                refresh_file_facts(self._db, resolved, book.facts)
                return "skipped"
            saved = save_book(
                self._db,
                {
                    **book.metadata,
                    "path": resolved,
                    "file_size": book.facts.size,
                    "file_mtime": book.facts.mtime,
                    "content_hash": book.facts.content_hash,
                    "fingerprint": book.facts.fingerprint,
                    "indexed_at": _index_timestamp(),
                    "metadata_version": METADATA_VERSION,
                },
            )
            return "indexed" if saved.created else "updated"

        outcomes: dict[str, str] = {}
        failed: dict[str, Exception] = {}
        try:
            with self._db.atomic():
                for resolved, book in batch.items():
                    try:
                        # Nested, so this is a savepoint: one book's failure
                        # undoes that book alone.
                        with self._db.atomic():
                            outcome = store(resolved, book)
                        outcomes[resolved] = outcome
                    except Exception as e:
                        if not self._db.conn.in_transaction:
                            # Some errors, a full disk among them, make SQLite
                            # roll back everything. Carrying on would store the
                            # rest outside the batch and miscount what was lost.
                            raise
                        failed[resolved] = e
        except Exception as e:
            # The batch did not commit, so none of it was stored.
            failed = {resolved: failed.get(resolved, e) for resolved in batch}
            outcomes = {}

        # A write that fails is an error rather than a warning: the database or
        # the disk is the problem, not the book, and --quiet promises to show
        # errors.
        for resolved, error in failed.items():
            logger.error(f"Failed to store {batch[resolved].path}: {error}")
            self._stats["failed"] += 1
        for resolved, outcome in outcomes.items():
            self._stats[outcome] += 1
            # A second path resolving to this file (for example, a symlink)
            # sees the facts just written and can skip extraction too.
            self._saved_facts[resolved] = batch[resolved].facts
            self._outdated.discard(resolved)
            self.stored.add(resolved)


def scan_and_index(
    root: Path,
    db: sqlite_utils.Database,
    console: Console | None = None,
    *,
    show_progress: bool = False,
    jobs: int = 1,
    full: bool = False,
) -> dict:
    """Scan a directory for EPUBs, extract metadata, and index into the database.

    Args:
        root: The root directory to scan for .epub files.
        db: The database connection.
        console: Optional Rich console for result output.
        show_progress: Whether to show a live display. Off by default, and
            opt-in rather than opt-out on purpose: the display shares a console
            with log records so a warning cannot tear through the bar, but that
            sharing only holds once something has installed
            :func:`ebdx.progress.log_sink` as loguru's sink. The CLI does that
            at startup and then passes its own choice here explicitly; a caller
            embedding the scanner has loguru writing to its own stderr handler
            until it does the same, and a display enabled by default would be
            corrupted by the first warning. It renders only when the diagnostic
            stream is a terminal, so turning it on costs a redirected run
            nothing.
        jobs: How many files to read at once. More than one helps on an SSD;
            on a spinning disk the extra seeking makes it slower, so the
            default is one. Writes always happen on the calling thread, in the
            order the files were found.
        full: Whether to read and hash the whole of every file. Otherwise a
            matching size and modification time, or failing that a matching
            fingerprint, is taken to mean that it is unchanged.

    Returns:
        A dictionary with per-run counts: ``total`` files found, ``indexed``
        newly added, ``updated`` already present and refreshed, ``skipped``
        whose contents are unchanged since they were saved, and ``failed``
        not indexed because they could not be read, changed while being read,
        or could not be stored.
    """
    if console is None:
        console = Console()

    # Find all epub files
    epub_files = _find_epub_files(root, show_progress=show_progress)
    console.print(f"[cyan]Found {len(epub_files)} EPUB file(s)[/cyan]")

    stats = {"total": len(epub_files), "indexed": 0, "updated": 0, "skipped": 0, "failed": 0}

    if not epub_files:
        return stats

    saved_facts = _saved_file_facts(db)
    outdated = _outdated_paths(db)

    writer = _BookWriter(db, stats, saved_facts, outdated)
    readings = _read_files(
        epub_files, lambda path: _read_file(path, saved_facts, outdated, full=full), jobs
    )
    with (
        closing(readings),
        file_progress(epub_files, "Extracting metadata", enabled=show_progress) as tracked,
    ):
        try:
            for _, reading in zip(tracked, readings, strict=True):
                if writer.is_pending(reading.resolved):
                    # Another path to a book still in the batch. Store it now,
                    # so this one is compared with what was really saved.
                    writer.flush()

                if reading.problem is not None:
                    # A file this run could not read is a warning -- expected in
                    # a messy library, and --quiet is meant to hide it.
                    logger.warning(reading.problem)
                    stats["failed"] += 1
                elif _is_current(reading, saved_facts, writer.stored):
                    stats["skipped"] += 1
                else:
                    writer.add(reading)

                # After every file, not only a stored one: a long run of skipped
                # or failed files must not hold a batch back.
                writer.flush_if_due()
        finally:
            # Also on the way out of an interrupted run, so that the books it
            # had already read are kept.
            writer.flush()

    return stats


def plan_index(
    root: Path,
    db: sqlite_utils.Database | None,
    console: Console | None = None,
    *,
    show_progress: bool = False,
    jobs: int = 1,
    full: bool = False,
) -> dict:
    """Report what :func:`scan_and_index` would do, without writing anything.

    Returns the same counts, so a dry run and the real run it predicts are
    directly comparable. ``db`` is ``None`` when no database exists yet, in
    which case every readable EPUB is a would-be insert.

    Metadata is extracted only for files whose complete stored facts do not
    match the current file, or whose metadata an older version extracted. That
    keeps the predicted counts aligned with the real incremental run while
    still reporting files that would fail during extraction. It gets the same
    progress display -- see :func:`scan_and_index` for what ``show_progress``
    means.
    """
    from ebdx.db import UnindexableDatabaseError, plan_mode

    if console is None:
        console = Console()

    # Settled before the library is scanned. Whether this database can be
    # indexed has nothing to do with how many files are in the library, and an
    # empty library must not turn an impossible run into a clean zero report.
    if db is None:
        mode = "insert-all"
    else:
        predicted = plan_mode(db)
        if predicted.mode == "unusable":
            # Not a layout this build writes, so no counts are predicted for
            # it -- see plan_mode. The CLI checks the mode first so it can
            # render this nicely; the raise is what protects every other
            # caller from a number that was never meant to be trusted.
            raise UnindexableDatabaseError(predicted.reason)
        mode = predicted.mode

    epub_files = _find_epub_files(root, show_progress=show_progress)
    console.print(f"[cyan]Found {len(epub_files)} EPUB file(s)[/cyan]")

    stats = {"total": len(epub_files), "indexed": 0, "updated": 0, "skipped": 0, "failed": 0}

    if not epub_files:
        return stats

    known_paths: set[str] = set()
    stored: set[str] = set()
    saved_facts: dict[str, FileStats] = {}
    outdated: set[str] = set()
    if mode == "compare" and db is not None:
        known_paths = {row[0] for row in db.execute("SELECT path FROM books")}
        saved_facts = _saved_file_facts(db)
        outdated = _outdated_paths(db)

    readings = _read_files(
        epub_files, lambda path: _read_file(path, saved_facts, outdated, full=full), jobs
    )
    with (
        closing(readings),
        file_progress(epub_files, "Extracting metadata", enabled=show_progress) as tracked,
    ):
        for _, reading in zip(tracked, readings, strict=True):
            if reading.problem is not None:
                logger.warning(reading.problem)
                stats["failed"] += 1
            elif reading.metadata is None or _is_current(reading, saved_facts, stored):
                stats["skipped"] += 1
            else:
                stats["updated" if reading.resolved in known_paths else "indexed"] += 1
                # Known, and current, from here on: a real run has stored this
                # path by now, so a later file resolving to it -- a symlink
                # beside its target, say -- is not a second insert.
                known_paths.add(reading.resolved)
                stored.add(reading.resolved)
                saved_facts[reading.resolved] = reading.facts
                outdated.discard(reading.resolved)

    return stats
