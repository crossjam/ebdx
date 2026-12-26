## ADDED Requirements

### Requirement: File facts can be refreshed without rewriting a book

The store SHALL be able to replace a book's saved size and modification time while
leaving its metadata, content hash, and `indexed_at` unchanged.

#### Scenario: A touched file

- **WHEN** a stored EPUB's modification time has changed but its contents have not
- **THEN** its record holds the new modification time and is otherwise unchanged
