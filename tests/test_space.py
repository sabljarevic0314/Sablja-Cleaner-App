import struct

import pytest
from conftest import junction, put

from cleaner import junk, remove, space
from cleaner.fsutil import Cancelled, Progress


def test_sizes_add_up_and_links_are_not_counted(tmp_path):
    put(tmp_path / "a" / "deep" / "big", b"x" * 9000)
    put(tmp_path / "a" / "small", b"x" * 1000)
    put(tmp_path / "b" / "mid", b"x" * 5000)
    junction(tmp_path / "again", tmp_path / "a")
    root = space.scan(str(tmp_path), Progress())
    assert (root.size, root.count) == (15000, 3)
    assert [(d.name, d.size) for d in root.dirs] == [("a", 10000), ("b", 5000)]
    deep = root.dirs[0].dirs[0]
    assert deep.path == str(tmp_path / "a" / "deep") and deep.files[0].path == str(tmp_path / "a" / "deep" / "big")


def test_many_small_files_are_added_up(tmp_path):
    for n in range(space.KEEP + 20):
        put(tmp_path / f"{n}", b"x" * (n + 1))
    root = space.scan(str(tmp_path), Progress())
    assert root.count == space.KEEP + 20 and len(root.files) == space.KEEP and root.rest == (20, sum(range(1, 21)))
    parts = space.slices(root)
    assert len(parts) == 8 and parts[-1][0] is None and sum(s for _, _, s in parts) == root.size


def test_stop(tmp_path):
    p = Progress()
    p.cancelled = True
    with pytest.raises(Cancelled):
        space.scan(str(tmp_path), p)


def test_reads_what_is_in_a_recycle_bin(tmp_path):
    """A made-up bin in the test folder."""
    user = tmp_path / "$Recycle.Bin" / "S-1-5-21"
    path = "C:\\Users\\me\\šljiva.iso"
    put(user / "$RABC.iso")
    put(user / "$IABC.iso", struct.pack("<qqqi", 2, 4096, 134_000_000_000_000_000, len(path) + 1) + (path + "\0").encode("utf-16-le"))
    put(user / "$IGONE.txt", b"\1" * 40)
    [(where, size, when)] = remove.bin_contents(str(tmp_path))
    assert (where, size) == (path, 4096) and 1.7e9 < when < 1.8e9


def test_bin_that_changed_since_the_scan_is_not_emptied(monkeypatch):
    monkeypatch.setattr(remove, "bin_info", lambda d: (999, 9))
    monkeypatch.setattr(remove, "empty_bin", lambda d: pytest.fail("emptied"))
    cat = next(c for c in junk.CATEGORIES if c.id == junk.BIN)
    r = junk.clean([(cat, junk.Item("X:\\", "X:\\", 5, 1, 0, "Recycle Bin on X:"))], remove.RECYCLE, Progress())
    assert r.skipped == [("Recycle Bin on X:", "changed since the scan")]


def test_every_kind_of_junk_says_what_the_risk_is():
    assert all("isk" in c.risk or "Permanent" in c.risk for c in junk.CATEGORIES)
