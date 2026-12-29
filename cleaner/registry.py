"""Registry entries that point at files which are gone. Everything removed is saved to a .reg file first."""

import os
import re
from dataclasses import dataclass, field
from datetime import datetime

from . import programs, reg, startup, store
from .fsutil import norm
from .remove import Report

BACKUPS = store.DATA / "registry backups"
_MS = r"Software\Microsoft\Windows"
_NAME = re.compile(r"\.(FriendlyAppName|ApplicationCompany)$")


@dataclass
class Item:
    key: str
    value: str | None              # None: the whole key
    label: str
    gone: str                      # the file that is missing
    allowed: bool = True           # False: needs administrator rights

    @property
    def id(self):
        return self.key, self.value


@dataclass
class Group:
    id: str
    title: str
    hint: str
    risk: str
    icon: str
    items: list = field(default_factory=list)


GROUPS = [
    Group("uninstall", "Programs that are already gone", "Still in the list of installed programs, but both the uninstaller and the program folder are missing.",
          "Low risk. If the program is still somewhere, it only disappears from the list of installed programs.", "DELETE_SWEEP"),
    Group("run", "Startup entries of missing programs", "Windows tries to start them at every sign-in and finds nothing.",
          "Low risk. A program that you install again adds its own entry.", "ROCKET_LAUNCH"),
    Group("paths", "Shortcuts for the Run box", "Names you can type after Win+R, pointing at a program that is gone.",
          "Low risk. Typing that name no longer does anything, which is already the case.", "TERMINAL"),
    Group("names", "Remembered program names", "Windows remembers the name and the compatibility check of every program you ever started.",
          "Low risk. Windows notes them again when it needs them.", "LABEL"),
    Group("dlls", "Shared files that are gone", "Counters for files that several programs once shared.",
          "Some risk. An old installer may complain about its counter. Needs administrator rights.", "EXTENSION"),
]
APP_PATHS = [rf"HKCU\{_MS}\CurrentVersion\App Paths", rf"HKLM\{_MS}\CurrentVersion\App Paths",
             r"HKLM\Software\WOW6432Node\Microsoft\Windows\CurrentVersion\App Paths"]
RUNS = [f"HKCU\\{startup.RUN}", f"HKLM\\{startup.RUN}", f"HKLM\\{startup.RUN32}"]
MUI = r"HKCU\Software\Classes\Local Settings\Software\Microsoft\Windows\Shell\MuiCache"
COMPAT = r"HKCU\Software\Microsoft\Windows NT\CurrentVersion\AppCompatFlags\Compatibility Assistant\Store"
DLLS = [rf"HKLM\{_MS}\CurrentVersion\SharedDLLs", r"HKLM\Software\WOW6432Node\Microsoft\Windows\CurrentVersion\SharedDLLs"]


def _gone(kind, key, value):
    """The missing file this entry points at, or None when the entry is fine or unclear."""
    if kind == "uninstall":
        v = {n.lower(): d for n, d, _ in reg.values(key)}
        command, folder = v.get("uninstallstring"), v.get("installlocation")
        if not v.get("displayname") or v.get("windowsinstaller") == 1 or v.get("systemcomponent") == 1 or not isinstance(command, str):
            return None
        exe = reg.split_command(command)[0]
        return exe if reg.missing(exe) and (not folder or reg.missing(folder)) else None
    if kind == "run":
        command = reg.get(key, value)
        path = reg.split_command(command)[0] if isinstance(command, str) else ""
    elif kind == "paths":
        path = reg.get(key, "")
        path = path if isinstance(path, str) else ""
    elif kind == "names":
        path = _NAME.sub("", value)
    else:
        path = value
    if kind != "run" and norm(os.path.expandvars(path).strip('"')).startswith(norm(os.environ.get("SystemRoot", r"C:\Windows")) + "\\"):
        return None                                    # Windows itself ships with entries like that
    return path.strip('"') if reg.missing(path) else None


def _candidates():
    """(kind, key, value, label): the only entries this module ever considers."""
    for root in programs.ROOTS:
        for s in reg.subkeys(root):
            yield "uninstall", f"{root}\\{s}", None, reg.get(f"{root}\\{s}", "DisplayName") or s
    for key in RUNS:
        for n, _, _ in reg.values(key):
            if n:
                yield "run", key, n, n
    for root in APP_PATHS:
        for s in reg.subkeys(root):
            yield "paths", f"{root}\\{s}", None, s
    for key, kind in ((MUI, "names"), (COMPAT, "names"), *((k, "dlls") for k in DLLS)):
        for n, _, _ in reg.values(key):
            if n:
                yield kind, key, n, _NAME.sub("", n)


def scan(progress):
    groups = {g.id: Group(g.id, g.title, g.hint, g.risk, g.icon) for g in GROUPS}
    rights = {}
    for kind, key, value, label in _candidates():
        progress.step(label)
        gone = _gone(kind, key, value)
        if gone:
            place = key if value is not None else key.rpartition("\\")[0]
            if place not in rights:
                rights[place] = reg.writable(place)
            groups[kind].items.append(Item(key, value, label, gone, rights[place]))
    return list(groups.values())


def clean(picked, progress):
    """picked: [(group id, item)]. Each entry is checked again, saved, and only then removed."""
    report, ok = Report(), []
    known = {(k, key, v) for k, key, v, _ in _candidates()}
    for kind, i in picked:
        progress.step(i.label)
        if (kind, i.key, i.value) not in known:
            report.skipped.append((i.label, "already gone"))
        elif not _gone(kind, i.key, i.value):
            report.skipped.append((i.label, "its file is back"))
        else:
            ok.append(i)
    drop(ok, report)
    return report


def drop(ok, report):
    """Save the entries (anything with key, value and label) to a backup file, then remove them."""
    if not ok:
        return
    BACKUPS.mkdir(parents=True, exist_ok=True)
    file, n = BACKUPS / f"{datetime.now():%Y-%m-%d %H.%M.%S}.reg", 2
    while file.exists():
        file, n = file.with_name(f"{file.stem} ({n}).reg"), n + 1
    lines = ["Windows Registry Editor Version 5.00", ""]
    for i in ok:
        lines += reg.export(i.key, i.value)
    file.write_text("\r\n".join(lines), encoding="utf-16", newline="")
    for i in ok:
        try:
            reg.drop_key(i.key) if i.value is None else reg.drop_value(i.key, i.value)
            report.removed.append((reg.full(i.key) + (f" : {i.value}" if i.value is not None else ""), 0))
        except OSError as ex:
            report.skipped.append((i.label, "no permission" if isinstance(ex, PermissionError) else ex.strerror or str(ex)))
