"""
Scanner module for ebdx.

Walks directories to find EPUB files and extracts their metadata
for indexing into the database.
"""

import itertools
import os
import sqlite3
import time
from collections import deque
from collections.abc import Callable, Iterator, Sequence
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import NamedTuple

import sqlite_utils
from loguru import logger
from rich.console import Console

from ebdx.matching import KnownBooks, Match, can_compare, same_contents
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


def _index_timestamp() -> str:
    """Return an explicit UTC timestamp for a successful indexing write."""
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


class _Reading(NamedTuple):
    """What reading one file found, before anything is stored or counted.

    ``problem`` says why the file cannot be indexed. Without one, ``metadata``
    is ``None`` when the book it holds appeared to be stored and current, and
    ``facts`` may still differ from the stored ones. ``verified`` is false if a
    full run could not read every byte. ``gone`` lists the other recorded paths
    of its book at which there is no longer a file.
    """

    path: Path
    resolved: str
    facts: FileStats
    metadata: dict | None = None
    problem: str | None = None
    verified: bool = True
    gone: tuple[str, ...] = ()


_UNKNOWN_FACTS = FileStats(None, None, None)


def _file_version(path: Path) -> tuple[int, int, int] | None:
    """Identify the version of a file on disk, without reading its contents."""
    try:
        found = path.stat()
    except OSError:
        return None
    return found.st_size, found.st_mtime_ns, found.st_ino


def _read_file(path: Path, known: KnownBooks, *, full: bool) -> _Reading:
    """Read one file's facts and, unless its book is stored and current, its metadata.

    A file whose size and modification time match its record is taken as
    unchanged without being opened, unless ``full`` asks for its contents to
    be checked too, or its book's metadata is out of date.

    Runs on worker threads, so it must not touch the database, and it reports
    a file it cannot read rather than raising.
    """
    from ebdx.extractor import extract_metadata

    resolved = str(path)
    facts = _UNKNOWN_FACTS
    verified = True
    try:
        resolved = str(path.resolve())
        saved = known.facts.get(resolved)
        if not can_compare(saved):
            saved = None
        refresh = known.is_outdated(resolved)
        if saved is not None and not full and not refresh and get_size_and_mtime(path) == saved[:2]:
            return _Reading(path, resolved, saved)

        version = _file_version(path)
        facts = get_file_stats(path, hash_contents=full)
        # A full run that could not read every byte has verified nothing.
        verified = not full or facts.content_hash is not None
        unchanged = saved is not None and verified and same_contents(saved, facts)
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

        extract = known.match(resolved, facts, verified=verified).needs_metadata
        metadata = extract_metadata(path) if extract else None
        if metadata is None and extract:
            problem = f"No metadata found for {path}"
        elif _file_version(path) != version:
            # Metadata and facts must describe the same file version. A change
            # partway through would otherwise save one version's metadata with
            # another's facts, allowing a later scan to incorrectly skip it.
            problem = f"File changed while reading {path}; deferring indexing"
            facts = _UNKNOWN_FACTS
        else:
            return _Reading(path, resolved, facts, metadata, verified=verified)
    except Exception as e:
        problem = f"Error reading {path}: {e}"
    return _Reading(path, resolved, facts, problem=problem, verified=verified)


def _match(reading: _Reading, known: KnownBooks) -> Match:
    return known.match(reading.resolved, reading.facts, verified=reading.verified)


def _settle(
    reading: _Reading, known: KnownBooks, read: Callable[[Path], _Reading]
) -> tuple[_Reading, Match]:
    """Match a file against the books stored by now, reading it again if need be.

    The file may have been read before its book was stored or replaced, so its
    metadata may be missing although it is now needed.
    """
    match = _match(reading, known)
    if match.needs_metadata and reading.metadata is None and reading.problem is None:
        reading = read(reading.path)._replace(gone=reading.gone)
        match = _match(reading, known)
    return reading, match


def _find_gone(reading: _Reading, known: KnownBooks) -> _Reading:
    """Note which of a book's other files no longer exist, if this one is new to it."""
    others = known.other_paths(reading.resolved, _match(reading, known))
    gone = tuple(other for other in others if _is_gone(other))
    return reading._replace(gone=gone) if gone else reading


def _is_gone(path: str) -> bool:
    """Whether there is definitely nothing at a path.

    A file that cannot be examined, on a disk with errors for example, may
    still be there.
    """
    try:
        Path(path).stat()
    except (FileNotFoundError, NotADirectoryError):
        return True
    except OSError as e:
        logger.info(f"Cannot tell whether {path} still exists: {e}")
    return False


def _find_missing(root: Path, known: KnownBooks, found: set[str]) -> tuple[list[str], list[str]]:
    """Return the recorded files that a run found missing, and those that returned.

    Only files beneath the root can be found missing, because nothing else was
    looked for. Neither list holds a file whose mark is already right.
    """
    beneath = os.path.join(root.resolve(), "")
    missing = [
        path
        for path in known.facts
        if path not in found
        and path not in known.missing
        and path.startswith(beneath)
        and _is_gone(path)
    ]
    return missing, sorted(known.missing & found)


def _replace_gone(
    reading: _Reading, match: Match, known: KnownBooks
) -> tuple[FileStats, tuple[str, ...]]:
    """Return the facts to save for a file, and the paths it replaces.

    A file that moved keeps the hash saved at its old path, for a later full
    run to check. With several old paths there is no telling which one it was.
    """
    replacing = tuple(p for p in known.other_paths(reading.resolved, match) if p in reading.gone)
    facts = reading.facts
    if len(replacing) == 1 and facts.content_hash is None:
        old = known.facts[replacing[0]]
        if old.fingerprint == facts.fingerprint:
            facts = facts._replace(content_hash=old.content_hash)
    return facts, replacing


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


class _UnreadableError(Exception):
    """A file could not be read again when it turned out to be needed."""


class _BookWriter:
    """Stores books in batches, keeping the run's counts and known books current.

    Books are held in memory and written in one short transaction, rather than
    in a transaction left open while files are read, so the database is not
    locked against other writers for the length of a scan. Nothing is counted
    until its batch has committed.
    """

    def __init__(
        self,
        db: sqlite_utils.Database,
        stats: dict,
        known: KnownBooks,
        read: Callable[[Path], _Reading],
    ) -> None:
        self._db = db
        self._stats = stats
        self._known = known
        self._read = read
        self._pending: list[_Reading] = []
        self._oldest = 0.0

    def add(self, book: _Reading) -> None:
        """Queue one book for the next batch."""
        if not self._pending:
            self._oldest = time.monotonic()
        self._pending.append(book)

    def flush_if_due(self) -> None:
        """Write the batch if it is full or has been held for long enough."""
        if self._pending and (
            len(self._pending) >= _BATCH_SIZE or time.monotonic() - self._oldest >= _BATCH_SECONDS
        ):
            self.flush()

    def flush(self) -> None:
        """Write every queued book, even if interrupted partway through."""
        batch, self._pending = self._pending, []
        if not batch:
            return
        try:
            self._write(batch)
        except BaseException:
            # Only an interrupt gets here, and it rolled the batch back. These
            # books have been read, so store them before letting it continue.
            self._known.rollback()
            self._write(batch)
            raise

    def _store(self, reading: _Reading) -> str:
        """Write one file, with its book if needed, and return the count it belongs to."""
        from ebdx.db import save_book, save_file
        from ebdx.extractor import METADATA_VERSION

        reading, match = _settle(reading, self._known, self._read)
        if reading.problem is not None:
            raise _UnreadableError(reading.problem)
        facts, replacing = _replace_gone(reading, match, self._known)

        book_id = match.book_id
        with self._db.atomic():
            if match.needs_metadata:
                book_id = save_book(
                    self._db,
                    {
                        **(reading.metadata or {}),
                        "path": reading.resolved,
                        "file_size": facts.size,
                        "file_mtime": facts.mtime,
                        "content_hash": facts.content_hash,
                        "fingerprint": facts.fingerprint,
                        "indexed_at": _index_timestamp(),
                        "metadata_version": METADATA_VERSION,
                    },
                    book_id=match.book_id,
                ).id
            assert book_id is not None  # only a book that needs metadata has none yet
            if replacing or not match.needs_metadata:
                save_file(self._db, reading.resolved, book_id, facts, replacing=replacing)
        self._known.record(
            reading.resolved, book_id, facts, replacing=replacing, metadata=match.needs_metadata
        )
        return match.outcome

    def _write(self, batch: list[_Reading]) -> None:
        """Store one batch, isolating each book's failure from the rest."""
        outcomes: list[str] = []
        failed: list[tuple[_Reading, Exception]] = []
        try:
            with self._db.atomic():
                for book in batch:
                    try:
                        # Stored in a savepoint, so that one book's failure
                        # undoes that book alone.
                        outcomes.append(self._store(book))
                    except Exception as e:
                        if not self._db.conn.in_transaction:
                            # Some errors, a full disk among them, make SQLite
                            # roll back everything. Carrying on would store the
                            # rest outside the batch and miscount what was lost.
                            raise
                        failed.append((book, e))
        except Exception as e:
            # The batch did not commit, so none of it was stored.
            self._known.rollback()
            reasons = {id(book): reason for book, reason in failed}
            failed = [(book, reasons.get(id(book), e)) for book in batch]
            outcomes = []
        else:
            self._known.commit()

        for book, error in failed:
            if isinstance(error, _UnreadableError):
                logger.warning(str(error))
            else:
                # An error rather than a warning: the database or the disk is
                # the problem, not the book, and --quiet promises to show
                # errors.
                logger.error(f"Failed to store {book.path}: {error}")
            self._stats["failed"] += 1
        for outcome in outcomes:
            self._stats[outcome] += 1


def scan_and_index(
    root: Path,
    db: sqlite_utils.Database,
    console: Console | None = None,
    *,
    show_progress: bool = False,
    jobs: int = 1,
    full: bool = False,
    chunk_size_chars: int = 1200,
    overlap_chars: int = 120,
    include_passage_stats: bool = False,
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
        neither whose path nor whose contents were known, ``updated`` changed,
        moved, or another copy of a known book, ``skipped``
        whose contents are unchanged since they were saved, and ``failed``
        not indexed because they could not be read, changed while being read,
        or could not be stored. Apart from these, ``missing`` recorded files
        beneath the root were newly found to be gone, and ``restored`` ones
        marked as missing were found again.
    """
    if console is None:
        console = Console()

    # Find all epub files
    epub_files = _find_epub_files(root, show_progress=show_progress)
    console.print(f"[cyan]Found {len(epub_files)} EPUB file(s)[/cyan]")

    stats = _new_stats(len(epub_files))

    known = KnownBooks.load(db)
    found: set[str] = set()
    if epub_files:

        def read(path: Path) -> _Reading:
            return _read_file(path, known, full=full)

        writer = _BookWriter(db, stats, known, read)
        readings = _read_files(epub_files, read, jobs)
        with (
            closing(readings),
            file_progress(epub_files, "Extracting metadata", enabled=show_progress) as tracked,
        ):
            try:
                for _, reading in zip(tracked, readings, strict=True):
                    found.add(reading.resolved)
                    if reading.problem is not None and reading.facts.fingerprint is not None:
                        # It may be a copy of a book still in the batch, which
                        # would make its unreadable metadata unnecessary.
                        writer.flush()
                    reading = _retry_if_known(reading, known, read)

                    if reading.problem is not None:
                        # A file this run could not read is a warning -- expected
                        # in a messy library, and --quiet is meant to hide it.
                        logger.warning(reading.problem)
                        stats["failed"] += 1
                    elif _is_current(reading, known):
                        stats["skipped"] += 1
                    else:
                        writer.add(_find_gone(reading, known))

                    # After every file, not only a stored one: a long run of
                    # skipped or failed files must not hold a batch back.
                    writer.flush_if_due()
            finally:
                # Also on the way out of an interrupted run, so that the books
                # it had already read are kept.
                writer.flush()

    # Only now, when every file has been looked for and moves are settled.
    _mark_missing(db, stats, *_find_missing(root, known, found))
    from ebdx.passage_store import index_passages

    passage_stats = index_passages(
        root,
        db,
        chunk_size_chars=chunk_size_chars,
        overlap_chars=overlap_chars,
    )
    _remove_unused_books(db)
    if include_passage_stats:
        stats.update(passage_stats)
    return stats


def _new_stats(total: int) -> dict:
    """Return the counts of a run that has not begun."""
    counted = ("indexed", "updated", "skipped", "failed", "missing", "restored")
    return {"total": total, **dict.fromkeys(counted, 0)}


def _mark_missing(
    db: sqlite_utils.Database, stats: dict, missing: list[str], returned: list[str]
) -> None:
    """Store which files are missing, and count the changes."""
    from ebdx.db import mark_missing_files

    if not missing and not returned:
        return  # without taking a write lock
    try:
        counts = mark_missing_files(db, missing, returned, _index_timestamp())
    except sqlite3.Error as e:
        logger.error(f"Failed to record which files are missing: {e}")
    else:
        stats["missing"], stats["restored"] = counts


def _retry_if_known(
    reading: _Reading, known: KnownBooks, read: Callable[[Path], _Reading]
) -> _Reading:
    """Read a file again if it failed for want of metadata that is not needed.

    A reader thread may have reached a damaged copy before the good one was
    stored. The result must not depend on which came first.
    """
    if reading.problem is not None and not _match(reading, known).needs_metadata:
        return read(reading.path)
    return reading


def _is_current(reading: _Reading, known: KnownBooks) -> bool:
    """Whether nothing has to be written for a file."""
    return (
        _match(reading, known).outcome == "skipped"
        and known.facts.get(reading.resolved) == reading.facts
    )


def _remove_unused_books(db: sqlite_utils.Database) -> None:
    """Remove the books that this run left without any file.

    Done last, because a file read late in the run may turn out to hold a book
    whose recorded path has been overwritten. A failure is left for the next
    run to put right; searches do not return such books meanwhile.
    """
    from ebdx.db import remove_books_without_files

    try:
        removed = remove_books_without_files(db)
    except sqlite3.Error as e:
        logger.warning(f"Could not remove books that no longer have a file: {e}")
    else:
        if removed:
            logger.info(f"Removed {removed} book(s) that no longer have a file")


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

    Metadata is extracted only for files whose contents are not those of a
    stored book, or whose metadata an older version extracted. That keeps
    the predicted counts aligned with the real incremental run while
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

    stats = _new_stats(len(epub_files))

    known = KnownBooks.load(db) if mode == "compare" and db is not None else KnownBooks()
    new_ids = itertools.count(-1, -1)  # never those of stored books
    found: set[str] = set()

    def read(path: Path) -> _Reading:
        return _read_file(path, known, full=full)

    readings = _read_files(epub_files, read, jobs)
    with (
        closing(readings),
        file_progress(epub_files, "Extracting metadata", enabled=show_progress) as tracked,
    ):
        for _, reading in zip(tracked, readings, strict=True):
            found.add(reading.resolved)
            reading, match = _settle(_retry_if_known(reading, known, read), known, read)
            if reading.problem is not None:
                logger.warning(reading.problem)
                stats["failed"] += 1
                continue

            stats[match.outcome] += 1
            if not _is_current(reading, known):
                # Known from here on, as a real run has stored it by now, so a
                # later copy of the same book is not a second insert.
                facts, replacing = _replace_gone(_find_gone(reading, known), match, known)
                known.record(
                    reading.resolved,
                    next(new_ids) if match.book_id is None else match.book_id,
                    facts,
                    replacing=replacing,
                    metadata=match.needs_metadata,
                )
                known.commit()

    missing, returned = _find_missing(root, known, found)
    stats["missing"], stats["restored"] = len(missing), len(returned)
    return stats
