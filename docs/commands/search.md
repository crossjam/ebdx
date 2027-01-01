# ebdx search

<!-- [[[cog
from click.testing import CliRunner
from ebdx.cli import cli
result = CliRunner().invoke(cli, ['search', '--help'], prog_name="ebdx")
cog.out("```text\n" + result.output + "```")
]]] -->
```text
Usage: ebdx search [OPTIONS] QUERY

  Search indexed EPUB metadata and passages.

  Searches across title, all authors, series, tags, and description using SQLite
  FTS5.

  QUERY is literal text: its words are searched for together, and any
  punctuation in it -- an apostrophe, a hyphen, a comma -- is part of the words
  rather than syntax. Pass --fts (or --raw) to write an FTS5 expression instead,
  with column filters, boolean operators and phrases.

  The publisher is searched only when an expression names it, as in
  publisher:reilly.

  Example:

      ebdx search "Dune"
      ebdx search "Ender's Game"
      ebdx search "Asimov" --limit 10
      ebdx search --fts "title:Dune NOT series:Chronicles"
      ebdx search --fts "publisher:reilly AND kubernetes"

Options:
  -d, --database FILE             Database path (default: XDG data directory)
  -l, --limit INTEGER RANGE       Maximum records to show; 0 shows all records.
                                  [default: 20; x>=0]
  --fts, --raw                    Read QUERY as an FTS5 expression instead of
                                  literal text
  --mode [hybrid|text|semantic|metadata]
                                  Retrieval method; --fts expressions are
                                  supported only with metadata mode  [default:
                                  hybrid]
  --help                          Show this message and exit.
```
<!-- [[[end]]] -->
