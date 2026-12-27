## MODIFIED Requirements

### Requirement: Metadata extraction reports failure rather than raising

Extraction SHALL return the available metadata for a readable EPUB, and SHALL signal failure without propagating an exception when a file is missing, unreadable, or not a valid EPUB.

#### Scenario: Valid EPUB yields metadata

- **WHEN** metadata is extracted from a well-formed EPUB
- **THEN** the title, authors, publisher, language, subject tags, and description recorded in the file are returned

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

## ADDED Requirements

### Requirement: Every author is extracted with its role

Extraction SHALL return every creator recorded in the EPUB, in document order, with the
role the EPUB assigns to it in either its EPUB 2 or EPUB 3 form. A creator without a role
SHALL be returned with an empty one. A blank creator, or one that repeats both the name and
the role of an earlier one, SHALL be omitted. A creator entry SHALL NOT be split into
several names.

#### Scenario: Several authors

- **WHEN** an EPUB records an author and an illustrator
- **THEN** both are returned in document order with their roles

#### Scenario: A blank creator comes first

- **WHEN** an EPUB's first creator is blank and its second is not
- **THEN** the second is returned as the first author

### Requirement: Descriptions are extracted as plain text

Extraction SHALL return the EPUB's first non-blank description with HTML markup removed,
entities decoded, and whitespace collapsed. Text in angle brackets that is not HTML SHALL
be kept in a description that contains no HTML.

#### Scenario: An HTML description

- **WHEN** a description contains HTML, whether escaped once or twice
- **THEN** its text is returned without tags or entities, and with words in separate
  paragraphs still separated

#### Scenario: A description mentioning code

- **WHEN** a plain-text description contains `std::vector<int>`
- **THEN** it is returned unchanged
