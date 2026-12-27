## ADDED Requirements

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
