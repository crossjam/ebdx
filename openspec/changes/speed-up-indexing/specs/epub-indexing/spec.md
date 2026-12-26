## MODIFIED Requirements

### Requirement: Metadata extraction reports failure rather than raising

Extraction SHALL return the available metadata for a readable EPUB, and SHALL signal failure without propagating an exception when a file is missing, unreadable, or not a valid EPUB.

#### Scenario: Valid EPUB yields metadata

- **WHEN** metadata is extracted from a well-formed EPUB
- **THEN** the title, author, publisher, language, and subject tags recorded in the file are returned

#### Scenario: Missing fields come back empty, not absent

- **WHEN** an EPUB declares only a title
- **THEN** extraction succeeds and the remaining text fields are empty rather than missing

#### Scenario: Corrupt file fails cleanly

- **WHEN** extraction is attempted on a file that is not a valid EPUB
- **THEN** failure is signalled to the caller and no exception escapes

#### Scenario: Damaged contents do not hide the metadata

- **WHEN** an EPUB's package metadata is readable but one of its chapters is missing or
  damaged
- **THEN** extraction returns its metadata

### Requirement: Indexing is idempotent over a library

The `index` command SHALL walk the given root, resolve each EPUB path, and compare the
file with its stored record. A record is comparable only if its saved size, modification
time, and SHA-256 content hash are all non-null.

- If the size and modification time both match a comparable record, the file SHALL be
  skipped without its contents being read, unless full verification was requested.
- Otherwise the file's contents SHALL be hashed. If the hash matches a comparable
  record, metadata extraction SHALL be skipped and any changed size or modification time
  SHALL be saved.
- Otherwise metadata SHALL be extracted and stored against the file's absolute path.

Before storing anything read from a file, indexing SHALL confirm that the file's size,
modification time, and identity on disk are unchanged since before it was read. Running
again over an unchanged library SHALL leave the number of stored books unchanged.

#### Scenario: First run populates the library

- **WHEN** `index` is run against a directory of readable EPUBs
- **THEN** one book record exists per EPUB file

#### Scenario: Second run adds no duplicates

- **WHEN** `index` is run a second time against the same unchanged directory after file
  facts were stored on the first run
- **THEN** none of those files is opened and the number of book
  records is the same as after the first run

#### Scenario: A legacy row is refreshed rather than skipped

- **WHEN** an existing book record is missing any of its saved size, modification
  time, or content hash
- **THEN** indexing its path extracts metadata and records current file facts

#### Scenario: Edited book is refreshed

- **WHEN** an EPUB’s content changes on disk along with its size or modification time, and `index` is
  run again
- **THEN** that file’s existing record is refreshed rather than skipped

#### Scenario: A file that changes during extraction is deferred

- **WHEN** an EPUB’s size, modification time, or identity on disk differs after it was read from
  before
- **THEN** nothing is stored for it, it is counted as failed, and a later run indexes
  the stable file

#### Scenario: Indexed library is searchable from a new process

- **WHEN** `index` completes and `search` is invoked afterwards in a separate process
  against the same database
- **THEN** the indexed books are returned by matching queries

#### Scenario: A touched file is not extracted again

- **WHEN** an EPUB's modification time changes but its contents do not
- **THEN** it is hashed and skipped, its saved modification time is refreshed, and the
  next run skips it without opening it

#### Scenario: Full verification finds a hidden change

- **WHEN** an EPUB's contents change while its size and modification time do not, and
  full verification is requested
- **THEN** the change is detected and its record is refreshed

## ADDED Requirements

### Requirement: Books are stored in batches without losing failure isolation

Indexing SHALL store books in batched transactions, SHALL NOT hold a write transaction
open while reading files, and SHALL count a book as indexed or updated only once its
batch has committed.

#### Scenario: One write fails

- **WHEN** storing one book in a batch fails
- **THEN** it is counted as failed and the other books in the batch are stored

#### Scenario: A whole batch is rolled back

- **WHEN** the database rolls back an entire batch
- **THEN** every book in it is counted as failed and indexing continues

#### Scenario: A run is interrupted

- **WHEN** the user interrupts indexing
- **THEN** the books whose readings had already been processed are stored

### Requirement: Parallel reading does not affect results

Indexing SHALL support reading several files at once. The counts, the stored records,
and the order in which new books are stored SHALL NOT depend on how many.

#### Scenario: Different thread counts agree

- **WHEN** the same library is indexed into new databases with one and with several jobs
- **THEN** both runs report the same counts and store the same books in the same order
