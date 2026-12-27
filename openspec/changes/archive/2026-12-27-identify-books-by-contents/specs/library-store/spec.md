## MODIFIED Requirements

### Requirement: Book records retain file facts from successful index writes

The store SHALL retain nullable `file_size`, `file_mtime`, `content_hash`, and
`fingerprint` fields with every location of a book, and a nullable `indexed_at` with every
book record. `file_size` SHALL be the file size in bytes,
`file_mtime` and `indexed_at` SHALL be ISO-8601 UTC timestamps, and `content_hash` SHALL
be a lowercase hexadecimal SHA-256 digest of the file when full verification computed
one. It SHALL be kept while the file's fingerprint is unchanged and cleared when a
changed file is stored without a new digest. `fingerprint` SHALL identify the file's zip
central directory and length. `indexed_at` SHALL identify
the successful write that recorded the metadata, not a later scan that
skipped the file or recorded another location.

The store SHALL write `indexed_at` explicitly in application code. It SHALL NOT rely on
a SQLite `ALTER TABLE ... ADD COLUMN` default expression for that value.

#### Scenario: A newly indexed book records its file facts

- **WHEN** a readable EPUB is indexed successfully
- **THEN** its location holds its size, UTC modification time, and fingerprint, and its book
  record the UTC time of that write

#### Scenario: A changed book refreshes its facts and write time

- **WHEN** a stored EPUB that is its book's only location has changed and is indexed
  successfully again
- **THEN** its existing record is updated with the newly observed file facts and a later
  `indexed_at` value, without creating another book record

#### Scenario: A skipped book retains its write time

- **WHEN** a scan determines that a stored EPUB is unchanged and skips it
- **THEN** its `indexed_at` value is unchanged

#### Scenario: A hash is unavailable

- **WHEN** metadata and other file facts can be saved but computing the content hash is
  not available
- **THEN** the location may retain `NULL` for `content_hash` without inventing a digest

#### Scenario: A changed book loses its old hash

- **WHEN** a book with a saved content hash changes and is indexed without full
  verification
- **THEN** its location's `content_hash` is `NULL`

#### Scenario: Copies keep their own facts

- **WHEN** two copies of a book have different modification times
- **THEN** each location holds its own

### Requirement: The scanner can retrieve saved file facts by path

The scanner SHALL read the saved size, modification time, content hash, and
fingerprint of every location in one query, keyed by absolute path, without modifying any row. The result
SHALL distinguish an unknown path from one whose file-fact fields are unknown.

#### Scenario: Saved facts are returned for a known path

- **WHEN** the saved facts are read and a file's facts were saved
- **THEN** its absolute path maps to the stored size, modification time, content
  hash, and fingerprint, and the record is unchanged

#### Scenario: An unindexed path has no saved facts

- **WHEN** the saved facts are read and a path is not a location of any book
- **THEN** that path is absent from the result, while a legacy record is present with
  `NULL` facts

### Requirement: Earlier layouts are migrated in place

When the store opens a database recorded at an earlier schema version that it knows how to
migrate from, it SHALL bring the database to the current version by applying, in order, each
migration step between the recorded version and the current one. Migration SHALL keep every
stored book and author record, with its identifier and field values unchanged, except that
records of identical files SHALL be merged as described under "Records of identical files are
merged on upgrade". A field that a
step adds SHALL hold a value derived from data the store already has, or otherwise the empty value
that extraction would give a book lacking that metadata, until the book is next indexed. A
field that a step moves to another table SHALL keep its value there.

Each step SHALL be atomic: its changes and the advance of the recorded version to that
step's target SHALL take effect together or not at all. A step that fails SHALL leave the
database at the last version whose step completed, with that version's records intact. A
later open SHALL resume from there.

#### Scenario: Rows and identifiers survive a migration

- **WHEN** a database holding books at an earlier, migratable version is opened, and no two
  of them have the same fingerprint
- **THEN** the recorded version is the current one, every previously stored book and author
  is present with the same identifier and field values, and no book record was added or
  removed

#### Scenario: Several steps apply in order

- **WHEN** a database recorded two or more versions behind the current one is opened
- **THEN** every intervening step is applied in version order and the recorded version is
  the current one

#### Scenario: Concurrent openers do not repeat a committed step

- **WHEN** two openers observe the same earlier version and the second waits for the first
  to finish a migration step
- **THEN** the second re-reads the version under the write lock and skips that already
  committed step

#### Scenario: Fresh databases include migration-owned schema objects

- **WHEN** a new database is created while migrations define additional managed tables or
  indexes
- **THEN** the core current schema and every migration-owned schema object are present at the
  current recorded version

#### Scenario: A partial migratable database receives pending schema changes

- **WHEN** a database at a migratable version has no `books` table but contains other managed
  data and is opened
- **THEN** missing core tables are created in the layout expected at its recorded version,
  pending migrations are applied in order, and the database reaches the current version

#### Scenario: Search works after a migration

- **WHEN** a database is migrated on open and a search is run that matched a book before the
  migration
- **THEN** the search returns that book, including after a step that rebuilds the full-text
  index

#### Scenario: An interrupted full-text rebuild is retried

- **WHEN** a migration commits after dropping the full-text index and the process is
  interrupted while the index is being recreated and refilled
- **THEN** the incomplete repair is rolled back, the index remains detectably absent or
  broken, and a later open recreates and refills it before returning

#### Scenario: Added fields are empty until re-indexed

- **WHEN** a migration adds a field to book records and the library is then indexed
- **THEN** a field that cannot be derived from stored data is empty for every book
  immediately after the migration, and holds the
  extracted value for each book the index run wrote

#### Scenario: A failing step leaves the last good version

- **WHEN** a migration step fails partway through
- **THEN** the open reports an error, the recorded version is the version the step started
  from, no change made by that step remains, and every record present before the step is
  still present

#### Scenario: An interrupted upgrade resumes

- **WHEN** a database left at an intermediate version by an earlier failed upgrade is opened
  again
- **THEN** the remaining steps are applied from that version and the recorded version is the
  current one

### Requirement: File facts can be refreshed without rewriting a book

The store SHALL be able to replace the saved size, modification time, content
hash, and fingerprint of one of a book's locations while leaving the book's metadata and
`indexed_at` unchanged.

#### Scenario: A touched file

- **WHEN** a stored EPUB's modification time has changed but its contents have not
- **THEN** its location holds the new modification time and its book is unchanged

### Requirement: Incompatible existing databases are rebuilt, not silently misread

The store SHALL record a schema version in the database file. When it opens a database whose schema predates path-keyed book identity, it SHALL rebuild the schema from scratch rather than operate against the older layout. A database at an earlier version that postdates path-keyed identity SHALL be migrated in place rather than rebuilt. A database recorded at a version newer than the store knows SHALL be left untouched.

#### Scenario: Pre-path database is rebuilt

- **WHEN** a database written by an earlier version, whose book records have no path, is opened
- **THEN** the schema is recreated at the current version and the tool proceeds without error

#### Scenario: Current database is left intact

- **WHEN** a database already at the current schema version is opened
- **THEN** no table is dropped and all existing records remain

#### Scenario: A migratable database is not rebuilt

- **WHEN** a database at an earlier version that postdates path-keyed identity is opened
- **THEN** it is migrated in place and none of its book or author records is discarded, except
  that records of identical files are merged as described under "Records of identical files
  are merged on upgrade"

#### Scenario: A newer database is left alone

- **WHEN** a database recorded at a version newer than the store knows is opened
- **THEN** no table is dropped, created, or altered and the recorded version is unchanged

### Requirement: File facts migrate without discarding history

When upgrading a database written before file facts existed, the store SHALL migrate it
in place using the established atomic migration mechanism. The migration SHALL add
nullable columns without a non-constant SQLite default; existing values in every
pre-existing book and author record SHALL be retained. Such a database holds no
fingerprints, so the upgrade SHALL NOT merge any of its records.

#### Scenario: A legacy database opens successfully

- **WHEN** a database written before file facts existed is opened
- **THEN** it reaches the current schema version with all pre-existing book and author
  rows intact, each book has its path as its only location, and the new file-fact fields
  are `NULL`

#### Scenario: Legacy timestamp history remains unknown

- **WHEN** a book row existed before `indexed_at` was introduced
- **THEN** its `indexed_at` is `NULL` until that book is successfully written by a later
  index run

## ADDED Requirements

### Requirement: A book is identified by its contents

The store SHALL hold one book record for all files that share a fingerprint, and SHALL
record the absolute path of each of those files as a location of that book. A path SHALL be
a location of at most one book. A file without a fingerprint SHALL have a book record of its
own. The store SHALL reject a book with no path.

#### Scenario: Path is recorded

- **WHEN** a book is saved from an EPUB at a given absolute path
- **THEN** that absolute path is one of the book's locations

#### Scenario: Saving the same path twice updates in place

- **WHEN** a book is saved for a path that is the only location of a stored book
- **THEN** the existing record is updated with the new metadata, its identifier is unchanged, and the total number of book records does not increase

#### Scenario: Identical files are one book

- **WHEN** two byte-identical EPUBs at different paths are saved
- **THEN** the store holds one book record with both paths as locations

#### Scenario: Different files are distinct books

- **WHEN** two EPUBs with different contents carry identical title and author metadata
- **THEN** the store holds two separate book records

#### Scenario: One of several copies changes

- **WHEN** a file is saved with new contents and its book has another location
- **THEN** the file becomes a location of a book with its new contents, and the earlier book
  keeps its metadata and its other location

#### Scenario: A book without a path is rejected

- **WHEN** a caller attempts to save a book with an empty or absent path
- **THEN** the store raises an error and writes no record

### Requirement: Records of identical files are merged on upgrade

Upgrading a database that identifies books by path SHALL merge the records that share a
fingerprint into one, without reading any EPUB. The record with the newest metadata version
SHALL be kept, or the one with the lowest identifier among equals, and the path and file
facts of every merged record SHALL become a location of it. Records without a fingerprint
SHALL NOT be merged.

#### Scenario: Duplicates are merged

- **WHEN** a database holds three records with one fingerprint and is upgraded
- **THEN** one record remains, it has three locations, each with the facts it had, and a
  search that matches the book returns it once

#### Scenario: An upgraded library is still current

- **WHEN** a database whose metadata is current is upgraded and its unchanged library is
  indexed again
- **THEN** every file is skipped without being opened

## REMOVED Requirements

### Requirement: A book is identified by its file path

**Reason**: A path changes when a file is moved, and copies of one file have several.

**Migration**: Replaced by "A book is identified by its contents". Paths are kept as the locations
of each book, and upgrading merges the records of identical files.
