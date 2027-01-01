# ebdx index

<!-- [[[cog
from click.testing import CliRunner
from ebdx.cli import cli
result = CliRunner().invoke(cli, ['index', '--help'], prog_name="ebdx")
cog.out("```text\n" + result.output + "```")
]]] -->
```text
Usage: ebdx index [OPTIONS] ROOT

  Index metadata from EPUB files in the specified directory.

  Recursively scans ROOT for .epub files, extracts their metadata, and stores it
  in a SQLite database with FTS5 search support.

Options:
  -d, --database FILE       Database path (default: XDG data directory). A new
                            one must end in .db, .sqlite, or .sqlite3
  -j, --jobs INTEGER RANGE  Files to read at once (default: up to 4 on a
                            detected SSD, otherwise 1)  [x>=1]
  --full                    Read and hash the whole of every file, to find
                            changes the quick check cannot
  --profile TEXT            Named embedding profile from the app config
                            profiles.toml
  --help                    Show this message and exit.
```
<!-- [[[end]]] -->
