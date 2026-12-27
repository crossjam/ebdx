## 1. Schema and store

- [x] 1.1 Add `author`, `description`, and `metadata_version` to the `books` column map, and
      a version 4 migration that adds them, creates `book_authors`, fills both author forms
      from `author_id`, and rebuilds the index; verify by migrating a version 3 database and
      comparing every earlier row and identifier
- [x] 1.2 Index `author` and `description` from the `books` row in the triggers and the
      refill query; verify that inserting, updating, and deleting a book adds and removes
      its search terms
- [x] 1.3 Create `book_authors` in new databases and drop it when an unmigratable one is
      rebuilt; verify that new and migrated databases have the same schema
- [x] 1.4 Make `save_book` write every author with position and role, replacing a book's
      earlier rows; verify that saving a book again with fewer authors leaves none behind
- [x] 1.5 Let `save_book` callers pass a single `author` string as they do now; verify that
      the existing store tests pass unchanged except where they assert the version number

## 2. Extraction

- [x] 2.1 Extract every non-blank creator with its role from either EPUB form, dropping
      exact repeats; verify with generated EPUBs for both forms, a blank role, a blank
      name, and a repeated name
- [x] 2.2 Extract the first non-blank description as plain text; verify with plain text,
      HTML, twice-escaped HTML, `std::vector<int>`, an inline tag within a word, and none

## 3. Refreshing existing books

- [x] 3.1 Read a file's metadata when its stored version is out of date, in real and dry
      runs; verify that an unchanged library is updated once and skipped on the next run, and
      that books outside the given root are left alone
- [x] 3.2 Keep the saved content hash when a refreshed file's size and modification time
      are unchanged, no saved fingerprint differs, and no hash was computed, and store the
      fingerprint; verify both after refreshing a migrated book, that a differing fingerprint
      clears the hash, and that a refresh under `--full` stores a differing hash
- [x] 3.3 Verify that an interrupted refresh resumes with only the remaining books, and that
      a file that cannot be read keeps its existing row
- [x] 3.4 Verify that a dry run against a version 3 database predicts the counts of the real
      run and changes nothing

## 4. Search

- [x] 4.1 Show all authors in results, and match any of them; verify by searching for a
      second author
- [x] 4.2 Add `description` as the last field of structured search records but not of the
      table; verify each format
- [x] 4.3 Accept `description:` as a column filter under `--fts`; verify a query that matches
      only a description
- [x] 4.4 Add the description to the columns named in the `search` help; verify the help text

## 5. Documentation and measurement

- [x] 5.1 Update the README's searched columns, record fields, and upgrade note, which
      says to index each root again; verify its
      examples against real output
- [x] 5.2 Index the 227-book sample from scratch and compare with the 0.9 s baseline; verify
      that it stays under 2 s
- [x] 5.3 Upgrade a copy of a real database, time the refresh and the run after it, and
      record both in design.md
