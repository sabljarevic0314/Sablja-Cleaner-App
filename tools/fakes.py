"""Made-up browser profiles and registry entries for the tests and the demo."""

import contextlib
import os
import sqlite3
import struct
import winreg
from pathlib import Path

from cleaner import reg, registry, startup

UNINSTALL = r"HKCU\Software\Microsoft\Windows\CurrentVersion\Uninstall"


def _db(path, script):
    path.parent.mkdir(parents=True, exist_ok=True)
    with contextlib.closing(sqlite3.connect(path)) as db:
        db.executescript(f"BEGIN;{script}COMMIT;")
        db.commit()


def firefox(profile):
    """300 visited pages, two bookmarks (one of them visited), 40 cookies."""
    pages = "".join(f"INSERT INTO moz_places VALUES({n}, 'https://site{n}.example/', 3, 1, 99, 170000000, {1 if n < 3 else 0}, {n}, 0);" for n in range(1, 301))
    _db(profile / "places.sqlite", f"""
        CREATE TABLE moz_origins(id INTEGER PRIMARY KEY, host TEXT);
        CREATE TABLE moz_places(id INTEGER PRIMARY KEY, url TEXT, visit_count INTEGER, typed INTEGER, frecency INTEGER, last_visit_date INTEGER,
                                foreign_count INTEGER, origin_id INTEGER, recalc_frecency INTEGER);
        CREATE TABLE moz_historyvisits(id INTEGER PRIMARY KEY, place_id INTEGER);
        CREATE TABLE moz_inputhistory(place_id INTEGER, input TEXT);
        CREATE TABLE moz_annos(id INTEGER PRIMARY KEY, place_id INTEGER);
        CREATE TABLE moz_bookmarks(id INTEGER PRIMARY KEY, fk INTEGER, title TEXT);
        {pages}
        INSERT INTO moz_origins SELECT id, 'site' || id FROM moz_places;
        INSERT INTO moz_historyvisits SELECT id, id FROM moz_places;
        INSERT INTO moz_annos VALUES(1, 1), (2, 50);
        INSERT INTO moz_bookmarks VALUES(1, NULL, 'folder'), (2, 1, 'one'), (3, 2, 'two');""")
    _db(profile / "favicons.sqlite", "CREATE TABLE moz_icons(id INTEGER);")
    _db(profile / "cookies.sqlite", "CREATE TABLE moz_cookies(id INTEGER);" + "INSERT INTO moz_cookies VALUES(1);" * 40)
    (profile / "logins.json").write_text("passwords")


def chromium(profile):
    _db(profile / "History", "CREATE TABLE urls(id INTEGER);" + "INSERT INTO urls VALUES(1);" * 120)
    _db(profile / "Network" / "Cookies", "CREATE TABLE cookies(id INTEGER);" + "INSERT INTO cookies VALUES(1);" * 25)
    for name in ("Bookmarks", "Login Data", "Visited Links"):
        (profile / name).write_text(name)


def windows(app, folder):
    """Entries for a program that exists (`app`) and for one that is gone."""
    gone = r"C:\No Such Folder 7f3a\App\app.exe"
    run, approved = f"HKCU\\{startup.RUN}", f"HKCU\\{startup.APPROVED}\\Run"
    reg.put(run, "Good app", f'"{app}" /c exit')
    reg.put(run, "Sleeping app", f"{app} /c exit")
    reg.put(approved, "Sleeping app", struct.pack("<IQ", 3, 1), winreg.REG_BINARY)
    reg.put(run, "Dead app", f'"{gone}" -silent')
    reg.put(run, "Unplugged app", r"Q:\Games\game.exe")
    for name, command, where in (("Good", f'"{app}" /c exit', folder), ("Dead", f'"{gone}" /S', ""), ("Moved", f'"{gone}" /S', folder)):
        key = f"{UNINSTALL}\\{name}"
        reg.put(key, "DisplayName", f"{name} program")
        reg.put(key, "UninstallString", command)
        reg.put(key, "InstallLocation", where)
        reg.put(key, "Publisher", "Somebody")
        reg.put(key, "DisplayVersion", "1.0")
        reg.put(key, "EstimatedSize", 2048, winreg.REG_DWORD)
    reg.put(f"{UNINSTALL}\\Dead\\Inner", "Paths", ["a", "šljiva"], winreg.REG_MULTI_SZ)
    reg.put(f"{UNINSTALL}\\Dead\\Inner", "Raw", b"\0\1\2", winreg.REG_BINARY)
    reg.put(f"{UNINSTALL}\\Dead\\Inner", "Expand", "%TEMP%\\x", winreg.REG_EXPAND_SZ)
    reg.put(f"{UNINSTALL}\\Dead\\Inner", 'Quote " and \\', "two\nlines")
    reg.put(f"{UNINSTALL}\\Hidden", "DisplayName", "Hidden part")
    reg.put(f"{UNINSTALL}\\Hidden", "UninstallString", gone)
    reg.put(f"{UNINSTALL}\\Hidden", "SystemComponent", 1, winreg.REG_DWORD)
    reg.put(f"{registry.APP_PATHS[0]}\\dead.exe", "", gone)
    reg.put(f"{registry.APP_PATHS[0]}\\good.exe", "", app)
    reg.put(registry.MUI, gone + ".FriendlyAppName", "Dead app")
    reg.put(registry.MUI, app + ".FriendlyAppName", "Good app")
    reg.put(registry.MUI, "LangID", b"\t\4", winreg.REG_BINARY)
    reg.put(registry.DLLS[0], r"C:\Windows\no-such-file.dll", 1, winreg.REG_DWORD)


def link(path, to):
    """A shortcut with nothing but its target."""
    text = to.encode("mbcs") + b"\0"
    info = struct.pack("<7I", 28 + 17 + len(text) + 1, 28, 1, 28, 45, 0, 45 + len(text)) + struct.pack("<4IB", 17, 3, 0, 16, 0) + text + b"\0"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(struct.pack("<I16sI52x", 76, bytes.fromhex("0114020000000000c000000000000046"), 2) + info)


def leftovers(env):
    """What the made-up player "Zamp" by Zed Sounds left behind after it was uninstalled, next to things of other programs."""
    e = {k: Path(v) for k, v in env.items()}
    home, exe = e["ProgramFiles(x86)"] / "Zamp", str(e["ProgramFiles(x86)"] / "Zamp" / "zamp.exe")
    alive = os.path.join(os.environ["SystemRoot"], "System32", "cmd.exe")
    (home / "Plugins").mkdir(parents=True)
    for p in (e["APPDATA"] / "Zamp/settings.ini", e["LOCALAPPDATA"] / "Zed Sounds/Zamp/cache.db", e["LOCALAPPDATA"] / "Zed Sounds/Other/x",
              e["ProgramFiles"] / "Zampler/x.dll", e["ProgramData"] / "Else/zamp.txt"):
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"x" * 3000)
    menu = e["APPDATA"] / "Microsoft/Windows/Start Menu/Programs"
    link(menu / "Zamp" / "Zamp.lnk", exe)
    link(menu / "Zamp" / "Uninstall.lnk", str(home / "un.exe"))
    link(menu / "Other.lnk", alive)
    link(e["USERPROFILE"] / "Desktop" / "Zamp.lnk", exe)
    link(e["USERPROFILE"] / "Desktop" / "Else.lnk", r"C:\No Such Folder 7f3a\else.exe")
    types = r"HKLM\Software\Classes"
    for t in ("MP3", "OGG"):
        reg.put(f"{types}\\Zamp.File.{t}", "", f"{t} file")
        reg.put(f"{types}\\Zamp.File.{t}\\DefaultIcon", "", f"{exe},1")
        for verb in ("open", "Enqueue"):
            reg.put(f"{types}\\Zamp.File.{t}\\shell\\{verb}\\command", "", f'"{exe}" "%1"')
    reg.put(f"{types}\\.mp3\\OpenWithProgids", "Zamp.File.MP3", "")
    reg.put(f"{types}\\.mp3\\OpenWithProgids", "Other.mp3", "")
    reg.put(f"{types}\\Directory\\shell\\Zamp.Play\\command", "", f'"{exe}" "%1"')
    reg.put(f"{types}\\Directory\\shell\\cmd\\command", "", f"{alive} /k")
    reg.put(f"{types}\\feed\\shell\\open\\command", "", f"{exe} %1")
    reg.put(f"{types}\\feed", "URL Protocol", "")
    reg.put(f"{types}\\Zamp.Live\\shell\\open\\command", "", f"{alive} %1")                       # its name, but it works
    reg.put(f"{types}\\Zampler.Doc\\shell\\open\\command", "", r"C:\No Such Folder 7f3a\zampler.exe %1")   # not its name
    reg.put(r"HKCU\Software\Classes\Applications\zamp.exe\shell\open\command", "", f'"{exe}" "%1"')
    reg.put(r"HKCU\Software\Zamp", "Volume", 7, winreg.REG_DWORD)
    reg.put(r"HKLM\Software\Zed Sounds\Zamp\Sub", "Key", "š")
    reg.put(r"HKLM\Software\Zed Sounds\Other", "Key", "1")
    reg.put(f"{registry.APP_PATHS[0]}\\zamp.exe", "", exe)
    reg.put(registry.RUNS[0], "Zamp Agent", f'"{exe}" -tray')
