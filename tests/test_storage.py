"""Tests for choosing a thread count from the kind of disk."""

import os

import pytest

from ebdx.utils import storage


@pytest.fixture
def block_device(tmp_path, monkeypatch):
    """Describe the disk holding ``tmp_path`` the way Linux does under /sys."""
    device = tmp_path.stat().st_dev
    monkeypatch.setattr(storage, "_BLOCK_DEVICES", tmp_path / "block")
    monkeypatch.setattr(os, "process_cpu_count", lambda: 16)
    (tmp_path / "block").mkdir()

    def describe(rotational, *, partition=False):
        disk = tmp_path / "devices" / "disk"
        (disk / "queue").mkdir(parents=True)
        (disk / "queue" / "rotational").write_text(f"{rotational}\n")
        entry = disk / "part1" if partition else disk
        entry.mkdir(exist_ok=True)
        name = f"{os.major(device)}:{os.minor(device)}"
        (tmp_path / "block" / name).symlink_to(entry)

    return describe


@pytest.mark.parametrize("partition", [False, True])
@pytest.mark.parametrize(("rotational", "jobs"), [(0, 4), (1, 1)])
def test_only_a_solid_state_disk_gets_several_jobs(
    tmp_path, block_device, rotational, jobs, partition
):
    block_device(rotational, partition=partition)
    assert storage.default_jobs(tmp_path) == jobs


def test_jobs_do_not_exceed_the_cpus(tmp_path, block_device, monkeypatch):
    block_device(0)
    monkeypatch.setattr(os, "process_cpu_count", lambda: 2)
    assert storage.default_jobs(tmp_path) == 2


def test_an_unidentified_disk_gets_one_job(tmp_path, block_device):
    assert storage.default_jobs(tmp_path) == 1


@pytest.mark.parametrize("missing", ["major", "minor"])
def test_a_system_without_device_numbers_gets_one_job(tmp_path, block_device, monkeypatch, missing):
    """Windows has neither function."""
    block_device(0)
    monkeypatch.delattr(os, missing)
    assert storage.default_jobs(tmp_path) == 1
