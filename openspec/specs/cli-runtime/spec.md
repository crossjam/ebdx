# cli-runtime Specification

## Purpose

The shared behavior of the `ebdx` command line: how much the tool prints while it works,
where it puts its database when not told otherwise, and the informational commands that
let a user see what version they have and where their data lives.

## Requirements

### Requirement: Output is quiet by default and adjustable

The CLI SHALL emit only warnings and errors on the diagnostic stream by default.
It SHALL accept a verbosity option that raises the level to informational and above, and
a quiet option that suppresses all but errors.
The quiet option SHALL also suppress the progress display, which is diagnostic rather
than a command result.

#### Scenario: Default run emits no debug chatter

- **WHEN** any command is run with no verbosity option and nothing goes wrong
- **THEN** no debug or informational log lines appear on the diagnostic stream

#### Scenario: Verbose exposes progress detail

- **WHEN** a command is run with the verbose option
- **THEN** informational log lines, including the database being opened, appear on the
  diagnostic stream — log detail, which the verbosity options govern independently of
  the rendered progress display

#### Scenario: Quiet suppresses warnings

- **WHEN** indexing encounters an unreadable file while the quiet option is set
- **THEN** no warning line is emitted, and the run’s failure count still reflects the
  file

#### Scenario: Quiet suppresses the progress display

- **WHEN** `index` or `discover` is run on a terminal with the quiet option set
- **THEN** no progress display is shown, while the command’s own results are still
  printed

#### Scenario: Command results are not suppressed

- **WHEN** `search` is run with the quiet option and matches exist
- **THEN** the result table is still printed

### Requirement: Database location resolves consistently

Commands that read or write the library SHALL use the path given by the database option when
present, and otherwise a single default path in the user's platform data directory. Only
commands that write SHALL create the data directory.

A database file SHALL be created only at a path whose name ends in a recognised database
suffix. A path that already holds a file SHALL be opened whatever it is named. A writing
command given a path that neither exists nor carries such a suffix SHALL report that it will
not create a database there, name the suffixes it accepts, and exit non-zero without creating
anything.

When a command, including any `sql` subcommand, reports that no database exists, the report
SHALL say whether the path came from the database option or is the default location, so a
path absorbed from a mistyped option is visible as such rather than reading as a missing
library.

#### Scenario: Explicit path is honoured

- **WHEN** a command is given an explicit database path
- **THEN** that file is used and the default location is neither read nor created

#### Scenario: Default path is shared across commands

- **WHEN** `index` is run with no database option and `search` is then run with no database
  option
- **THEN** both resolve to the same default database file

#### Scenario: Read-only commands do not create directories

- **WHEN** `search` is run with no database option and no data directory exists
- **THEN** no data directory is created

#### Scenario: An unnamed path is not created

- **WHEN** a writing command is given a database path that does not exist and whose name
  carries no recognised database suffix
- **THEN** the refusal is reported with the suffixes that are accepted, the exit status is
  non-zero, and no file is created at that path

#### Scenario: An existing database is opened whatever it is called

- **WHEN** a command is given a database path that already holds a file whose name carries no
  recognised database suffix
- **THEN** that file is used as before, and the naming rule does not apply

#### Scenario: A dry run refuses the same path without creating it

- **WHEN** a writing command that would refuse to create a database at the given path is run
  under the dry-run option
- **THEN** the same refusal is reported, and nothing is created

#### Scenario: A missing database names the option it came from

- **WHEN** a reading command is given a database path that does not exist
- **THEN** the report identifies both the path and the option that supplied it

#### Scenario: A missing default database does not blame the option

- **WHEN** a reading command is run with no database option and no default database exists
- **THEN** the report identifies the path as the default location

### Requirement: Informational commands describe the installation

The CLI SHALL provide commands reporting the installed version, and the project summary
together with the resolved data directory and default database path.

#### Scenario: Version is reported

- **WHEN** the version command is run
- **THEN** the installed package version is printed

#### Scenario: About names the resolved paths

- **WHEN** the about command is run
- **THEN** the output includes the data directory and default database path that other
  commands would use

#### Scenario: Informational commands need no database

- **WHEN** the version or about command is run with no database present
- **THEN** it succeeds and creates no database file

### Requirement: Schema inspection reflects the live database

The schema command SHALL list the tables, indexes, and triggers of the resolved
database, and SHALL explain how to create one when the file does not exist.

#### Scenario: Schema of an indexed library

- **WHEN** the schema command is run against a database created by indexing
- **THEN** the book, author, and full-text tables are listed

#### Scenario: Schema without a database

- **WHEN** the schema command is run and no database exists at the resolved path
- **THEN** the message names the missing path and points at the `index` command

### Requirement: A dry run makes no durable change

The CLI SHALL accept a dry-run option that, when set, causes every command to leave the
data directory, the database file, and the database’s contents and schema exactly as it
found them. A dry run SHALL exit 0 when nothing went wrong.

#### Scenario: Nothing is created where nothing existed

- **WHEN** `index` is run with the dry-run option and no data directory or database file
  exists at the resolved location
- **THEN** no data directory is created, no database file is created, and the exit
  status is 0

#### Scenario: An existing library is left byte-for-byte alone

- **WHEN** `index` is run with the dry-run option against a library already indexed into
  an existing database
- **THEN** the number of book records, the recorded schema version, and the database
  file’s modification time are unchanged afterwards

#### Scenario: A read-looking command repairs nothing

- **WHEN** `search` or `schema` is run with the dry-run option against a database whose
  full-text index has been dropped or replaced by an ordinary table
- **THEN** the set of objects in the database and its recorded schema version are
  unchanged afterwards, and no index is rebuilt or repopulated

#### Scenario: An out-of-date database is not rebuilt

- **WHEN** `search` or `schema` is run with the dry-run option against a database whose
  recorded schema version predates path-keyed book identity
- **THEN** no table is dropped or created and the recorded schema version is unchanged

#### Scenario: A migratable database is not migrated

- **WHEN** `index`, `search`, or `schema` is run with the dry-run option against a
  database recorded at an earlier, migratable schema version
- **THEN** no migration step is applied, the database’s tables, columns, indexes, and
  triggers are unchanged, and the recorded schema version is unchanged

#### Scenario: Read-only commands are unaffected

- **WHEN** `discover`, `about`, or `version` is run with the dry-run option
- **THEN** each behaves exactly as it does without the option

### Requirement: A dry run reports what it would have done

Under the dry-run option, a command that would otherwise change state SHALL report the
changes it would have made rather than silently doing nothing, and SHALL mark its output
as a dry run so the report cannot be mistaken for a completed run.
A command that cannot change state has no such report to be mistaken, and SHALL NOT be
labelled — its output stays byte-identical so it remains usable in a pipeline.

#### Scenario: Each file is classified

- **WHEN** `index` is run with the dry-run option over a library where some books are
  already indexed and others are not
- **THEN** the summary reports how many files would be newly indexed and how many would
  be updated, using the same counts a real run would produce

#### Scenario: Creation of the store is announced

- **WHEN** `index` is run with the dry-run option and no data directory or database
  exists
- **THEN** the output states that the data directory, the database file, and the schema
  would be created

#### Scenario: Failures stay truthful

- **WHEN** `index` is run with the dry-run option over a library containing a file that
  cannot be read
- **THEN** that file is counted as failed, because determining it requires only reading

### Requirement: Prediction is exact for databases the tool produced

A dry run SHALL report the counts a real run would produce for any database this tool
wrote — at the current layout, at an earlier one it migrates in place, or at an earlier
one it knows how to rebuild.
It SHALL NOT attempt to predict the outcome for a layout it does not recognise, since
doing so would require reproducing the whole of the schema-setup and write paths and
would drift from them.
Such a database SHALL instead be reported as unusable, naming what is wrong and
directing the user to rebuild it, and the command SHALL exit non-zero.

Recognition SHALL be structural — the tables, their columns, and the indexes and
triggers that are expected to exist at the schema version the database records, so that
an earlier layout lacking only what later versions add is recognised rather than
rejected. It SHALL NOT extend to the definitions of those objects, since comparing them
means comparing stored SQL text against the text this build happens to emit, and a
database altered to keep an object’s name while changing its body is indistinguishable
from a healthy one by any cheaper means.

#### Scenario: A current library is predicted exactly

- **WHEN** `index` is run with the dry-run option against a database this tool wrote
- **THEN** the reported counts equal those of the equivalent real run

#### Scenario: An earlier layout is predicted exactly

- **WHEN** `index` is run with the dry-run option against a database recorded at an
  earlier layout, which a real run rebuilds from scratch
- **THEN** every readable file is reported as a would-be insert, matching the real run

#### Scenario: A rebuild hides what is stored now

- **WHEN** `search` is run with the dry-run option against a database recorded at an
  earlier layout, whose stored rows a real run would discard while rebuilding
- **THEN** no results are shown, and the output says the library must be re-indexed
  first

#### Scenario: A migratable earlier layout is predicted exactly

- **WHEN** `index` is run with the dry-run option against a database recorded at an
  earlier layout that a real run migrates in place
- **THEN** the reported counts equal those of the equivalent real run — files already
  stored are reported as updates and the rest as inserts — and the output names each
  migration that would be applied

#### Scenario: A partial migratable layout names pending migrations

- **WHEN** `schema` is run with the dry-run option against a migratable database without
  a `books` table
- **THEN** the output reports creation of the core schema and names each pending
  migration without changing the database

#### Scenario: A migration keeps stored rows visible

- **WHEN** `search` is run with the dry-run option against a database recorded at an
  earlier layout that a real run migrates in place
- **THEN** results are drawn from the stored rows, the output notes that migrations are
  pending, and it does not say the library must be re-indexed

#### Scenario: A query needing a migrated layout is explained

- **WHEN** `search` is run with the dry-run option against a migratable earlier layout,
  with a query that fails only because it refers to something a pending migration would
  add
- **THEN** the output says the query depends on the pending migration rather than
  reporting an error in the query, and the exit status is 0

#### Scenario: An earlier layout lacking only later additions is recognised

- **WHEN** `index` is run with the dry-run option against a database recorded at an
  earlier, migratable version whose tables have every column that version defines and
  none that later versions add
- **THEN** the database is not reported as unusable

#### Scenario: An unrecognised layout is reported, not predicted

- **WHEN** `index` is run with the dry-run option against a database whose tables are
  not the ones this tool writes
- **THEN** no counts are reported, the output names what is wrong, it directs the user
  to rebuild the database, and the exit status is non-zero

#### Scenario: An unrecognised layout is reported by a reading command too

- **WHEN** `search` is run with the dry-run option against a database whose tables are
  not the ones this tool writes
- **THEN** the database is reported as unusable, naming what is wrong and directing the
  user to rebuild it, and the exit status is non-zero — whatever the query says, and
  whatever the real command would have failed on first

#### Scenario: Output is labelled

- **WHEN** a command that would otherwise create or modify the data directory, the
  database file, or its contents is run with the dry-run option
- **THEN** the output identifies the run as a dry run

#### Scenario: Commands with nothing to suppress are not labelled

- **WHEN** a command that cannot change state is run with the dry-run option
- **THEN** no dry-run label is added and its output is byte-identical to the same
  command run without the option

### Requirement: The dry-run option is given before the command

The dry-run option SHALL be accepted in the same position as the verbosity options —
before the subcommand — and the help text SHALL make that ordering discoverable.

#### Scenario: Group position is accepted

- **WHEN** the dry-run option is given before the subcommand name
- **THEN** it takes effect for that subcommand

#### Scenario: The option is documented

- **WHEN** the top-level help is shown
- **THEN** the dry-run option is listed among the options that precede the command

### Requirement: Long-running commands show progress on the diagnostic stream

Commands that walk a library or read every file in one SHALL show a live progress
display while they work, so a long run is distinguishable from a hung one.
The display is diagnostic, not a result: it SHALL be written to the diagnostic stream,
never to the stream that carries command results, and it SHALL share a console with log
records so that a record emitted while the display is live is shown in full and the
display is redrawn after it.

The display SHALL report a determinate position — how many of a known total are done —
once the set of files to process is known, and SHALL report an indeterminate, advancing
state with a running count for the directory walk that produces that set, whose total
cannot be known until the walk ends.

#### Scenario: Indexing reports its position

- **WHEN** `index` is run over a library on a terminal
- **THEN** a display appears while files are processed, reporting how many of the total
  have been done and naming the file in hand

#### Scenario: Discovery reports its position

- **WHEN** `discover` is run over a library on a terminal
- **THEN** a display appears while the directory is walked and while the listing is
  built

#### Scenario: A walk with no known total still shows activity

- **WHEN** a command is walking a directory tree and the number of files it will find is
  not yet known
- **THEN** the display advances and reports how many EPUB files have been found so far,
  rather than claiming a proportion of a total it cannot know

#### Scenario: A warning during the display stays readable

- **WHEN** indexing encounters an unreadable file while the display is live
- **THEN** the warning is emitted in full on its own line, the run’s failure count still
  reflects the file, and the display continues afterwards

#### Scenario: Results are not disturbed

- **WHEN** an indexing run that showed a display finishes
- **THEN** the summary table is rendered whole, with no progress output left interleaved
  with it

#### Scenario: A dry run shows the same display

- **WHEN** `index` is run with the dry-run option over a library on a terminal
- **THEN** the same display appears, because the same walk and the same extraction pass
  are performed, and the dry-run label and summary are unchanged

### Requirement: The progress display never reaches a redirected stream

A progress display SHALL be shown only when the diagnostic stream is a terminal.
When that stream is redirected to a file or a pipe, no display, partial frame, or
terminal control sequence SHALL be written, and the stream carrying command results
SHALL be unaffected in every case.

#### Scenario: A piped run stays clean

- **WHEN** `index` or `discover` is run with its output redirected to a file
- **THEN** the file contains the command’s ordinary output and no progress frames or
  cursor-control sequences

#### Scenario: Results are unchanged by the display

- **WHEN** a command that shows a display is run with its diagnostic stream on a
  terminal and again with that stream redirected, its result stream redirected in both
  runs
- **THEN** the result output is byte-identical between the two runs

### Requirement: Index results identify unchanged files that were skipped

The `index` command SHALL report the number of discovered files that were skipped
because their contents were found to be unchanged: either their size and modification
time matched the saved facts, or their fingerprint or content hash did.
The result SHALL continue to distinguish newly indexed files, updated files, and
failures from skipped files. A file SHALL be reported as newly indexed only if neither its
path nor its contents were known, and a file found at a new path with known contents SHALL
be reported as updated.

#### Scenario: An unchanged second run reports skips

- **WHEN** `index` is run twice over an unchanged library whose first run saved file
  facts
- **THEN** the second result reports every readable existing file as skipped and reports
  zero indexed and zero updated files

#### Scenario: A changed file is not reported as skipped

- **WHEN** an EPUB’s saved fingerprint or content hash is found to differ from its
  current one
- **THEN** the index result reports it as updated after a successful write, not as
  skipped

#### Scenario: A failed file is distinct from a skipped file

- **WHEN** the index command cannot read or extract metadata from one EPUB, cannot store
  it, or finds that it changed while being read
- **THEN** that file is counted as failed and is not included in the skipped count

#### Scenario: A file without a content hash is never skipped

- **WHEN** an EPUB’s metadata can be extracted and stored but neither its fingerprint
  nor its content hash can be computed
- **THEN** it is reported as indexed or updated rather than failed, and every later run
  refreshes it rather than reporting it as skipped

#### Scenario: Moves and copies are predicted exactly

- **WHEN** `index` is run with the dry-run option over a library in which some files have
  moved and others are new copies of known books
- **THEN** both are reported as updated, and all counts equal those of the equivalent real
  run

### Requirement: The CLI provides read-only SQLite inspection commands

The CLI SHALL provide an `sql` command group with a `--database/-d` option that defaults
to the same database path used by the other database commands.
The option SHALL be accepted either before the SQL subcommand or on the subcommand
itself; a subcommand-level value SHALL take precedence.
The group SHALL expose read-only sqlite-utils-compatible commands for `query`, `tables`,
`views`, `schema`, `rows`, `indexes`, `triggers`, `dump`, `search`, and
`analyze-tables`. It SHALL support the shared output options `--nl`, `--arrays`,
`--csv`, `--tsv`, `--no-headers`, `-t/--table`, `--fmt`, and `--json-cols`, plus
`--load-extension` where sqlite-utils supports it.
`search` SHALL provide sqlite-utils' full-text search options for the selected table.
`analyze-tables` SHALL provide its read-only analysis options but SHALL NOT expose
sqlite-utils' `--save` option.

The group SHALL NOT expose sqlite-utils' `memory` or `plugins` commands: `memory` works
on a separate in-memory import database, and `plugins` reports installed environment
extensions rather than inspecting the selected library database.

#### Scenario: SQL inspection uses the default database

- **WHEN** `ebdx sql tables` is run without `--database` after a library has been
  indexed
- **THEN** it lists the tables in ebdx’s default database, including `books` and
  `books_fts`

#### Scenario: SQL inspection uses an explicit database

- **WHEN** `ebdx sql schema --database library.db` is run
- **THEN** it reads `library.db` and does not read or create the default database

#### Scenario: Query output supports sqlite-utils formats

- **WHEN** `ebdx sql query --csv --database library.db "select title from books"` is run
- **THEN** stdout is valid CSV produced from the query result

#### Scenario: SQL search uses the selected table’s FTS index

- **WHEN** `ebdx sql search books dune` is run against an indexed library
- **THEN** it returns matching book rows using sqlite-utils output formatting

#### Scenario: SQL search can quote a raw term

- **WHEN** `ebdx sql search --quote books "science fiction"` is run
- **THEN** the search term is passed through sqlite-utils' FTS quoting rules

#### Scenario: Table analysis does not save results

- **WHEN** `ebdx sql analyze-tables books` is run
- **THEN** it reports column analysis and the database has no `_analyze_tables` table

#### Scenario: Excluded commands are absent

- **WHEN** `ebdx sql --help` is run
- **THEN** `memory` and `plugins` are not listed as subcommands

### Requirement: SQL inspection is read-only

Every `ebdx sql` command SHALL open the selected database read-only and SHALL refuse any
SQL write. A failed write SHALL leave the selected database unchanged.
The protection SHALL also cover a query that attaches another database and then attempts
to write to it.

#### Scenario: A write query is refused

- **WHEN** `ebdx sql query --database library.db "delete from books"` is run
- **THEN** it exits non-zero, reports the SQLite write failure, and the rows in `books`
  are unchanged

#### Scenario: An attached write is refused

- **WHEN** a query attaches another database and then attempts to write to it
- **THEN** it exits non-zero and neither database is modified

### Requirement: SQL inspection does not create or traceback on bad paths

The `sql` group SHALL not create a database file when the selected path does not exist.
It SHALL report the missing path and direct the user to `ebdx index <directory>`. A path
that exists but is not a usable SQLite database SHALL be reported through the CLI’s
normal unusable-database error without a traceback.

#### Scenario: Missing database

- **WHEN** `ebdx sql tables --database missing.db` is run
- **THEN** it exits non-zero, says no database was found, suggests `ebdx index`, and
  leaves `missing.db` absent

#### Scenario: Non-SQLite file

- **WHEN** `ebdx sql schema --database not-a-database.db` is run against a non-SQLite
  file
- **THEN** it exits non-zero with a friendly unusable-database message and no traceback

### Requirement: Commands support structured output

The CLI SHALL accept a global `--format` option with values `table`, `json`, `jsonl`,
and `csv`, defaulting to `table`. Discovery, search, indexing summaries, schema, about,
and version SHALL support these formats.
Structured stdout SHALL contain only the payload, with complete field values.
Diagnostics and dry-run explanations SHALL go to stderr.
Errors SHALL exit non-zero, except that `schema` in table format reports a missing
database as an informational message and exits successfully.

#### Scenario: Schema without a database in structured formats

- **WHEN** `schema` is run with a structured format and no database exists at the
  resolved path
- **THEN** it exits non-zero, because there is no payload to emit

#### Scenario: Structured output round-trips

- **WHEN** records contain commas, quotes, newlines, long paths, or null values
- **THEN** the complete stdout parses in the selected format without lost text and JSON
  preserves nulls and numeric values

#### Scenario: Empty structured listings

- **WHEN** a listing has no records
- **THEN** JSON emits an empty array, JSONL emits no records, CSV emits only its header,
  and the command exits successfully

#### Scenario: Spreadsheet-oriented CSV exports

- **WHEN** a caller selects `--format csv`, with or without explicit `--safe-csv`
- **THEN** formula-like string cells beginning with `=`, `+`, `-`, or `@`, including
  after leading whitespace, and strings beginning with tab, carriage return, or newline
  are prefixed with an apostrophe
- **AND** numeric values and nulls retain their usual serialization
- **AND** `--format csv --no-safe-csv` preserves original string values

#### Scenario: Dry-run output remains parseable

- **WHEN** a supported command runs with a structured format and `--dry-run`
- **THEN** stdout contains only its records, planning explanations go to stderr, and no
  durable state changes

#### Scenario: Human output remains compatible

- **WHEN** the format is table and no listing is truncated
- **THEN** existing human output is preserved

#### Scenario: SQL retains native formats

- **WHEN** `sql` is invoked with a non-table global format
- **THEN** a usage error directs the caller to SQL’s native format options

### Requirement: Listings share a limit policy

Discovery and search SHALL accept `--limit/-l`, defaulting to 20, with zero meaning
unlimited and negative values rejected.
The limit SHALL apply equally to every output format.
Truncated human listings SHALL report displayed and total counts; structured listings
SHALL report truncation on stderr.

#### Scenario: A negative limit is rejected

- **WHEN** a caller supplies a negative listing limit
- **THEN** the command exits with a usage error before scanning or opening a database

#### Scenario: Structured exports respect the limit

- **WHEN** more than 20 records exist and no explicit limit is supplied
- **THEN** structured output contains 20 records and stderr reports the total

### Requirement: Index options control verification and parallelism

The `index` command SHALL accept `--full`, which reads and hashes the whole of every file, and `--jobs/-j N`,
which sets how many files are read at once and rejects values below one. Without
`--jobs`, it SHALL read several files at once only when the library's disk is known to be
solid state. Both options SHALL apply equally to a dry run.

#### Scenario: Unidentified or spinning disk

- **WHEN** `index` runs without `--jobs` on a disk that spins or cannot be identified
- **THEN** files are read one at a time

#### Scenario: Solid-state disk

- **WHEN** `index` runs without `--jobs` on a disk reported as solid state
- **THEN** up to four files, and no more than the available CPUs, are read at once

### Requirement: Usage errors point at the option separator

An argument beginning with a dash is read as an option, so text a user meant as a value is
claimed before the command sees it. This holds for one dash and for two: a short option may
absorb the rest of the token as its value, and a two-dash token is read as a long option.
When argument parsing rejects a command line carrying such a token, the error SHALL explain
that text beginning with a dash is separated from options with `--`. A command line that was
parsed and then refused for another reason SHALL NOT carry that explanation.

#### Scenario: A dashed argument is rejected

- **WHEN** a command line containing an argument that begins with a dash -- one dash or two,
  the `--` separator itself excepted -- is rejected by argument parsing
- **THEN** the error explains that `--` separates text from options, and the exit status is
  non-zero

#### Scenario: A separated argument is read as text

- **WHEN** an argument beginning with a dash, one dash or two, is given after `--`
- **THEN** it is used as the command's argument rather than read as an option

### Requirement: Index results report missing and returned files

The `index` command SHALL report how many locations the run marked as missing and how many it
cleared, in table output and as `missing` and `restored` in structured output. Neither SHALL be
part of the total of files found, and a file that has returned SHALL also be counted as any other
file found is. If the marks cannot be stored, the command SHALL report an error and zero for both.

#### Scenario: A deleted file is reported once

- **WHEN** one file of an indexed library is deleted and the library is indexed twice
- **THEN** the first result reports one missing file and the second reports none

#### Scenario: A returned file is reported

- **WHEN** a missing file is put back unchanged and its library is indexed
- **THEN** the result reports one restored file, which is also counted as found and skipped

#### Scenario: A dry run predicts both counts

- **WHEN** `index` is run with the dry-run option over a library from which some files have
  disappeared and to which others have returned
- **THEN** all counts equal those of the equivalent real run, and no mark is changed

#### Scenario: An earlier layout is searched in a dry run

- **WHEN** `search` is run with the dry-run option against a database that lacks only the
  field for missing files
- **THEN** its results are shown, with none marked as missing
