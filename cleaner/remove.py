"""The only module that removes anything. Every target is checked again right before it goes."""

import ctypes
import os
import shutil
import stat
import struct
import time
import winreg
from ctypes import wintypes
from dataclasses import dataclass, field

from .fsutil import IN_USE, Cancelled, canonical, inside, is_link, lock_state, long, measure, norm

RECYCLE, PERMANENT = "recycle", "permanent"


@dataclass
class Target:
    path: str
    root: str                      # the target must be strictly inside this folder
    atomic: bool = False           # all or nothing: one file in use keeps the whole folder
    min_age: float = 0             # seconds since anything inside last changed
    must_be_empty: bool = False
    expect: dict | None = None     # {normalised path: (size, mtime_ns)} as scanned; any difference keeps it


@dataclass
class Report:
    removed: list = field(default_factory=list)    # (path, size)
    skipped: list = field(default_factory=list)    # (path, reason)
    cancelled: bool = False

    @property
    def size(self):
        return sum(s for _, s in self.removed)


# ----- Recycle Bin -----
class _FileOp(ctypes.Structure):
    _fields_ = [("hwnd", wintypes.HWND), ("wFunc", wintypes.UINT), ("pFrom", ctypes.c_void_p), ("pTo", ctypes.c_void_p),
                ("fFlags", ctypes.c_ushort), ("fAnyOperationsAborted", wintypes.BOOL), ("hNameMappings", ctypes.c_void_p),
                ("lpszProgressTitle", wintypes.LPCWSTR)]


class _BinInfo(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("i64Size", ctypes.c_longlong), ("i64NumItems", ctypes.c_longlong)]


_shell = ctypes.WinDLL("shell32")
_shell.SHFileOperationW.argtypes = [ctypes.POINTER(_FileOp)]
_shell.SHQueryRecycleBinW.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(_BinInfo)]
_shell.SHQueryRecycleBinW.restype = ctypes.c_long
_shell.SHEmptyRecycleBinW.argtypes = [wintypes.HWND, wintypes.LPCWSTR, wintypes.DWORD]
_shell.SHEmptyRecycleBinW.restype = ctypes.c_long
_k32 = ctypes.WinDLL("kernel32")
_FO_DELETE = 3
# silent, no confirmation (the app has asked), undo = Recycle Bin, no error boxes, but do warn before a permanent delete
_FLAGS = 0x0004 | 0x0010 | 0x0040 | 0x0400 | 0x4000


def fixed_drives():
    mask = _k32.GetLogicalDrives()
    drives = [f"{chr(65 + i)}:\\" for i in range(26) if mask >> i & 1]
    return [d for d in drives if _k32.GetDriveTypeW(d) == 3]


def bin_info(drive):
    """(bytes, items) in one drive's Recycle Bin."""
    info = _BinInfo(cbSize=ctypes.sizeof(_BinInfo))
    if _shell.SHQueryRecycleBinW(drive, ctypes.byref(info)) != 0:
        return 0, 0
    return info.i64Size, info.i64NumItems


def bin_contents(drive):
    """[(where it was, bytes, when it was deleted)] in this user's Recycle Bin, biggest first. Only reads.

    Windows keeps a small $I file next to each deleted thing: version, size, time, and the original path."""
    out, base = [], os.path.join(drive, "$Recycle.Bin")
    try:
        users = [e.path for e in os.scandir(base) if e.is_dir(follow_symlinks=False)]
    except OSError:
        return out
    for user in users:
        try:
            names = [n for n in os.listdir(user) if n.upper().startswith("$I")]
        except OSError:
            continue                                   # another user's
        for n in names:
            try:
                with open(os.path.join(user, n), "rb") as f:
                    raw = f.read(70_000)
                version, size, ticks = struct.unpack_from("<qqq", raw)
                path = raw[28 if version == 2 else 24:].decode("utf-16-le", "replace").split("\0")[0]
            except (OSError, struct.error):
                continue
            if path and os.path.lexists(os.path.join(user, "$R" + n[2:])):
                out.append((path, size, max(0, ticks / 1e7 - 11_644_473_600)))
    return sorted(out, key=lambda x: -x[1])


def empty_bin(drive):
    return _shell.SHEmptyRecycleBinW(None, drive, 0x1 | 0x2 | 0x4) == 0


def _reg(hive, key, name):
    try:
        with winreg.OpenKey(hive, key) as k:
            return winreg.QueryValueEx(k, name)[0]
    except OSError:
        return None


def bin_capacity(drive):
    """Bytes the drive's Recycle Bin may hold; 0 when things deleted there skip the bin."""
    if _k32.GetDriveTypeW(drive) != 3:
        return 0
    base = r"Software\Microsoft\Windows\CurrentVersion"
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        if _reg(hive, base + r"\Policies\Explorer", "NoRecycleFiles"):
            return 0
    buf = ctypes.create_unicode_buffer(64)
    if _k32.GetVolumeNameForVolumeMountPointW(drive, buf, 64):
        key = base + r"\Explorer\BitBucket\Volume" + "\\" + buf.value[len("\\\\?\\Volume"):].rstrip("\\")
        if _reg(winreg.HKEY_CURRENT_USER, key, "NukeOnDelete"):
            return 0
        cap = _reg(winreg.HKEY_CURRENT_USER, key, "MaxCapacity")
        if cap is not None:
            return cap * 1024 * 1024
    total, first = shutil.disk_usage(drive).total, 40 * 1024 ** 3       # what Windows uses until the user changes it
    return int(min(total, first) * 0.10 + max(0, total - first) * 0.05)


class Bin:
    """Keeps the bin from overflowing: Windows would silently throw out the oldest things in it."""

    def __init__(self):
        self.room = {}

    def refuse(self, path, size):
        drive = os.path.splitdrive(os.path.abspath(path))[0] + "\\"
        if drive.startswith("\\\\"):
            return "this drive has no Recycle Bin"
        if drive not in self.room:
            cap = bin_capacity(drive)
            self.room[drive] = cap - bin_info(drive)[0] if cap else None
        room = self.room[drive]
        if room is None:
            return "this drive has no Recycle Bin"
        if size > room:
            return "does not fit in the Recycle Bin"
        if len(os.path.abspath(path)) > 255:
            return "path too long for the Recycle Bin"
        return None

    def used(self, path, size):
        self.room[os.path.splitdrive(os.path.abspath(path))[0] + "\\"] -= size


def _recycle(path):
    names = ctypes.create_unicode_buffer(os.path.abspath(path) + "\0")     # plus the buffer's own null: a list of one
    op = _FileOp(None, _FO_DELETE, ctypes.cast(names, ctypes.c_void_p), None, _FLAGS, False, None, None)
    code = _shell.SHFileOperationW(ctypes.byref(op))
    if os.path.lexists(path):
        return f"Windows refused (code {code})"
    return None


# ----- permanent -----
def _unlink(path):
    try:
        os.unlink(long(path))
    except PermissionError:
        os.chmod(long(path), stat.S_IWRITE)                     # read-only files
        os.unlink(long(path))


def _erase(path, tree):
    """Remove exactly what was measured, file by file; anything that appeared since then keeps its folder."""
    try:
        for f, _, _ in tree.files:
            _unlink(f)
        if os.path.isdir(path):
            for d in [*reversed(tree.dirs), path]:
                os.rmdir(long(d))
    except OSError as ex:
        return ex.strerror or str(ex)
    return None


# ----- checks -----
def refusal(t):
    """Why this target must not be touched at all, or None."""
    if not os.path.lexists(t.path):
        return "already gone"
    if not inside(t.path, t.root):
        return "outside the scanned folder"
    if len(os.path.splitdrive(os.path.abspath(t.path))[1].strip("\\")) == 0:
        return "is a whole drive"
    try:
        if is_link(os.lstat(t.path)):
            return "is a link"
    except OSError:
        return "no permission"
    if norm(canonical(t.path)) != norm(t.path):
        return "reached through a link"
    return None


def _check(t, tree):
    if t.min_age and time.time() - tree.newest < t.min_age:
        return "changed recently"
    if t.must_be_empty and (tree.files or tree.links or tree.errors):
        return "no longer empty"
    if t.expect is not None:
        now = {norm(p): (s, m) for p, s, m in tree.files}
        if tree.links or tree.errors or now != t.expect:
            return "changed since the scan"
    return None


def _remove_one(t, mode, report, bin_, progress):
    why = refusal(t)
    if why:
        report.skipped.append((t.path, why))
        return
    tree = measure(t.path)
    why = _check(t, tree)
    if why:
        report.skipped.append((t.path, why))
        return

    def go(path, size, sub):
        why = bin_.refuse(path, size) if mode == RECYCLE else None
        why = why or (_recycle(path) if mode == RECYCLE else _erase(path, sub))
        if why:
            report.skipped.append((path, why))
            return False
        if mode == RECYCLE:
            bin_.used(path, size)
        report.removed.append((path, size))
        return True

    states = {f: lock_state(f) for f, _, _ in tree.files}
    busy = {f: s for f, s in states.items() if s}
    folder = os.path.isdir(t.path)
    own = lock_state(t.path) if folder and not busy else None
    if not busy and not own and not tree.links and not tree.errors:
        go(t.path, tree.size, tree)
        return
    if t.atomic or t.must_be_empty or t.expect is not None or not folder:
        reason = next(iter(busy.values()), None) or own or ("contains links" if tree.links else "could not be read")
        report.skipped.append((t.path, reason))
        return
    # A folder still partly in use: take the free files, leave the rest and any links where they are.
    if own and not busy:
        report.skipped.append((t.path, own))
        return
    for f, size, m in tree.files:
        progress.step()
        if f in busy:
            report.skipped.append((f, busy[f]))
        else:
            go(f, size, type(tree)(files=[(f, size, m)]))
    for d in [*reversed(tree.dirs), t.path]:
        try:
            os.rmdir(long(d))                                   # only succeeds on folders that are now empty
        except OSError:
            pass


def remove(targets, mode, progress, bin_=None):
    """Remove the targets; never raises for one bad item. Things that can't use the Recycle Bin are skipped, not erased."""
    report, count = Report(), len(targets) if bin_ is None else None      # a caller with its own Bin counts for itself
    bin_ = bin_ or Bin()
    ctypes.windll.ole32.CoInitialize(None)
    try:
        for i, t in enumerate(targets):
            progress.step(t.path, i if count else None, count)
            try:
                _remove_one(t, mode, report, bin_, progress)
            except OSError as ex:
                report.skipped.append((t.path, ex.strerror or str(ex)))
    except Cancelled:
        report.cancelled = True
    finally:
        ctypes.windll.ole32.CoUninitialize()
    return report


__all__ = ["RECYCLE", "PERMANENT", "Bin", "Target", "Report", "remove", "refusal", "bin_info", "bin_contents", "bin_capacity", "empty_bin",
           "fixed_drives", "IN_USE"]
