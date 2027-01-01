# ebdx about

<!-- [[[cog
from click.testing import CliRunner
from ebdx.cli import cli
result = CliRunner().invoke(cli, ['about', '--help'], prog_name="ebdx")
cog.out("```text\n" + result.output + "```")
]]] -->
```text
Usage: ebdx about [OPTIONS]

  Display information about the ebdx project.

  Shows project summary, version, and default storage paths.

Options:
  --help  Show this message and exit.
```
<!-- [[[end]]] -->
