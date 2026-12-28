"""Shared helpers. Tests only ever remove things inside build/tests; `rm` refuses anything else."""

import os
import subprocess
import time
from pathlib import Path

import pytest

from cleaner import fsutil, remove
from cleaner.fsutil import Progress
from cleaner.remove import PERMANENT, Target

SANDBOX = Path(__file__).resolve().parent.parent / "build" / "tests"
SANDBOX.parent.mkdir(exist_ok=True)


def put(path, data=b"x" * 5000, age=0):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    if age:
        old(path, age)
    return path


def old(path, age):
    t = time.time() - age
    for p in [*(path.rglob("*") if path.is_dir() else []), path]:
        os.utime(p, (t, t))


def junction(link, to):
    subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(to)], check=True, capture_output=True)


def rm(paths, root, mode=PERMANENT, **kw):
    for p in [root, *paths]:
        assert Path(os.path.abspath(p)).is_relative_to(SANDBOX)
    return remove.remove([Target(str(p), str(root), **kw) for p in paths], mode, Progress())


def reasons(report):
    return [r for _, r in report.skipped]


@pytest.fixture
def exclusive():
    """Hold a file open the way a running program does."""
    held = []

    def hold(path):
        h = fsutil._k32.CreateFileW(str(path), 0x80000000, 0, None, 3, 0, None)
        assert h != fsutil._INVALID
        held.append(h)
    yield hold
    for h in held:
        fsutil._k32.CloseHandle(h)
