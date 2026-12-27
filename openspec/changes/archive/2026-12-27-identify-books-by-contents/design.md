## Context

`books.path` is unique and is how a file is matched to its record. `books` also holds facts about that file: size, modification time, SHA-256 hash (only after `--full`), and a fingerprint, which is a hash of the zip directory and file length. The zip directory lists the name, sizes, and CRC-32 of every member, so different contents give different fingerprints. Computing one reads only the end of the file.

Measured on the maintainer's library (2,310 files, 138.7 GB, on a USB hard disk):

- Every file has a fingerprint, and there are 1,926 different ones. 283 are shared by two or more files, up to 8.
- No group sharing a fingerprint holds differing SHA-256 hashes or metadata. In 268 of the 283 groups every file has a hash. No hash appears under two fingerprints.
- 41 title and author pairs have more than one fingerprint. Those files differ and must stay separate.
- Hashing the whole library would take about 45 minutes, so identity cannot depend on SHA-256.

## Goals / Non-Goals

**Goals:**

- Moving, renaming, or remounting files adds no books and keeps identifiers.
- Identical files are one book with several locations.
- Unchanged libraries stay as fast to re-index as now, about 0.5 s for this one.

**Non-Goals:**

- Finding locations whose files are gone, beyond the ones a move explains (`f6q6`).
- Matching editions, or choosing the best of several.
- Choosing which copy to show. The rule only has to be predictable.

## Decisions

### The fingerprint identifies a book

SHA-256 is stronger but costs a full read. ISBNs identify an edition rather than a file and are often missing. A path relative to a library root would survive a remount but not a rename, and needs a new concept in the CLI.

The fingerprint does not notice damage to a file's data that leaves the zip directory intact. For identity that is the right answer, because a damaged copy is still a copy of that book. `--full` still finds the damage through the SHA-256 hash saved for each location.

A file without a fingerprint is not matched to any other and is a book of its own.

### Locations get their own table

```sql
CREATE TABLE book_files (
    path TEXT PRIMARY KEY, book_id INTEGER NOT NULL REFERENCES books(id),
    file_size INTEGER, file_mtime TEXT, content_hash TEXT, fingerprint TEXT
) WITHOUT ROWID
```

It is indexed by `book_id` and by `fingerprint`. Facts describe a file, so they belong here. Metadata, `indexed_at`, and `metadata_version` describe a book and stay in `books`.

The columns are removed from `books`. Keeping `books.path` for convenience was considered: it would keep existing SQL working, but would be a second copy of the truth to maintain on every move, and its unique index would fail when two files swap names partway through a run.

The migration mechanism only knows added columns, so it also needs to know removed ones: the layout expected at version N includes a column that a later step removes.

### How a file is matched

For each file, in the order found:

| Path | Contents | Result | Count |
|---|---|---|---|
| known | unchanged | nothing written, or facts refreshed | skipped |
| known | same, metadata out of date | book refreshed | updated |
| known | same fingerprint, but `--full` finds a different SHA-256 hash | book refreshed, or the file counted as failed if it cannot be read | updated |
| known | changed to those of another book | location moves to that book | updated |
| known | changed, not known, only location of its book | book updated in place, keeping its identifier | updated |
| known | changed, not known, book has other locations | new book for this file | updated |
| new | those of a known book | location added | updated |
| new | not known | new book | indexed |

So `indexed` means that neither the path nor the contents were known. Metadata is not extracted for a file whose contents belong to a known book with current metadata.

The outcome is decided when books are stored, on one thread and in order, so it does not depend on the number of jobs. When several locations of an out-of-date book are read in one run, the first refreshes the book and the rest are skipped unless their own facts changed.

### A move replaces the old location

When known contents turn up at a new path, the book's other locations are checked on disk. Those that do not exist are removed, and if there was exactly one its saved SHA-256 hash carries over to the new location, for a later `--full` run to check. Only "not found" counts as gone; a permission or I/O error does not.

A second copy on an unplugged drive can be dropped this way, if the same book is found at a new path meanwhile. Nothing but the location is lost, and indexing that drive adds it back.

The checks run outside the write transaction, and only for new locations of known books.

### Books without a location are removed at the end of a run

When a file is overwritten with another book, its old book can be left with no location. Today its record would be overwritten, so removing it loses nothing more. It is removed at the end of the run rather than at once: two files that swap names would otherwise delete a book just before its file is reached.

Search only returns books with a location, so one left over from an interrupted run does not show. The next completed run removes it.

### Which path is shown

The first location in path order is shown. `paths` lists all of them in the same order, as a JSON array in every structured format, including inside a CSV cell. `path` keeps its meaning and type.

### Merging on upgrade

The migration creates `book_files` from `books`. Of the records sharing a fingerprint, it keeps the one with the newest metadata version, then the lowest identifier, and links every path to it. The rest are deleted with their author links. Records without a fingerprint are kept as they are, and join another book, if they match one, when their file is next read. The search index is dropped first and rebuilt afterwards, as in version 4.

A prototype on a copy of the maintainer's database took 0.09 s, not counting the search index, and gave 1,926 books and 2,310 locations.

## Risks / Trade-offs

- [SQL that reads `books.path` stops working] → Called out as breaking, with the replacement join in the README. The error names the missing column.
- [Identifiers of merged duplicates disappear] → Nothing in ebdx stores them. The surviving record keeps its own.
- [The path shown can be of a file that was deleted while another copy remains] → As now, deleted files are not noticed; `paths` lists the alternatives. `f6q6` addresses it.
- [A library moved before its files ever had fingerprints is not recognised] → Applies only to databases last indexed before 0.2.0. Indexing once before moving avoids it.
- [User-created views or indexes on the removed columns make the upgrade fail] → The step is atomic, so the database is left at version 4.

## Migration Plan

The upgrade happens the first time a command other than a dry run opens the database. It cannot be undone, so the README advises copying the file first. A dry run says that the migration is pending and, as with version 4, cannot search until it has been applied.
