# Tasks

## 1. Passage extraction and persistence

- [x] 1.1 Add ordered EPUB content extraction with chapter title and source locator, and verify indexed passages follow the EPUB spine order.
- [x] 1.2 Add character-based paragraph-aware chunking with configurable size and overlap, and verify passage lengths and overlap for normal and oversized paragraphs.
- [x] 1.3 Add the atomic database migration for passages, passage FTS5, profile state, and durable embedding rows, and verify schema inspection shows the new objects while existing book rows remain present.
- [x] 1.4 Integrate passage extraction into normal indexing with a text-version marker, and verify an unchanged metadata-only database gains passages while a second unchanged run adds none.

## 2. Profile configuration

- [x] 2.1 Add app-directory TOML profile loading and validation for model ID, chunking, batch size, and optional query/passage prefixes, and verify an invalid profile reports its field and source location.
- [x] 2.2 Add profile selection to indexing and persist a resolved active-profile snapshot per database, and verify separate databases can retain different profiles.
- [x] 2.3 Detect profile changes and refresh only affected derived data, and verify a model-only change leaves passages intact while a chunking change rebuilds passages and marks their embeddings pending.

## 3. Resumable embedding

- [x] 3.1 Add `llm` model resolution and batched inference with local-oriented plugin support, plus the SQLite vector index, and verify a selected local model produces a queryable vector for a passage.
- [x] 3.2 Add the separate embedding command with per-batch durable commits and pending/complete/failed counts, and verify a rerun skips completed passages and retries incomplete ones.
- [x] 3.3 Handle missing plugins, unavailable models, and interrupted batches without discarding completed embeddings, and verify lexical passage search remains usable after an embedding failure.

## 4. Passage and hybrid search

- [x] 4.1 Add text, semantic, and hybrid retrieval, merging metadata FTS5, passage FTS5, and semantic rankings by passage identity, and verify one result is emitted per matching passage.
- [x] 4.2 Add chapter/excerpt/path fields and same-book grouping to table output while preserving structured passage records, and verify JSON and CSV keep the required passage context.
- [x] 4.3 Preserve search-mode fallback and errors, and verify hybrid search returns lexical results with incomplete vectors while semantic-only search explains when it cannot run.

## 5. User documentation

- [x] 5.1 Document passage indexing, profile TOML, model/plugin provisioning, resumable embedding, and search modes, and verify the examples match the implemented CLI help and profile format.
- [x] 5.2 Document the local-first plugin convention and disclose that explicitly selected hosted models send passage and query text to their provider.
