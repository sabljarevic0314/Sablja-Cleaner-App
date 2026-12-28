import ctypes
import os
import shutil

import pytest
from conftest import junction, put, reasons, rm

from cleaner import fsutil, remove
from cleaner.fsutil import Progress
from cleaner.remove import PERMANENT, RECYCLE, Target, refusal


def test_junctions_are_never_followed(tmp_path):
    precious = put(tmp_path / "outside" / "precious.txt")
    box = tmp_path / "box"
    put(box / "sub" / "junk.txt")
    junction(box / "sub" / "link", precious.parent)
    t = fsutil.measure(str(box))
    assert t.links == 1 and t.size == 5000
    rm([box / "sub"], box)
    assert precious.exists() and (box / "sub" / "link").exists()
    assert not (box / "sub" / "junk.txt").exists()


def test_target_that_is_or_goes_through_a_link_is_refused(tmp_path):
    precious = put(tmp_path / "outside" / "precious.txt")
    root = tmp_path / "root"
    root.mkdir()
    junction(root / "link", precious.parent)
    r = rm([root / "link", root / "link" / "precious.txt"], root)
    assert reasons(r) == ["is a link", "reached through a link"] and precious.exists()


def test_refuses_the_root_itself_and_anything_outside(tmp_path):
    """Asks the check only; nothing is handed to the remover."""
    (tmp_path / "a").mkdir()
    (tmp_path / "ab").mkdir()
    for p in (tmp_path / "a", tmp_path / "ab", tmp_path / "a" / ".." / "ab", tmp_path):
        assert refusal(Target(str(p), str(tmp_path / "a"))) == "outside the scanned folder"


def test_in_use_file_stays_and_the_rest_goes(tmp_path, exclusive):
    a, b = put(tmp_path / "d" / "a"), put(tmp_path / "d" / "b")
    exclusive(a)
    r = rm([tmp_path / "d"], tmp_path)
    assert a.exists() and not b.exists() and reasons(r) == ["in use"] and r.size == 5000


def test_atomic_folder_in_use_is_left_whole(tmp_path, exclusive):
    a, b = put(tmp_path / "_MEI1" / "a"), put(tmp_path / "_MEI1" / "b")
    exclusive(a)
    r = rm([tmp_path / "_MEI1"], tmp_path, atomic=True)
    assert a.exists() and b.exists() and not r.removed


def test_loaded_dll_counts_as_in_use(tmp_path):
    dll = tmp_path / "copy.dll"
    shutil.copy(r"C:\Windows\System32\version.dll", dll)
    assert fsutil.lock_state(str(dll)) is None
    h = ctypes.WinDLL(str(dll))
    assert fsutil.lock_state(str(dll)) is not None
    ctypes.windll.kernel32.FreeLibrary(ctypes.c_void_p(h._handle))


def test_read_only_files_can_go(tmp_path):
    f = put(tmp_path / "d" / "f")
    os.chmod(f, 0o400)
    assert rm([tmp_path / "d"], tmp_path).size == 5000 and not f.exists()


@pytest.mark.skipif(not os.environ.get("SABLJA_TEST_BIN"), reason="leaves one tiny folder in the real Recycle Bin")
def test_recycle_bin_really_receives_it(tmp_path):
    f = put(tmp_path / "sablja cleaner test" / "šđčćž.txt", b"to the bin")
    before = remove.bin_info("C:\\")
    r = rm([f.parent], tmp_path, RECYCLE)
    after = remove.bin_info("C:\\")
    assert not f.parent.exists() and r.size == 10, r.skipped
    assert after[1] == before[1] + 1


def test_what_does_not_fit_the_bin_is_skipped_not_erased(tmp_path, monkeypatch):
    f = put(tmp_path / "f")
    monkeypatch.setattr(remove, "bin_capacity", lambda d: 1)
    assert reasons(rm([f], tmp_path, RECYCLE)) == ["does not fit in the Recycle Bin"]
    monkeypatch.setattr(remove, "bin_capacity", lambda d: 0)
    assert reasons(rm([f], tmp_path, RECYCLE)) == ["this drive has no Recycle Bin"]
    assert f.exists()


def test_stop_button(tmp_path):
    f, p = put(tmp_path / "a"), Progress()
    p.cancelled = True
    r = remove.remove([Target(str(f), str(tmp_path))], PERMANENT, p)
    assert r.cancelled and f.exists()
