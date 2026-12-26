"""Tests for which database paths are created, and how a swallowed option is reported.

A token such as ``-dune`` parses as ``-d une``, so a typo can name a database.
"""

import pytest
from click.testing import CliRunner

from ebdx import cli as cli_module
from ebdx.cli import cli

SEPARATOR_HINT = "put -- before"


@pytest.fixture
def workdir(tmp_path, make_epub, monkeypatch):
    """A working directory holding a one-book library, with its own data directory."""
    make_epub("lib/dune.epub", title="Dune", author="Frank Herbert")
    monkeypatch.setattr(cli_module, "get_data_dir", lambda: tmp_path / "data")
    monkeypatch.chdir(tmp_path)
    return tmp_path


def _run(*args):
    return CliRunner().invoke(cli, [str(arg) for arg in args])


def _files(directory):
    return sorted(path.name for path in directory.iterdir())


@pytest.mark.parametrize("dry_run", [[], ["--dry-run"]])
@pytest.mark.parametrize("option", [["-dune"], ["-d", "mylibrary"], ["-d", ".db"], ["-d.db"]])
def test_index_does_not_create_a_database_at_an_unnamed_path(workdir, dry_run, option):
    result = _run(*dry_run, "index", "lib", *option)

    assert result.exit_code != 0
    assert "Will not create a database at" in result.output
    assert ".db, .sqlite, or .sqlite3" in result.output
    assert "-d/--database" in result.output
    assert _files(workdir) == ["lib"]


@pytest.mark.parametrize("name", ["library.db", "library.sqlite", "library.sqlite3", "x.SQLite"])
def test_index_creates_a_database_with_a_recognised_suffix(workdir, name):
    result = _run("index", "lib", "-d", name)

    assert result.exit_code == 0, result.output
    assert _files(workdir) == sorted(["lib", name])


def test_an_existing_database_is_used_whatever_it_is_called(workdir):
    assert _run("index", "lib", "-d", "library.db").exit_code == 0
    (workdir / "library.db").rename(workdir / "mylibrary")

    for args in (
        ["--dry-run", "index", "lib", "-d", "mylibrary"],
        ["index", "lib", "-d", "mylibrary"],
        ["search", "Dune", "-d", "mylibrary"],
        ["schema", "-d", "mylibrary"],
        ["sql", "tables", "-d", "mylibrary"],
    ):
        result = _run(*args)
        assert result.exit_code == 0, result.output


def test_a_fragment_that_names_a_database_is_still_created(workdir):
    """The guard's known limit: this path looks as deliberate as any other."""
    assert _run("index", "lib", "-database.db").exit_code == 0
    assert "atabase.db" in _files(workdir)


READING_COMMANDS = [
    ["search", "Foundation"],
    ["schema"],
    ["sql", "tables"],
]


@pytest.mark.parametrize("command", READING_COMMANDS)
def test_a_missing_database_names_the_option_it_came_from(workdir, command):
    result = _run(*command, "-dune")

    assert "No database found at: une (given as -d/--database)" in result.output
    assert _files(workdir) == ["lib"]


def test_a_missing_database_from_the_sql_group_option_is_named_too(workdir):
    result = _run("sql", "-dune", "tables")

    assert "No database found at: une (given as -d/--database)" in result.output


@pytest.mark.parametrize("command", READING_COMMANDS)
def test_a_missing_default_database_is_not_blamed_on_the_option(workdir, command):
    result = _run(*command)

    assert "No database found at:" in result.output
    assert "(the default location)" in result.output
    assert "--database" not in result.output


@pytest.mark.parametrize(
    "args",
    [
        ["search", "-Dune"],
        ["search", "-dune"],
        ["search", "--Dune"],
        ["search", "Dune", "-lord"],
        ["index", "-x"],
        ["sql", "query", "-x"],
        ["-x"],
    ],
)
def test_a_rejected_dashed_argument_explains_the_separator(workdir, args):
    result = _run(*args)

    assert result.exit_code == 2
    assert SEPARATOR_HINT in result.output


@pytest.mark.parametrize(
    "args",
    [
        ["search"],
        ["search", "--", "-Dune", "extra"],
        # Parsed correctly, and refused for another reason.
        ["--verbose", "--quiet", "version"],
    ],
)
def test_other_usage_errors_do_not_mention_the_separator(workdir, args):
    result = _run(*args)

    assert result.exit_code == 2
    assert SEPARATOR_HINT not in result.output


@pytest.mark.parametrize("name", ["-Dune", "--Dune"])
def test_a_separated_argument_is_read_as_text(workdir, name):
    (workdir / "lib").rename(workdir / name)

    indexed = _run("index", "-d", "library.db", "--", name)
    assert indexed.exit_code == 0, indexed.output

    found = _run("--format", "jsonl", "search", "-d", "library.db", "--", name)
    assert found.exit_code == 0, found.output
    assert '"title": "Dune"' in found.output
