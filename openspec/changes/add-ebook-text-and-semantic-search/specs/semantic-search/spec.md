# Spec Delta

## Purpose

Provides local-first, passage-level semantic retrieval over indexed EPUB text, with configurable embedding profiles and resumable embedding generation that fits the existing per-database library workflow.

## ADDED Requirements

### Requirement: Embedding profiles are selectable and reproducible
The user SHALL be able to select a named embedding profile that specifies an available embedding model and its relevant parameters, including passage chunk size and overlap measured in characters. Named profiles SHALL be readable from TOML in the application data directory. Each database SHALL retain the resolved profile settings used for its active semantic index, and SHALL use no more than one active profile at a time.

#### Scenario: A selected profile is recorded
- **WHEN** an embedding profile is selected for a database
- **THEN** the database records the resolved model and passage settings used by its semantic index

#### Scenario: A profile is reused with another database
- **WHEN** the same named profile is selected for a second database
- **THEN** the second database uses the profile's resolved settings independently of the first database

#### Scenario: A database has one active profile
- **WHEN** a different profile is selected for a database
- **THEN** that profile becomes the database's active profile and semantic search uses only its embeddings

### Requirement: Embedding provider selection is explicit and local-first
The user SHALL explicitly select an available embedding model through a named profile. ebdx SHALL NOT automatically install embedding plugins or choose a model. Documentation and examples SHALL recommend local-oriented plugins and providers for the default offline-first workflow. ebdx SHALL permit a user to explicitly select a hosted model, and SHALL document that the selected provider receives passage and query text when hosted inference is configured.

#### Scenario: A local model is selected
- **WHEN** the user selects a locally operated model or API in a profile
- **THEN** embedding generation and query embedding use that selected local provider

#### Scenario: A hosted model is selected explicitly
- **WHEN** the user selects a hosted model in a profile
- **THEN** ebdx uses that provider and documentation makes clear that passage and query text are sent to it

#### Scenario: A model is unavailable
- **WHEN** the selected model provider cannot be reached
- **THEN** embedding generation reports the failure and preserves previously completed embeddings

### Requirement: Embedding generation is resumable
The semantic indexing operation SHALL persist completed passage embeddings as work proceeds. A later run SHALL skip embeddings already complete for the active profile and retry passages that remain incomplete or failed.

#### Scenario: An interrupted run resumes
- **WHEN** embedding generation stops after some passages have completed
- **THEN** a later run continues with incomplete passages and retains the completed embeddings

#### Scenario: A failed batch is retried
- **WHEN** a batch fails while other batches have completed
- **THEN** completed embeddings remain usable and a later run retries the failed passages without duplicating completed work

#### Scenario: Progress is reported
- **WHEN** embedding generation processes pending passages
- **THEN** it reports completed, pending, and failed passage counts

### Requirement: Profile changes refresh the affected derived data
Changing a database's active embedding model SHALL regenerate embeddings from its existing passages. Changing passage chunking settings SHALL regenerate passages and refresh both their lexical index and embeddings. Neither change SHALL require re-reading EPUB metadata when the EPUB files are otherwise unchanged.

#### Scenario: The embedding model changes
- **WHEN** the active model changes while passage settings remain the same
- **THEN** embeddings are regenerated from the existing passages for the new model

#### Scenario: Chunking settings change
- **WHEN** the active profile changes passage chunk size or overlap
- **THEN** passages are rebuilt and their lexical and semantic indexes are refreshed

### Requirement: Semantic search ranks passages by meaning
Semantic search SHALL embed the query with the database's active profile and return passages ordered by semantic similarity, including each passage's book and chapter context.

#### Scenario: A semantically related passage is found
- **WHEN** a query describes a passage's meaning without repeating its words
- **THEN** semantic search returns that passage with its book and chapter context

#### Scenario: Semantic search has no active embeddings
- **WHEN** semantic search is requested for a database with no active profile or no completed passage embeddings
- **THEN** it reports that semantic indexing is unavailable and explains how to configure or run embedding generation
