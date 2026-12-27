"""
Matching module for ebdx.

Decides which book each scanned file belongs to. Real and dry runs both use it,
so that what a dry run predicts is what a real run does.
"""

from collections.abc import Iterable
from typing import Any, NamedTuple

import sqlite_utils

from ebdx.utils.file_stats import FileStats


class Match(NamedTuple):
    """What to do with one file.

    ``outcome`` is the count it belongs to. ``book_id`` is the book it holds, or
    ``None`` for a new one. ``needs_metadata`` says that the book has to be
    written, and not only the facts about this file.
    """

    outcome: str
    book_id: int | None
    needs_metadata: bool


def can_compare(facts: FileStats | None) -> bool:
    """Whether enough is known about a file to tell if it has changed.

    A partial read is deliberately never trusted as a change detector. It is
    still stored after a successful extraction so a later scan can retry it.
    """
    return (
        facts is not None
        and facts.size is not None
        and facts.mtime is not None
        and (facts.fingerprint is not None or facts.content_hash is not None)
    )


def same_contents(saved: FileStats, current: FileStats) -> bool:
    """Whether a file still holds what was recorded, by the best shared evidence.

    The content hash decides when both sides have one, because it sees damage
    that the fingerprint cannot.
    """
    if saved.content_hash is not None and current.content_hash is not None:
        return saved.content_hash == current.content_hash
    return saved.fingerprint is not None and saved.fingerprint == current.fingerprint


_ABSENT = object()


class KnownBooks:
    """The stored books and their files, kept current as a run proceeds.

    Reader threads consult it while the calling thread changes it. They may see
    a change that is later undone, so what they conclude is only a hint, and
    each file is matched again when its turn comes.

    Fingerprints are kept here, and not only looked up in the database, because
    when two files swap names the first one read overwrites the only record of
    what its book contained.
    """

    def __init__(self) -> None:
        self.facts: dict[str, FileStats] = {}
        self.missing: set[str] = set()  # paths marked before this run
        self._book: dict[str, int] = {}  # by path
        self._paths: dict[int, tuple[str, ...]] = {}  # by book
        self._contents: dict[str, int] = {}  # book by fingerprint
        self._outdated: dict[int, bool] = {}  # by book
        self._seen: dict[str, bool] = {}  # paths written by this run
        self._undo: list[tuple[dict, Any, Any]] = []

    @classmethod
    def load(cls, db: sqlite_utils.Database) -> "KnownBooks":
        """Read every stored book.

        A dry run reads a database that a real run would migrate first. The
        books are then the ones that the migration would leave, and columns
        that are missing hold facts that are unknown.
        """
        from ebdx.extractor import METADATA_VERSION

        known = cls()
        tables = db.table_names()
        columns = db["books"].columns_dict if "books" in tables else {}
        if "book_files" in tables:
            if "missing_since" in db["book_files"].columns_dict:
                known.missing = {
                    path
                    for (path,) in db.execute(
                        "SELECT path FROM book_files WHERE missing_since IS NOT NULL"
                    )
                }
            rows = db.execute(
                "SELECT f.path, b.id, b.metadata_version, f.file_size, f.file_mtime, "
                "f.content_hash, f.fingerprint "
                "FROM book_files f JOIN books b ON b.id = f.book_id "
                "ORDER BY b.metadata_version DESC, b.id"
            )
        elif "path" in columns:
            wanted = ("file_size", "file_mtime", "content_hash", "fingerprint")
            facts = ", ".join(name if name in columns else "NULL" for name in wanted)
            version = "metadata_version" if "metadata_version" in columns else "0"
            rows = db.execute(
                f"SELECT path, id, {version} AS version, {facts} "
                "FROM books ORDER BY version DESC, id"
            )
        else:
            return known  # not a layout with books that can be matched to files

        merging = "book_files" not in tables
        for path, book_id, version, *facts in rows:
            stats = FileStats(*facts)
            if merging and stats.fingerprint is not None:
                book_id = known._contents.get(stats.fingerprint, book_id)
            known.facts[path] = stats
            known._book[path] = book_id
            known._paths[book_id] = (*known._paths.get(book_id, ()), path)
            if stats.fingerprint is not None:
                known._contents.setdefault(stats.fingerprint, book_id)
            # The first row of a book is the one that the upgrade keeps.
            known._outdated.setdefault(book_id, version < METADATA_VERSION)
        return known

    def is_outdated(self, path: str) -> bool:
        """Whether an older version extracted the metadata of the book at a path."""
        book_id = self._book.get(path)
        return book_id is not None and self._outdated.get(book_id, False)

    def match(self, path: str, facts: FileStats, *, verified: bool = True) -> Match:
        """Decide what to do with a file, given its facts.

        ``verified`` is false when the file's contents were meant to be checked
        in full and could not be. It is then not taken to be unchanged.
        """
        saved = self.facts.get(path)
        current = self._book.get(path)
        comparable = saved is not None and can_compare(saved)
        if comparable and saved == facts and path in self._seen:
            # Stored by this run, and reached again through a symlink.
            return Match("skipped", current, False)

        unchanged = comparable and verified and same_contents(saved, facts)
        holder = None if facts.fingerprint is None else self._contents.get(facts.fingerprint)
        if holder is not None and holder != current:
            return Match("updated", holder, self._outdated.get(holder, False))
        if current is None:
            return Match("indexed", None, True)
        if unchanged and not self._outdated.get(current, False):
            return Match("skipped", current, False)
        if holder is None and not unchanged and len(self._paths.get(current, ())) > 1:
            # The book's other files still hold what it describes.
            return Match("updated", None, True)
        return Match("updated", current, True)

    def other_paths(self, path: str, match: Match) -> tuple[str, ...]:
        """Return where else a book is recorded, if a file is new to that book."""
        if match.book_id is None or self._book.get(path) == match.book_id:
            return ()
        return self._paths.get(match.book_id, ())

    def record(
        self,
        path: str,
        book_id: int,
        facts: FileStats,
        *,
        replacing: Iterable[str] = (),
        metadata: bool,
    ) -> None:
        """Note that a file has been stored, with new ``metadata`` or without."""
        previous = self._book.get(path)
        if previous == book_id:
            old = self.facts[path].fingerprint
            if old is not None and old != facts.fingerprint and self._contents.get(old) == book_id:
                self._set(self._contents, old, _ABSENT)  # the book has been replaced
        elif previous is not None:
            self._drop_path(previous, path)
        for gone in replacing:
            self._drop_path(book_id, gone)
            self._set(self._book, gone, _ABSENT)
            self._set(self.facts, gone, _ABSENT)
        if previous != book_id:
            self._set(self._paths, book_id, (*self._paths.get(book_id, ()), path))
        self._set(self._book, path, book_id)
        self._set(self.facts, path, facts)
        self._set(self._seen, path, True)
        if facts.fingerprint is not None:
            self._set(self._contents, facts.fingerprint, book_id)
        if metadata:
            self._set(self._outdated, book_id, False)

    def commit(self) -> None:
        """Keep every change recorded so far."""
        self._undo.clear()

    def rollback(self) -> None:
        """Undo every change recorded since the last commit."""
        while self._undo:
            mapping, key, value = self._undo.pop()
            if value is _ABSENT:
                mapping.pop(key, None)
            else:
                mapping[key] = value

    def _drop_path(self, book_id: int, path: str) -> None:
        self._set(self._paths, book_id, tuple(p for p in self._paths[book_id] if p != path))

    def _set(self, mapping: dict, key: Any, value: Any) -> None:
        self._undo.append((mapping, key, mapping.get(key, _ABSENT)))
        if value is _ABSENT:
            mapping.pop(key, None)
        else:
            mapping[key] = value
