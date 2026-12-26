# Speed Up Indexing

## Why

Indexing a 227-book, 12.9 GB sample from an SSD took 192 seconds. Most of that went on
decompressing chapters and images to reach the metadata, and on hashing every file twice.
Re-indexing an unchanged library also read and hashed all of it.

## What Changes

- Extraction reads only the EPUB's container and package documents.
- Books are stored in short batched transactions.
- Each file is hashed once. A change during reading is detected from the file's size,
  modification time, and inode.
- Files can be read on several threads (`--jobs`), by default only on a disk known to be
  solid state.
- A file whose size and modification time match its record is skipped without being
  read. `--full` restores hashing of every file.

## Capabilities

### Modified Capabilities

- `epub-indexing`: extraction scope, change detection, batching, and parallel reads.
- `cli-runtime`: what a skip means, and the `--jobs` and `--full` options.
- `library-store`: refreshing file facts without rewriting metadata.

## Impact

- A change that preserves both size and modification time is found only with `--full`.
- A book with readable metadata but damaged chapters is now indexed instead of failing.
- A crash can lose the books of one unwritten batch; the next run indexes them.
- `sqlite-utils` 4.0 or newer is required.
- No schema change: stored hashes remain SHA-256.

Tracked in kata `4g4y`, `pcsk`, and `ajaz`.
