# ebdx discover

<!-- [[[cog
from click.testing import CliRunner
from ebdx.cli import cli
result = CliRunner().invoke(cli, ['discover', '--help'], prog_name="ebdx")
cog.out("```text\n" + result.output + "```")
]]] -->
```text
Usage: ebdx discover [OPTIONS] [PATHS]...

  Recursively find and list EPUB files.

  Scans the specified PATHS for .epub files and displays them in a table. If no
  paths are provided, scans the current directory.

Options:
  -l, --limit INTEGER RANGE  Maximum records to show; 0 shows all records.
                             [default: 20; x>=0]
  --help                     Show this message and exit.
```
<!-- [[[end]]] -->
