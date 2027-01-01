# Design

## Context

See proposal.md for the motivation and scope. The current extractor reads only EPUB package metadata and skips the manifest and spine. The scanner can skip an unchanged file without opening it, and SQLite migrations already provide atomic schema upgrades. The database uses FTS5 for metadata search.

## Goals / Non-Goals

**Goals:**
- Keep EPUB text indexing and lexical search useful without an embedding model.
- Make passage text, profile settings, and completed embeddings durable in the library database.
- Let one database use one active profile while TOML profiles can be reused across databases.
- Support local model plugins and locally operated model APIs through `llm`.

**Non-Goals:**
- Automatic installation of embedding plugins, automatic selection of a model, or downloading model weights during indexing and search.
- Simultaneously searching multiple embedding profiles in one database.
- Indexing formats other than EPUB.

## Decisions

### Extract in reading order and chunk by characters

Extend EPUB reading to follow spine order and extract readable document text with a chapter title and source document locator when present. A shared chunker will split at paragraph boundaries where possible, split oversized paragraphs at word boundaries, and add configured overlap measured in characters. The initial built-in chunk defaults are 1,200 characters with 120 characters of overlap; named profiles can override both. A chunker version is recorded so algorithm changes refresh old passages.

This keeps chunk behavior consistent across embedding runtimes. Token-count chunking would track model context lengths more closely but requires tokenizer support that is not consistently exposed by local API plugins.

### Store reusable TOML profiles and a database snapshot

Read named profiles from the application's config directory in `profiles.toml`. A profile contains an `llm` embedding model ID, chunk size and overlap, batch size, and optional query and passage prefixes. `index --profile NAME` selects a profile and applies its chunk settings. Without a selected embedding profile, indexing uses the built-in text-only chunk defaults. `embed` processes pending vectors for the active database profile.

Persist the resolved active settings and a profile fingerprint in the database. Search reads this snapshot, not a possibly changed TOML file. Editing TOML alone has no effect; selecting that profile again applies it. A model change reuses current passages and marks their vectors for regeneration. A chunking or chunker-version change re-extracts passages, refreshes passage FTS, and marks embeddings pending. Separate database files can select different profiles.

### Use `llm` for embedding generation

Resolve the model by ID through the `llm` Python API and use its batched embedding API with a bounded batch size. Install embedding plugins in the same Python environment as ebdx. This covers the Sentence Transformers/Hugging Face, ONNX, GGUF/llama.cpp, and Ollama plugin paths without ebdx implementing each inference engine.

Local inference is the default convention, not a runtime-enforced boundary. ebdx does not automatically install embedding plugins or choose a model; users provision plugins and select a model ID in a named profile. Documentation and examples recommend local-oriented plugins such as Sentence Transformers/Hugging Face, ONNX, GGUF/llama.cpp, and Ollama. A user may explicitly select a hosted model for an experiment; in that case, the selected provider receives passage and query text. Query and passage prefixes are profile settings for models that need asymmetric input formatting.

Use ebdx-owned tables for passage identity, progress, and active profile state rather than `llm.Collection` as the search store. The LLM collection API's documented similarity method scans every vector, so it does not provide a suitable retrieval index for a large passage collection.

### Keep passage, lexical, and vector data in SQLite

Add passage rows, a passage FTS5 index with synchronization triggers, an active-profile record, and durable embedding rows. Keep vectors keyed by passage and profile fingerprint so successful batches can commit independently and reruns can skip completed work.

Use `sqlite-vec` as a local SQLite vector index for nearest-passage candidates. It avoids a separate service and keeps retrieval in the existing database. Pin the extension version because it is pre-v1; the vector index is derived and can be rebuilt from durable embedding rows. Rebuild the active vector index when its model dimension changes.

### Combine retrieval rankings at search time

For hybrid search, collect ranked metadata FTS hits, passage FTS hits, and nearest vector hits, then combine their rankings with reciprocal rank fusion. Merge multiple retrieval signals for the same passage into one result. Metadata-only book hits remain valid results without a passage excerpt. Apply the result limit after fusion, and group repeated book titles in table output while preserving one record per passage hit in structured formats.

If the active profile has incomplete vectors or its selected provider is unavailable, hybrid search returns the available lexical results. Semantic-only search reports an actionable error when it cannot embed the query or has no usable vectors.

### Migrate without discarding metadata

Add a schema migration for passage and embedding tables without changing or rebuilding stored book metadata. Existing databases have no passage text, so the next normal index run detects that absence and reads each EPUB to populate passages. Keep the existing metadata FTS behavior and make passage FTS repairable from stored passage rows.

## Risks / Trade-offs

- **Local plugin availability varies by environment** → Report the missing model/plugin with installation guidance; keep metadata and passage text usable without it.
- **An explicitly selected hosted model sends text to its provider** → Keep local-oriented plugin choices in the default documentation and state clearly that provider locality follows the model selected by the user.
- **Embedding runs can be slow or interrupted** → Commit bounded batches, persist per-passage progress, and retry only incomplete work.
- **The vector extension is pre-v1 and may change** → Pin a known version and keep the vector index rebuildable from stored vectors.
- **Character chunking may exceed a model's token limit in some languages** → Keep chunk limits configurable per profile and surface model input errors per passage without losing completed work.
- **Large passage collections increase database size** → Store compact vector values and make inactive profile vectors eligible for cleanup after a profile switch completes.

## Benchmarking note

Use `/mnt/tank/data/ebdx-benchmark/sample` as the fixed corpus for future benchmarking experiments so results remain comparable with the original 10% ebook-library sample. The directory contained 227 EPUB files when checked on 2027-01-01. Keep the sample selection unchanged across comparisons; record any corpus changes alongside benchmark results.

## Migration Plan

1. Apply an atomic SQLite migration that adds passage, passage FTS, profile, and embedding state without removing existing book data.
2. On the next `index` run, detect books without current passages and extract them using the active or built-in text-only chunk settings.
3. Run the separate embedding operation to populate vectors for the selected profile; it may be interrupted and resumed.
4. If the migration or vector index repair fails, preserve book rows and successful embedding batches, then retry derived index repair on a later open or embedding run.

Rollback consists of using the prior ebdx version against a database schema it understands only after restoring a pre-migration backup; the new version must leave older database backups untouched.
