"""What an uninstalled program left behind: folders, shortcuts, its own registry keys and file types.

A folder or key counts only when it carries the program's exact name or was its install folder, and no program that is still
installed uses that name or folder. File types, menu entries and shortcuts count only when the file they open is surely gone."""

import os
import re
import stat
import struct
import sys
from dataclasses import dataclass, field

from . import programs, reg, registry, remove, startup
from .fsutil import NO_ACCESS, inside, is_link, lock_state, measure, norm, profile_folder

CLASSES = [r"HKCU\Software\Classes", r"HKLM\Software\Classes"]
SOFTWARE = [r"HKCU\Software", r"HKCU\Software\WOW6432Node", r"HKLM\Software", r"HKLM\Software\WOW6432Node"]
# names that belong to Windows or to many programs at once
SHARED = {"adobe", "amd", "appdata", "application", "applications", "apps", "bin", "cache", "caches", "classes", "clients", "commonfiles",
          "comms", "config", "crashdumps", "data", "default", "desktop", "docs", "documents", "dotnet", "downloads", "drivers", "fonts",
          "games", "google", "history", "installer", "installshieldinstallationinformation", "intel", "internetexplorer", "java", "khronos",
          "local", "locallow", "logs", "media", "modifiablewindowsapps", "mozilla", "nvidia", "nvidiacorporation", "odbc", "openssh", "oracle",
          "packagecache", "packages", "partner", "policies", "program", "programfiles", "programs", "publishers", "python",
          "registeredapplications", "roaming", "setup", "software", "startmenu", "startup", "system", "system32", "temp", "tools",
          "uninstall", "uninstallinformation", "update", "updates", "user", "users", "virtualstore", "wow6432node"}


@dataclass
class Gone:
    """A program that was uninstalled, or just a name the user typed."""
    name: str
    publisher: str = ""
    places: list = field(default_factory=list)     # folders it was in
    key: str = ""                                  # its entry in the list of installed programs


@dataclass
class Item:
    label: str
    detail: str = ""
    path: str = ""                                 # a file or folder, or:
    key: str = ""                                  # a registry key,
    value: str | None = None                       # or one value in it
    size: int = 0
    allowed: bool = True                           # False: needs administrator rights

    @property
    def id(self):
        return self.path or (self.key, self.value)


FOLDERS = ("folders", "Folders", "Folders with the program's name, or the one it was installed in.",
           "Some risk. They can hold your settings, saved games, projects or profiles. They go to the Recycle Bin.", "FOLDER")
LINKS = ("links", "Shortcuts", "In the Start menu, on the desktop or on the taskbar; the program they open is gone.",
         "Low risk. They no longer open anything. They go to the Recycle Bin.", "SHORTCUT")
SETTINGS = ("settings", "Registry settings", "What the program noted for itself, or told Windows about itself.",
            "Low risk. Its settings or licence key are lost if you install it again. Saved to a backup file first.", "APP_REGISTRATION")
TYPES = ("types", "File types and right-click menus", "Entries that open a file with the program that is gone.",
         "Low risk. Files that still ask for this program will ask you what to open them with. Saved to a backup file first.", "INSERT_DRIVE_FILE")


# ----- names -----
def _words(text):
    return re.findall(r"(?:[^\W_]|[+#])+", text.lower())


def _plain(text):
    return "".join(_words(text))


def _short(name):
    """The name without version, bits and what is in brackets."""
    parts = re.sub(r"\([^)]*\)|\[[^\]]*\]", " ", name).split()
    while len(parts) > 1 and re.fullmatch(r"[-–]|v?\d[\w.]*|x64|x86|win\d+|(32|64)-?bit|version|\w\w-\w\w", parts[-1], re.I):
        parts.pop()
    return " ".join(parts)


def _usable(plain):
    return len(plain) >= 3 and plain not in SHARED and not plain.isdigit() and not plain.startswith(("microsoft", "windows"))


def _names(gone):
    """Every way the program writes its own name: {plain: words}."""
    out = [gone.name, _short(gone.name)]
    sub = gone.key.rpartition("\\")[2]
    if sub and "{" not in sub:
        out.append(re.sub(r"_is1$", "", sub))
    own = f" {' '.join(_words(gone.name))} "
    out += [b for b in (os.path.basename(p) for p in gone.places) if _words(b) and f" {' '.join(_words(b))} " in own]
    return {_plain(n): " ".join(_words(n)) for n in out if _usable(_plain(n))}


def _in_publisher(gone):
    """(names of the maker's folder, names of the program inside it), as in Google\\Chrome."""
    maker, name = _words(gone.publisher), _words(_short(gone.name))
    if not maker or maker[0] in ("microsoft", "windows"):
        return set(), {}
    same = 0
    while same < min(len(maker), len(name) - 1) and maker[same] == name[same]:
        same += 1
    out = {"".join(name): " ".join(name)}
    if same:
        out["".join(name[same:])] = " ".join(name)     # to compare with other programs the whole name counts
    return {"".join(maker), maker[0]}, {k: v for k, v in out.items() if len(k) >= 2}


def _installed(but=""):
    """[(name, folders)] of everything still installed, hidden parts included."""
    out = []
    for root in programs.ROOTS:
        for sub in reg.subkeys(root):
            key = f"{root}\\{sub}"
            v = {n.lower(): d for n, d, _ in reg.values(key)}
            if key != but and isinstance(v.get("displayname"), str):
                out.append((v["displayname"], programs.places(v)))
    return out


# ----- places -----
def _dirs(env):
    def at(name, *more):
        return [os.path.normpath(os.path.join(env[name], *more))] if env.get(name) else []
    apps = [*at("ProgramFiles"), *at("ProgramFiles(x86)"), *at("ProgramW6432"), *at("LOCALAPPDATA", "Programs")]
    data = [*at("LOCALAPPDATA"), *at("APPDATA"), *at("LOCALAPPDATA", "..", "LocalLow"), *at("ProgramData")]
    menus = [*at("APPDATA", "Microsoft", "Windows", "Start Menu", "Programs"), *at("ProgramData", "Microsoft", "Windows", "Start Menu", "Programs")]
    desks = [*at("USERPROFILE", "Desktop"), *at("PUBLIC", "Desktop"), *at("OneDrive", "Desktop"),
             *at("APPDATA", "Microsoft", "Internet Explorer", "Quick Launch")]
    return [list({norm(p): p for p in group}.values()) for group in (apps, data, menus, desks)]


def _subfolders(path):
    try:
        with os.scandir(path) as found:
            return [e for e in found if e.is_dir(follow_symlinks=False) and not is_link(e.stat(follow_symlinks=False))]
    except OSError:
        return []


def _in_use(path, others):
    """An installed program, or this app, lives in this folder."""
    p = norm(path)
    return any(norm(o) == p or inside(o, path) for _, places in others for o in places) or inside(sys.executable, path)


def _was_its_own(place, apps, names):
    """The install folder, when it surely belonged to this program alone."""
    if not re.match(r"[A-Za-z]:\\.+", place):
        return False
    for root in apps:
        if inside(place, root):
            return _plain(os.path.relpath(place, root).split("\\")[0]) not in SHARED
    windows = os.environ.get("SystemRoot", r"C:\Windows")
    return _plain(os.path.basename(place)) in names and not inside(place, windows) and not profile_folder(place)


# ----- shortcuts -----
def target(path):
    """The file a .lnk opens, or "" when it does not say so plainly."""
    try:
        with open(path, "rb") as f:
            raw = f.read(65536)
        size, flags = struct.unpack_from("<I16xI", raw)
        if size != 76 or not flags & 2:
            return ""
        at = 76 + (2 + struct.unpack_from("<H", raw, 76)[0] if flags & 1 else 0)
        _, head, what, _, base, _, suffix = struct.unpack_from("<7I", raw, at)
        if not what & 1:
            return ""
        if head >= 0x24:
            base, suffix = struct.unpack_from("<2I", raw, at + 28)

            def text(o):
                end = o
                while raw[end:end + 2] not in (b"\0\0", b""):
                    end += 2
                return raw[o:end].decode("utf-16-le", "replace")
        else:
            def text(o):
                return raw[o:raw.index(b"\0", o)].decode("mbcs", "replace")
        return text(at + base) + text(at + suffix)
    except (OSError, struct.error, ValueError):
        return ""


def _links(folder, deep=True):
    for here, dirs, files in os.walk(folder):
        dirs[:] = [d for d in dirs if deep and not is_link(os.lstat(os.path.join(here, d)))]
        yield from (os.path.join(here, f) for f in files if f.lower().endswith(".lnk"))


def _only_dead_shortcuts(folder):
    """True only when a folder contains dead shortcuts and nothing else."""
    try:
        with os.scandir(folder) as it:
            entries = list(it)
    except OSError:
        return False
    found = False
    for e in entries:
        try:
            st = e.stat(follow_symlinks=False)
        except OSError:
            return False
        if is_link(st):
            return False
        if stat.S_ISDIR(st.st_mode):
            if not _only_dead_shortcuts(e.path):
                return False
            found = True
        elif stat.S_ISREG(st.st_mode) and e.name.lower().endswith(".lnk"):
            if not reg.missing(target(e.path)):
                return False
            found = True
        else:
            return False
    return found


# ----- file types -----
def _exe(command):
    return reg.split_command(command)[0] if isinstance(command, str) else ""


def _verbs(key):
    """[(key of the menu entry, program it starts)]"""
    out = []
    for v in reg.subkeys(key + "\\shell"):
        command = reg.get(f"{key}\\shell\\{v}\\command", "")
        if command:
            out.append((f"{key}\\shell\\{v}", _exe(command)))
    return out


def _types(names, ours, progress):
    """File types and menu entries whose program is gone: [(key, value, missing file)]."""
    dead = {}
    for root in CLASSES:
        tops = reg.subkeys(root)
        subs = [f"{box}\\{s}" for box in ("Applications", "SystemFileAssociations") for s in reg.subkeys(f"{root}\\{box}")]
        for n, name in enumerate([*tops, *subs, "Directory\\Background"]):
            progress.step(name, n, len(tops) + len(subs) + 1)
            key, box = f"{root}\\{name}", name.partition("\\")[0]
            if name in ("CLSID", "Interface", "WOW6432Node", "TypeLib", "Local Settings"):
                continue
            verbs = _verbs(key)
            gone = [(k, x) for k, x in verbs if reg.missing(x)]
            named = name[0] not in ".*" and (_plain(name) in names or _plain(name.split(".")[0]) in names) and "\\" not in name
            if named and not verbs:
                icon = reg.get(key + "\\DefaultIcon", "")
                x = icon.rpartition(",")[0] or icon if isinstance(icon, str) else ""
                gone = [(key, x)] if reg.missing(x) else []
            own_exe = box == "Applications" and any(ours(x) for _, x in gone)
            if gone and len(gone) >= len(verbs) and (named or own_exe):
                dead[key] = (None, gone[0][1])                          # nothing in it works any more
            else:
                dead |= {k: (None, x) for k, x in gone if ours(x)}      # someone else's type, with our menu entry
    ids = {k.rpartition("\\")[2].lower() for k in dead if k.count("\\") == 3}
    out = [(k, v, x) for k, (v, x) in dead.items()]
    for root in CLASSES if ids else ():
        for ext in reg.subkeys(root):
            if ext.startswith("."):
                key = f"{root}\\{ext}\\OpenWithProgids"
                out += [(key, v, "its file type") for v, _, _ in reg.values(key) if v.lower() in ids]
    return out


# ----- all of it -----
def find(gone, progress, env=None):
    """(groups, names of installed programs because of which the program's name was not used)"""
    env = env or os.environ
    others = _installed(gone.key)
    spoken = [(n, f" {' '.join(_words(n))} ") for n, _ in others]
    names, (makers, inner), still = _names(gone), _in_publisher(gone), set()

    def free(table):
        out = set()
        for plain, words in table.items():
            clash = {n for n, text in spoken if f" {words} " in text or _plain(n) == plain}
            still.update(clash)
            if not clash:
                out.add(plain)
        return out
    names, inner = free(names), free(inner)
    apps, data, menus, desks = _dirs(env)

    # folders
    old = [p for p in gone.places if _was_its_own(p, apps, names) and not _in_use(p, others)]
    bases = [*old, *(os.path.join(a, n) for a in apps for n in (gone.name, _short(gone.name)) if _plain(n) in names)]
    folders = {norm(p): p for p in old if os.path.isdir(p)}
    for root in dict.fromkeys([*apps, *data]):
        progress.step(root)
        for e in _subfolders(root):
            plain = _plain(e.name)
            hit = [e] if plain in names else []
            if plain in makers and inner:
                hit += [s for s in _subfolders(e.path) if _plain(s.name) in inner]
            for h in hit:
                if not _in_use(h.path, others):
                    folders[norm(h.path)] = h.path
                    if root in apps:
                        bases.append(h.path)
    tops = [p for p in folders.values() if not any(inside(p, o) for o in folders.values())]

    def ours(path):
        return any(inside(path, b) for b in bases)

    def dead(link):
        to = target(link)
        return to if to and reg.missing(to) and (ours(to) or _plain(os.path.splitext(os.path.basename(link))[0]) in names) else ""

    def thing(path, detail=""):
        tree = measure(path, progress)
        n = len(tree.files)
        return Item(path, detail or (f"{n:,} file{'' if n == 1 else 's'}" if n else "empty"), path=path, size=tree.size,
                    allowed=lock_state(path) != NO_ACCESS)

    # shortcuts
    links = []
    for menu in menus:
        whole = [e.path for e in _subfolders(menu) if _plain(e.name) in names
                 and _only_dead_shortcuts(e.path) and not _in_use(e.path, others)]
        links += [thing(p) for p in whole]
        links += [thing(x, f"missing: {dead(x)}") for x in _links(menu) if not any(inside(x, w) for w in whole) and dead(x)]
    for desk in desks:
        links += [thing(x, f"missing: {dead(x)}") for x in _links(desk, deep=desk.endswith("Quick Launch")) if dead(x)]

    # registry
    keys = []
    for root in SOFTWARE:
        for s in reg.subkeys(root):
            if _plain(s) in names:
                keys.append((f"{root}\\{s}", None, ""))
            if _plain(s) in makers and inner:
                keys += [(f"{root}\\{s}\\{x}", None, "") for x in reg.subkeys(f"{root}\\{s}") if _plain(x) in inner]
        if root.endswith("WOW6432Node"):
            continue                                   # Windows shows the two below there a second time
        for kind in reg.subkeys(f"{root}\\Clients"):
            keys += [(f"{root}\\Clients\\{kind}\\{x}", None, "") for x in reg.subkeys(f"{root}\\Clients\\{kind}") if _plain(x) in names]
        keys += [(f"{root}\\RegisteredApplications", v, "") for v, _, _ in reg.values(f"{root}\\RegisteredApplications") if _plain(v) in names]
    for root in registry.APP_PATHS:
        for s in reg.subkeys(root):
            x = reg.get(f"{root}\\{s}", "")
            if isinstance(x, str) and reg.missing(x) and ours(x.strip('"')):
                keys.append((f"{root}\\{s}", None, x))
    for key in registry.RUNS:
        keys += [(key, n, _exe(c)) for n, c, _ in reg.values(key) if n and reg.missing(_exe(c)) and ours(_exe(c))]
    rights = {}

    def entry(key, value, missing):
        place = key.rpartition("\\")[0] if value is None else key
        if place not in rights:
            rights[place] = reg.writable(place)
        return Item(key + (f" : {value}" if value is not None else ""), f"missing: {missing}" if missing else "", key=key, value=value,
                    allowed=rights[place] and (value is not None or reg.writable(key)))
    groups = [registry.Group(*about, items) for about, items in (
        (FOLDERS, [thing(p) for p in sorted(tops, key=str.lower)]), (LINKS, links),
        (SETTINGS, [entry(*k) for k in dict.fromkeys(keys)]), (TYPES, [entry(*t) for t in _types(names, ours, progress)]))]
    return groups, sorted(still)


def clean(gone, picked, progress, env=None):
    """Remove the picked items ({id}: from `find`). Everything is looked up again; what no longer counts as a leftover stays."""
    now = {i.id: i for g in find(gone, progress, env)[0] for i in g.items}
    report = remove.Report()
    report.skipped += [(i.label, "already gone or in use again") for i in picked if i.id not in now]
    ok = [now[i.id] for i in picked if i.id in now]
    registry.drop([i for i in ok if i.key], report)
    files = remove.remove([remove.Target(i.path, os.path.dirname(i.path)) for i in ok if i.path], remove.RECYCLE, progress)
    report.removed += files.removed
    report.skipped += files.skipped
    report.cancelled = files.cancelled
    return report
