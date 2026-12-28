import os

import pytest
from conftest import junction, put, reasons

from cleaner import dupes, empty, fsutil
from cleaner.fsutil import Progress
from cleaner.remove import PERMANENT

BIG = os.urandom(300_000)


def names(paths):
    return [os.path.basename(p) for p in paths]


def test_empty_folders(tmp_path):
    (tmp_path / "e" / "f" / "g").mkdir(parents=True)
    put(tmp_path / "full" / "x.txt")
    (tmp_path / "full" / "hole").mkdir()
    (tmp_path / "AppData" / "none").mkdir(parents=True)
    (tmp_path / ".git" / "refs").mkdir(parents=True)
    (tmp_path / "haslink").mkdir()
    junction(tmp_path / "haslink" / "j", tmp_path / "full")
    found = empty.scan([str(tmp_path)], Progress())
    assert [os.path.relpath(p, tmp_path) for p, _ in found] == ["e", os.path.join("full", "hole")]
    late = put(tmp_path / "e" / "f" / "late.txt")
    r = empty.clean(found, Progress(), PERMANENT)
    assert late.exists() and reasons(r) == ["no longer empty"] and not (tmp_path / "full" / "hole").exists()


def test_system_places_are_never_scanned():
    p = Progress()
    for d in (r"C:\Windows", r"C:\Program Files", os.environ["LOCALAPPDATA"], os.environ["APPDATA"], r"C:\ProgramData",
              os.path.join(os.environ["USERPROFILE"], "AppData")):
        assert fsutil.protected(d) and empty.scan([d], p) == [] and dupes.scan([d], p).scanned == 0
    assert not fsutil.protected(r"D:\Books") and fsutil.profile_folder(os.path.expanduser(r"~\Documents"))


def test_duplicates_by_content(tmp_path):
    put(tmp_path / "a/1.bin", BIG)
    put(tmp_path / "b/2.bin", BIG)
    middle = bytearray(BIG)
    middle[150_000] ^= 1                                       # same size, same start and end
    put(tmp_path / "c/3.bin", bytes(middle))
    put(tmp_path / "s1.txt", b"small")
    put(tmp_path / "s2.txt", b"small")
    put(tmp_path / "z1", b"")
    put(tmp_path / "z2", b"")
    res = dupes.scan([str(tmp_path)], Progress())
    assert [names(r.path for r in g.files) for g in res.files] == [["1.bin", "2.bin"], ["s1.txt", "s2.txt"]]
    assert res.files[0].wasted == 300_000


def test_one_file_seen_twice_is_not_a_duplicate(tmp_path):
    f = put(tmp_path / "a" / "x.bin")
    os.link(f, tmp_path / "a" / "hard.bin")
    junction(tmp_path / "j", tmp_path / "a")
    roots = [str(tmp_path), str(tmp_path / "a"), str(tmp_path / "j"), str(tmp_path).upper()]
    assert dupes.scan(roots, Progress()).files == []


def test_last_copy_can_not_be_removed(tmp_path):
    a, b, c = (put(tmp_path / n / "x") for n in "abc")
    res = dupes.scan([str(tmp_path)], Progress())
    every = [str(a), str(b), str(c)]
    assert dupes.conflicts(res, every, []) and not dupes.conflicts(res, every[:2], [])
    with pytest.raises(ValueError):
        dupes.clean(res, every, [], Progress(), PERMANENT)
    c.write_bytes(b"different")                                # the copy to keep changed after the scan
    r = dupes.clean(res, every[:2], [], Progress(), PERMANENT)
    assert not r.removed and a.exists() and b.exists() and "copy to keep" in reasons(r)[0]


def test_changed_duplicate_is_kept(tmp_path):
    a, b = put(tmp_path / "a"), put(tmp_path / "b")
    res = dupes.scan([str(tmp_path)], Progress())
    a.write_bytes(b"y" * 5000)
    os.utime(a, (1, 1))
    assert reasons(dupes.clean(res, [str(a)], [], Progress(), PERMANENT)) == ["changed since the scan"] and b.exists()


def album(d, extra=None):
    for n in range(3):
        put(d / f"{n}.jpg", bytes([n]) * 3000)
    put(d / "sub" / "deep.jpg", b"deep" * 999)
    put(d / "sub" / "nothing", b"")
    if extra:
        put(d / extra, b"only here")


def test_duplicate_folders(tmp_path):
    album(tmp_path / "one")
    album(tmp_path / "two")
    album(tmp_path / "three", "own.txt")                       # has one more file: not a duplicate as a whole
    res = dupes.scan([str(tmp_path)], Progress())
    assert [names(p for p, _ in g.folders) for g in res.folders] == [["one", "two"], ["sub", "sub", "sub"]]
    assert res.folders[0].same_names and res.folders[0].count == 5
    one, two = str(tmp_path / "one"), str(tmp_path / "two")
    assert not dupes.conflicts(res, [], [one, two])            # "three" still has every file
    r = dupes.clean(res, [], [one], Progress(), PERMANENT)
    assert not os.path.exists(one) and os.path.exists(two) and not r.skipped


def test_folder_and_file_ticks_are_checked_together(tmp_path):
    album(tmp_path / "one")
    album(tmp_path / "two")
    res = dupes.scan([str(tmp_path)], Progress())
    one, f = str(tmp_path / "one"), str(tmp_path / "two" / "1.jpg")
    assert len(dupes.conflicts(res, [f], [one])) == 1
    assert dupes.freed(res, [str(tmp_path / "one" / "1.jpg")], [one]) == 3 * 3000 + 4 * 999


def test_folder_with_a_new_file_is_kept(tmp_path):
    album(tmp_path / "one")
    album(tmp_path / "two")
    res = dupes.scan([str(tmp_path)], Progress())
    new = put(tmp_path / "one" / "new.txt")
    r = dupes.clean(res, [], [str(tmp_path / "one")], Progress(), PERMANENT)
    assert new.exists() and (tmp_path / "one" / "0.jpg").exists() and reasons(r) == ["changed since the scan"]


def test_folder_inside_its_only_twin(tmp_path):
    put(tmp_path / "outer" / "inner" / "x")
    put(tmp_path / "y")                                        # same contents, so x has a digest
    assert dupes.scan([str(tmp_path)], Progress()).folders == []


def test_stop_button(tmp_path):
    put(tmp_path / "a")
    p = Progress()
    p.cancelled = True
    with pytest.raises(fsutil.Cancelled):
        dupes.scan([str(tmp_path)], p)
