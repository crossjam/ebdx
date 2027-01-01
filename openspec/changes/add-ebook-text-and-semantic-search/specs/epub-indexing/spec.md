# Spec Delta

## ADDED Requirements

### Requirement: EPUB text is extracted into ordered passages
Indexing SHALL extract readable text from an EPUB's reading order and store it as passages associated with the book. Each passage SHALL retain its order and chapter title when available, and SHALL respect the selected profile's character-based chunk size and overlap.

#### Scenario: Passages follow EPUB reading order
- **WHEN** a readable EPUB with multiple spine documents is indexed
- **THEN** its passages are stored in reading order with chapter titles when available

#### Scenario: Long text is split into bounded passages
- **WHEN** a chapter contains more text than the selected chunk size
- **THEN** it is split into passages at readable text boundaries, with the configured character overlap

#### Scenario: Short chapters remain searchable
- **WHEN** a chapter's readable text is shorter than the selected chunk size
- **THEN** its text is stored as a passage associated with that chapter

### Requirement: Passage text remains current and idempotent
Indexing SHALL create or refresh passage text when an EPUB changes, when passage extraction logic changes, or when the selected profile's chunking settings change. Re-indexing unchanged files with unchanged extraction and chunking settings SHALL not add duplicate passages.

#### Scenario: An indexed EPUB changes
- **WHEN** an EPUB's contents change and it is indexed again
- **THEN** its old passages are replaced by passages extracted from the current contents

#### Scenario: Passage extraction is upgraded
- **WHEN** an indexed EPUB is scanned after passage extraction logic changes
- **THEN** its passages are refreshed even if the EPUB file facts are unchanged

#### Scenario: A metadata-only database is indexed
- **WHEN** a database contains metadata for an unchanged EPUB but no passage text
- **THEN** indexing reads the EPUB and creates its passages

#### Scenario: An unchanged EPUB is indexed again
- **WHEN** an EPUB has current passages and its file and chunking settings are unchanged
- **THEN** indexing leaves its passages unchanged and creates no duplicates

### Requirement: Passage indexing does not depend on embedding inference
The normal EPUB indexing operation SHALL extract and lexically index passage text without requiring an embedding model or model API to be available. It SHALL NOT attempt semantic embedding generation as part of passage extraction.

#### Scenario: No embedding profile is configured
- **WHEN** an EPUB is indexed without an embedding profile
- **THEN** its metadata and passage text are indexed for lexical search

#### Scenario: The local embedding service is unavailable
- **WHEN** an EPUB is indexed while the selected local embedding service is unavailable
- **THEN** metadata and passage text are still indexed successfully
