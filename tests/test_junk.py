import os

import pytest
from conftest import old, put, reasons

from cleaner import junk
from cleaner.fsutil import Progress
from cleaner.remove import PERMANENT

DAY = 86400


@pytest.fixture
def user(tmp_path):
    """A made-up Windows user; the scan is told to look here instead of the real folders."""
    env = {"LOCALAPPDATA": "L", "APPDATA": "R", "USERPROFILE": "H", "SystemRoot": "W", "ProgramData": "P"}
    env = {k: str(tmp_path / v) for k, v in env.items()}
    env["TEMP"] = str(tmp_path / "L" / "Temp")
    for v in env.values():
        os.makedirs(v)
    return tmp_path, env


def by_id(env):
    return {c.id: c for c in junk.scan(Progress(), env)}


def test_scan_finds_and_sorts_out(user):
    p, env = user
    put(p / "L/Temp/old.tmp", age=3 * DAY)
    put(p / "L/Temp/new.tmp")
    put(p / "L/Temp/_MEI000027fc2/python.dll")
    old(p / "L/Temp/_MEI000027fc2", 3 * DAY)
    put(p / "L/Temp/half/old", age=3 * DAY)
    put(p / "L/Temp/half/new")
    put(p / "L/pip/cache/http/x")
    put(p / "H/.cargo/registry/cache/y")
    put(p / "H/.cargo/bin/cargo.exe")
    put(p / "H/.rustup/toolchains/stable/rustc.exe")
    put(p / "H/.flet/client/flet-desktop-full-1.1.2/flet/flet.exe")
    put(p / "H/.flet/client/flet-desktop-full-1.1.2-00905dbc8f9a/flet/flet.exe")
    old(p / "H/.flet/client", 3 * DAY)
    put(p / "R/discord/Local State")
    put(p / "R/discord/Cache/data_0")
    put(p / "R/discord/Local Storage/leveldb/keep")
    put(p / "R/notelectron/Cache/keep")
    put(p / "L/App/logs/app.log", age=30 * DAY)
    put(p / "L/App/logs/000003.log", age=30 * DAY)
    put(p / "L/Microsoft/Windows/Explorer/thumbcache_96.db")
    put(p / "L/Microsoft/Windows/Explorer/other.db")
    c = by_id(env)
    names = {k: sorted(os.path.basename(i.path) for i in v.items) for k, v in c.items()}
    assert names["temp"] == ["old.tmp"] and c["temp"].recent == 2
    assert names["mei"] == ["_MEI000027fc2"]
    assert names["flet"] == ["flet-desktop-full-1.1.2-00905dbc8f9a"]        # not the shared, downloaded one
    assert names["packages"] == ["cache", "http"]
    assert names["browser"] == ["data_0"]
    assert names["logs"] == ["app.log"]
    assert names["thumbs"] == ["thumbcache_96.db"]
    assert not c["bin"].items
    assert not any(c[k].ticked for k in ("packages", "bin", "logs"))


def test_clean_removes_only_the_picked_items(user):
    p, env = user
    put(p / "L/Temp/a.tmp", age=3 * DAY)
    put(p / "L/Temp/b.tmp", age=3 * DAY)
    cat = by_id(env)["temp"]
    a = next(i for i in cat.items if i.path.endswith("a.tmp"))
    r = junk.clean([(cat, a)], PERMANENT, Progress())
    assert [os.path.basename(x) for x, _ in r.removed] == ["a.tmp"] and (p / "L/Temp/b.tmp").exists()


def test_temp_item_touched_after_the_scan_is_kept(user):
    p, env = user
    f = put(p / "L/Temp/a.tmp", age=3 * DAY)
    cat = by_id(env)["temp"]
    os.utime(f)
    assert reasons(junk.clean([(cat, cat.items[0])], PERMANENT, Progress())) == ["changed recently"] and f.exists()
