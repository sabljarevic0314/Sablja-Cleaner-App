"""Reading the disk safely: links are never followed, system places are never entered, locks are detected."""

import ctypes
import os
import stat
from ctypes import wintypes
from dataclasses import dataclass, field

REPARSE = stat.FILE_ATTRIBUTE_REPARSE_POINT
HIDDEN_SYSTEM = stat.FILE_ATTRIBUTE_HIDDEN | stat.FILE_ATTRIBUTE_SYSTEM

# Never looked into by the duplicate and empty-folder scans, wherever they are.
SKIP_NAMES = {"appdata", "application data", "$recycle.bin", "system volume information", "windowsapps", "recovery",
              "config.msi", "msocache", "node_modules", "venv", "site-packages", "__pycache__", "steamapps"}
# Never looked into at the top of any drive.
SKIP_TOP = {"windows", "windows.old", "program files", "program files (x86)", "programdata", "perflogs", "$windows.~bt",
            "$windows.~ws", "$winreagent"}


class Cancelled(Exception):
    pass


class Progress:
    """Shared between a worker thread and the window: what is happening now, and a stop button."""

    def __init__(self):
        self.text, self.done, self.total, self.cancelled = "", 0, 0, False

    def step(self, text=None, done=None, total=None):
        if self.cancelled:
            raise Cancelled
        if text is not None:
            self.text = text
        if done is not None:
            self.done = done
        if total is not None:
            self.total = total


def norm(path):
    return os.path.normcase(os.path.abspath(path))


def canonical(path):
    """Full real path: 8.3 names (SABLJA~1) expanded and links resolved."""
    return os.path.realpath(path)


def inside(path, root):
    """True when path is strictly below root."""
    p, r = norm(path), norm(root).rstrip("\\")
    return p.startswith(r + "\\") and p != r + "\\"


def is_link(st):
    """Symlinks, junctions, mount points and cloud placeholders are all reparse points."""
    return stat.S_ISLNK(st.st_mode) or bool(getattr(st, "st_file_attributes", 0) & REPARSE)


def _system_dirs():
    names = ("SystemRoot", "ProgramFiles", "ProgramFiles(x86)", "ProgramW6432", "ProgramData", "LOCALAPPDATA", "APPDATA")
    return {norm(os.environ[n]) for n in names if os.environ.get(n)}


def protected(path):
    """True for Windows, Program Files, ProgramData, AppData and other places these scans must not touch."""
    p = norm(path)
    drive, rest = os.path.splitdrive(p)
    parts = [x for x in rest.split("\\") if x]
    if parts and parts[0] in SKIP_TOP:
        return True
    if any(x in SKIP_NAMES for x in parts):
        return True
    return any(p == s or p.startswith(s + "\\") for s in _system_dirs())


def skip_dir(entry, st):
    """Folders a scan of the user's own folders does not enter."""
    n = entry.name.lower()
    return (is_link(st) or bool(st.st_file_attributes & HIDDEN_SYSTEM) or n[:1] in (".", "$") or protected(entry.path))


def profile_folder(path):
    """Desktop, Documents, Pictures and the like belong to Windows even when empty."""
    parent = norm(os.path.dirname(path))
    homes = {norm(canonical(os.path.expanduser("~"))), norm(os.environ.get("PUBLIC", r"C:\Users\Public"))}
    return parent in homes or os.path.dirname(parent) in ("c:\\", ) and os.path.basename(parent) == "users"


def clean_roots(paths):
    """Real paths of the picked folders, without repeats and without folders that are inside another picked one."""
    real = []
    for p in paths:
        r = canonical(p)
        if os.path.isdir(r) and norm(r) not in [norm(x) for x in real]:
            real.append(r)
    return [r for r in real if not any(inside(r, o) for o in real)]


@dataclass
class Tree:
    """What is inside a folder (or one file)."""
    size: int = 0
    newest: float = 0
    files: list = field(default_factory=list)      # (path, size, mtime_ns)
    dirs: list = field(default_factory=list)       # subfolders, parents first
    links: int = 0
    errors: int = 0


def measure(path, progress=None):
    """Walk a file or folder without following links."""
    t = Tree()
    try:
        st = os.lstat(path)
    except OSError:
        t.errors += 1
        return t
    if is_link(st):
        t.links += 1
        return t
    if not stat.S_ISDIR(st.st_mode):
        t.size, t.newest, t.files = st.st_size, st.st_mtime, [(path, st.st_size, st.st_mtime_ns)]
        return t
    t.newest = st.st_mtime
    todo = [path]
    while todo:
        d = todo.pop()
        if progress:
            progress.step()
        try:
            with os.scandir(d) as it:
                entries = list(it)
        except OSError:
            t.errors += 1
            continue
        for e in entries:
            try:
                st = e.stat(follow_symlinks=False)
            except OSError:
                t.errors += 1
                continue
            if is_link(st):
                t.links += 1
                continue
            t.newest = max(t.newest, st.st_mtime)
            if stat.S_ISDIR(st.st_mode):
                t.dirs.append(e.path)
                todo.append(e.path)
            else:
                t.size += st.st_size
                t.files.append((e.path, st.st_size, st.st_mtime_ns))
    return t


# ----- locks -----
_k32 = ctypes.WinDLL("kernel32", use_last_error=True)
_k32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD,
                             wintypes.DWORD, wintypes.HANDLE]
_k32.CreateFileW.restype = wintypes.HANDLE
_k32.CloseHandle.argtypes = [wintypes.HANDLE]
_INVALID = wintypes.HANDLE(-1).value
_DELETE, _WRITE_DATA = 0x00010000, 0x0002
_OPEN_EXISTING, _BACKUP, _OPEN_REPARSE = 3, 0x02000000, 0x00200000

IN_USE, NO_ACCESS = "in use", "no permission"


def long(path):
    p = os.path.abspath(path)
    if p.startswith("\\\\"):
        return p if p.startswith("\\\\?\\") else "\\\\?\\UNC\\" + p[2:]
    return "\\\\?\\" + p


def _open(path, access):
    """0 when the file could be opened with nobody else holding it, else the Windows error."""
    h = _k32.CreateFileW(long(path), access, 0, None, _OPEN_EXISTING, _BACKUP | _OPEN_REPARSE, None)
    if h == _INVALID:
        return ctypes.get_last_error() or 5
    _k32.CloseHandle(h)
    return 0


def lock_state(path):
    """None when the file can be removed now, else IN_USE or NO_ACCESS.

    Asking for write access too catches running programs and loaded DLLs, which Windows lets others open for delete."""
    try:
        attrs = os.lstat(path).st_file_attributes
    except OSError:
        return NO_ACCESS
    simple = attrs & (stat.FILE_ATTRIBUTE_READONLY | stat.FILE_ATTRIBUTE_DIRECTORY)
    err = _open(path, _DELETE if simple else _DELETE | _WRITE_DATA)
    return None if err == 0 else IN_USE if err in (32, 33, 1224) else NO_ACCESS


class _Query(ctypes.Structure):
    _fields_ = [("PropertyId", wintypes.DWORD), ("QueryType", wintypes.DWORD), ("Additional", ctypes.c_byte * 4)]


class _Seek(ctypes.Structure):
    _fields_ = [("Version", wintypes.DWORD), ("Size", wintypes.DWORD), ("IncursSeekPenalty", ctypes.c_byte)]


def is_ssd(path):
    """True only when Windows says the drive has no seek time; reading many files at once is slower on a hard drive."""
    drive = os.path.splitdrive(os.path.abspath(path))[0]
    h = _k32.CreateFileW("\\\\.\\" + drive, 0, 3, None, _OPEN_EXISTING, 0, None)
    if h == _INVALID:
        return False
    try:
        query, out, got = _Query(7, 0), _Seek(), wintypes.DWORD()          # 7: StorageDeviceSeekPenaltyProperty
        ok = _k32.DeviceIoControl(wintypes.HANDLE(h), 0x2D1400, ctypes.byref(query), ctypes.sizeof(query),
                                  ctypes.byref(out), ctypes.sizeof(out), ctypes.byref(got), None)
        return bool(ok) and not out.IncursSeekPenalty
    finally:
        _k32.CloseHandle(h)


def human(n):
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.0f} {unit}" if unit == "B" or n >= 100 else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.2f} TB"
