# ebdx embed

<!-- [[[cog
from click.testing import CliRunner
from ebdx.cli import cli
result = CliRunner().invoke(cli, ['embed', '--help'], prog_name="ebdx")
cog.out("```text\n" + result.output + "```")
]]] -->
```text
Usage: ebdx embed [OPTIONS]

  Generate or resume embeddings for passages in the active profile.

Options:
  -d, --database FILE  Database path (default: XDG data directory)
  --help               Show this message and exit.
```
<!-- [[[end]]] -->
