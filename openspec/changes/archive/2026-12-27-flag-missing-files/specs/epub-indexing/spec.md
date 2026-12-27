## ADDED Requirements

### Requirement: Missing files are marked, not forgotten

A completed index run SHALL mark as missing every recorded location beneath the given root,
after resolving it, at which no file exists. It SHALL NOT mark a location outside that root, one
at which something exists, or one that cannot be examined. It SHALL NOT remove a location or a
book because its file is missing; the removal of old locations when a book is found at a new path
is unchanged. A location that is already marked SHALL keep the time it was first found missing.

A completed run SHALL clear the mark of every location at which it finds a file, whether or not
the file can be read. A run that is interrupted MAY leave marks as they were.

#### Scenario: A file is deleted

- **WHEN** one file of an indexed library is deleted and the library is indexed again
- **THEN** its book and location are kept, the location is marked as missing, and every other
  record is unchanged

#### Scenario: A file returns

- **WHEN** a file whose location is marked as missing is put back unchanged and its library is
  indexed again
- **THEN** the mark is cleared without opening the file, and no book is added

#### Scenario: A file returns with other contents

- **WHEN** a different EPUB is found at a location marked as missing
- **THEN** it is stored as any changed file is, and the mark is cleared

#### Scenario: An unreadable file is not missing

- **WHEN** a location marked as missing holds a file again, but the file cannot be read
- **THEN** the file is counted as failed and the mark is cleared

#### Scenario: Another directory is not affected

- **WHEN** the database holds files from two directories, a file is deleted from each, and only
  the first directory is indexed
- **THEN** only the file from the first directory is marked, even if the name of the second
  begins with that of the first

#### Scenario: An unrelated run does not clear marks

- **WHEN** a location outside the given root is marked as missing
- **THEN** its mark is unchanged after the run

#### Scenario: The directory has become empty

- **WHEN** an indexed directory still exists but holds no files, and it is indexed again
- **THEN** every location beneath it is marked, none is counted as failed, and no book or
  location is removed

#### Scenario: A location cannot be examined

- **WHEN** a recorded file is not found in the walk and an error other than its absence prevents
  checking its path
- **THEN** its location is not marked

#### Scenario: A file has moved

- **WHEN** a file is moved within its library and the library is indexed again
- **THEN** its old location is replaced by the new one, and nothing is marked as missing

#### Scenario: One of several copies is deleted

- **WHEN** a book has two locations, the file at one is deleted, and the library is indexed again
- **THEN** that location is marked and the other is not

#### Scenario: The time of the first discovery is kept

- **WHEN** a library is indexed twice after one of its files is deleted
- **THEN** the time recorded by the first of those runs is unchanged after the second

#### Scenario: An interrupted run marks nothing

- **WHEN** a run is interrupted before it has read every file
- **THEN** no location is marked as missing by that run

#### Scenario: An unchanged library is not written to

- **WHEN** no file has disappeared or returned and every file is unchanged
- **THEN** the run writes nothing to the database
