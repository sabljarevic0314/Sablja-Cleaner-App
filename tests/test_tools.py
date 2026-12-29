"""Startup, Uninstall, Browsers, Registry and deleting from Disk space. The registry tests run in a branch of their own."""

import contextlib
import os
import sqlite3
import subprocess
import sys
import uuid
import winreg
from pathlib import Path

import pytest
from conftest import SANDBOX, junction, put

sys.path.insert(0, str(SANDBOX.parent.parent / "tools"))
import fakes  # noqa: E402

from cleaner import browsers, programs, reg, registry, space, startup  # noqa: E402
from cleaner.fsutil import Progress  # noqa: E402

APP = r"C:\Windows\System32\cmd.exe"


@pytest.fixture
def windows(tmp_path, monkeypatch):
    base = r"Software\SabljaCleanerTest"
    monkeypatch.setattr(reg, "SANDBOX", f"{base}\\{uuid.uuid4().hex}")
    monkeypatch.setattr(registry, "BACKUPS", tmp_path / "backups")
    put(tmp_path / "Good" / "big.bin", b"x" * 9000)
    fakes.windows(APP, str(tmp_path / "Good"))
    yield tmp_path
    here = reg.SANDBOX
    assert here.startswith(base + "\\")
    for hive in ("HKCU", "HKLM"):
        if reg.exists(hive + "\\Software"):
            reg.drop_key(hive + "\\Software")
        with contextlib.suppress(OSError):
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, f"{here}\\{hive}")
    winreg.DeleteKey(winreg.HKEY_CURRENT_USER, here)
    with contextlib.suppress(OSError):                 # another test may still be using it
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, base)


def tree(key):
    return sorted(reg.values(key), key=str), {s: tree(f"{key}\\{s}") for s in reg.subkeys(key)}


# ----- startup -----
def test_startup_is_switched_not_deleted(windows):
    env = {"APPDATA": str(windows / "R"), "ProgramData": str(windows / "P")}
    put(windows / "R" / startup.FOLDER / "Note.lnk")
    put(windows / "R" / startup.FOLDER / "desktop.ini")
    found = {e.name: e for e in startup.scan(env=env)}
    assert {n: (e.on, e.gone) for n, e in found.items()} == {
        "Good app": (True, False), "Sleeping app": (False, False), "Dead app": (True, True), "Unplugged app": (True, False), "Note.lnk": (True, False)}
    before = reg.values(found["Good app"].source)
    for name in ("Good app", "Note.lnk"):
        assert startup.switch(found[name], False) is None
        assert {e.name: e.on for e in startup.scan(env=env)}[name] is False
    assert startup.switch(found["Sleeping app"], True) is None and found["Sleeping app"].on
    assert reg.values(found["Good app"].source) == before and (windows / "R" / startup.FOLDER / "Note.lnk").exists()
    reg.drop_value(found["Dead app"].source, "Dead app")
    assert startup.switch(found["Dead app"], False) == "it is no longer there"


# ----- uninstall -----
def test_programs_are_listed_and_only_their_own_uninstaller_is_started(windows, monkeypatch):
    started = []
    monkeypatch.setattr(programs, "launch", lambda exe, args="", verb="open": started.append((exe, args)))
    found = {p.name: p for p in programs.scan(Progress())}
    assert set(found) == {"Good program", "Dead program", "Moved program"}
    assert found["Dead program"].size == 2048 * 1024
    assert programs.uninstall(found["Good program"]) is None and started == [(APP, "/c exit")]
    assert programs.uninstall(found["Dead program"]) == "its uninstaller is missing" and len(started) == 1


def test_size_is_measured_unless_two_programs_share_the_folder(windows):
    sizes = {p.name: p.size for p in programs.scan(Progress())}
    assert sizes["Good program"] == 2048 * 1024                             # shares its folder with "Moved"
    reg.drop_key(f"{fakes.UNINSTALL}\\Moved")
    assert {p.name: p.size for p in programs.scan(Progress())}["Good program"] == 9000


@pytest.mark.parametrize("command, result", [
    (f'"{APP}" /x "a b"', (APP, '/x "a b"')), (f"{APP} /x", (APP, "/x")), (r"C:\Windows\System32\cmd /x", (APP, "/x")),
    (r"C:\No Such 7f3a\My App\un.exe /S", (r"C:\No Such 7f3a\My App\un.exe", "/S")), ("winget uninstall x", ("winget", "uninstall x"))])
def test_command_lines(command, result):
    exe, args = reg.split_command(command)
    assert (exe.lower(), args) == (result[0].lower(), result[1])


# ----- registry -----
def test_registry_lists_only_entries_whose_file_is_surely_gone(windows):
    found = {g.id: sorted(i.label for i in g.items) for g in registry.scan(Progress())}
    assert found == {"uninstall": ["Dead program"], "run": ["Dead app"], "paths": ["dead.exe"],
                     "names": [r"C:\No Such Folder 7f3a\App\app.exe"], "dlls": []}


def test_registry_backup_puts_everything_back(windows):
    whole = "HKCU\\Software"
    before = tree(whole)
    picked = [(g.id, i) for g in registry.scan(Progress()) for i in g.items]
    r = registry.clean(picked, Progress())
    assert len(r.removed) == 4 and not r.skipped and not any(g.items for g in registry.scan(Progress()))
    after = tree(whole)
    assert after != before and reg.get(f"HKCU\\{startup.RUN}", "Good app") and reg.exists(f"{fakes.UNINSTALL}\\Moved")
    [file] = registry.BACKUPS.iterdir()
    subprocess.run(["reg", "import", str(file)], check=True, capture_output=True)
    assert tree(whole) == before


def test_registry_entry_is_checked_again_before_it_goes(windows):
    picked = [(g.id, i) for g in registry.scan(Progress()) for i in g.items if g.id == "run"]
    reg.put(f"HKCU\\{startup.RUN}", "Dead app", APP)
    r = registry.clean(picked, Progress())
    assert [w for _, w in r.skipped] == ["its file is back"] and reg.get(f"HKCU\\{startup.RUN}", "Dead app") == APP
    made_up = registry.Item("HKCU\\Software", None, "everything", "x")
    assert registry.clean([("uninstall", made_up)], Progress()).removed == [] and not registry.BACKUPS.exists()


# ----- browsers -----
@pytest.fixture
def profiles(tmp_path):
    env = {"LOCALAPPDATA": str(tmp_path / "L"), "APPDATA": str(tmp_path / "R")}
    fox, brave = tmp_path / "R/librewolf/Profiles/abc.default", tmp_path / "L/BraveSoftware/Brave-Browser/User Data/Default"
    fakes.firefox(fox)
    fakes.chromium(brave)
    return env, fox, brave


def items(env):
    return {(g.title, i.kind): i for g in browsers.scan(Progress(), env) for i in g.items}


def test_history_goes_and_bookmarks_and_passwords_stay(profiles):
    env, fox, brave = profiles
    found = items(env)
    assert {k: i.count for k, i in found.items()} == {("LibreWolf", "history"): 300, ("LibreWolf", "cookies"): 40, ("Brave", "history"): 120,
                                                      ("Brave", "cookies"): 25}
    r = browsers.clean([i for (_, kind), i in found.items() if kind == "history"], Progress())
    assert len(r.removed) == 2 and not r.skipped
    with contextlib.closing(sqlite3.connect(fox / "places.sqlite")) as db:
        assert db.execute("SELECT url, visit_count, last_visit_date FROM moz_places").fetchall() == [
            ("https://site1.example/", 0, None), ("https://site2.example/", 0, None)]
        assert [db.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in ("moz_bookmarks", "moz_historyvisits", "moz_annos", "moz_origins")] == [3, 0, 1, 2]
        assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
    assert b"site77.example" not in (fox / "places.sqlite").read_bytes()
    assert (fox / "cookies.sqlite").exists() and (fox / "logins.json").exists()
    assert sorted(p.name for p in brave.iterdir()) == ["Bookmarks", "Login Data", "Network"]
    assert set(items(env)) == {("LibreWolf", "cookies"), ("Brave", "cookies")}


def test_open_browser_is_left_alone(profiles, exclusive):
    env, fox, brave = profiles
    found = items(env)
    exclusive(fox / "places.sqlite")
    exclusive(brave / "Network" / "Cookies")
    now = items(env)
    assert now["LibreWolf", "history"].busy and now["Brave", "cookies"].busy and not now["Brave", "history"].busy
    r = browsers.clean([found["LibreWolf", "history"], found["Brave", "cookies"]], Progress())
    assert [w for _, w in r.skipped] == ["the browser is open"] * 2 and (fox / "favicons.sqlite").exists()


def test_broken_history_file_is_not_changed(profiles):
    env, fox, _ = profiles
    with contextlib.closing(sqlite3.connect(fox / "places.sqlite")) as db:
        db.execute("DROP TABLE moz_bookmarks")
        db.commit()
    before = (fox / "places.sqlite").read_bytes()
    r = browsers.clean([items(env)["LibreWolf", "history"]], Progress())
    assert not r.removed and r.skipped and (fox / "places.sqlite").read_bytes() == before


# ----- deleting on the Disk space page -----
def test_what_can_not_be_deleted_by_hand():
    env = {"SystemRoot": r"C:\Windows", "ProgramFiles": r"C:\Program Files", "ProgramFiles(x86)": r"C:\Program Files (x86)", "ProgramData": r"C:\ProgramData",
           "LOCALAPPDATA": r"C:\Users\me\AppData\Local", "APPDATA": r"C:\Users\me\AppData\Roaming", "USERPROFILE": r"C:\Users\me"}
    for no in ("C:\\", "D:\\", r"C:\Windows", r"C:\windows\Temp\x", r"C:\Program Files\App\x.dll", r"C:\Program Files (x86)\Steam\steamapps\common\Game",
               r"D:\Program Files\x", r"C:\ProgramData\x", r"C:\Users", r"C:\Users\me", r"C:\Users\other", r"C:\Users\me\AppData", r"C:\Users\me\AppData\Local",
               r"C:\Users\me\AppData\LocalLow", r"C:\Users\me\AppData\Roaming\Microsoft\x", r"C:\Users\me\AppData\Local\Packages\x", r"C:\pagefile.sys",
               r"C:\Users\me\AppData\Local\Programs\App", r"D:\$RECYCLE.BIN\x", r"D:\System Volume Information", r"D:\WindowsApps\x",
               r"C:\Users\me\AppData\Local\Temp", os.path.join(os.path.expanduser("~"), "Documents")):
        assert space.forbidden(no, env), no
    for yes in (r"D:\Films", r"D:\big.iso", r"C:\Coding\old", r"C:\Users\me\Downloads\x.zip", r"C:\Users\me\AppData\Local\OldApp",
                r"D:\SteamLibrary\steamapps\common\Game", r"C:\Users\me\AppData\Local\Temp\x"):
        assert space.forbidden(yes, env) is None, yes
    assert space.warning(r"C:\Users\me\AppData\Local\OldApp") and space.warning(r"C:\Users\me\.cargo") and space.warning(r"D:\Films") is None


def test_deleted_folder_leaves_the_tree_and_the_sizes(tmp_path):
    put(tmp_path / "a" / "deep" / "big", b"x" * 9000)
    put(tmp_path / "a" / "small", b"x" * 1000)
    put(tmp_path / "b", b"x" * 500)
    root = space.scan(str(tmp_path), Progress())
    a = root.dirs[0]
    space.detach(a.dirs[0])
    assert (root.size, root.count, a.size, a.count, a.dirs) == (1500, 2, 1000, 1, [])
    space.detach(root.files[0])
    assert (root.size, root.files) == (1000, [])


def test_missing_is_only_true_when_it_is_certain(tmp_path):
    junction(tmp_path / "link", tmp_path)
    assert reg.missing(r"C:\No Such Folder 7f3a\x.exe") and not reg.missing(str(tmp_path / "link"))
    for unsure in ("", "x.exe", r"\\server\share\x.exe", r"Q:\x.exe", r"%NOPE%\x.exe", "C:\\"):
        assert not reg.missing(unsure), unsure
    assert Path(APP).exists() and not reg.missing(APP)
