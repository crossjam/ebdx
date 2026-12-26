## Context

See proposal.md for the motivation. These facts about the current code shape the approach:

- `books_fts` is an external-content FTS5 table kept in step by triggers on `books`. Its
  `author` value comes from a subquery on `books.author_id`. Removing a row from the index
  requires supplying exactly the values that were indexed.
- `save_book` looks up one author and writes one `books` row.
- The scanner skips a file when its stored size and modification time match, and skips
  extraction when its fingerprint or hash matches.
- Migrations add columns and may own extra tables through `ensure_schema`.

A survey of the 227-book benchmark sample found:

| Finding | Books |
| --- | --- |
| More than one creator | 61 |
| Role given as EPUB 3 `<meta refines>` | 50 |
| The same name listed twice | 13 |
| A description | 125 |
| More than one description | 0 |

Roles also appear as the EPUB 2 `opf:role` attribute, which is often present but blank.

## Goals / Non-Goals

**Goals:**

- One mechanism that lets any later release add extracted metadata and have existing
  libraries pick it up.
- An interrupted refresh resumes where it stopped.

**Non-Goals:**

- Splitting one creator entry that holds several people, such as "James Phoenix and
  Michael Taylor". Names such as "Neff, Gina" make any rule wrong for some books.
- Author sort names (`qedj`) and `dc:contributor`.
- Showing descriptions in the results table.
- Removing `authors` rows that no book uses any more. That is already the case today.

## Decisions

### A join table, plus the combined names on the book row

`book_authors(book_id, position, author_id, role)`, keyed by `(book_id, position)`, records
the authors. `books` also gains an `author` text column holding the names joined with
", ", which is what the index and search results read.

The index needs one value per book, and must be given the same value again to remove it.
Reading it from the join table would make the triggers depend on rows in another table,
which do not exist yet when the book row is inserted and may already have changed when it
is updated. Keeping the text on the book row makes the triggers depend on that row alone.

**Alternative rejected:** triggers on `book_authors` that rebuild the entry. Each author
row would update the index, and a removal could be given values that no longer match.

`books.author_id` stays and refers to the first author. Removing it means rebuilding the
table, for no benefit to users.

Names are de-duplicated in the text. The join table drops a repeat only when both the name
and the role match, so someone who both wrote and illustrated a book keeps both roles.

### Roles are read from both EPUB forms

The `opf:role` attribute is used when it is not blank, otherwise a `<meta property="role">`
that refines the creator's `id`. A missing role is stored as an empty string. It is not
assumed to be `aut`.

### HTML is stripped only when it is HTML

`BeautifulSoup` treats anything in angle brackets as a tag: "Use std::vector<int> and
<stdio.h>" loses both. This library is full of programming books, so a description is
parsed only if it contains a tag from a fixed list of HTML names. Block tags and `<br>`
become spaces, inline tags disappear without splitting words, entities are decoded, and
whitespace is collapsed. Text that still contains a listed tag after decoding was escaped
twice, so it gets one more pass, and no further ones.

Text with both HTML and code in angle brackets can still lose the code. That was judged
acceptable for a search field.

### A per-book metadata version decides when to read again

`books.metadata_version` records which version of the extractor produced the row, starting
at 1. A migrated row holds 0. The scanner reads a file's metadata when the stored version
is older than the current one, whatever its size, date, fingerprint, or hash say.

- Because it is stored per book, an interrupted refresh resumes, and a book whose file is
  missing keeps what it has.
- A refreshed book counts as `updated`, and its `indexed_at` changes.
- If its size and modification time are unchanged, no saved fingerprint differs, and the run
  computed no hash, a saved one is kept. The file was not shown to have changed, and discarding the hash would lose what
  `--full` compares against. A hash that `--full` computes always replaces the saved one.
- Only files beneath the root given to `index` are read. A library indexed from several
  roots is refreshed as each one is indexed again.
- Raising the constant is all a later release needs to do.

**Alternative rejected:** clearing the saved sizes and dates in the migration. It triggers
the same reading, but discards facts, and cannot tell "needs reading" from "never known".

**Alternative rejected:** a `--refresh` option. Users would have to know they needed it,
and until then their searches would silently miss books.

### No column weights

With descriptions indexed, the default ranking still put every title match in the top 10
for `python`, `rust`, and `security` on the sample, the same as with weights. Weights can
be added if real use shows a need.

## Results

| Measurement | Result |
| --- | --- |
| Fresh index of the 227-book sample, SSD | 1.0 s (0.9 s before) |
| Refresh of 2,311 books after upgrading, spinning disk | 77 s |
| The run after it | 0.5 s |
| Books that gained co-authors | 592 |
| Books that gained a description | 1,276 |
| Database size | 1.8 MB to 3.6 MB |

The refresh was run on a copy of a real database. Every other field, and all saved content
hashes, were unchanged. The disk cache was not cleared, so a cold refresh may take longer.
In 18 descriptions some entities remain, because their publisher escaped them three times.

## Risks / Trade-offs

- [The first run after upgrading opens every book] → A minute or two on a spinning disk,
  once. The README says so, and a dry run reports the books as "would update".
- [A failed read during the refresh] → The existing row is kept, the file is counted as
  failed, and it is tried again on the next run.
- [`author` text and `book_authors` could disagree] → Both are written by `save_book` in
  one transaction, and nothing else writes them.
- [More matches make a search less precise] → `--fts "title:..."` still narrows it.
- [", " is also used inside some names] → Exact names are available from `book_authors`.

## Migration Plan

One step, to schema version 4: add `author`, `description`, and `metadata_version` to
`books`; create `book_authors`; fill `author` and one `book_authors` row from the existing
`author_id` where the name is not empty; then drop the search index so that the established
repair path rebuilds it. Search therefore works, with the old data, before the refresh.

To roll back, restore a copy of the database. Older versions do not support the new layout.
