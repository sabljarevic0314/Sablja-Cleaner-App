"""Small registry helpers. Keys are written like HKCU\\Software\\...; the 32-bit half is always named WOW6432Node."""

import ctypes
import os
import re
import struct
import winreg

from .fsutil import norm
from .remove import fixed_drives

HIVES = {"HKCU": (winreg.HKEY_CURRENT_USER, "HKEY_CURRENT_USER"), "HKLM": (winreg.HKEY_LOCAL_MACHINE, "HKEY_LOCAL_MACHINE")}
SANDBOX = ""                       # tests and the demo: a key below HKEY_CURRENT_USER used instead of the real registry
_DELETE = 0x00010000


def _at(key):
    hive, _, sub = key.partition("\\")
    return (winreg.HKEY_CURRENT_USER, f"{SANDBOX}\\{hive}\\{sub}") if SANDBOX else (HIVES[hive][0], sub)


def full(key):
    hive, _, sub = key.partition("\\")
    return f"HKEY_CURRENT_USER\\{SANDBOX}\\{hive}\\{sub}" if SANDBOX else f"{HIVES[hive][1]}\\{sub}"


def _all(key, read):
    out = []
    try:
        with winreg.OpenKey(*_at(key)) as k:
            while True:
                out.append(read(k, len(out)))
    except OSError:
        return out                                     # no (more) entries, or no such key


def values(key):
    """[(name, data, type)]"""
    return _all(key, winreg.EnumValue)


def subkeys(key):
    return _all(key, winreg.EnumKey)


def get(key, name, default=None):
    try:
        with winreg.OpenKey(*_at(key)) as k:
            return winreg.QueryValueEx(k, name)[0]
    except OSError:
        return default


def put(key, name, data, kind=winreg.REG_SZ):
    with winreg.CreateKeyEx(*_at(key), 0, winreg.KEY_SET_VALUE) as k:
        winreg.SetValueEx(k, name, 0, kind, data)


def exists(key):
    try:
        winreg.OpenKey(*_at(key)).Close()
        return True
    except OSError:
        return False


def writable(key):
    """False when only an administrator may change it. A key that isn't there yet counts as its parent."""
    while not exists(key) and "\\" in key:
        key = key.rpartition("\\")[0]
    try:
        winreg.OpenKey(*_at(key), 0, winreg.KEY_SET_VALUE | winreg.KEY_CREATE_SUB_KEY | _DELETE).Close()
        return True
    except OSError:
        return False


def drop_value(key, name):
    with winreg.OpenKey(*_at(key), 0, winreg.KEY_SET_VALUE) as k:
        winreg.DeleteValue(k, name)


def drop_key(key):
    for s in subkeys(key):
        drop_key(f"{key}\\{s}")
    winreg.DeleteKey(*_at(key))


# ----- backup in the format of regedit -----
def _data(value, kind):
    if kind == winreg.REG_SZ and isinstance(value, str) and not re.search(r"[\r\n\0]", value):
        return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'
    if kind == winreg.REG_DWORD:
        return f"dword:{value or 0:08x}"
    if kind in (winreg.REG_SZ, winreg.REG_EXPAND_SZ):
        raw = ((value or "") + "\0").encode("utf-16-le", "surrogatepass")
    elif kind == winreg.REG_MULTI_SZ:
        raw = ("".join(s + "\0" for s in value or []) + "\0").encode("utf-16-le", "surrogatepass")
    elif kind == winreg.REG_QWORD:
        raw = struct.pack("<Q", value or 0)
    else:
        raw = value or b""
    return f"hex({kind:x}):" + ",".join(f"{b:02x}" for b in raw)


def export(key, name=None):
    """Lines that put back one value, or (name None) the whole key with everything below it."""
    def line(n, v, t):
        n = n.replace("\\", "\\\\").replace('"', '\\"')
        return (f'"{n}"' if n else "@") + "=" + _data(v, t)
    vals = [v for v in values(key) if name is None or v[0] == name]
    out = [f"[{full(key)}]", *[line(*v) for v in vals], ""]
    if name is None:
        for s in subkeys(key):
            out += export(f"{key}\\{s}")
    return out


# ----- commands and paths found in the registry -----
def split_command(command):
    """(program, arguments) of a command line as Windows programs write them, quoted or not."""
    c = os.path.expandvars(command or "").strip()
    if c.startswith('"'):
        exe, _, args = c[1:].partition('"')
        return exe.strip(), args.strip()
    words = c.split(" ")
    for n in range(1, len(words) + 1):                 # C:\Program Files\App\app.exe /x : the longest start that is a file
        start = " ".join(words[:n])
        for exe in (start, start + ".exe"):
            if os.path.isfile(exe) and os.path.isabs(exe):
                return exe, " ".join(words[n:]).strip()
    m = re.match(r"(.+?\.(?:exe|com|bat|cmd|msi|scr))(?=\s|$)(.*)", c, re.I)
    return (m[1], m[2].strip()) if m else (words[0], " ".join(words[1:]).strip())


def missing(path):
    """True only when it is certain that the file or folder is gone: not when a drive is unplugged or access is denied."""
    p = os.path.expandvars(path or "").strip().strip('"')
    if "%" in p or not re.match(r"[A-Za-z]:\\.", p) or p[:3].upper() not in fixed_drives():
        return False
    tries, win = [p], norm(os.environ.get("SystemRoot", r"C:\Windows"))
    if norm(p).startswith(win + "\\system32\\"):       # 32-bit programs mean SysWOW64 when they say System32
        tries.append(win + "\\syswow64" + norm(p)[len(win + "\\system32"):])
    if norm(p).startswith(win + "\\sysnative\\"):
        tries = [win + "\\system32" + norm(p)[len(win + "\\sysnative"):]]
    for t in tries:
        try:
            os.lstat(t)
            return False
        except (FileNotFoundError, NotADirectoryError):
            continue
        except OSError:
            return False
    return True


def is_admin():
    return bool(ctypes.windll.shell32.IsUserAnAdmin())
