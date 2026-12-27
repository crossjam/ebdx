## MODIFIED Requirements

### Requirement: Index results identify unchanged files that were skipped

The `index` command SHALL report the number of discovered files that were skipped
because their contents were found to be unchanged: either their size and modification
time matched the saved facts, or their fingerprint or content hash did.
The result SHALL continue to distinguish newly indexed files, updated files, and
failures from skipped files. A file SHALL be reported as newly indexed only if neither its
path nor its contents were known, and a file found at a new path with known contents SHALL
be reported as updated.

#### Scenario: An unchanged second run reports skips

- **WHEN** `index` is run twice over an unchanged library whose first run saved file
  facts
- **THEN** the second result reports every readable existing file as skipped and reports
  zero indexed and zero updated files

#### Scenario: A changed file is not reported as skipped

- **WHEN** an EPUB’s saved fingerprint or content hash is found to differ from its
  current one
- **THEN** the index result reports it as updated after a successful write, not as
  skipped

#### Scenario: A failed file is distinct from a skipped file

- **WHEN** the index command cannot read or extract metadata from one EPUB, cannot store
  it, or finds that it changed while being read
- **THEN** that file is counted as failed and is not included in the skipped count

#### Scenario: A file without a content hash is never skipped

- **WHEN** an EPUB’s metadata can be extracted and stored but neither its fingerprint
  nor its content hash can be computed
- **THEN** it is reported as indexed or updated rather than failed, and every later run
  refreshes it rather than reporting it as skipped

#### Scenario: Moves and copies are predicted exactly

- **WHEN** `index` is run with the dry-run option over a library in which some files have
  moved and others are new copies of known books
- **THEN** both are reported as updated, and all counts equal those of the equivalent real
  run
