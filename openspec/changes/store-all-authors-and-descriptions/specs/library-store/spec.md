## MODIFIED Requirements

### Requirement: Authors are stored once and reused

The store SHALL keep one author record per distinct author name and SHALL link each book to the record of each of its authors, in order and with the author's
role. Saving a book again SHALL replace its earlier links.

#### Scenario: Repeated author name reuses one record

- **WHEN** several books by the same author name are saved
- **THEN** exactly one author record exists for that name, and each book references it

#### Scenario: Books with unknown authorship are still stored

- **WHEN** a book whose extracted author is empty is saved
- **THEN** the book is stored and searching or listing it does not fail

#### Scenario: A book with several authors

- **WHEN** a book with two authors is saved
- **THEN** it is linked to both author records, in the order given

#### Scenario: A changed author list leaves nothing behind

- **WHEN** a book is saved again with fewer or different authors
- **THEN** it is linked only to the authors given

### Requirement: Full-text index tracks the book records

The store SHALL maintain a full-text index over book title, the names of all its authors, series, tags, and description that reflects the current contents of the book records after every insert, update, and delete.

#### Scenario: New book becomes findable

- **WHEN** a book is saved
- **THEN** a full-text query matching its title returns that book

#### Scenario: Updated book reflects new values

- **WHEN** a book already in the store is saved again with a different title
- **THEN** a full-text query for the new title returns it, and a query for the old title does not

#### Scenario: Deleted book disappears from search

- **WHEN** a book record is deleted
- **THEN** a full-text query matching its former title does not return it

### Requirement: Earlier layouts are migrated in place

When the store opens a database recorded at an earlier schema version that it knows how to
migrate from, it SHALL bring the database to the current version by applying, in order, each
migration step between the recorded version and the current one. Migration SHALL keep every
stored book and author record, with its identifier and field values unchanged. A field that a
step adds SHALL hold a value derived from data the store already has, or otherwise the empty value
that extraction would give a book lacking that metadata, until the book is next indexed.

Each step SHALL be atomic: its changes and the advance of the recorded version to that
step's target SHALL take effect together or not at all. A step that fails SHALL leave the
database at the last version whose step completed, with that version's records intact. A
later open SHALL resume from there.

#### Scenario: Rows and identifiers survive a migration

- **WHEN** a database holding books at an earlier, migratable version is opened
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

### Requirement: Fingerprints are added without losing saved facts

Opening a database from the version before fingerprints SHALL add the nullable field in
place and SHALL keep every saved fact, so that an unchanged book with a saved content
hash can still be recognised as unchanged.

#### Scenario: Unchanged books after the migration

- **WHEN** such a database is migrated and its unchanged library is indexed again
- **THEN** each book is read once if its metadata is out of date, its saved content hash is
  kept, and the next run skips it without opening it

## ADDED Requirements

### Requirement: Existing authors survive the move to several authors

Upgrading a database that stores one author per book SHALL keep that author as the book's
first and only author until the book is next indexed.

#### Scenario: Searching before the refresh

- **WHEN** such a database is upgraded and searched before the library is indexed again
- **THEN** each book is still found by, and shown with, the author it had
