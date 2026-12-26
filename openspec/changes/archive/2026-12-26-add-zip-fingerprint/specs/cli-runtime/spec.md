## MODIFIED Requirements

### Requirement: Index results identify unchanged files that were skipped

The `index` command SHALL report the number of discovered files that were skipped
because their contents were found to be unchanged: either their size and modification
time matched the saved facts, or their fingerprint or content hash did.
The result SHALL continue to distinguish newly indexed files, updated files, and
failures from skipped files.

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

### Requirement: Index options control verification and parallelism

The `index` command SHALL accept `--full`, which reads and hashes the whole of every file, and `--jobs/-j N`,
which sets how many files are read at once and rejects values below one. Without
`--jobs`, it SHALL read several files at once only when the library's disk is known to be
solid state. Both options SHALL apply equally to a dry run.

#### Scenario: Unidentified or spinning disk

- **WHEN** `index` runs without `--jobs` on a disk that spins or cannot be identified
- **THEN** files are read one at a time

#### Scenario: Solid-state disk

- **WHEN** `index` runs without `--jobs` on a disk reported as solid state
- **THEN** up to four files, and no more than the available CPUs, are read at once
