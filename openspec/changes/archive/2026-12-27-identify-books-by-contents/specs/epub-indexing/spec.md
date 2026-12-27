## MODIFIED Requirements

### Requirement: Indexing is idempotent over a library

The `index` command SHALL walk the given root, resolve each EPUB path, and compare the
file with the facts saved for that path. Such a record is comparable only if its saved size and
modification time are non-null and it has a saved fingerprint or SHA-256 content hash.

- If the size and modification time both match a comparable record, the file SHALL be
  skipped without being opened, unless full verification was requested.
- Otherwise the file's fingerprint SHALL be computed from its zip central directory and
  length, without reading the rest of the file. Full verification SHALL also compute its
  SHA-256 content hash.
- If the contents match a comparable record, metadata extraction SHALL be skipped and
  any changed facts SHALL be saved. Content hashes SHALL decide when both are known;
  otherwise fingerprints SHALL.
- Otherwise, if the file's fingerprint is that of a stored book and its path is not yet a
  location of that book, the path SHALL become one, and metadata extraction SHALL be skipped
  if the book's metadata is current.
- Otherwise metadata SHALL be extracted and stored in the book that has the file's
  fingerprint. If there is none, it SHALL be stored in the file's existing book if the path is
  that book's only location, and in a new book if not.

A record SHALL note which version of the extracted metadata it holds. If that version is
older than the one the tool now extracts, the file's metadata SHALL be extracted and stored
whatever its saved facts say. If the file's size and modification time are unchanged, no
new content hash was computed, and no saved fingerprint differs from the current one, a
saved content hash SHALL be kept. Only files beneath the given root
are read, so records for books elsewhere keep their older metadata until their own root is
indexed.

Full verification SHALL NOT treat a file as unchanged if its content hash could not be
computed.

Before storing anything read from a file, indexing SHALL confirm that the file's size,
modification time, and identity on disk are unchanged since before it was read. Running
again over an unchanged library SHALL leave the number of stored books unchanged.

A completed run SHALL remove any book that no longer has a location.

#### Scenario: First run populates the library

- **WHEN** `index` is run against a directory of readable EPUBs
- **THEN** one book record exists for each different EPUB, and every file is a location of its
  book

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
- **THEN** the file is refreshed rather than skipped, and keeps its existing record if that
  record has no other location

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

#### Scenario: Unchanged books gain newly supported metadata once

- **WHEN** a library indexed by an earlier version is indexed after an upgrade that adds
  extracted metadata
- **THEN** every readable book beneath the given root is reported as updated and holds the
  new metadata, and the next run over that root skips it without opening it

#### Scenario: A refresh with full verification saves the new hash

- **WHEN** a book due for a refresh has changed without its size or modification time
  changing, and full verification is requested
- **THEN** its record holds the content hash computed by that run

#### Scenario: An interrupted refresh resumes

- **WHEN** a run that is refreshing metadata is interrupted and `index` is run again
- **THEN** books already refreshed are skipped and only the remaining ones are read

#### Scenario: A book that cannot be read keeps its record

- **WHEN** a book due for a refresh cannot be read
- **THEN** it is counted as failed, its existing record is unchanged, and the next run tries
  it again

#### Scenario: Two files swap names

- **WHEN** two indexed EPUBs exchange paths and `index` is run again
- **THEN** both books keep their identifiers and metadata, each with its new path as its
  location

#### Scenario: A file is replaced by a copy of another book

- **WHEN** the only file of a book is overwritten with the contents of another stored book
- **THEN** the path becomes a location of that other book, and the book that has no location
  left is removed when the run completes

### Requirement: One bad file does not stop the run

Indexing SHALL continue past any EPUB it cannot stat, read, hash, or store, and SHALL
report per-run counts of files found, newly indexed, updated, skipped, and failed. A file
is newly indexed only if neither its path nor its contents were known. A file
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

## ADDED Requirements

### Requirement: Moved files keep their book

When the contents of a stored book are found at a new path, indexing SHALL add that path to
the book, and SHALL remove those of the book's other locations at which no file exists. It
SHALL NOT remove a location that exists or that cannot be examined. If exactly one location
is removed, its saved content hash SHALL be kept for the new one unless the run computed one.

#### Scenario: A library is moved

- **WHEN** an indexed library is moved to another directory and indexed there, whether or not
  the database was moved too
- **THEN** the number of books and their identifiers are unchanged, every file is reported as
  updated, each book's locations are its new paths, and the next run skips every file

#### Scenario: A file is renamed

- **WHEN** one indexed file is renamed and its library is indexed again
- **THEN** no book is added, and its book's location is the new path

#### Scenario: A copy is added

- **WHEN** an indexed file is copied to a second path and the library is indexed again
- **THEN** no book is added, the copy is reported as updated, and the book has both locations

#### Scenario: A location cannot be examined

- **WHEN** a book is found at a new path and an error other than the file's absence prevents
  checking its old one
- **THEN** both locations are kept

#### Scenario: A moved file was damaged

- **WHEN** a book whose content hash was saved is moved, its data is damaged without changing
  its zip directory, and it is indexed at its new path and then again with full verification
- **THEN** the full run detects the change
