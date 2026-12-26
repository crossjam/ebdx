# Design

## Measurements

| Case | Original | Full hash, once | Fingerprint |
| --- | --- | --- | --- |
| 227-book sample, SSD | 192 s | 13.1 s | 0.9 s |
| Spinning disk, per GB | 26 s | 19 s | 0.9 s |

On the sample, fingerprints grouped files exactly as SHA-256 did.

## Decisions

**Hash the raw directory bytes and the file length.** Parsed fields would depend on how
a given Python version decodes them.

**A separate column.** Reusing `content_hash` would leave two kinds of digest in one
field with no way to tell them apart.

**Keep a verified hash while the fingerprint matches; clear it when the file changes.**
Keeping it lets a full run notice later damage. Clearing it stops a digest from
describing an earlier version of the file.

**Migrated rows are not backfilled.** Size and modification time still allow a skip
where a content hash was saved, and backfilling would open every book on the first run. A migrated book that is touched is
extracted once more.
