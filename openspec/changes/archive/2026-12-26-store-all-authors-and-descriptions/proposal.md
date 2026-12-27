## Why

Search misses books it should find. Only a book's first author is stored, so co-authors
are invisible: in a 300-book sample, 91 books (30%) had more than one. The blurb is not
stored at all, although 183 of the 300 (61%) carry one, so a book can be found by the
words in its title but not by what it is about.

Storing new metadata exposes a second gap. Indexing skips unchanged files, and even
`--full` does not re-read their metadata, so an existing library would never gain the new
fields.

## What Changes

- Every `dc:creator` is stored, in order, with its role when the EPUB states one.
- Search matches any of a book's authors, and results show all of them.
- The book's description is stored as plain text and searched.
- Structured search records gain a `description` field. The table does not show it.
- After an upgrade that adds metadata, the next `index` run re-reads each book beneath the
  given root once, even if its file has not changed. Later runs skip unchanged files as
  before.
- The `search` help lists descriptions among the searched columns.
- **BREAKING** (narrowly): the `author` field in search records can hold several names.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `epub-indexing`: which metadata is extracted, and when an unchanged file is read again.
- `library-store`: several authors per book, descriptions, and what a migration fills in.
- `book-search`: descriptions are searched, and what result records contain.

## Impact

- Code: `extractor.py`, `db.py` (schema version 4), `scanner.py`, `cli.py`, README.
- Existing databases upgrade in place. The first `index` afterwards opens every book
  beneath its root and reports it as updated. At about 60 ms per book measured on a spinning disk, that is two
  to three minutes for 2,311 books.
- That run also fills in the fingerprints that older rows lack.
- Books match more queries than before. In a 227-book sample, `python` went from 10
  matches to 13 and `security` from 5 to 9.
- `beautifulsoup4` is already a declared dependency but is not imported today. This change
  starts using it.
- kata: `ydcx`, `2kv2`. Unblocks `qedj` (author sort names).
