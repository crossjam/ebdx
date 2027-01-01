# ebdx version

<!-- [[[cog
from click.testing import CliRunner
from ebdx.cli import cli
result = CliRunner().invoke(cli, ['version', '--help'], prog_name="ebdx")
cog.out("```text\n" + result.output + "```")
]]] -->
```text
Usage: ebdx version [OPTIONS]

  Display the ebdx version.

Options:
  --help  Show this message and exit.
```
<!-- [[[end]]] -->
