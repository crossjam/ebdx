"""Command classes that explain ``--`` when a dashed argument is rejected."""

from collections.abc import Iterator
from contextlib import contextmanager

import click

_SEPARATOR = "--"
_HINT = (
    "An argument that begins with a dash is read as an option. To use it as text, put -- before it."
)


def _has_dashed_token(args: list[str]) -> bool:
    """Whether any token was open to being read as an option.

    Nothing after ``--`` was, and a lone ``-`` is an ordinary argument.
    """
    options = args[: args.index(_SEPARATOR)] if _SEPARATOR in args else args
    return any(token.startswith("-") and token != "-" for token in options)


@contextmanager
def _separator_hint(ctx: click.Context, args: list[str]) -> Iterator[None]:
    """Add the hint to a usage error raised while ``args`` are being parsed.

    Only parsing is covered. A command line that parsed and was then refused by
    a command's own checks was understood correctly.
    """
    dashed = _has_dashed_token(args)
    try:
        yield
    except click.UsageError as e:
        if not dashed:
            raise
        raise click.UsageError(f"{e.format_message()}\n\n{_HINT}", ctx=e.ctx or ctx) from e


class HintedCommand(click.Command):
    """A command whose parsing errors explain ``--`` where it could help."""

    def parse_args(self, ctx: click.Context, args: list[str]) -> list[str]:
        with _separator_hint(ctx, list(args)):
            return super().parse_args(ctx, args)


class HintedGroup(click.Group):
    """A group that does the same, and passes it on to its commands."""

    command_class = HintedCommand

    def parse_args(self, ctx: click.Context, args: list[str]) -> list[str]:
        with _separator_hint(ctx, list(args)):
            return super().parse_args(ctx, args)
