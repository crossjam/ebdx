## 1. Store

- [x] 1.1 Let a migration declare removed columns, so that the layout expected at each earlier
      version is still recognised; verify with databases at versions 1 to 4, in dry and real runs
- [x] 1.2 Add the version 5 migration: create `book_files`, merge records sharing a fingerprint,
      drop the moved columns, and rebuild the search index; verify merging, untouched records
      without a fingerprint, that a failure leaves version 4 intact, and that an upgraded
      database has the same schema as a fresh one
- [x] 1.3 Change `save_book` and the facts refresh to match by location and fingerprint; verify
      each row of the design's matching table
- [x] 1.4 Return each book once from search and its count, with its first path and all paths;
      verify that a book without a location is not returned

## 2. Indexing

- [x] 2.1 Load the known fingerprints with the saved facts and skip extraction for known contents
      with current metadata; verify that a copy and a moved file are not extracted
- [x] 2.2 Replace locations that no longer exist when a book is found at a new path; verify a
      moved library, a renamed file, a moved database, an added copy, a location that cannot be
      examined, and that a saved content hash follows a moved file
- [x] 2.3 Remove books without a location at the end of a run; verify swapped files, a file
      replaced by another book, and an interrupted run followed by a complete one
- [x] 2.4 Predict the same counts in a dry run, changing nothing; verify over moves, copies, and
      copies that are all new in the same run
- [x] 2.5 Verify that counts and stored records are the same with one job and with several when
      the library holds copies

## 3. Output and documentation

- [x] 3.1 Show the number of other locations in the search table, and add `paths` to structured
      output; verify in JSON, JSONL, and CSV
- [x] 3.2 Update the README: how books are identified, moving a library, counts, output fields,
      SQL examples with the join, the one-way upgrade, and the limitation on deleted files

## 4. Verification

- [x] 4.1 Upgrade a copy of the real database: expect 1,926 books and 2,310 locations, metadata
      unchanged, and an immediate re-index that skips every file; record the times
- [x] 4.2 Benchmark a fresh index of the 227-book sample and an unchanged run against the version
      on `main`; investigate if either is more than 10% slower
- [x] 4.3 Move a copy of the sample and re-index it; expect no new books
- [x] 4.4 Run the full test suite, lint, formatting, and type checks, and validate the change
      with `openspec validate --strict`
