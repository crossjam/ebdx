## 1. Store

- [x] 1.1 Track the columns of `book_files` for each schema version, as for `books`; verify that
      databases at versions 1 to 5 are recognised, and that one at version 5 or 6 lacking a
      column it should have is not
- [x] 1.2 Add the version 6 migration for `missing_since`; verify an upgrade keeps every value,
      and that an upgraded database has the same schema as a fresh one
- [x] 1.3 Add a function that marks and clears locations in one transaction; verify that nothing
      else changes and that an existing mark keeps its time
- [x] 1.4 Choose the path that search shows and return the missing ones; verify books with none,
      some, and all of their files missing, and a version 5 database opened read-only

## 2. Indexing

- [x] 2.1 Find the missing and returned locations beneath the root at the end of a completed run;
      verify a deleted and a returned file, neighbouring directories, a root given as a symlink,
      an empty root, a path that cannot be examined, a moved file, and one of several copies
- [x] 2.2 Write the marks last and report failures; verify that an interrupted run marks nothing,
      that a failed write is an error with zero counts, and that an unchanged run writes nothing
- [x] 2.3 Predict both counts in a dry run; extend the randomised test, which already deletes
      files, to check marks and to put deleted files back

## 3. Output and documentation

- [x] 3.1 Show both counts in the index summaries and structured output, for real and dry runs
- [x] 3.2 Mark missing books in the search table, and add `missing` and `missing_paths` to
      structured output; verify in every format
- [x] 3.3 Update the README: what is marked and when, unplugged drives, output fields, an SQL
      example that lists missing files, and the limitation on pruning

## 4. Verification

- [x] 4.1 On a copy of the real database, upgrade and re-index: expect every file skipped, none
      missing, and no other change
- [x] 4.2 With a copy of the sample, delete files, index, put them back, and index again; expect
      the counts to match and the final database to equal the first
- [x] 4.3 Benchmark unchanged runs against `main`; investigate if more than 10% slower
- [x] 4.4 Run the full test suite, lint, formatting, and type checks, and validate the change
      with `openspec validate --strict`
