"""Installed programs. Removing one starts the program's own uninstaller, like Windows Settings does."""

import ctypes
import os
import re
from collections import Counter
from ctypes import wintypes
from dataclasses import dataclass, field

from . import reg, space
from .fsutil import Cancelled, Progress, _system_dirs, norm

ROOTS = [r"HKLM\Software\Microsoft\Windows\CurrentVersion\Uninstall",
         r"HKLM\Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall",
         r"HKCU\Software\Microsoft\Windows\CurrentVersion\Uninstall"]
_GUID = re.compile(r"\{[0-9A-Fa-f-]{36}\}")


@dataclass
class Program:
    name: str
    version: str
    publisher: str
    date: str                      # yyyymmdd or ""
    size: int
    folder: str
    command: str
    key: str
    places: list = field(default_factory=list)     # folders it says it is in, whether they exist or not


def _text(v):
    return v.strip().strip("\0") if isinstance(v, str) else ""


def _folder(path):
    """The install folder when it surely belongs to one program, else ""."""
    p = os.path.expandvars(path).strip().strip('"').rstrip("\\")
    if not re.match(r"[A-Za-z]:\\.+", p) or norm(p) in _system_dirs() or not os.path.isdir(p):
        return ""
    windows = norm(os.environ.get("SystemRoot", r"C:\Windows"))
    return "" if norm(p) == windows or norm(p).startswith(windows + "\\") else p


def places(v):
    """The folders an entry in the list of installed programs names: where it is, its uninstaller and its icon."""
    out = [_text(v.get("installlocation")).strip('"')]
    out += [os.path.dirname(reg.split_command(_text(c))[0]) for c in (v.get("uninstallstring"), re.sub(r",\s*-?\d+$", "", _text(v.get("displayicon"))))]
    return list({norm(p): p.rstrip("\\") for p in map(os.path.expandvars, out) if re.match(r"[A-Za-z]:\\.+", p)}.values())


def scan(progress):
    found = {}
    for root in ROOTS:
        for sub in reg.subkeys(root):
            key = f"{root}\\{sub}"
            v = {n.lower(): d for n, d, _ in reg.values(key)}
            name, command = _text(v.get("displayname")), _text(v.get("uninstallstring"))
            if not name or not command or v.get("systemcomponent") == 1 or v.get("parentkeyname") or v.get("noremove") == 1:
                continue
            if v.get("windowsinstaller") == 1 and _GUID.fullmatch(sub):
                command = f"msiexec.exe /X{sub}"
            size, date = v.get("estimatedsize"), _text(v.get("installdate"))
            found.setdefault((name, _text(v.get("displayversion")), command), Program(
                name, _text(v.get("displayversion")), _text(v.get("publisher")), date if re.fullmatch(r"\d{8}", date) else "",
                size * 1024 if isinstance(size, int) else 0, _folder(_text(v.get("installlocation"))), command, key, places(v)))
    out = list(found.values())
    shared = Counter(norm(p.folder) for p in out if p.folder)
    for n, p in enumerate(out):
        progress.step(p.name, n, len(out))
        if p.folder and shared[norm(p.folder)] == 1:   # what programs say about their size is often missing or old
            try:
                p.size = _measure(p.folder, progress) or p.size
            except OSError:
                pass
    return sorted(out, key=lambda p: -p.size)


def _measure(folder, progress):
    class Linked(Progress):                            # keeps the bar of the outer scan, but obeys its Stop button
        cancelled = property(lambda self: progress.cancelled, lambda self, v: None)
    inner = Linked()
    size = space.scan(folder, inner).size
    if progress.cancelled:
        raise Cancelled
    return size


_shell = ctypes.WinDLL("shell32")
_shell.ShellExecuteW.argtypes = [wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.LPCWSTR, ctypes.c_int]
_shell.ShellExecuteW.restype = ctypes.c_ssize_t


def launch(exe, args="", verb="open"):
    """Start a program; Windows asks for administrator rights itself when it needs them. None, or why it did not start."""
    code = _shell.ShellExecuteW(None, verb, exe, args or None, None, 1)
    return None if code > 32 else "it was not allowed to start" if code == 5 else "its uninstaller is missing" if code in (2, 3) else \
        f"Windows refused (code {code})"


def uninstall(p):
    """Start the uninstaller. Returns why it did not start, or None."""
    if not reg.exists(p.key):
        return "it is already gone"
    exe, args = reg.split_command(p.command)
    if reg.missing(exe):
        return "its uninstaller is missing"
    return launch(exe, args)
