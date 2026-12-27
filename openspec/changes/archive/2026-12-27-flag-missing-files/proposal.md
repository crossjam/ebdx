## Why

`ebdx` does not notice when an indexed file disappears. A deleted book stays in search results for good, with a path that no longer exists and nothing to say so. The record itself should stay, because a missing file often means an unplugged drive or an unmounted share, but a reader should be able to tell which results they can open.

## What Changes

- After reading a library, `index` checks the recorded paths beneath that directory that it did not find, and marks those at which no file exists with the time they were first found missing. It never deletes a record for this reason.
- Paths outside the directory being indexed are never marked, and neither are paths that cannot be examined.
- A marked path is cleared as soon as an index run finds a file there again. An unchanged file does not have to be opened for that.
- `index`, and its dry run, report how many files are newly missing and how many have returned.
- `search` still returns a book whose files are all missing, and marks it. If only some are missing, the path shown is one that is not.
- Structured search output gains `missing` and `missing_paths`; structured index output gains `missing` and `restored`.
- Schema version 6 adds `book_files.missing_since`. It is added in place, and reads no EPUB.

Not included:

- Removing books or paths that are gone for good. That should be an explicit command.
- Checking the disk during a search. The mark is as of the last index run.
- An option to hide missing books from search.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `library-store`: a location records since when its file has been missing.
- `epub-indexing`: which paths a run marks as missing, and when a mark is cleared.
- `book-search`: which path is shown, and how missing files appear.
- `cli-runtime`: the new counts in real and dry runs.

## Impact

- `src/ebdx/db.py`: migration to version 6, layout checks for `book_files`, search query, marking and clearing.
- `src/ebdx/matching.py` and `src/ebdx/scanner.py`: finding missing and returned paths, shared by real and dry runs.
- `src/ebdx/cli.py`: summary tables, search table, structured fields.
- README, including its "No pruning" limitation.
- Not breaking for SQL. Builds before version 6 cannot use an upgraded database. No new dependencies. kata: `f6q6`.
