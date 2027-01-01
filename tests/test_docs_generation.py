"""Check that generated CLI help snippets stay current."""

import os
import subprocess
import sys
from pathlib import Path


def test_cli_docs_are_up_to_date():
    """Ensure Cog can regenerate CLI docs without changing committed output."""
    repo_root = Path(__file__).resolve().parents[1]
    command_docs = sorted((repo_root / "docs" / "commands").glob("*.md"))
    assert command_docs, "Expected CLI documentation files under docs/commands"
    before = {path: path.read_bytes() for path in command_docs}

    env = os.environ.copy()
    env["PYTHONPATH"] = str(repo_root / "src")
    env["COLUMNS"] = "100"
    subprocess.run(
        [sys.executable, "-m", "cogapp", "-r", *map(str, command_docs)],
        cwd=repo_root,
        env=env,
        check=True,
    )

    changed = [
        path.relative_to(repo_root)
        for path, content in before.items()
        if path.read_bytes() != content
    ]
    message = f"CLI docs are stale ({', '.join(map(str, changed))}); run `uv run poe docs:cli`."
    assert not changed, message
