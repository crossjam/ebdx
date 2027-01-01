# Global command help

<!-- [[[cog
from click.testing import CliRunner
from ebdx.cli import cli
result = CliRunner().invoke(cli, ['--help'], prog_name="ebdx")
cog.out("```text\n" + result.output + "```")
]]] -->
```text
Usage: ebdx [OPTIONS] COMMAND [ARGS]...

  ebdx - eBook Database tool.

  Index and search EPUB metadata from your personal library.

Options:
  -v, --verbose                   Show informational log output (database opens,
                                  rebuilds).
  -q, --quiet                     Suppress warnings; show only errors.
  --dry-run                       Report what would change without changing it.
                                  Give it before the command.
  --format [table|json|jsonl|csv]
                                  Result format. Give it before the command.
                                  [default: table]
  --safe-csv / --no-safe-csv      Escape formula-like CSV text; --no-safe-csv
                                  exports raw values. Requires --format csv.
                                  [default: safe-csv]
  --help                          Show this message and exit.

Commands:
  about     Display information about the ebdx project.
  discover  Recursively find and list EPUB files.
  embed     Generate or resume embeddings for passages in the active profile.
  index     Index metadata from EPUB files in the specified directory.
  schema    Display the database schema.
  search    Search indexed EPUB metadata and passages.
  sql       Read-only sqlite-utils inspection commands for the ebdx database.
  version   Display the ebdx version.
```
<!-- [[[end]]] -->
