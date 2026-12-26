"""Choosing how hard to drive the disk a library is stored on."""

import os
from pathlib import Path

_BLOCK_DEVICES = Path("/sys/dev/block")
_SSD_JOBS = 4


def default_jobs(root: Path) -> int:
    """Return how many files under ``root`` to read at once.

    Several only when the disk is known not to spin. Parallel reads make a
    spinning disk seek between files and finish later, so anything that cannot
    be identified -- a network share, ZFS or btrfs, any system but Linux -- is
    read one file at a time.
    """
    if _is_solid_state(root):
        return min(_SSD_JOBS, os.process_cpu_count() or 1)
    return 1


def _is_solid_state(path: Path) -> bool:
    """Whether Linux reports the disk holding ``path`` as non-rotational."""
    try:
        device = path.stat().st_dev
        entry = (_BLOCK_DEVICES / f"{os.major(device)}:{os.minor(device)}").resolve(strict=True)
        # A partition has no queue of its own; the disk above it does.
        queue = next(d / "queue" for d in (entry, entry.parent) if (d / "queue").is_dir())
        return (queue / "rotational").read_text().strip() == "0"
    except (AttributeError, OSError, StopIteration):
        # AttributeError: Windows has no device numbers to look up.
        return False
