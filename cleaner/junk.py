"""Junk that Windows and apps leave behind: where it is, how big it is, and which kinds are ticked at first."""

import fnmatch
import glob
import os
import re
import stat
import time
from dataclasses import dataclass, field

from . import remove
from .fsutil import canonical, is_link, measure, norm

HOUR, DAY = 3600, 86400


@dataclass
class Item:
    path: str
    root: str
    size: int
    files: int
    newest: float
    name: str = ""
    inside: list = field(default_factory=list)     # Recycle Bin: [(where it was, bytes, when deleted)]


@dataclass
class Category:
    id: str
    title: str
    hint: str
    risk: str                      # what can go wrong, in small print
    icon: str
    ticked: bool
    atomic: bool = False
    min_age: float = 0
    items: list = field(default_factory=list)
    recent: int = 0                # items left out because something in them changed recently
    unread: int = 0                # items (or parts of them) that need administrator rights to read

    @property
    def size(self):
        return sum(i.size for i in self.items)

    def target(self, item):
        return remove.Target(item.path, item.root, self.atomic, self.min_age)


BIN = "bin"
CATEGORIES = [
    Category("temp", "Temporary files", "Left in the Temp folders by programs. Only things untouched for a day.",
             "Low risk. An installer that is waiting for a restart may still need its files, so restart the PC first.",
             "SCHEDULE", True, min_age=DAY),
    Category("mei", "PyInstaller leftovers", "_MEI folders that single-file Python apps leave in Temp when they crash or "
             "are killed. Folders of running apps are skipped.",
             "Low risk. Nothing of yours is in them, and the app makes a new one at every start.",
             "EXTENSION_OFF", True, atomic=True, min_age=HOUR),
    Category("flet", "Unpacked Flet clients", "Each single-file Flet app unpacks its own copy of the window engine here. "
             "An app you still use unpacks it again by itself, offline.",
             "Low risk. The app's next start takes a little longer. If you deleted the app, its copy is of no use.",
             "UNARCHIVE", True, atomic=True, min_age=DAY),
    Category("crash", "Crash dumps and error reports", "Memory snapshots of crashed programs, for developers.",
             "No risk to your files. You lose the clues if you still want to find out why something crashed.",
             "BUG_REPORT", True),
    Category("thumbs", "Thumbnail and icon cache", "Explorer makes them again when you open a folder. Usually partly in use.",
             "No risk to your files. Folders full of pictures open slowly once, while the previews are made again.",
             "IMAGE", True),
    Category("shader", "Graphics shader cache", "Games and apps rebuild it; the first start afterwards can stutter.",
             "Low risk. Games may stutter or load longer the first time you play.",
             "VIDEOGAME_ASSET", True),
    Category("browser", "Browser and app caches", "Web caches of browsers and apps like Discord. Logins, history and "
             "settings are not touched.",
             "Low risk. Pages load slower once, and pictures seen before need the internet again.",
             "PUBLIC", True),
    Category("logs", "Old log files", "Log files of apps and Windows, older than a week.",
             "Some risk. A log can hold something you want, such as a chat, or the reason why a program or backup failed.",
             "ARTICLE", False, min_age=7 * DAY),
    Category("packages", "Package caches", "Gradle, Cargo, Rustup, pip, uv, Pub, npm and NuGet downloads.",
             "High risk for working offline. Your next build downloads gigabytes again, and fails without internet.",
             "INVENTORY_2", False),
    Category(BIN, "Recycle Bin", "Things you deleted earlier, from any program. They still take up space and can be put back until you empty it.",
             "Permanent. Nothing in it can be restored afterwards, so look through the list first.",
             "DELETE", False),
]

_CHROMIUM = ("Cache", "Code Cache", "GPUCache", "DawnCache", "DawnGraphiteCache", "DawnWebGPUCache", "GrShaderCache",
             "GraphiteDawnCache", "ShaderCache", "Media Cache")
_MEI = re.compile(r"_MEI[0-9A-Za-z]+$")
_FLET = re.compile(r"flet-desktop-.+-[0-9a-f]{12}$|\.trash-\w+$")
_DB_LOG = re.compile(r"^\d+\.log$", re.I)              # 000003.log belongs to a LevelDB database: never a log file


def _dirs(pattern):
    return [p for p in glob.glob(pattern, include_hidden=True) if os.path.isdir(p)]


def places(env):
    """{category id: [(folder, name filter)]}: every entry of the folder that passes the filter is one item."""
    local, roaming, home = env["LOCALAPPDATA"], env["APPDATA"], env["USERPROFILE"]
    win, data = env["SystemRoot"], env["ProgramData"]
    j = os.path.join
    temps = [env.get("TEMP") or j(local, "Temp"), j(local, "Temp"), j(win, "Temp")]

    def every(*paths):
        return [(p, None) for p in paths]

    web = []
    users = [j(local, *b.split("/"), "User Data") for b in
             ("Google/Chrome", "Microsoft/Edge", "BraveSoftware/Brave-Browser", "Vivaldi", "Chromium")]
    apps = [d for base in (local, roaming) for d in _dirs(j(glob.escape(base), "*"))
            if os.path.isfile(j(d, "Local State")) or os.path.isdir(j(d, "Local Storage"))]
    for u in users + apps:
        for prof in [u, *_dirs(j(glob.escape(u), "Default")), *_dirs(j(glob.escape(u), "Profile *")),
                     *_dirs(j(glob.escape(u), "Partitions", "*"))]:
            web += [j(prof, c) for c in _CHROMIUM]
    for fox in (j("Mozilla", "Firefox"), "librewolf"):
        for prof in _dirs(j(glob.escape(j(local, fox)), "Profiles", "*")):
            web += [j(prof, "cache2"), j(prof, "startupCache")]
    wer = [j(b, "Microsoft", "Windows", "WER", d) for b in (local, data) for d in ("ReportArchive", "ReportQueue", "Temp")]
    return {
        "temp": [(t, lambda n: not _MEI.match(n)) for t in temps],
        "mei": [(t, lambda n: bool(_MEI.match(n))) for t in temps],
        "flet": [(j(home, ".flet", "client"), lambda n: bool(_FLET.search(n)))],
        "crash": every(j(local, "CrashDumps"), j(win, "Minidump"), j(win, "LiveKernelReports"), *wer,
                       *[j(u, "Crashpad", "reports") for u in users + apps])
        + [(win, lambda n: n.lower() == "memory.dmp")],
        "thumbs": [(j(local, "Microsoft", "Windows", "Explorer"),
                    lambda n: fnmatch.fnmatch(n.lower(), "thumbcache_*.db") or fnmatch.fnmatch(n.lower(), "iconcache_*.db"))],
        "shader": every(j(local, "D3DSCache"), j(local, "AMD", "DxCache"), j(local, "AMD", "DxcCache"),
                        j(local, "AMD", "GLCache"), j(local, "AMD", "VkCache"), j(local, "NVIDIA", "DXCache"),
                        j(local, "NVIDIA", "GLCache")),
        "browser": every(*web),
        "logs": [(d, is_log) for d in log_dirs(local, roaming)] + [(j(win, "Logs", d), is_log) for d in ("CBS", "DISM")],
        "packages": every(j(home, ".gradle", "caches"), j(home, ".gradle", "wrapper", "dists"), j(home, ".cargo", "registry"),
                          j(home, ".cargo", "git"), j(home, ".rustup", "downloads"), j(home, ".rustup", "tmp"),
                          j(local, "pip", "cache"), j(local, "uv", "cache"), j(local, "Pub", "Cache"),
                          j(local, "npm-cache"), j(home, ".nuget", "packages")),
    }


def is_log(name):
    n = name.lower()
    return bool(re.search(r"\.log(\.\d+|\.old|\.gz)?$|\.etl$", n)) and not _DB_LOG.match(n)


def log_dirs(*bases):
    """Folders named log or logs, up to three levels below AppData\\Local and AppData\\Roaming."""
    out = []

    def look(d, depth):
        try:
            with os.scandir(d) as it:
                entries = list(it)
        except OSError:
            return
        for e in entries:
            try:
                st = e.stat(follow_symlinks=False)
            except OSError:
                continue
            if not stat.S_ISDIR(st.st_mode) or is_link(st):
                continue
            if e.name.lower() in ("log", "logs"):
                out.append(e.path)
            elif depth < 3 and e.name.lower() not in ("temp", "packages", "package cache"):
                look(e.path, depth + 1)
    for b in bases:
        look(b, 1)
    return out


def _collect(cat, where, seen, progress):
    for folder, wanted in where:
        root = canonical(folder)
        try:
            if is_link(os.lstat(folder)) or not os.path.isdir(root):
                continue
            with os.scandir(root) as it:
                entries = [e for e in it if wanted is None or wanted(e.name)]
        except FileNotFoundError:
            continue
        except OSError:
            cat.unread += 1
            continue
        for e in entries:
            progress.step(e.path)
            key = norm(e.path)
            try:
                st = e.stat(follow_symlinks=False)
                if key in seen or is_link(st) or (cat.id == "logs" and stat.S_ISDIR(st.st_mode)):
                    continue
            except OSError:
                cat.unread += 1
                continue
            seen.add(key)
            t = measure(e.path, progress)
            cat.unread += bool(t.errors)
            if t.errors and not t.files:
                continue
            if cat.min_age and time.time() - t.newest < cat.min_age:
                cat.recent += 1
                continue
            cat.items.append(Item(e.path, root, t.size, len(t.files), t.newest))
    cat.items.sort(key=lambda i: -i.size)


def scan(progress, env=None):
    """Fresh categories with their items. `env` replaces the environment (tests use a made-up user folder)."""
    real, env = env is None, env or os.environ
    where, seen, out = places(env), set(), []
    for n, c in enumerate(CATEGORIES):
        cat = Category(c.id, c.title, c.hint, c.risk, c.icon, c.ticked, c.atomic, c.min_age)
        progress.step(cat.title, n, len(CATEGORIES))
        if cat.id != BIN:
            _collect(cat, where[cat.id], seen, progress)
        elif real:
            for d in remove.fixed_drives():
                size, count = remove.bin_info(d)
                if count:
                    cat.items.append(Item(d, d, size, count, 0, f"Recycle Bin on {d[:2]}",
                                          remove.bin_contents(d)))
        out.append(cat)
    return out


def clean(picked, mode, progress):
    """picked: [(category, item)]. The Recycle Bin is emptied first, so what goes into it now can still be restored."""
    first = remove.Report()
    for cat, item in picked:
        if cat.id == BIN:
            if remove.bin_info(item.path) != (item.size, item.files):
                first.skipped.append((item.name, "changed since the scan"))       # something you have not seen is in it
            elif remove.empty_bin(item.path):
                first.removed.append((item.name, item.size))
            else:
                first.skipped.append((item.name, "Windows refused"))
    rest = remove.remove([c.target(i) for c, i in picked if c.id != BIN], mode, progress)
    rest.removed[:0], rest.skipped[:0] = first.removed, first.skipped
    return rest
