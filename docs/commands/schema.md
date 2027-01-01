# ebdx schema

<!-- [[[cog
from click.testing import CliRunner
from ebdx.cli import cli
result = CliRunner().invoke(cli, ['schema', '--help'], prog_name="ebdx")
cog.out("```text\n" + result.output + "```")
]]] -->
```text
Usage: ebdx schema [OPTIONS]

  Display the database schema.

  Shows the tables and indexes in the ebdx SQLite database.

Options:
  -d, --database FILE  Show schema for a specific database file
  --help               Show this message and exit.
```
<!-- [[[end]]] -->
