## Why

The publisher of each book is stored but cannot be searched with `ebdx search`. In the maintainer's library, `ebdx search "O'Reilly"` finds 3 books although 286 are published by O'Reilly. Finding them takes an SQL query.

## What Changes

- `ebdx search --fts 'publisher:reilly'` finds books by publisher, and can be combined with other terms, as in `--fts 'publisher:reilly AND kubernetes'`.
- The publisher matches only when it is named. A plain search never matches it, and neither does an `--fts` expression that does not mention it. Otherwise a word such as `press` would return 297 books instead of 14.
- In an expression that does name the publisher, a word without a column of its own is searched for in every column, the publisher included.
- Schema version 7 adds the publisher to the search index. The index is rebuilt from the stored books, and reads no EPUB.
- The order of results can change slightly, because relevance takes the length of the indexed text into account.

Not included:

- Treating different spellings of one publisher as the same.
- Showing the publisher in search results.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `library-store`: the full-text index covers the publisher.
- `book-search`: when a query matches the publisher.

## Impact

- `src/ebdx/db.py`: indexed columns, migration to version 7, how a query is prepared.
- `src/ebdx/cli.py`: help text of `search`.
- README.
- `ebdx sql search`, which runs queries on the index directly, does match the publisher.
- Builds before version 7 cannot use an upgraded database. No new dependencies. kata: `nm7q`.
