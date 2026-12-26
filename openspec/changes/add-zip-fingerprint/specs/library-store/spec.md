## MODIFIED Requirements

### Requirement: Book records retain file facts from successful index writes

The store SHALL retain nullable `file_size`, `file_mtime`, `content_hash`,
`fingerprint`, and `indexed_at` fields with every book record. `file_size` SHALL be the file size in bytes,
`file_mtime` and `indexed_at` SHALL be ISO-8601 UTC timestamps, and `content_hash` SHALL
be a lowercase hexadecimal SHA-256 digest of the file when full verification computed
one. It SHALL be kept while the file's fingerprint is unchanged and cleared when a
changed file is stored without a new digest. `fingerprint` SHALL identify the file's zip
central directory and length. `indexed_at` SHALL identify
the successful write that recorded the metadata and file facts, not a later scan that
skipped the file.

The store SHALL write `indexed_at` explicitly in application code. It SHALL NOT rely on
a SQLite `ALTER TABLE ... ADD COLUMN` default expression for that value.

#### Scenario: A newly indexed book records its file facts

- **WHEN** a readable EPUB is indexed successfully
- **THEN** its book record contains its size, UTC modification time, fingerprint, and
  the UTC time of that write

#### Scenario: A changed book refreshes its facts and write time

- **WHEN** a stored EPUB has changed and is indexed successfully again
- **THEN** its existing record is updated with the newly observed file facts and a later
  `indexed_at` value, without creating another book record

#### Scenario: A skipped book retains its write time

- **WHEN** a scan determines that a stored EPUB is unchanged and skips it
- **THEN** its `indexed_at` value is unchanged

#### Scenario: A hash is unavailable

- **WHEN** metadata and other file facts can be saved but computing the content hash is
  not available
- **THEN** the record may retain `NULL` for `content_hash` without inventing a digest

#### Scenario: A changed book loses its old hash

- **WHEN** a book with a saved content hash changes and is indexed without full
  verification
- **THEN** its `content_hash` is `NULL`

### Requirement: The scanner can retrieve saved file facts by path

The scanner SHALL read the saved size, modification time, content hash, and
fingerprint of every stored book in one query, keyed by absolute path, without modifying any row. The result
SHALL distinguish a missing book record from one whose file-fact fields are unknown.

#### Scenario: Saved facts are returned for a known path

- **WHEN** the saved facts are read and a book's facts were saved
- **THEN** its absolute path maps to the stored size, modification time, content
  hash, and fingerprint, and the record is unchanged

#### Scenario: An unindexed path has no saved facts

- **WHEN** the saved facts are read and a path has no book record
- **THEN** that path is absent from the result, while a legacy record is present with
  `NULL` facts

### Requirement: File facts can be refreshed without rewriting a book

The store SHALL be able to replace a book's saved size, modification time, content
hash, and fingerprint while leaving its metadata and `indexed_at` unchanged.

#### Scenario: A touched file

- **WHEN** a stored EPUB's modification time has changed but its contents have not
- **THEN** its record holds the new modification time and is otherwise unchanged

## ADDED Requirements

### Requirement: Fingerprints are added without losing saved facts

Opening a database from the version before fingerprints SHALL add the nullable field in
place and SHALL keep every saved fact, so that an unchanged book with a saved content
hash is still skipped.

#### Scenario: Unchanged books after the migration

- **WHEN** such a database is migrated and its unchanged library is indexed again
- **THEN** every book with a saved content hash is skipped without being opened, and any
  other book is extracted and stored with its fingerprint
