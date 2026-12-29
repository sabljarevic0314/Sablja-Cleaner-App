"""Programs that start with Windows. They are switched on and off the way Task Manager does it, never deleted."""

import os
import struct
import time
import winreg
from dataclasses import dataclass

from . import reg

RUN = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN32 = r"Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Run"
APPROVED = r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved"
FOLDER = os.path.join("Microsoft", "Windows", "Start Menu", "Programs", "Startup")


@dataclass
class Entry:
    name: str
    command: str
    source: str                    # the Run key, or the Startup folder
    approved: str                  # the key where Windows notes that it is switched off
    everyone: bool                 # for all users of the PC
    on: bool
    allowed: bool                  # False: needs administrator rights
    gone: bool                     # its program no longer exists


def _is_on(key, name):
    data = reg.get(key, name)
    return not (isinstance(data, bytes) and data and data[0] & 1)      # odd first byte: switched off


def scan(progress=None, env=None):
    env, out = env or os.environ, []
    for hive, run, half in (("HKCU", RUN, "Run"), ("HKLM", RUN, "Run"), ("HKLM", RUN32, "Run32")):
        key, approved = f"{hive}\\{run}", f"{hive}\\{APPROVED}\\{half}"
        allowed = reg.writable(approved)
        for name, command, _ in reg.values(key):
            if name and isinstance(command, str) and command.strip():
                out.append(Entry(name, command, key, approved, hive == "HKLM", _is_on(approved, name), allowed,
                                 reg.missing(reg.split_command(command)[0])))
    for hive, base in (("HKCU", env.get("APPDATA")), ("HKLM", env.get("ProgramData"))):
        folder, approved = os.path.join(base or "", FOLDER), f"{hive}\\{APPROVED}\\StartupFolder"
        allowed = reg.writable(approved)
        try:
            files = [e for e in os.scandir(folder) if e.is_file() and e.name.lower() != "desktop.ini"]
        except OSError:
            continue
        for e in files:
            out.append(Entry(e.name, e.path, folder, approved, hive == "HKLM", _is_on(approved, e.name), allowed, False))
    return sorted(out, key=lambda e: (not e.on, e.name.lower()))


def switch(entry, on):
    """Returns why it did not work, or None."""
    there = os.path.exists(entry.command) if os.path.isabs(entry.source) else reg.get(entry.source, entry.name) is not None
    if not there:
        return "it is no longer there"
    when = 0 if on else int((time.time() + 11_644_473_600) * 1e7)
    try:
        reg.put(entry.approved, entry.name, struct.pack("<IQ", 2 if on else 3, when), winreg.REG_BINARY)
    except OSError as ex:
        return "it needs administrator rights" if isinstance(ex, PermissionError) else ex.strerror
    entry.on = _is_on(entry.approved, entry.name)
    return None if entry.on == on else "Windows did not keep the change"
