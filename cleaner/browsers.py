"""Browsing history and cookies. Bookmarks, passwords, open tabs and settings are never touched. Removed for good."""

import contextlib
import glob
import os
import sqlite3
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from .fsutil import Progress, lock_state
from .remove import PERMANENT, Report, Target, remove

CHROMIUM = [("Google Chrome", "LOCALAPPDATA", "Google/Chrome/User Data"), ("Microsoft Edge", "LOCALAPPDATA", "Microsoft/Edge/User Data"),
            ("Brave", "LOCALAPPDATA", "BraveSoftware/Brave-Browser/User Data"), ("Vivaldi", "LOCALAPPDATA", "Vivaldi/User Data"),
            ("Chromium", "LOCALAPPDATA", "Chromium/User Data"), ("Opera", "APPDATA", "Opera Software/Opera Stable"),
            ("Opera GX", "APPDATA", "Opera Software/Opera GX Stable")]
FIREFOX = [("Firefox", "APPDATA", "Mozilla/Firefox"), ("LibreWolf", "APPDATA", "librewolf"), ("Waterfox", "APPDATA", "Waterfox"),
           ("Zen Browser", "APPDATA", "zen")]
# The first file of each list is the one a running browser holds open. Firefox keeps bookmarks in places.sqlite: see forget().
FILES = {("chromium", "history"): ["History", "History-journal", "Visited Links", "Top Sites", "Top Sites-journal", "Shortcuts",
                                   "Shortcuts-journal", "Favicons", "Favicons-journal", "Network Action Predictor",
                                   "Network Action Predictor-journal"],
         ("chromium", "cookies"): ["Network/Cookies", "Network/Cookies-journal"],
         ("firefox", "history"): ["places.sqlite", "favicons.sqlite", "favicons.sqlite-wal", "favicons.sqlite-shm"],
         ("firefox", "cookies"): ["cookies.sqlite", "cookies.sqlite-wal", "cookies.sqlite-shm"]}
COUNT = {("chromium", "history"): "SELECT count(*) FROM urls", ("chromium", "cookies"): "SELECT count(*) FROM cookies",
         ("firefox", "history"): "SELECT count(*) FROM moz_places WHERE last_visit_date IS NOT NULL",
         ("firefox", "cookies"): "SELECT count(*) FROM moz_cookies"}
NAMES = {"history": ("History", "page", "Pages you visited and the list of downloads. The downloaded files stay."),
         "cookies": ("Cookies", "cookie", "Signs you out of most websites.")}


@dataclass
class Item:
    browser: str
    engine: str
    kind: str                      # history or cookies
    profile: str                   # folder
    count: int | None              # None: could not be read
    size: int
    busy: bool                     # the browser is open

    @property
    def id(self):
        return self.profile, self.kind

    def files(self):
        return [p for f in FILES[self.engine, self.kind] if os.path.isfile(p := os.path.join(self.profile, *f.split("/")))]


@dataclass
class Group:
    title: str
    items: list = field(default_factory=list)


def _count(item):
    """How many entries, read without disturbing the browser."""
    try:
        with contextlib.closing(sqlite3.connect(Path(item.files()[0]).as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
            return db.execute(COUNT[item.engine, item.kind]).fetchone()[0]
    except (sqlite3.Error, OSError, IndexError):
        return None


def scan(progress, env=None):
    env, out = env or os.environ, []
    for engine, browsers in (("chromium", CHROMIUM), ("firefox", FIREFOX)):
        for name, base, sub in browsers:
            home = os.path.join(env.get(base) or "", *sub.split("/"))
            e = glob.escape(home)
            dirs = [home, *glob.glob(e + r"\Default"), *glob.glob(e + r"\Profile *")] if engine == "chromium" else glob.glob(e + r"\Profiles\*")
            for d in dirs:
                g = Group(name)
                for kind in NAMES:
                    progress.step(d)
                    i = Item(name, engine, kind, d, None, 0, False)
                    files = i.files()
                    if not files or not files[0].endswith(FILES[engine, kind][0].split("/")[-1]):
                        continue
                    i.size, i.busy, i.count = sum(os.path.getsize(f) for f in files), bool(lock_state(files[0])), _count(i)
                    if i.count != 0:
                        g.items.append(i)
                if g.items:
                    out.append(g)
    names = Counter(g.title for g in out)
    for g in out:
        if names[g.title] > 1:
            g.title += f" ({os.path.basename(g.items[0].profile)})"
    return out


def forget(path):
    """Cut the history out of Firefox's places.sqlite; bookmarks are in the same file and stay. All of it happens, or nothing."""
    with contextlib.closing(sqlite3.connect(path, timeout=1, isolation_level=None)) as db:
        def marks():
            return db.execute("SELECT count(*), count(p.id) FROM moz_bookmarks b LEFT JOIN moz_places p ON p.id = b.fk").fetchone()
        db.execute("PRAGMA secure_delete = ON")
        db.execute("BEGIN EXCLUSIVE")
        try:
            before = marks()
            tables = {n for n, in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
            columns = {c[1] for c in db.execute("PRAGMA table_info(moz_places)")}
            for t in ("moz_historyvisits", "moz_historyvisits_extra", "moz_inputhistory", "moz_places_metadata", "moz_places_metadata_search_queries"):
                if t in tables:
                    db.execute(f"DELETE FROM {t}")
            db.execute("DELETE FROM moz_places WHERE foreign_count = 0 AND id NOT IN (SELECT fk FROM moz_bookmarks WHERE fk IS NOT NULL)")
            db.execute("UPDATE moz_places SET visit_count = 0, typed = 0, last_visit_date = NULL, frecency = -1"
                       + (", recalc_frecency = 1" if "recalc_frecency" in columns else ""))
            for t in ("moz_annos", "moz_places_extra"):
                if t in tables:
                    db.execute(f"DELETE FROM {t} WHERE place_id NOT IN (SELECT id FROM moz_places)")
            if "moz_origins" in tables and "origin_id" in columns:
                db.execute("DELETE FROM moz_origins WHERE id NOT IN (SELECT origin_id FROM moz_places WHERE origin_id IS NOT NULL)")
            if marks() != before:
                raise sqlite3.DatabaseError("a bookmark would have been lost")
            db.execute("COMMIT")
        except BaseException:
            db.execute("ROLLBACK")
            raise
        db.execute("VACUUM")
        db.execute("PRAGMA wal_checkpoint(TRUNCATE)")


def clean(items, progress):
    report = Report()
    for i in items:
        name, files = f"{i.browser} {NAMES[i.kind][0].lower()} ({i.profile})", i.files()
        progress.step(name)
        if not files:
            report.skipped.append((name, "already gone"))
        elif lock_state(files[0]):
            report.skipped.append((name, "the browser is open"))
        else:
            before = sum(os.path.getsize(f) for f in files)
            try:
                if (i.engine, i.kind) == ("firefox", "history"):
                    forget(files[0])
                    files = [f for f in files[1:] if os.path.exists(f)]
                r = remove([Target(f, i.profile) for f in files], PERMANENT, Progress())
                report.skipped += r.skipped
            except (sqlite3.Error, OSError) as ex:
                report.skipped.append((name, str(ex)))
                continue
            after = sum(os.path.getsize(f) for f in i.files())
            if not r.skipped:
                report.removed.append((name, max(0, before - after)))
    return report
