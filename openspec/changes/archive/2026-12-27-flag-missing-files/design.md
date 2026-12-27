## Context

Since schema version 5, `book_files` has one row for each path at which a book was found. `index` adds and updates rows for the files it finds. It removes a row only when the same book turns up at a new path and nothing exists at the old one. It never looks at recorded paths that it did not come across.

Checking all 2,310 paths of the maintainer's library with `stat` took 0.06 s with the directories cached. An unchanged index run takes about 0.45 s.

## Goals / Non-Goals

**Goals:**

- A reader can see which search results cannot be opened.
- Nothing is lost when a drive is unplugged, and everything returns when it is plugged in and indexed.
- Indexing one directory says nothing about another.
- An unchanged run writes nothing, as now.

**Non-Goals:**

- Deleting records, or a policy for how long to keep them.
- Knowing the state of the disk at the moment of a search.

## Decisions

### One nullable timestamp for each path

`book_files.missing_since` is `NULL` while the file is present as far as is known, and otherwise the UTC time of the run that first found it missing. Later runs leave that time alone.

A second column, `last_seen_at`, was considered. It would have to be written for every file on every run, turning an unchanged run that writes nothing into one that rewrites the whole table and takes the write lock. A Boolean would be simpler, but would not say how long a file has been gone, which a later cleanup command would need.

### Which paths are checked

After the files have been read, the run takes the recorded paths beneath the resolved root, leaves out those it found, and calls `stat` on the rest. A path is marked only if the answer is that nothing exists there. "Permission denied", an I/O error, or a file that exists but was not walked, such as one below an unreadable directory, leaves it alone. This is the same test that moves already use.

"Beneath" compares path components, so indexing `/books/sci` does not concern `/books/scifi`.

In an unchanged library no paths are left over, so the check costs nothing.

Recorded paths are resolved ones. A book reached through a symlink that leads out of the root is recorded where it really is, so only indexing that place can mark it.

### An empty root marks everything beneath it

If a share is not mounted, its mount point is an empty directory and every book recorded beneath it is marked. Refusing to do so was considered, but an empty directory is also what remains when someone deletes their books, and `ebdx` cannot tell the two apart. Marking loses nothing, and the next run with the share mounted clears the marks without opening a file. The count in the summary shows what happened.

If the root itself does not exist, `index` already stops with an error before touching the database.

### Marking happens last, and only in a completed run

Moves are settled first: a book found at a new path drops its old one, which is then no longer there to be marked. An interrupted run marks nothing, because it cannot say which files it would have found.

Marks and clears are written together in one transaction. If that fails, the run reports an error and neither count, and the next run tries again.

### Any file that is found again clears its mark

That includes a file that cannot be read: it is counted as failed, but it is not missing. Finding the path in the walk is enough.

### Two counts beside the existing five

Every file found is counted once, as indexed, updated, skipped, or failed, and those add up to the total. Missing files were not found, so `missing` stands apart from that sum. `restored` does too, since a returned file is also skipped or updated. Both count changes made by this run, so an unchanged run reports zero for each.

The dry run uses the same function to find both sets, so its counts agree.

### What a search shows

The user chose to keep missing books in the results, marked. They stay in relevance order and count towards the limit.

- `path` is the first path in path order that is not marked, or the first of all if every one is.
- `paths` still lists every path. `missing_paths` lists the marked ones.
- `missing` is true when every path is marked.
- The table adds `(missing)` to the path of such a book. Otherwise it counts the other paths as now, and says how many of them are missing: `/a.epub (+2 more, 1 missing)`.

Checking the disk instead of the mark was considered. It would be exact, but would wake sleeping disks and could hang on a dead network share.

### Adding a column to a table that a migration created

The layout checks know which columns `books` and `authors` had at each version, but treat `book_files` as fixed. It has to join them, so that a version 5 database without the new column is recognised as one that can be upgraded.

New databases create `book_files` through the version 5 step and then need the column too, so the version 6 step adds it if it is not there.

A dry run may search a version 5 database, which has no marks. The search then treats no path as missing, rather than failing.

## Risks / Trade-offs

- [Indexing with a drive unplugged marks many books] → The count is reported, nothing is lost, and the next run undoes it.
- [A mark can be out of date in either direction until the next run] → Documented. Search output describes the last index run.
- [A copy on an unplugged drive is dropped, not marked, if the book is then found at a new path] → Existing behaviour for moves, and documented. Indexing that drive adds it back.
- [Marks for deleted books stay for good] → Intended for now. `missing_since` gives a later cleanup command what it needs.

## Migration Plan

The upgrade happens the first time a command other than a dry run opens the database. Every path starts unmarked, and the next index run of each directory marks what is missing. As with earlier versions there is no way back other than a copy of the file.
