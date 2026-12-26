## MODIFIED Requirements

### Requirement: Indexing is idempotent over a library

The `index` command SHALL walk the given root, resolve each EPUB path, and compare the
file with its stored record. A record is comparable only if its saved size and
modification time are non-null and it has a saved fingerprint or SHA-256 content hash.

- If the size and modification time both match a comparable record, the file SHALL be
  skipped without being opened, unless full verification was requested.
- Otherwise the file's fingerprint SHALL be computed from its zip central directory and
  length, without reading the rest of the file. Full verification SHALL also compute its
  SHA-256 content hash.
- If the contents match a comparable record, metadata extraction SHALL be skipped and
  any changed facts SHALL be saved. Content hashes SHALL decide when both are known;
  otherwise fingerprints SHALL.
- Otherwise metadata SHALL be extracted and stored against the file's absolute path.

Full verification SHALL NOT treat a file as unchanged if its content hash could not be
computed.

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

- **WHEN** an existing book record is missing its saved size, its saved modification
  time, or both its fingerprint and its content hash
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
- **THEN** it is skipped after its fingerprint is compared, its saved modification time is refreshed, and the
  next run skips it without opening it

#### Scenario: Full verification finds a hidden change

- **WHEN** an EPUB's contents change while its size and modification time do not, its
  content hash was saved, and full verification is requested
- **THEN** the change is detected and its record is refreshed

#### Scenario: Damage behind an intact zip directory

- **WHEN** a book's data is damaged without changing its zip directory
- **THEN** an ordinary run skips it, and a full run detects the change if a content hash
  was saved, refreshing the record if the metadata can still be read and otherwise
  counting the file as failed and leaving its record unchanged

### Requirement: One bad file does not stop the run

Indexing SHALL continue past any EPUB it cannot stat, read, hash, or store, and SHALL
report per-run counts of files found, newly indexed, updated, skipped, and failed. A file
is counted as failed only when the current run writes nothing for it, even if an earlier
run's row for it is retained; a file written without the facts needed to
compare it is counted as indexed or updated and is ineligible for later skips.

#### Scenario: Unreadable file is counted and skipped

- **WHEN** a directory holds both valid EPUBs and one corrupt or unreadable file, and
  `index` is run
- **THEN** every valid EPUB is indexed or skipped as applicable, the bad file is counted
  as failed, and the command exits successfully

#### Scenario: A file that cannot be hashed is still indexed

- **WHEN** an EPUB's metadata is extracted but neither its fingerprint nor its content
  hash can be computed
- **THEN** it is stored with both `NULL`, counted as indexed or updated, and
  refreshed rather than skipped on every later run

#### Scenario: Counts distinguish new from updated

- **WHEN** `index` is run over a library and is then run again after one EPUB changes
  and one new EPUB is added
- **THEN** the second run reports the new file as indexed, the changed file as updated,
  and every unchanged pre-existing file as skipped

#### Scenario: Empty directory

- **WHEN** `index` is run against a directory containing no EPUBs
- **THEN** it reports zero found and exits successfully
