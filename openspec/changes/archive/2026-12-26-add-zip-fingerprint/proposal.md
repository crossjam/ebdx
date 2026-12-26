# Add Zip Fingerprints

## Why

After `speed-up-indexing`, a fresh index still reads every byte of every book to compute
a SHA-256. On a spinning disk that is nearly all of the remaining time.

## What Changes

- A fingerprint of the zip central directory and file length replaces the SHA-256 for
  detecting changes. It reads a few kilobytes per book.
- It is stored in a new nullable `fingerprint` column, added by an in-place migration.
- **BREAKING**: `content_hash` is computed only by `index --full`, and is otherwise
  `NULL` for new and changed books.

## Capabilities

### Modified Capabilities

- `epub-indexing`: how a file is compared with its record.
- `library-store`: the `fingerprint` field and when `content_hash` is present.
- `cli-runtime`: when a file is reported as skipped.

## Impact

- Damage to a book's data that leaves its zip directory intact is found only with
  `--full`, and only if an earlier `--full` run recorded its hash.
- kata `w4sp` proposes `content_hash` as a book's identity. It would need to use the
  fingerprint instead, or require a full run.
- Depends on `speed-up-indexing`, which must be archived first.

Tracked in kata `vycz`.
