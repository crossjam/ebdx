# ebdx

Index EPUB metadata and readable text into a SQLite database, then search passages with
full-text and local semantic retrieval.

`ebdx` walks a directory of `.epub` files, reads the Dublin Core metadata out of each
one, and stores it in SQLite with FTS5 indexes over metadata and chapter passages.
Books are identified by their contents, so copies of a file are one book, and re-running
`index` after moving files updates books in place rather than piling up duplicates.

## Requirements

Python 3.13 or newer. Text extraction and full-text search work offline without a model.
Semantic search is local-first and uses the embedding provider selected in a profile.

## Install

From a clone, with [uv](https://docs.astral.sh/uv/):

```console
$ git clone https://github.com/crossjam/ebdx
$ cd ebdx
$ uv tool install .
```

Or run it from the checkout without installing:

```console
$ uv run ebdx --help
```

## Quick start

Index a library, then search it. The default hybrid search combines metadata and passage
text with semantic ranking when embeddings are available:

```console
$ ebdx index ~/books
Indexing EPUBs in: /home/you/books
Database: /home/you/.local/share/ebdx/ebdx.db
Found 3 EPUB file(s)

Indexing complete!
    Indexing Summary
┏━━━━━━━━━━━━━━━┳━━━━━━━┓
┃ Metric        ┃ Count ┃
┡━━━━━━━━━━━━━━━╇━━━━━━━┩
│ Total found   │     3 │
│ Newly indexed │     3 │
│ Updated       │     0 │
│ Skipped       │     0 │
│ Failed        │     0 │
│ Newly missing │     0 │
│ Restored      │     0 │
└───────────────┴───────┘

$ ebdx search Asimov
                          Search Results (1 found)
┏━━━━━━━━━━━━┳━━━━━━━━━━━━━━┳━━━━━━━━┳━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┓
┃ Title      ┃ Author       ┃ Series ┃ Index ┃ Path                        ┃
┡━━━━━━━━━━━━╇━━━━━━━━━━━━━━╇━━━━━━━━╇━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┩
│ Foundation │ Isaac Asimov │        │       │ /home/you/books/scifi/fou… │
└────────────┴──────────────┴────────┴───────┴─────────────────────────────┘
```

Indexing is incremental.
Running it again skips, without opening it, every EPUB whose size and modification time
match the stored facts:

```console
$ ebdx index ~/books
...
│ Total found   │     3 │
│ Newly indexed │     0 │
│ Updated       │     0 │
│ Skipped       │     3 │
│ Failed        │     0 │
│ Newly missing │     0 │
│ Restored      │     0 │
```

A file is newly indexed only if neither its path nor its contents were known.
A moved file, or another copy of a known book, is counted as updated
([Moving and copying files](#moving-and-copying-files)).
A file that cannot be read is counted under `Failed` and the run continues.
`Newly missing` and `Restored` count [files that have disappeared or returned](#missing-files).

An EPUB whose size or modification time has changed is checked against a fingerprint of
its zip directory, which lists every file inside with its checksum.
Its metadata is read again only if the fingerprint is not that of a known book.

These checks read a few kilobytes per book, so they miss damage to a book’s contents
that leaves its zip directory intact, and an edit that preserves both size and
modification time.
`ebdx index --full` reads and hashes every file, and finds both in books it has already
hashed once.
The SHA-256 of each file is stored in `book_files.content_hash`, which is empty for a file
that has never been indexed with `--full` or has changed since.

A new version of `ebdx` may read more from each book, such as co-authors or a description.
The next `index` then opens every book under the directory you give it once, changed or
not, and counts it as updated.
If you index several directories, run it again for each.
Until then, searches use the metadata already stored.

On an SSD, `index` reads up to four files at once.
On a spinning disk, or one it cannot identify (network shares, ZFS, btrfs, and systems
other than Linux), it reads one at a time, because parallel reads there are slower.
`--jobs N` overrides the choice.

## Commands

| Command | What it does |
| --- | --- |
| `ebdx discover [PATHS...]` | List the `.epub` files under one or more paths, without touching a database |
| `ebdx index ROOT [--profile NAME]` | Scan `ROOT`, extract metadata and chapter passages, optionally select an embedding profile |
| `ebdx embed` | Generate or resume embeddings for passages in the active profile |
| `ebdx search QUERY [--mode hybrid\|text\|semantic\|metadata]` | Search passage text and metadata; hybrid is the default |
| `ebdx schema` | Print the tables, indexes, and triggers in the database |
| `ebdx sql COMMAND` | Run a read-only sqlite-utils inspection command against the database |
| `ebdx about` | Show version, summary, and where data is stored |
| `ebdx version` | Print the version |

See the [CLI guide](docs/cli.md) for the full command reference and generated help output.

Global options, which go before the subcommand:

- `-v`, `--verbose` — show informational logs (database opens, index rebuilds)
- `-q`, `--quiet` — errors only
- `--dry-run` — report what would change, and change nothing ([Dry run](#dry-run))
- `--format {table,json,jsonl,csv}` — select result output (default `table`)

By default only warnings and errors are logged.
Command results are printed regardless.

`index`, `search`, and `schema` accept `-d/--database PATH` to use a database other than
the default.
`index` creates a new database only if its name ends in `.db`, `.sqlite`, or `.sqlite3`,
so that a typo such as `-dune`, which means `-d une`, does not leave a stray file.
A database that already exists is opened whatever it is called.
An argument that begins with a dash is read as an option; put `--` before it to use it as
text, as in `ebdx index -- -books`.

`discover` and `search` take `-l/--limit N` (default 20); zero lists
everything, and negative limits are rejected.
The same limit applies in every format.
Truncated tables report how many rows are shown and the total found.
`search` also takes `--fts`/`--raw`, which reads the query as an FTS5 expression instead
of literal text ([search](#search)).

## Passage and semantic search

Normal indexing extracts readable text in EPUB spine order and stores passages with their
chapter title and source document. The default chunk size is 1,200 characters with 120
characters of overlap. An unchanged EPUB is skipped after its passage index is current.
Text search works without an embedding profile or model.

Named embedding profiles live in the app config directory at
`~/.config/ebdx/profiles.toml` on Linux (the platform's standard config directory is used
on other systems). For example:

```toml
[profiles.local]
model_id = "sentence-transformers/all-MiniLM-L6-v2"
chunk_size_chars = 1200
overlap_chars = 120
batch_size = 32
query_prefix = ""
passage_prefix = ""
```

Install the matching `llm` embedding plugin and provision its model separately. ebdx does
not automatically install embedding plugins, choose a model, or download model weights.
The recommended local-oriented plugins are `llm-sentence-transformers` for local Hugging
Face/Sentence Transformers models, `llm-ollama` for a locally running Ollama server,
`llm-gguf` for a llama.cpp/GGUF path, and `llm-embed-onnx` for ONNX models.

For Ollama, install the optional dependencies with `uv sync --extra ollama` (or install
the `ollama` extra when installing ebdx with pip). This installs the `llm-ollama` plugin
and its Ollama client dependency; the Ollama server and model still need to be provisioned
separately.

For example, with Ollama running locally at its default endpoint, download a local model
and add a profile to `~/.config/ebdx/profiles.toml`:

```console
$ ollama pull nomic-embed-text
```

```toml
[profiles.ollama]
model_id = "ollama/nomic-embed-text"
chunk_size_chars = 1200
overlap_chars = 120
batch_size = 32
query_prefix = ""
passage_prefix = ""
```

Use the same database for indexing, embedding, and querying. Indexing selects and stores
the profile; `embed` can be rerun to resume incomplete work:

```console
$ ebdx index ~/books --database ~/library-ollama.db --profile ollama
$ ebdx embed --database ~/library-ollama.db
$ ebdx search "distributed tracing" --database ~/library-ollama.db --mode semantic
$ ebdx search "distributed tracing" --database ~/library-ollama.db  # hybrid by default
```

Offline semantic search depends on selecting a locally operated model or API. You can
explicitly install/configure a hosted provider and select one of its models for an
experiment; when you do, that provider receives passage and query text. The model ID in
the profile determines which provider `llm` uses.

Select a profile while indexing, then run embedding as a separate resumable operation:

```console
$ ebdx index ~/books --profile local
$ ebdx embed
$ ebdx search "space elevator"                 # hybrid by default
$ ebdx search "space elevator" --mode text
$ ebdx search "space elevator" --mode semantic
$ ebdx search "space elevator" --mode metadata
```

Profiles are resolved from TOML when selected and snapshotted in each database. One
database has one active profile; separate databases can use different profiles. Changing
only the model keeps existing passages and schedules their vectors for regeneration.
Changing chunk size or overlap rebuilds passage boundaries and makes their vectors pending.
Embedding batches commit independently, so rerunning `ebdx embed` skips completed passages
and retries failures. Hybrid search keeps returning lexical matches when vectors are
incomplete or the selected model provider is unavailable. Semantic-only search reports
that condition.

Structured search results include `passage_id`, `chapter_title`, `excerpt`, `source`,
`score`, and `match_type`. Each matching passage is a separate record; metadata-only hits
have a null `passage_id`.

### Structured output

Put `--format` before the command.
Use `--limit 0` for a complete discovery or search export:

```console
$ ebdx --format json discover ~/books --limit 0
$ ebdx --format jsonl search Herbert --limit 0
$ ebdx --format csv schema --database ~/library.db
$ ebdx --dry-run --format json index ~/books
```

Structured stdout contains only records; progress, errors, truncation notices, and
dry-run plans go to stderr.
Values retain their full text, including long paths, quotes, commas, and newlines.
JSON keeps numbers and nulls; CSV has a header and empty cells for null values.
Empty listings emit `[]` in JSON, no lines in JSONL, and just the header in CSV.

CSV exports enable `--safe-csv` by default.
Spreadsheet software can interpret text beginning with `=`, `+`, `-`, or `@` as a
formula. `--safe-csv` prefixes these strings (including after leading whitespace) and
strings beginning with a tab, carriage return, or newline with an apostrophe.
This changes the exported cell text.
For exact values in programmatic round trips, use
`ebdx --format csv --no-safe-csv search Herbert`. Numeric values and nulls keep their
usual serialization.
Explicit `--safe-csv` or `--no-safe-csv` goes before the command, requires
`--format csv`, and applies to ebdx’s friendly commands.

| Command | Record fields |
| --- | --- |
| `discover` | `filename`, `parent`, full resolved `path` |
| `search` | `id`, `passage_id`, `title`, `author`, `series`, `series_index`, `path`, `description`, `chapter_title`, `excerpt`, `source`, `score`, `match_type`, `paths`, `missing`, `missing_paths` |
| `index` | `total`, `indexed`, `updated`, `skipped`, `failed`, `missing`, `restored`, `dry_run`, `passages_updated`, `passages_skipped`, `passages_failed` |
| `schema` | `name`, `type`, `sql` |
| `about` | `version`, `summary`, `repository`, `data_directory`, `database` |
| `version` | `version` |

`paths` lists every file that holds the book, in path order, and `missing_paths` those that
were [missing](#missing-files) when last looked for.
`path` is the first that was not, and `missing` is true if all of them were.
In CSV, `paths` and `missing_paths` are the text of JSON arrays.

In index results, `total` is the sum of `indexed`, `updated`, `skipped`, and `failed`.
`missing` and `restored` are counted separately.

JSON emits arrays for listings and one object for index, about, and version.
JSONL emits one object per line; indexing emits one summary line.
Dry-run index summaries contain predicted counts and `dry_run: true`. A dry-run search
that cannot query an index it would need to repair emits an empty listing and explains
the pending repair on stderr.
Dry runs leave the database unchanged.

`ebdx sql` uses its own output options, such as `--csv`, `--nl`, and `--table`. A
non-table global `--format` with `sql` is a usage error; place its native format options
after the SQL subcommand instead.

### sql

`ebdx sql` exposes the read-only sqlite-utils inspection commands `query`, `tables`,
`views`, `schema`, `rows`, `indexes`, `triggers`, `dump`, `search`, and
`analyze-tables`. The database option can be placed on the group or after the SQL
subcommand:

```console
$ ebdx sql --database ~/library.db tables --counts
$ ebdx sql --database ~/library.db query --csv "select title, published from books"
$ ebdx sql query --csv --database ~/library.db "select title, published from books"
$ ebdx sql search --csv books Dune
$ ebdx sql analyze-tables books
```

The paths, sizes, dates, fingerprints, and hashes of files are in `book_files`, with one row
for each file. Join it to `books` to list files, or to find books stored more than once:

```console
$ ebdx sql query --csv "select title, path from books join book_files on book_id = id"
$ ebdx sql query --table "select title, count(*) as copies from books
    join book_files on book_id = id group by id having copies > 1"
```

List the files that are missing, longest first:

```console
$ ebdx sql query --table "select title, path, missing_since from books
    join book_files on book_id = id where missing_since is not null order by missing_since"
```

The group opens the database through SQLite’s read-only mode and rejects writes,
including writes to an attached database.
`ebdx schema` remains the friendly Rich view; `ebdx sql schema` is the raw
sqlite-utils-compatible schema output.
A missing database is not created — run `ebdx index <directory>` first.
`search` is the raw sqlite-utils FTS form and takes the content table, such as `books`;
the top-level `ebdx search` remains the friendly literal-by-default command.
It searches every indexed column, so unlike `ebdx search` it always matches the publisher.
`analyze-tables` never saves its results.
The unrelated sqlite-utils `memory` and `plugins` commands are intentionally not exposed
here.

### discover

Finds `.epub` files without creating or opening a database.
The extension is matched case-insensitively, so `BOOK.EPUB` is found too, and directory
symlinks are not followed.

```console
$ ebdx discover ~/books
                               Discovered 3 EPUB file(s)
┏━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┓
┃ Filename          ┃ Path                               ┃
┡━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┩
│ frankenstein.epub │ /home/you/books/classics           │
│ dune.epub         │ /home/you/books/scifi              │
│ foundation.epub   │ /home/you/books/scifi              │
└───────────────────┴────────────────────────────────────┘
```

### search

A query is **literal text**. Its words are searched for together across the indexed
columns `title`, `author`, `series`, `tags`, and `description`, and a book matches when
it carries all of them — in any column, adjacent or not.
The publisher is searched only [when you name it](#searching-by-publisher).

```console
$ ebdx search "Dune"
$ ebdx search "Herbert Dune"      # both words, wherever they sit
```

Punctuation is part of the words, so nothing needs escaping and no title can be rejected
as a bad query:

```console
$ ebdx search "Ender's"
                          Search Results (1 found)
```

`Dune, Messiah`, `Mr. Mercedes`, `Moby-Dick; or, The Whale` and `R_AND_D, Inc.` are all
ordinary queries. So is anything that merely looks like syntax — `AND`, `-Dune`,
`badcol:Dune`, an unbalanced quote — which is searched for rather than interpreted or
refused.

A query *starting* with `-` is the one that needs help, and not from the search engine:
the shell convention is that a leading dash introduces an option, so `ebdx` reads it as
one before the query is ever looked at.
Separate it with `--`, as with any other command:

```console
$ ebdx search -- "-Dune"
```

#### Expression syntax: `--fts`

Pass `--fts` (or `--raw`) to write
[SQLite FTS5 syntax](https://www.sqlite.org/fts5.html#full_text_query_syntax) instead.
Nothing in the query is quoted or reinterpreted.
The one addition is that an expression that does not name `publisher` is kept from
[matching it](#searching-by-publisher).

```console
$ ebdx search --fts "title:Dune"              # one column
$ ebdx search --fts "{title author}:Herbert"  # several columns
$ ebdx search --fts "description:desert"      # only the blurb
$ ebdx search --fts "publisher:reilly"        # only the publisher
$ ebdx search --fts "Dune OR Foundation"      # boolean
$ ebdx search --fts "NEAR(Frank Herbert, 5)"  # proximity
$ ebdx search --fts "Found*"                  # prefix
$ ebdx search --fts '"Frank Herbert"'         # exact phrase
$ ebdx search --fts "title:Dune NOT series:Chronicles"  # exclude matches
```

The `--` rule above applies here too, and a column filter is where it bites: an
expression *beginning* with `-` is read as an option before the search sees it.

```console
$ ebdx search --fts -- "-series:Chronicles title:Dune"
```

That form searches every column but `series` for “Chronicles”, and still requires
`title:Dune` — it does not drop books in the series, which is what `NOT` above is for.

Note that `NEAR` is a function in FTS5, not an infix operator.
The FTS3/4 spelling `Frank NEAR Herbert` parses without error but is read as three
ordinary terms — one of them the word “near” — so it quietly matches nothing.

Under the flag the engine’s errors are yours too: a query FTS5 cannot parse is reported
and exits non-zero, rather than quietly matching nothing.

```console
$ ebdx search --fts 'badcol:Dune'
Invalid search query: no such column: badcol
Aborted!

$ ebdx search 'badcol:Dune'      # without the flag, an ordinary search
No results found.
```

Why the default is literal: FTS5’s grammar claims `"`, `:`, `*`, `(`, `)`, `{`, `}`,
`^`, `+` and a leading `-`, and rejects most other punctuation outright, so ordinary
titles fail to parse as expressions.
Guessing which of the two a user meant needs a copy of FTS5’s lexer, and a copy drifts.
Asking is cheaper and cannot be wrong.

#### Searching by publisher

An expression that names the `publisher` column searches it, alone or with other terms:

```console
$ ebdx search --fts "publisher:reilly"
$ ebdx search --fts "publisher:reilly AND kubernetes"
$ ebdx search --fts 'publisher:"no starch" NOT title:python'
```

Punctuation separates words, so O'Reilly is indexed as `o` and `reilly`.
`publisher:reilly` finds it with either kind of apostrophe, and with or without “Media” or
“Inc.”, but `publisher:oreilly` does not.
To use the whole name, put it in double quotes, because an apostrophe outside them is a syntax
error:

```console
$ ebdx search --fts "publisher:\"O'Reilly\""
```

No other search matches the publisher: neither literal text, nor an expression that does not
name it.
A word such as `press` would otherwise return every book of some publishers.
In an expression that does name it, a word without a column of its own is searched for in every
column, the publisher included.
To avoid that, name a column for it too, as in `publisher:reilly AND title:press`.

#### Books with several files

A book appears once however many copies of its file there are.
The table shows the first path and counts the others, as in `/home/you/books/dune.epub (+2
more)`; the [structured formats](#structured-output) list them all.
If some are [missing](#missing-files), the table shows one that is not.
A book whose files are all missing is still listed, with `(missing)` after its path.

### Dry run

`--dry-run` goes before the subcommand, like `-v` and `-q`. It reports what the command
would do and leaves the data directory, the database file, and its contents and schema
exactly as it found them.

Against a library that has not been indexed yet, it names everything it would create:

```console
$ ebdx --dry-run index ~/books
DRY RUN — planning an index run; nothing will be changed
Would index EPUBs in: /home/you/books
Database: /home/you/.local/share/ebdx/ebdx.db
Would: create the data directory /home/you/.local/share/ebdx
Would: create the database file /home/you/.local/share/ebdx/ebdx.db
Would: create the books, authors, and full-text schema
Found 3 EPUB file(s)

Dry run complete — no changes were made.
 Indexing Summary (dry run)
┏━━━━━━━━━━━━━━━━━━━━┳━━━━━━━┓
┃ Metric             ┃ Count ┃
┡━━━━━━━━━━━━━━━━━━━━╇━━━━━━━┩
│ Total found        │     3 │
│ Would index        │     3 │
│ Would update       │     0 │
│ Would skip         │     0 │
│ Would fail         │     0 │
│ Would mark missing │     0 │
│ Would restore      │     0 │
└────────────────────┴───────┘
```

The counts are the ones a real run would produce, because both compare files with the stored
books in the same way. Adding one book to an indexed library, and renaming another:

```console
$ ebdx --dry-run index ~/books
...
│ Total found        │     4 │
│ Would index        │     1 │
│ Would update       │     1 │
│ Would skip         │     2 │
│ Would fail         │     0 │
│ Would mark missing │     0 │
│ Would restore      │     0 │
```

A file that cannot be read is still counted under `Would fail` — determining that needs
only a read.

`search` and `schema` look like reads, but a normal open of the database creates missing
tables, stamps the schema version, and rebuilds a damaged search index.
Under `--dry-run` they skip that check and connect through SQLite’s read-only URI, so
the open cannot write even by accident.
They report the repairs a real open would have performed instead of performing them:

```console
$ ebdx --dry-run schema
DRY RUN — inspecting the schema read-only; nothing will be changed
Would: rebuild the books_fts search index and refill it from 3 stored book(s)
```

`discover`, `about`, and `version` cannot change anything, so `--dry-run` leaves them
alone — no label is added and their output stays byte-identical, which keeps them usable
in a pipeline.

#### It declines to guess

For a database layout `ebdx` did not write, a dry run does not predict counts.
It names what is wrong, tells you to rebuild, and exits non-zero:

```console
$ ebdx --dry-run search Asimov
DRY RUN — searching read-only; nothing will be changed
Not a usable ebdx database: the books table is missing 'title', 'author_id', … and
the authors table is missing 'name' at schema version 0
Delete /home/you/.local/share/ebdx/ebdx.db and run 'ebdx index <directory>' to rebuild it.
Aborted!
```

Predicting those cases would mean reproducing the whole schema-setup and write path, and
any subset of tables, columns, indexes, and triggers can be absent.
A copy of that logic drifts from the original, and a missed corner is a dry run
promising a run that cannot happen.
Re-indexing from the EPUBs on disk is cheap, so it says so.

Recognition is structural: which tables and columns exist, that `books_fts` is an FTS5
table, and that paths are unique.
It stops there — stored SQL text is never compared against the text this build emits, so
a trigger kept under its own name with a rewritten body still reads as healthy.

A database from an earlier version is a different case: the dry run names the upgrade that
a real run would apply, and predicts its counts.
Searches may have to wait for the upgrade.

A database so old that it has no paths cannot be upgraded. A real run rebuilds it from
scratch, so the dry run reports every readable file as a would-be insert.
Because that rebuild discards what is stored now, `ebdx --dry-run search` shows no
results against one and says the library must be re-indexed first.

## Where things live

The database defaults to the XDG data directory — on Linux
`~/.local/share/ebdx/ebdx.db`. Run `ebdx about` to see the resolved paths on your
system, or pass `--database` to put it somewhere else.

Stored paths are absolute and resolved, so indexing `.` and then `~/books` records each
file once rather than twice.

### Moving and copying files

Files with the same zip directory are the same book, whatever they are called and wherever
they are.
After moving or renaming files, or a whole library, index the new location: each book keeps
its record, and paths at which there is no longer a file are replaced.
Copies are recorded as further files of the same book.
Files that differ in any way, such as two editions with the same title, are separate books.

This needs a fingerprint for each file, which `ebdx` has recorded since version 0.2.0.
If a database was last indexed with an earlier version, index the library once before moving
it.

When a book is found at a new path, `ebdx` drops its other paths at which nothing exists,
including those on a drive that is not connected.
Indexing that drive again adds them back.

### Missing files

When `ebdx index` finishes reading a directory, it checks the files recorded beneath it that it
did not find, and marks those that no longer exist.
Nothing is deleted: the drive may only be unplugged, and the book’s metadata is still true.
The mark is cleared when the file is next found, without opening it if it has not changed.

- Only files beneath the directory you index are checked.
- If a drive or share is not mounted but its empty mount point is indexed, every book beneath it
  is marked. Mount it and index it again to clear the marks.
- `search` goes by the marks and does not look at the disk, so they are as recent as the last
  `index` of that directory.

### Upgrading

A database from an earlier version is upgraded in place the first time it is opened, without
reading any book.
This cannot be undone, and earlier versions cannot use the upgraded database, so copy the
file first if you may want to go back.

The version that identifies books by their contents merges the records of identical files into
one, so searches return fewer results if the library holds copies.
It also moves `path`, `file_size`, `file_mtime`, `content_hash`, and `fingerprint` from
`books` to `book_files`, so SQL that reads them from `books` needs [the join](#sql).

### Repairing the search index

If the search index is ever found damaged — dropped, or replaced by a non-FTS5 table —
it is rebuilt from the stored books the next time the database is opened.
Your book rows are kept; only the derived index is recomputed.
Run the command under `--dry-run` to see that a rebuild is pending without triggering
it.

## Limitations

These are deliberate for now, not oversights:

- **`series` is not extracted.** The extractor reads Dublin Core metadata, and Calibre
  records series as `<meta name="calibre:series" content="…">`, which it does not match.
  The `Series` and `Index` columns are therefore empty for essentially every book.
  The schema and the FTS index already carry the fields, so filling them in later needs
  no migration.
- **`.epub` only.** No other formats, no cover extraction, no indexing of book text —
  metadata only.
- **No pruning.** Books whose files were deleted are [marked as missing](#missing-files), but
  there is no command to remove them.

## Development

```console
$ uv sync
$ uv run poe qa          # ruff + ty + pytest
```

Individual tasks: `poe lint`, `poe lint:fix`, `poe format`, `poe type`, `poe test`,
`poe test:cov`. Run `uv run poe --help` for the full list.

Test EPUBs are generated rather than committed: `tests/conftest.py` builds minimal valid
files at whatever metadata a test needs, so no book binaries live in the repo.
