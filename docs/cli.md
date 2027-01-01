# ebdx CLI guide

This guide links to the complete help output for each command. The help snippets are
generated from the Click CLI so option names and defaults stay in sync with the program.

See [global options and command list](commands/root.md) for the top-level help output.

## Commands

| Command | Description | Reference |
| --- | --- | --- |
| `about` | Display project information | [About](commands/about.md) |
| `discover` | Find EPUB files under a path | [Discover](commands/discover.md) |
| `embed` | Generate or resume passage embeddings | [Embed](commands/embed.md) |
| `index` | Index EPUB metadata and passages | [Index](commands/index.md) |
| `schema` | Display the database schema | [Schema](commands/schema.md) |
| `search` | Search metadata and passages | [Search](commands/search.md) |
| `sql` | Inspect the database with sqlite-utils | [SQL](commands/sql.md) |
| `version` | Display the installed version | [Version](commands/version.md) |

## Regenerating help snippets

Command pages embed `--help` output with [Cog](https://cog.readthedocs.io/). After changing
CLI commands or options, regenerate the snippets with:

```console
$ uv run poe docs:cli
```

The generated documentation test checks that the committed snippets match the current CLI.
