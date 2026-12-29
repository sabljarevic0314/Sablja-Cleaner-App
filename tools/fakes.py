"""Made-up browser profiles and registry entries for the tests and the demo."""

import contextlib
import sqlite3
import struct
import winreg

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
