"""
CLI module for the ebdx eBook Database tool.

Provides a Click-based command-line interface with discover, index, and search
commands for managing an EPUB metadata index.
"""

import json
import sqlite3
from importlib.metadata import metadata as get_metadata
from importlib.metadata import version as get_version
from pathlib import Path

import click
from loguru import logger
from platformdirs import user_data_dir
from rich.console import Console
from rich.markup import escape

from ebdx.output import Listing, emit, limit_option, output_format
from ebdx.progress import diagnostic_console, file_progress, log_sink, short_name, walk_progress
from ebdx.sql import sql as sql_group
from ebdx.usage import HintedGroup

APP_NAME = "ebdx"
APP_AUTHOR = "crossjam"


class ResultConsole(Console):
    """Keep human reports on stderr when stdout is a structured payload."""

    def print(self, *args, **kwargs):
        if output_format() != "table":
            return diagnostic_console().print(*args, **kwargs)
        return super().print(*args, **kwargs)


console = ResultConsole()
SEARCH_FIELDS = (
    "id",
    "passage_id",
    "title",
    "author",
    "series",
    "series_index",
    "path",
    "description",
    "chapter_title",
    "excerpt",
    "source",
    "score",
    "match_type",
    "paths",
    "missing",
    "missing_paths",
)
DISCOVERY_FIELDS = ("filename", "parent", "path")
SCHEMA_FIELDS = ("name", "type", "sql")
# A new database is created only under one of these names.
DATABASE_SUFFIXES = (".db", ".sqlite", ".sqlite3")
INDEX_FIELDS = (
    "total",
    "indexed",
    "updated",
    "skipped",
    "failed",
    "missing",
    "restored",
    "dry_run",
    "passages_updated",
    "passages_skipped",
    "passages_failed",
)


def _configure_logging(*, verbose: bool, quiet: bool) -> None:
    """Replace loguru's default sink with one at the requested level.

    Default is WARNING; ``--verbose`` lifts it to INFO (so the per-open
    "Opening database" line shows), ``--quiet`` drops it to ERROR. Rich
    ``console.print`` output is unaffected — it carries command results, not
    logs, and stays visible under ``--quiet``.

    Records go through :func:`ebdx.progress.log_sink` rather than straight to
    ``sys.stderr`` so they share a console with the progress display. Writing
    to the stream directly would put a record inside a live bar, which would
    then redraw over it; sharing the console makes Rich lift the record clear
    of the display and redraw below it.

    ``colorize`` is asked for explicitly because loguru does not colour a
    function sink on its own: the console it now writes to knows whether it is
    talking to a terminal, and drops the colour when it is not.
    """
    if verbose and quiet:
        raise click.UsageError("Pass at most one of -v/--verbose and -q/--quiet.")
    level = "INFO" if verbose else "ERROR" if quiet else "WARNING"
    logger.remove()
    logger.add(log_sink, level=level, colorize=True)


def _get_pkg_version() -> str:
    """Return the installed package version, or 'unknown' if unavailable."""
    try:
        return get_version("ebdx")
    except Exception:
        return "unknown"


def _parse_pkg_metadata():
    """Return (summary, repository_url) from package metadata."""
    try:
        meta = get_metadata("ebdx")
        summary = meta["Summary"] or ""
        repo_url = ""
        for entry in meta.get_all("Project-URL") or []:
            label, _, link = entry.partition(", ")
            if label.strip().lower() == "repository":
                repo_url = link.strip()
                break
    except Exception:
        summary = repo_url = "unknown"
    return summary, repo_url


def _open_database(database, *, read_only: bool = False):
    """Open ``database``, reporting an unusable file instead of raising.

    Opening runs the schema check, which is itself SQLite work: a locked
    file, a truncated file, or something that is not a database at all fails
    here rather than at query time. Every command goes through this so none
    of them can print a traceback for a bad database file.

    Under ``read_only`` the schema check is skipped and SQLite refuses writes,
    which is what a dry run needs. Callers must confirm the file exists first:
    a read-only connection cannot create one, and the resulting error would be
    reported here as an unusable database rather than a missing one.
    """
    from ebdx.db import get_database

    try:
        return get_database(str(database), read_only=read_only)
    except sqlite3.DatabaseError as e:
        _abort_unusable_database(database, e)


def _refuse_unnamed_database(database) -> None:
    """Stop before creating a database at a path that does not look like one.

    ``-dune`` parses as ``-d une``, so a mistyped option can name a database
    that nobody asked for. Only creation is restricted: a file that already
    exists is opened whatever it is called.
    """
    path = Path(database)
    if path.exists() or path.suffix.lower() in DATABASE_SUFFIXES:
        return
    console.print(
        f"[red]Will not create a database at:[/red] {escape(str(database))} "
        "(given as -d/--database)",
        soft_wrap=True,
    )
    console.print(
        "[yellow]The name of a new database must end in .db, .sqlite, or .sqlite3.[/yellow]",
        soft_wrap=True,
    )
    raise click.Abort()


def report_missing_database(database, *, given: bool) -> None:
    """Say that there is no database at a path, and where the path came from.

    Naming the option makes a path swallowed from a mistyped one recognisable,
    rather than reading as a missing library.
    """
    source = "given as -d/--database" if given else "the default location"
    console.print(
        f"[red]No database found at:[/red] {escape(str(database))} ({source})", soft_wrap=True
    )
    console.print("[yellow]Run 'ebdx index <directory>' to create a database first.[/yellow]")


def _abort_unusable_database(database, error) -> None:
    """Report a file SQLite cannot read as an ebdx database, and stop."""
    console.print(f"[red]Cannot open database:[/red] {error}")
    console.print(f"[yellow]Not a usable ebdx database: {database}[/yellow]")
    raise click.Abort() from error


def _inspect(database, fn, *args, **kwargs):
    """Run a read-only schema inspection, reporting a bad file instead of raising.

    A read-only open does no schema work, so a corrupt or locked file is not
    discovered until the first query -- which for a dry run is one of these
    inspections. Without this they would escape as a traceback, the very thing
    _open_database exists to prevent.
    """
    try:
        return fn(*args, **kwargs)
    except sqlite3.DatabaseError as e:
        _abort_unusable_database(database, e)


def _is_dry_run(ctx: click.Context) -> bool:
    """Whether this run was started with the group's ``--dry-run`` flag."""
    return bool((ctx.obj or {}).get("dry_run"))


def _show_progress(ctx: click.Context) -> bool:
    """Whether this run asked for a progress display.

    ``--quiet`` silences it: the established rule is that quiet hides
    diagnostics while command results stay visible, and a progress display is
    diagnostic. Whether one is actually drawn also depends on stderr being a
    terminal, which :mod:`ebdx.progress` decides in one place for every caller.
    """
    return not bool((ctx.obj or {}).get("quiet"))


def _dry_run_banner(action: str) -> None:
    """Announce a dry run so its output cannot be read as a completed one."""
    console.print(f"[bold yellow]DRY RUN[/bold yellow] — {action}; nothing will be changed")


def _summary_table(title: str, rows: list[tuple[str, str]]):
    """Build the two-column metric/count table the index commands report with."""
    from rich.table import Table

    table = Table(title=title)
    table.add_column("Metric", style="cyan")
    table.add_column("Count", style="magenta", justify="right")
    for metric, count in rows:
        table.add_row(metric, count)
    return table


def _reject_unrecognised(database, db) -> None:
    """Stop a dry run whose database is not structurally the one this build writes.

    Applied by the reading commands as well as `index`: the requirement is that
    such a database is reported as unusable, whatever the command would
    otherwise have failed on.
    """
    from ebdx.db import unrecognised_structure

    reason = _inspect(database, unrecognised_structure, db)
    if reason:
        _report_unusable(database, reason)


def _report_unusable(database, reason: str) -> None:
    """Report a layout this build does not write, and stop."""
    console.print(f"[red]Not a usable ebdx database:[/red] {reason}")
    console.print(
        f"[yellow]Delete {database} and run 'ebdx index <directory>' to rebuild it.[/yellow]"
    )
    raise click.Abort()


def _abort_invalid_query(error) -> None:
    """Report an unparseable search query and stop."""
    console.print(f"[red]Invalid search query:[/red] {error}")
    raise click.Abort() from error


def _report_pending_work(db, database) -> list[str]:
    """Print the schema work a real open would have done, and return it."""
    from ebdx.db import describe_pending_schema_work

    pending = _inspect(database, describe_pending_schema_work, db)
    for item in pending:
        console.print(f"[yellow]Would:[/yellow] {item}")
    return pending


def _dry_run_index(
    root: Path,
    database,
    *,
    using_default: bool,
    show_progress: bool = True,
    jobs: int = 1,
    full: bool = False,
) -> None:
    """Report what ``index`` would do, touching neither disk nor database.

    A dry run walks the library and reads the same files a real run would, so
    it takes about as long and shows the same display; only the label and the
    summary wording distinguish the two.
    """
    from ebdx.db import describe_pending_schema_work, plan_mode
    from ebdx.scanner import plan_index

    _dry_run_banner("planning an index run")
    console.print(f"[cyan]Would index EPUBs in:[/cyan] {root}")
    console.print(f"[cyan]Database:[/cyan] {database}")

    would_do = []
    data_dir = get_data_dir()
    if using_default and data_dir.exists() and not data_dir.is_dir():
        console.print(f"[red]Cannot create the data directory:[/red] {data_dir} is not a directory")
        raise click.Abort()
    if using_default and not data_dir.exists():
        would_do.append(f"create the data directory {data_dir}")

    # Only the default location is created for you. An explicit --database in a
    # directory that does not exist cannot be created by SQLite, so a real run
    # fails on open -- report that rather than a tidy creation plan.
    parent = Path(database).parent
    if not Path(database).exists() and not using_default and not parent.is_dir():
        console.print(f"[red]Cannot index this database:[/red] {parent} does not exist")
        console.print("[yellow]A real run would fail to open the database file.[/yellow]")
        raise click.Abort()

    db = None
    if Path(database).exists():
        db = _open_database(database, read_only=True)
        predicted = _inspect(database, plan_mode, db)
        if predicted.mode == "unusable":
            # Not a layout this build writes, so what a real run would do
            # cannot be predicted without reproducing the whole schema-setup
            # and write paths here. Say what is wrong instead of guessing.
            _report_unusable(database, predicted.reason)
        would_do.extend(_inspect(database, describe_pending_schema_work, db))
    else:
        would_do.append(f"create the database file {database}")
        would_do.append("create the books, authors, and full-text schema")

    for item in would_do:
        console.print(f"[yellow]Would:[/yellow] {item}")

    stats = _inspect(
        database, plan_index, root, db, console, show_progress=show_progress, jobs=jobs, full=full
    )

    if output_format() != "table":
        emit([{**stats, "dry_run": True}], INDEX_FIELDS, single=True)
        return

    console.print()
    console.print("[yellow]Dry run complete — no changes were made.[/yellow]")
    console.print(
        _summary_table(
            "Indexing Summary (dry run)",
            [
                ("Total found", str(stats["total"])),
                ("Would index", str(stats["indexed"])),
                ("Would update", str(stats["updated"])),
                ("Would skip", str(stats["skipped"])),
                ("Would fail", str(stats["failed"])),
                ("Would mark missing", str(stats["missing"])),
                ("Would restore", str(stats["restored"])),
            ],
        )
    )


def get_data_dir() -> Path:
    """Get the XDG compliant data directory for the app."""
    return Path(user_data_dir(APP_NAME, APP_AUTHOR))


def _ensure_data_dir() -> Path:
    """Create the app data directory if it doesn't exist and return it.

    Call this only from commands that actually write to the data directory.
    """
    data_dir = get_data_dir()
    try:
        data_dir.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        # A file sitting where the directory belongs, or an unwritable parent.
        console.print(f"[red]Cannot create the data directory:[/red] {data_dir}: {e}")
        raise click.Abort() from e
    return data_dir


def get_default_db_path() -> Path:
    """Get the default path for the SQLite database in the XDG data directory."""
    return get_data_dir() / "ebdx.db"


@click.group(cls=HintedGroup)
@click.option(
    "-v",
    "--verbose",
    is_flag=True,
    help="Show informational log output (database opens, rebuilds).",
)
@click.option(
    "-q",
    "--quiet",
    is_flag=True,
    help="Suppress warnings; show only errors.",
)
@click.option(
    "--dry-run",
    is_flag=True,
    help="Report what would change without changing it. Give it before the command.",
)
@click.option(
    "--format",
    "result_format",
    type=click.Choice(["table", "json", "jsonl", "csv"]),
    default="table",
    show_default=True,
    help="Result format. Give it before the command.",
)
@click.option(
    "--safe-csv/--no-safe-csv",
    default=True,
    show_default=True,
    help="Escape formula-like CSV text; --no-safe-csv exports raw values. Requires --format csv.",
)
@click.pass_context
def cli(
    ctx: click.Context,
    verbose: bool,
    quiet: bool,
    dry_run: bool,
    result_format: str,
    safe_csv: bool,
):
    """ebdx - eBook Database tool.

    Index and search EPUB metadata from your personal library.
    """
    _configure_logging(verbose=verbose, quiet=quiet)
    # Carried on ctx.obj rather than module globals so the CliRunner tests stay
    # order-independent; subcommands read them with @click.pass_context.
    # ``quiet`` rides along because it decides more than the log level now: it
    # also suppresses the progress display.
    ctx.ensure_object(dict).update(
        {
            "dry_run": dry_run,
            "quiet": quiet,
            "format": result_format,
            "safe_csv": safe_csv,
        }
    )
    if (
        ctx.get_parameter_source("safe_csv") == click.core.ParameterSource.COMMANDLINE
        and result_format != "csv"
    ):
        raise click.UsageError("--safe-csv/--no-safe-csv requires --format csv.")
    if ctx.invoked_subcommand == "sql" and result_format != "table":
        raise click.UsageError("sql uses native format options: --csv, --nl, or --table.")


@cli.command()
@click.argument("paths", nargs=-1, type=click.Path(exists=True, path_type=Path))
@limit_option
@click.pass_context
def discover(ctx: click.Context, paths: tuple[Path, ...], limit: int):
    """Recursively find and list EPUB files.

    Scans the specified PATHS for .epub files and displays them in a table.
    If no paths are provided, scans the current directory.
    """
    from ebdx.scanner import iter_epub_files

    if not paths:
        paths = (Path.cwd(),)

    show_progress = _show_progress(ctx)

    epub_files: list[Path] = []
    for path in paths:
        if path.is_file() and path.suffix.lower() == ".epub":
            epub_files.append(path)
        elif path.is_dir():
            # Each directory is its own walk with its own unknowable total, so
            # each gets its own pulsing display naming the root it is under.
            with walk_progress(
                iter_epub_files(path), f"Scanning {short_name(path)}", enabled=show_progress
            ) as walked:
                epub_files.extend(walked)

    listing = Listing.bounded(epub_files, limit)
    if output_format() != "table":
        listing.notice()
        emit(
            [
                {"filename": p.name, "parent": str(p.resolve().parent), "path": str(p.resolve())}
                for p in listing.rows
            ],
            DISCOVERY_FIELDS,
        )
        return

    if not epub_files:
        console.print("[yellow]No EPUB files discovered.[/yellow]")
        return

    from rich.table import Table
    from rich.text import Text

    table = Table(title=listing.title(f"Discovered {len(epub_files)} EPUB file(s)"))
    table.add_column("Filename", style="cyan")
    table.add_column("Path", style="magenta")

    # Building the table is a row per file, which on a large library is long
    # enough to be worth reporting -- and by now the total is known, so this
    # half of the display is a real position rather than a pulse.
    with file_progress(listing.rows, "Listing files", enabled=show_progress) as tracked:
        for epub in tracked:
            # Wrapped as Text, not passed as strings: a real filename may
            # contain square brackets, and Rich would read those as markup
            # and drop them from the listing.
            table.add_row(Text(epub.name), Text(str(epub.parent)))

    console.print(table)


@cli.command()
@click.argument(
    "root",
    type=click.Path(exists=True, file_okay=False, path_type=Path),
)
@click.option(
    "--database",
    "-d",
    type=click.Path(file_okay=True, dir_okay=False),
    default=None,
    help="Database path (default: XDG data directory). A new one must end in .db, .sqlite, "
    "or .sqlite3",
)
@click.option(
    "--jobs",
    "-j",
    type=click.IntRange(min=1),
    default=None,
    help="Files to read at once (default: up to 4 on a detected SSD, otherwise 1)",
)
@click.option(
    "--full",
    is_flag=True,
    help="Read and hash the whole of every file, to find changes the quick check cannot",
)
@click.option(
    "--profile",
    help="Named embedding profile from the app config profiles.toml",
)
@click.pass_context
def index(
    ctx: click.Context, root: Path, database, jobs: int | None, full: bool, profile: str | None
):
    """Index metadata from EPUB files in the specified directory.

    Recursively scans ROOT for .epub files, extracts their metadata,
    and stores it in a SQLite database with FTS5 search support.
    """
    from ebdx.scanner import scan_and_index
    from ebdx.utils.storage import default_jobs

    if jobs is None:
        jobs = default_jobs(root)
    dry_run = _is_dry_run(ctx)

    using_default = database is None
    if using_default:
        # Creating the data directory is itself a change, so a dry run only
        # computes the path it would have used.
        if not dry_run:
            _ensure_data_dir()
        database = get_default_db_path()
    else:
        _refuse_unnamed_database(database)

    show_progress = _show_progress(ctx)

    if dry_run:
        _dry_run_index(
            root,
            database,
            using_default=using_default,
            show_progress=show_progress,
            jobs=jobs,
            full=full,
        )
        return

    console.print(f"[cyan]Indexing EPUBs in:[/cyan] {root}")
    console.print(f"[cyan]Database:[/cyan] {database}")

    db = _open_database(database)
    chunk_size_chars = 1200
    overlap_chars = 120
    resolved_profile = None
    if profile:
        from dataclasses import asdict

        from ebdx.profiles import load_profile

        try:
            resolved_profile = load_profile(profile)
        except ValueError as error:
            raise click.ClickException(str(error)) from error
        chunk_size_chars = resolved_profile.chunk_size_chars
        overlap_chars = resolved_profile.overlap_chars
        db.execute(
            "INSERT INTO embedding_profile(id, name, model_id, "
            "settings_json, fingerprint, updated_at) "
            "VALUES (1, ?, ?, ?, ?, strftime('%Y-%m-%dT%H:%M:%fZ','now')) "
            "ON CONFLICT(id) DO UPDATE SET name=excluded.name, model_id=excluded.model_id, "
            "settings_json=excluded.settings_json, fingerprint=excluded.fingerprint, "
            "updated_at=excluded.updated_at",
            (
                resolved_profile.name,
                resolved_profile.model_id,
                json.dumps(asdict(resolved_profile), sort_keys=True),
                resolved_profile.fingerprint,
            ),
        )
    else:
        from ebdx.profiles import active_profile

        try:
            resolved_profile = active_profile(db)
        except ValueError as error:
            raise click.ClickException(str(error)) from error
    if resolved_profile:
        chunk_size_chars = resolved_profile.chunk_size_chars
        overlap_chars = resolved_profile.overlap_chars
    stats = scan_and_index(
        root,
        db,
        console,
        show_progress=show_progress,
        jobs=jobs,
        full=full,
        chunk_size_chars=chunk_size_chars,
        overlap_chars=overlap_chars,
        include_passage_stats=True,
    )

    if output_format() != "table":
        emit([{**stats, "dry_run": False}], INDEX_FIELDS, single=True)
        return

    console.print()
    console.print("[green]Indexing complete![/green]")

    from rich.table import Table

    summary = Table(title="Indexing Summary")
    summary.add_column("Metric", style="cyan")
    summary.add_column("Count", style="magenta", justify="right")
    summary.add_row("Total found", str(stats["total"]))
    summary.add_row("Newly indexed", str(stats["indexed"]))
    summary.add_row("Updated", str(stats.get("updated", 0)))
    summary.add_row("Skipped", str(stats.get("skipped", 0)))
    summary.add_row("Failed", str(stats["failed"]))
    summary.add_row("Newly missing", str(stats["missing"]))
    summary.add_row("Restored", str(stats["restored"]))
    console.print(summary)
    passage_summary = Table(title="Passage Indexing")
    passage_summary.add_column("Metric", style="cyan")
    passage_summary.add_column("Count", style="magenta", justify="right")
    passage_summary.add_row("Indexed", str(stats.get("passages_updated", 0)))
    passage_summary.add_row("Unchanged", str(stats.get("passages_skipped", 0)))
    passage_summary.add_row("Failed", str(stats.get("passages_failed", 0)))
    console.print(passage_summary)


@cli.command()
@click.option(
    "--database",
    "-d",
    type=click.Path(file_okay=True, dir_okay=False),
    default=None,
    help="Database path (default: XDG data directory)",
)
@click.pass_context
def embed(ctx: click.Context, database):
    """Generate or resume embeddings for passages in the active profile."""
    from ebdx.embedding import embed_pending
    from ebdx.profiles import active_profile

    given = database is not None
    database = database or get_default_db_path()
    if not Path(database).exists():
        report_missing_database(database, given=given)
        raise click.Abort()
    db = _open_database(database, read_only=_is_dry_run(ctx))
    try:
        profile = active_profile(db)
    except ValueError as error:
        raise click.ClickException(str(error)) from error
    if profile is None:
        raise click.ClickException("No active embedding profile. Run index --profile NAME first.")
    if _is_dry_run(ctx):
        raise click.ClickException("embed cannot run with --dry-run because it writes vectors.")
    try:
        stats = embed_pending(db, profile)
    except RuntimeError as error:
        raise click.ClickException(str(error)) from error
    if output_format() != "table":
        emit([stats], ("pending", "complete", "failed"), single=True)
    else:
        _summary_table(
            "Embedding Summary", [(key.title(), str(value)) for key, value in stats.items()]
        )


def _path_note(row: dict) -> str:
    """Say what a search result's one displayed path leaves out."""
    notes = []
    if row["missing"]:
        notes.append("missing")
    others = len(row["paths"]) - 1
    if others:
        notes.append(f"+{others} more")
        if row["missing_paths"] and not row["missing"]:
            notes.append(f"{len(row['missing_paths'])} missing")
    return f" ({', '.join(notes)})" if notes else ""


@cli.command()
@click.argument("query")
@click.option(
    "--database",
    "-d",
    type=click.Path(file_okay=True, dir_okay=False),
    default=None,
    help="Database path (default: XDG data directory)",
)
@limit_option
@click.option(
    "--fts",
    "--raw",
    "fts",
    is_flag=True,
    help="Read QUERY as an FTS5 expression instead of literal text",
)
@click.option(
    "--mode",
    type=click.Choice(["hybrid", "text", "semantic", "metadata"]),
    default="hybrid",
    show_default=True,
    help="Retrieval method; --fts expressions are supported only with metadata mode",
)
@click.pass_context
def search(ctx: click.Context, query: str, database, limit: int, fts: bool, mode: str):
    """Search indexed EPUB metadata and passages.

    Searches across title, all authors, series, tags, and description using
    SQLite FTS5.

    QUERY is literal text: its words are searched for together, and any
    punctuation in it -- an apostrophe, a hyphen, a comma -- is part of the
    words rather than syntax. Pass --fts (or --raw) to write an FTS5
    expression instead, with column filters, boolean operators and phrases.

    The publisher is searched only when an expression names it, as in
    publisher:reilly.

    Example:

    \b
        ebdx search "Dune"
        ebdx search "Ender's Game"
        ebdx search "Asimov" --limit 10
        ebdx search --fts "title:Dune NOT series:Chronicles"
        ebdx search --fts "publisher:reilly AND kubernetes"
    """
    from ebdx.db import InvalidQueryError, validate_query
    from ebdx.search import count_passage_results, search_passages

    given = database is not None
    if not given:
        database = get_default_db_path()

    dry_run = _is_dry_run(ctx)
    if dry_run:
        _dry_run_banner("searching read-only")

    # This guard must stay ahead of the open: under --dry-run the database is
    # opened read-only, and a read-only connection to a file that does not
    # exist raises, which would be reported as an unusable database rather
    # than a missing one.
    if not Path(database).exists():
        report_missing_database(database, given=given)
        raise click.Abort()

    db = _open_database(database, read_only=dry_run)

    if (
        fts
        and mode != "metadata"
        and ctx.get_parameter_source("mode") != click.core.ParameterSource.DEFAULT
    ):
        raise click.UsageError("--fts expressions apply only to --mode metadata")

    # A real search opens the database before it looks at the query, so an
    # unreadable file is reported ahead of an unparseable query. A read-only
    # open defers that discovery to the first query, so touch the file here to
    # keep the two in the same order.
    _inspect(database, db.table_names)
    if dry_run:
        _reject_unrecognised(database, db)

    # Then the query: under --fts one that cannot be parsed is a query error
    # whatever else the database turns out to need, and it must be settled
    # before the dry-run reporting below. Literal text is always searchable, so
    # this is a no-op there -- the preflight and the real search below are
    # given the same flag precisely so they cannot disagree about that.
    try:
        validate_query(query, fts=fts)
    except InvalidQueryError as e:
        _abort_invalid_query(e)

    repairable = False
    if dry_run:
        from ebdx.db import would_discard_existing_rows, would_repair_search

        _report_pending_work(db, database)
        if _inspect(database, would_discard_existing_rows, db):
            # Anything stored now is discarded by the rebuild, so showing it
            # would be showing rows a real search never sees.
            console.print(
                "[yellow]No results can be shown: the rebuild discards everything "
                "stored now, and the library must be re-indexed first.[/yellow]"
            )
            if output_format() != "table":
                emit([], SEARCH_FIELDS)
            return
        repairable = _inspect(database, would_repair_search, db)
    try:
        results = search_passages(db, query, mode=mode, limit=limit, fts=fts)
        total = count_passage_results(db, query, mode=mode, fts=fts)
    except RuntimeError as error:
        raise click.ClickException(str(error)) from error
    except InvalidQueryError as e:  # pragma: no cover - settled above
        _abort_invalid_query(e)
    except sqlite3.DatabaseError as e:
        if dry_run and repairable:
            # The query needs an index this dry run is refusing to build. That
            # is the reported outcome, not a failure of the dry run: a real
            # search would have rebuilt the index and succeeded. Anything else
            # -- a layout left untouched, an unrecognised one -- is a genuine
            # database error and falls through to the message below.
            console.print(f"[yellow]The search cannot run until that happens:[/yellow] {e}")
            if output_format() != "table":
                emit([], SEARCH_FIELDS)
            return
        # search_books validates the query first, so reaching here means the
        # database cannot serve the search: a locked file, a corrupt index,
        # schema drift. Reported separately so it is never mistaken for the
        # user mistyping a query. DatabaseError is the parent of
        # OperationalError and also covers corruption reported directly.
        console.print(f"[red]Database error:[/red] {e}")
        console.print(
            f"[yellow]The database at {database} may be damaged; delete it "
            "and re-run 'ebdx index <directory>' to rebuild.[/yellow]"
        )
        raise click.Abort() from e

    listing = Listing.bounded(results, limit, total=total)
    if output_format() != "table":
        listing.notice()
        emit(listing.rows, SEARCH_FIELDS)
        return

    if not results:
        console.print("[yellow]No results found.[/yellow]")
        return

    from rich.table import Table

    table = Table(title=listing.title(f"Search Results ({len(results)} found)"))
    table.add_column("Title", style="cyan")
    table.add_column("Author", style="magenta")
    table.add_column("Series", style="green")
    table.add_column("Index", style="yellow")
    table.add_column("Path", style="blue")
    table.add_column("Chapter", style="bright_blue")
    table.add_column("Excerpt", style="white", max_width=72, overflow="ellipsis")

    grouped_results = []
    book_order = []
    by_book = {}
    for row in results:
        book_id = row["id"]
        if book_id not in by_book:
            by_book[book_id] = []
            book_order.append(book_id)
        by_book[book_id].append(row)
    for book_id in book_order:
        grouped_results.extend(by_book[book_id])

    previous_book = None
    for row in grouped_results:
        first_for_book = row["id"] != previous_book
        if first_for_book and previous_book is not None:
            table.add_section()
        series_index = row.get("series_index")
        table.add_row(
            row["title"] if first_for_book else "",
            row["author"] if first_for_book else "",
            (row.get("series") or "") if first_for_book else "",
            ("" if series_index is None else str(series_index)) if first_for_book else "",
            (row["path"] + _path_note(row)) if first_for_book else "",
            row.get("chapter_title", ""),
            row.get("excerpt", ""),
        )
        previous_book = row["id"]

    console.print(table)


@cli.command()
@click.option(
    "--database",
    "-d",
    type=click.Path(file_okay=True, dir_okay=False),
    default=None,
    help="Show schema for a specific database file",
)
@click.pass_context
def schema(ctx: click.Context, database):
    """Display the database schema.

    Shows the tables and indexes in the ebdx SQLite database.
    """
    given = database is not None
    if not given:
        database = get_default_db_path()

    dry_run = _is_dry_run(ctx)
    if dry_run:
        _dry_run_banner("inspecting the schema read-only")

    # Guard before the open, for the same reason as in `search`.
    if not Path(database).exists():
        report_missing_database(database, given=given)
        if output_format() != "table":
            raise click.Abort()
        return

    db = _open_database(database, read_only=dry_run)
    if dry_run:
        _reject_unrecognised(database, db)
        _report_pending_work(db, database)

    from rich.table import Table

    table = Table(title="Database Schema")
    table.add_column("Table", style="cyan")
    table.add_column("Type", style="magenta")
    table.add_column("SQL", style="white")

    results = _inspect(
        database,
        db.execute,
        "SELECT name, type, sql FROM sqlite_master "
        "WHERE type IN ('table','index','trigger') "
        "ORDER BY type, name",
    ).fetchall()

    if output_format() != "table":
        emit([dict(zip(SCHEMA_FIELDS, row, strict=True)) for row in results], SCHEMA_FIELDS)
        return

    for name, typ, sql_text in results:
        table.add_row(name, typ, sql_text or "")

    console.print(table)


@cli.command()
def about():
    """Display information about the ebdx project.

    Shows project summary, version, and default storage paths.
    """
    summary, repo_url = _parse_pkg_metadata()
    data_dir = get_data_dir()
    db_path = get_default_db_path()

    if output_format() != "table":
        fields = ("version", "summary", "repository", "data_directory", "database")
        emit(
            [
                dict(
                    zip(
                        fields,
                        (_get_pkg_version(), summary, repo_url, str(data_dir), str(db_path)),
                        strict=True,
                    )
                )
            ],
            fields,
            single=True,
        )
        return

    lines = [
        "ebdx",
        f"  version: {_get_pkg_version()}",
        f"  summary: {summary}",
        f"  repository: {repo_url}",
        "",
        f"  data directory: {data_dir}",
        f"  default database: {db_path}",
        "",
        "  next steps: ebdx index <directory> | ebdx search <query>",
    ]
    console.print("\n".join(lines), soft_wrap=True)


@cli.command()
def version():
    """Display the ebdx version."""
    if output_format() != "table":
        emit([{"version": _get_pkg_version()}], ("version",), single=True)
    else:
        console.print(f"ebdx, version {_get_pkg_version()}")


cli.add_command(sql_group)


def main():
    cli()


if __name__ == "__main__":
    main()
