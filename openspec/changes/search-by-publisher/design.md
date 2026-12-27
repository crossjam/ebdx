## Context

`books_fts` is an FTS5 table over the title, author, series, tags, and description of `books`. A plain search quotes each word and lets FTS5 match it in any column. `--fts` passes an expression through as written, after checking it against an empty table with the same columns. That check is what tells a mistyped query from a damaged database.

FTS5 searches every column of the index by default, so adding the publisher would by itself make every search match it. The maintainer decided on 2026-12-27 that a plain search must not.

Measured on a copy of the maintainer's library (1,926 books, 109 without a publisher):

| Query | Matches now | If the publisher matched by default |
|---|---|---|
| `manning` | 1 | 149 |
| `press` | 14 | 297 |
| `apress` | 0 | 90 |

`publisher:reilly` finds 286 books, the same as `publisher LIKE '%reilly%'` in SQL. That covers every spelling in use, because the apostrophe, straight or curly, separates words.

## Goals / Non-Goals

**Goals:**

- Search by publisher, alone or with other terms.
- Every query that works now returns the same books.

**Non-Goals:**

- Merging the spellings of a publisher's name.
- Keeping the order of results exactly as it was.

## Decisions

### Limit a query to the other columns unless it names the publisher

FTS5 can apply a column filter to a whole expression: `{title author series tags description} : (…)`. Filters inside it still apply, and a book has to satisfy both. Every search is wrapped this way unless it is an expression that names the publisher.

Such a wrapped expression matches what it matched before the publisher was indexed. 28 expressions of different kinds, including prefixes, phrases, `NEAR`, `^`, `NOT`, and excluded columns, gave the same books on the maintainer's library as the present index does.

### Let FTS5 say whether an expression names the publisher

The filter cannot be applied to every expression, because `{title} : (publisher:reilly)` matches nothing. Looking for the text `publisher:` in the query would misread phrases, spacing, quoted column names, and lists such as `{title publisher}`. The project has avoided having a copy of the FTS5 grammar before, for good reason.

Instead the expression is tried on two empty tables:

1. One with every column. If FTS5 rejects it here, it is invalid, and is reported as now.
2. One without the publisher. If FTS5 accepts it here, it does not name the publisher, and is wrapped. If not, it does, and is run as written.

### Words without a column in an expression that names the publisher

In `publisher:reilly AND kubernetes`, the word `kubernetes` is searched for in every column, the publisher included. Excluding it there would need a parser. It rarely matters, since such a word would have to be part of a publisher's name, and naming a column avoids it: `publisher:reilly AND title:press`. The README says so.

### One index rather than two

A separate index for the publisher would leave the present one and its ranking untouched, and would need no wrapping. But one FTS5 expression cannot search two tables, so `publisher:reilly AND kubernetes` would not work without splitting it, which again needs a parser.

### Ranking

FTS5 ranks by a formula that includes the length of a book's whole indexed text. A few words of publisher change that slightly. For the queries tried, at least 16 of the first 20 results stayed among the first 20. The set of all matches is the same.

### Rebuilding the index

The migration drops the index, as in versions 4 and 5, and the usual repair recreates it. Rebuilding took 0.06 s for the maintainer's library. No stored value changes, so books are not read again and the metadata version stays as it is.

A dry run can still search a version 6 database, since the wrapped query names only the columns that the index at hand has. Later versions that add columns stay searchable the same way. A query that names the publisher fails there, and is reported as waiting for the migration.

## Risks / Trade-offs

- [`ebdx sql search books manning` now matches publishers] → It runs raw FTS queries. The README says so.
- [A user expects plain `ebdx search manning` to find the publisher] → The README and the help text show the `publisher:` form.
- [Results move by a few places] → Accepted; see above.

## Migration Plan

The upgrade happens the first time a command other than a dry run opens the database. As with earlier versions there is no way back other than a copy of the file.
