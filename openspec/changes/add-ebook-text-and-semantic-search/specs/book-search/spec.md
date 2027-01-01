# Spec Delta

## ADDED Requirements

### Requirement: Search offers text, semantic, and hybrid retrieval
Search SHALL support text-only, semantic-only, and hybrid retrieval. Text-only search SHALL match indexed metadata and passage text. Semantic-only search SHALL match passage meaning using the database's active embedding profile. Hybrid search SHALL be the default and SHALL combine metadata, passage text, and available semantic matches.

#### Scenario: Text search matches passage text
- **WHEN** a query matches words found in an indexed passage but not in book metadata
- **THEN** text-only search returns the matching passage

#### Scenario: Semantic search matches meaning
- **WHEN** a query describes the meaning of an indexed passage without matching its words
- **THEN** semantic-only search returns that passage

#### Scenario: Hybrid search is the default
- **WHEN** a query is issued without selecting a retrieval mode
- **THEN** search combines metadata, passage text, and available semantic matches

#### Scenario: Hybrid search works with incomplete embeddings
- **WHEN** some indexed passages do not yet have embeddings or semantic inference is unavailable
- **THEN** hybrid search still returns metadata and lexical passage matches

### Requirement: Passage results identify their source and matching text
Each passage result SHALL identify its book and include the matching passage text, chapter title when available, and a path to an EPUB location. Search SHALL return each matching passage as its own result, even when several results belong to the same book. Human-readable output MAY group results by book.

#### Scenario: A passage result has chapter context
- **WHEN** search returns a passage from a chapter with a title
- **THEN** the result includes the book, chapter title, matching text, and an EPUB location

#### Scenario: A passage has no chapter title
- **WHEN** search returns a passage whose source document has no chapter title
- **THEN** the result includes the book and matching text with its best available source label

#### Scenario: Several passages from one book match
- **WHEN** more than one passage from a book matches a query
- **THEN** each matching passage is returned as a separate result and may be grouped under that book in human-readable output

#### Scenario: Structured passage records preserve context
- **WHEN** a passage result is emitted as JSON or CSV
- **THEN** its structured record includes the book identity, passage identity, chapter context, excerpt, and EPUB path

### Requirement: Search mode errors are actionable
Text-only search SHALL remain available without embeddings. Semantic-only search SHALL report an actionable error when no active embedding profile or completed embeddings are available. Hybrid search SHALL continue with available metadata and lexical passage indexes when semantic search cannot run.

#### Scenario: Semantic-only search has no active profile
- **WHEN** semantic-only search is requested for a database with no active embedding profile
- **THEN** it reports that semantic indexing is unavailable and explains how to configure and run it

#### Scenario: Text-only search needs no model
- **WHEN** text-only search is run with no embedding model configured
- **THEN** metadata and passage results are returned without trying to load a model
