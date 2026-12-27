## 1. Store

- [ ] 1.1 Add the publisher to the indexed columns, with a version 7 migration that rebuilds the
      index; verify upgrades from versions 1 to 6, that saved, changed, and deleted books are
      reflected, and that no stored value changes
- [ ] 1.2 Limit queries to the other columns unless an expression names the publisher; verify
      every scenario in the spec, quoted and upper-case column names, and that a damaged database
      is still told apart from an invalid query
- [ ] 1.3 Verify that expressions without the publisher return the same books as an index without
      it, over generated expressions and books

## 2. Command and documentation

- [ ] 2.1 Update the help text of `search`; verify the examples from the README at the command
      line, and dry runs against a version 6 database
- [ ] 2.2 Update the README: searching by publisher, which queries match it, terms without a
      column, and `ebdx sql search`

## 3. Verification

- [ ] 3.1 On a copy of the real database, upgrade and compare with SQL: `publisher:reilly` finds
      the same books as `publisher LIKE '%reilly%'`, and searches that do not name the publisher
      return the same books as on `main`
- [ ] 3.2 Benchmark searches, a fresh index of the sample, and an unchanged run against `main`;
      investigate if any is more than 10% slower
- [ ] 3.3 Run the full test suite, lint, formatting, and type checks, and validate the change
      with `openspec validate --strict`
