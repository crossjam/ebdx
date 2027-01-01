# Spec Delta

## ADDED Requirements

### Requirement: Passage records persist with their book and source context
The store SHALL persist each indexed passage with its book, reading order, source document, optional chapter title, and text. Updating a book's extracted passages SHALL remove obsolete passages and leave no duplicate passage records.

#### Scenario: A passage survives reopening
- **WHEN** a passage is stored and the database is closed and reopened
- **THEN** the passage text, book association, order, and source context are retained

#### Scenario: Replacing extracted passage text
- **WHEN** a book's passage extraction is refreshed
- **THEN** its current passage records replace the obsolete records without duplicates

#### Scenario: Passage text is searchable
- **WHEN** passage text is inserted, updated, or removed
- **THEN** the lexical passage index reflects the current stored passage text

### Requirement: The store records the active embedding profile
Each database SHALL persist the resolved settings of its active embedding profile, including model identity and passage chunking settings. The store SHALL associate stored embedding state with that profile and SHALL keep only one profile active in a database at a time.

#### Scenario: The active profile is stored
- **WHEN** a profile is selected for a database
- **THEN** its resolved settings are retained in that database for later indexing and search

#### Scenario: A profile is switched
- **WHEN** a different profile is selected for a database
- **THEN** the database records the new active settings and does not treat embeddings from the previous profile as current

#### Scenario: Separate databases use separate profiles
- **WHEN** two database files select different profiles
- **THEN** each database retains and uses its own active settings independently

### Requirement: Passage embedding progress is durable
The store SHALL retain completed embeddings and distinguish passages that are pending, complete, or failed for the active profile. Updating one batch SHALL leave previously completed batches intact if a later batch fails.

#### Scenario: A completed batch remains after a later failure
- **WHEN** one embedding batch is saved and a subsequent batch fails
- **THEN** the earlier batch remains complete and usable

#### Scenario: A completed embedding is recognized on retry
- **WHEN** embedding generation is rerun for the same active profile
- **THEN** completed passages are not written again and pending or failed passages can be retried

#### Scenario: Passage refresh invalidates its embedding
- **WHEN** a passage's text is replaced or removed
- **THEN** its old embedding is no longer treated as current for semantic search
