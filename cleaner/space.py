"""What takes up the space: every folder below a start folder with its total size, and which of them may be deleted by hand."""

import os
import queue
import shutil
import stat
import sys
import threading

from .fsutil import SKIP_TOP, Cancelled, canonical, inside, is_link, is_ssd, norm, profile_folder

KEEP = 100                         # biggest files listed one by one in each folder; the rest are added up


class Node:
    """A folder, or one file (dirs is None)."""
    __slots__ = ("name", "parent", "size", "count", "dirs", "files", "rest", "blocked")

    def __init__(self, name, parent=None, size=0, is_dir=True):
        self.name, self.parent, self.size = name, parent, size
        self.count = 0 if is_dir else 1            # files in it, at any depth
        self.dirs = [] if is_dir else None
        self.files = []                            # Node, biggest first
        self.rest = (0, 0)                         # (files, bytes) not listed in `files`
        self.blocked = False                       # could not be opened

    @property
    def path(self):
        parts, n = [], self
        while n.parent:
            parts.append(n.name)
            n = n.parent
        return os.path.join(n.name, *reversed(parts))

    def children(self):
        """Folders and files together, biggest first."""
        return sorted([*self.dirs, *self.files], key=lambda n: -n.size) if self.dirs is not None else []


def _read(node, path):
    """Fill one folder; returns [(sub node, path)]. Links are not entered, so nothing is counted twice."""
    subs, sizes = [], []
    try:
        with os.scandir(path) as it:
            for e in it:
                try:
                    st = e.stat(follow_symlinks=False)
                except OSError:
                    continue
                if stat.S_ISDIR(st.st_mode):
                    if not is_link(st):
                        subs.append((Node(e.name, node), e.path))
                elif not stat.S_ISLNK(st.st_mode):
                    sizes.append((st.st_size, e.name))
    except OSError:
        node.blocked = True
    sizes.sort(reverse=True)
    node.files = [Node(name, node, size, is_dir=False) for size, name in sizes[:KEEP]]
    node.rest = (len(sizes) - len(node.files), sum(s for s, _ in sizes[KEEP:]))
    node.size, node.count = sum(s for s, _ in sizes), len(sizes)
    node.dirs = [n for n, _ in subs]
    return subs


def drives():
    """[(root, total, free)] of the drives that are there now."""
    out = []
    for d in os.listdrives():
        try:
            u = shutil.disk_usage(d)
        except OSError:
            continue
        if u.total:
            out.append((d, u.total, u.free))
    return out


def used(path):
    """Bytes in use on the drive when path is a whole drive, else 0."""
    drive, rest = os.path.splitdrive(path)
    return shutil.disk_usage(path).used if not rest.strip("\\") else 0


def scan(path, progress):
    path = canonical(path)
    if not os.path.isdir(path):
        raise OSError(f"{path} is not there")
    root, total = Node(path), used(path)
    todo, order, lock, seen = queue.LifoQueue(), [], threading.Lock(), [0]
    todo.put((root, path))

    def worker():
        while (job := todo.get()) is not None:
            node, where = job
            try:
                if not progress.cancelled:
                    subs = _read(node, where)
                    with lock:
                        order.append(node)         # parents always come before their children
                        seen[0] += node.size
                        progress.text = where
                        progress.done, progress.total = (min(seen[0], total), total) if total else (0, 0)
                    for s in subs:
                        todo.put(s)
            finally:
                todo.task_done()
    threads = [threading.Thread(target=worker, daemon=True) for _ in range(8 if is_ssd(path) else 2)]
    for t in threads:
        t.start()
    todo.join()
    for _ in threads:
        todo.put(None)
    if progress.cancelled:
        raise Cancelled
    for n in reversed(order):
        n.dirs.sort(key=lambda d: -d.size)
        if n.parent:
            n.parent.size += n.size
            n.parent.count += n.count
    return root


def slices(node, most=7):
    """[(Node or None, label, size)] for the pie: the biggest things in a folder, and one slice for all the others."""
    kids = [k for k in node.children() if k.size]
    top = [(k, k.name, k.size) for k in kids[:most]]
    left = node.size - sum(s for _, _, s in top)
    others = len(kids) - len(top) + node.rest[0]
    return top + ([(None, f"{others:,} smaller items", left)] if left > 0 else [])


def detach(node):
    """Take a deleted file or folder out of the tree and out of the sizes above it."""
    up = node.parent
    (up.dirs if node.dirs is not None else up.files).remove(node)
    while up:
        up.size -= node.size
        up.count -= node.count
        up = up.parent


# ----- what may be deleted by hand -----
_WINDOWS, _PROGRAM = "It belongs to Windows.", "Programs live here. Use the Uninstall page, so nothing is left behind."
_TOP_FILES = {"pagefile.sys", "swapfile.sys", "hiberfil.sys", "bootmgr", "bootnxt", "dumpstack.log", "dumpstack.log.tmp"}


def forbidden(path, env=None):
    """Why this must not be deleted from the Disk space page, or None."""
    env, p = env or os.environ, norm(path)
    parts = [x for x in os.path.splitdrive(p)[1].split("\\") if x]

    def at(name, *more):
        return norm(os.path.join(env[name], *more)) if env.get(name) else None

    def within(folder):
        return folder and (p == folder or inside(p, folder))
    if not parts:
        return "It is a whole drive."
    if parts[0].startswith("program files") or "windowsapps" in parts or any(map(within, (at("ProgramFiles"), at("ProgramFiles(x86)"),
                                                                                         at("LOCALAPPDATA", "Programs")))):
        return _PROGRAM
    if parts[0] == "$recycle.bin":
        return "Empty the Recycle Bin on the Clean up page instead."
    if parts[0] in SKIP_TOP - {"windows.old"} or parts[0][0] == "$" or parts[0] in ("system volume information", "recovery", "boot", "efi",
                                                                                 "documents and settings", "config.msi") \
            or len(parts) == 1 and parts[0] in _TOP_FILES:
        return _WINDOWS
    if parts[0] == "windows.old":
        return "Remove it with Disk Cleanup in Windows, which knows how."
    if any(map(within, (at("SystemRoot"), at("ProgramData"), at("LOCALAPPDATA", "Microsoft"), at("LOCALAPPDATA", "Packages"),
                        at("APPDATA", "Microsoft")))):
        return _WINDOWS
    if profile_folder(path) or len(parts) == 2 and parts[0] == "users" or p == at("LOCALAPPDATA", "Temp") \
            or any(f and (p == f or inside(f, p)) for f in (at("SystemRoot"), at("ProgramFiles"), at("ProgramData"), at("LOCALAPPDATA"),
                                                           at("APPDATA"), at("USERPROFILE"), at("LOCALAPPDATA", "..", "LocalLow"))):
        return "Windows needs this folder itself. You can delete what is inside it."
    if getattr(sys, "frozen", False) and (within(norm(os.path.dirname(sys.executable))) or inside(sys.executable, p)):
        return "Sablja Cleaner is running from here."
    return None


def warning(path):
    """An extra line for the question before deleting, or None."""
    parts = [x for x in norm(path).split("\\") if x]
    if "appdata" in parts:
        return "This is in AppData, where programs keep their settings, saved games and logins. You may lose those."
    if "steamapps" in parts:
        return "This belongs to Steam. Uninstalling the game in Steam or on the Uninstall page is cleaner."
    if any(x.startswith(".") for x in parts):
        return "Folders that start with a dot hold settings or downloads of programs and code projects. Something may need it."
    return None
