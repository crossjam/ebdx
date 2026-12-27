## Why

A book is identified by the absolute path of its file. Moving or renaming a file, remounting the library, or taking the database to another machine therefore makes every book look new, and indexing adds a second record for each one. It also makes copies of one file look like different books: in the maintainer's library of 2,310 EPUBs, only 1,926 are different files, so searches repeat 283 of the books.

Every indexed file already has a fingerprint that depends only on its contents and is cheap to compute. It can identify the book instead.

## What Changes

- Files with the same fingerprint are one book. The book appears once in search results, and every location it was found at is recorded.
- A moved or renamed file keeps its book, including the record's identifier. Its old location is replaced once that file is confirmed gone.
- Files that differ in any way, such as two editions with the same title and author, remain separate books.
- Search shows one path for each book. The table notes how many other locations there are, and structured output gains a `paths` field that lists them all.
- `index` reports a file as newly indexed only if neither its path nor its contents were known. A moved file, or another copy of a known book, is reported as updated.
- Schema version 5 moves the path and file facts of each book to a table of locations and merges existing duplicates. It is done in place and reads no EPUB.
- **BREAKING**: `books.path`, `file_size`, `file_mtime`, `content_hash`, and `fingerprint` move to `book_files`, so SQL written against `books` for them must join that table. Earlier builds cannot use an upgraded database.

Not included:

- Marking or removing locations whose files have disappeared without being found elsewhere (kata `f6q6`).
- Matching different editions or builds of a book by ISBN or title.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `library-store`: books are identified by contents instead of path, file facts belong to a location, and a migration may merge records of identical files.
- `epub-indexing`: how files are matched to books, how moves and copies are handled, and what the counts mean.
- `book-search`: one result for each book, with all its locations.
- `cli-runtime`: predicted and reported counts for moved files and copies.

## Impact

- `src/ebdx/db.py`: migration, support for migrations that remove columns, `save_book`, search queries, dry-run layout checks.
- `src/ebdx/scanner.py`: matching by fingerprint, moves, run counts, dry-run planning.
- `src/ebdx/cli.py`: the search table and the `paths` field.
- README, including its SQL examples and the notes on moved libraries.
- No new dependencies. kata: `w4sp`.
