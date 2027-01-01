# Proposal

## Why

The library can currently find books only from recorded metadata, even though useful search context is inside the EPUB text. Adding passage-level lexical and semantic search will let readers find relevant sections by remembered wording or meaning. The feature is local-first and keeps text indexing and lexical search usable without any embedding provider.

## What Changes

- Extract readable EPUB text in reading order and index it as passages associated with their book and chapter.
- Return passage excerpts and chapter titles with matching results.
- Add semantic retrieval over passage embeddings and make hybrid metadata, text, and semantic search the default, with text-only and semantic-only modes available.
- Keep passage extraction and lexical indexing in the normal index operation; provide a separate resumable operation for embedding generation so model failures and long runs do not block text indexing.
- Support explicitly selected embedding models and parameters, including passage chunk size and overlap. Use Simon Willison's `llm` package for model access. Recommend local-oriented plugins such as Sentence Transformers/Hugging Face, ONNX, GGUF/llama.cpp, and Ollama; hosted models remain available only when explicitly selected by the user for experimentation.
- Support reusable named profiles in app-directory TOML and record the resolved active profile in each database. Each database uses one active profile; separate databases can use different profiles.
- Track embedding progress and profile identity so interrupted work can resume. Changing a model regenerates vectors from existing passages; changing chunking rebuilds passages and their lexical and semantic indexes.

## Capabilities

### New Capabilities

- `semantic-search`: Passage embedding generation, resumable progress, and semantic retrieval, with local-first recommendations.

### Modified Capabilities

- `epub-indexing`: Extract passage text and chapter context during library indexing.
- `book-search`: Add passage-level text and semantic search modes and hybrid results.
- `library-store`: Persist passage text, locations, and embedding state alongside existing book records.

## Impact

- Affects EPUB extraction, scanner/index workflows, SQLite schema and derived indexes, search CLI/output, and `llm` model configuration.
- Adds a dependency or integration on Simon Willison's `llm` package. ebdx does not automatically install embedding plugins or choose a model; local model files and local API servers must be provisioned by the user before offline semantic use.
- Embedding work must tolerate unavailable models, API failures, and interruption while preserving completed batches and lexical search availability.
