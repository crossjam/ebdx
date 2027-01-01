# ebdx sql

<!-- [[[cog
from click.testing import CliRunner
from ebdx.cli import cli
result = CliRunner().invoke(cli, ['sql', '--help'], prog_name="ebdx")
cog.out("```text\n" + result.output + "```")
]]] -->
```text
Usage: ebdx sql [OPTIONS] COMMAND [ARGS]...

  Read-only sqlite-utils inspection commands for the ebdx database. The default
  database contains the books and books_fts tables. Use 'ebdx schema' for the
  friendly Rich view.

Options:
  -d, --database FILE  Database path (default: ebdx's XDG data-directory
                       database)
  --help               Show this message and exit.

Commands:
  analyze-tables  Analyze table columns without saving results to the...
  dump            Dump the database as SQL without changing it.
  indexes         Show indexes in the database.
  query           Execute a read-only SQL query.
  rows            Output rows from a table.
  schema          Show the raw sqlite-utils schema.
  search          Execute a raw full-text search against an FTS table.
  tables          List tables in the database.
  triggers        Show triggers in the database.
  views           List views in the database.
```
<!-- [[[end]]] -->
