## ADDED Requirements

### Requirement: A location records since when its file has been missing

The store SHALL hold, with every location of a book, a nullable `missing_since` field: `NULL`
while the file is not known to be missing, and otherwise the ISO-8601 UTC time at which an
index run first found it missing. Setting or clearing it SHALL NOT change the book, the
location's file facts, or `indexed_at`.

#### Scenario: A new location is not missing

- **WHEN** a book is saved from a file
- **THEN** the `missing_since` of its location is `NULL`

#### Scenario: Marking leaves everything else alone

- **WHEN** a location is marked as missing and later cleared
- **THEN** its book and file facts are the same as before, and the book is found by the same
  searches throughout

#### Scenario: An upgraded database starts unmarked

- **WHEN** a database from before this field existed is upgraded
- **THEN** every book and location is kept with its values, and every `missing_since` is `NULL`
