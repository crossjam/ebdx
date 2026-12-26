# Design

## Measurements

| Case | Before | After |
| --- | --- | --- |
| Fresh index, SSD, default options | 192 s | 13.1 s |
| Fresh index, SSD, one thread | 192 s | 42 s |
| Re-index, unchanged, SSD | not measured | 0.24 s |

## Decisions

**Threads, not processes.** Hashing is nearly all that remains, and it releases the GIL.

**One reader by default on unidentified disks.** On the ZFS library, held on a spinning
disk, 2 and 4 threads hashed at 0.05-0.06 GB/s against 0.08-0.09 GB/s for one. ZFS does
not expose whether its disks spin, so an unknown disk is treated as a spinning one.

**Batches are held in memory, not in an open transaction.** Reading 100 books can take
minutes on a slow disk, and the database would be locked throughout.

**Savepoint per book.** One book's failure is undone alone. If SQLite rolls back the
whole transaction, every book in the batch is reported as failed.

**Existing timestamps are compared as stored.** They have microsecond precision, which
avoids a migration to nanoseconds.

## Not included

Replacing SHA-256 with a hash of the zip's central directory took 0.73 s for the sample
in a prototype. It would change what `content_hash` means and cannot detect disk
corruption, so it needs its own proposal.
