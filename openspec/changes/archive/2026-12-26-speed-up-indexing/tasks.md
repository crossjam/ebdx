# Tasks

## 1. Metadata-only extraction and batched writes (4g4y)

- [x] 1.1 Stop extraction after the package metadata
- [x] 1.2 Store books in batches, isolating failures
- [x] 1.3 Keep the books already read when a run is interrupted

## 2. Single hash and parallel reads (pcsk)

- [x] 2.1 Hash once and compare file versions around the read
- [x] 2.2 Add `--jobs`, with results independent of the thread count
- [x] 2.3 Choose the default from the kind of disk

## 3. Stat fast path (ajaz)

- [x] 3.1 Skip on matching size and modification time
- [x] 3.2 Refresh the facts of a touched file without extraction
- [x] 3.3 Add `--full`
- [x] 3.4 Document the trade-off in the README
