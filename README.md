# Sablja Cleaner

Finds junk, duplicate files and empty folders on a Windows PC, shows what takes up the space, uninstalls programs, controls what starts
with Windows, and clears browser history, cookies and dead registry entries. Works offline: no account, no tracking.
The internet is only used to look for a new version on GitHub, once a day, and you can turn that off.

## Install

From [Releases](../../releases/latest):

- **`SabljaCleaner-Setup.exe`**: installer, adds it to the Start menu.
- **`SabljaCleaner-Portable.zip`**: unpack it anywhere and start `SabljaCleaner.exe`. Keep the folder together.

Windows may warn about an unknown publisher, because the app is not signed.

## Use

Pick a page on the left, press **Scan**, tick, look through the list, then press the button at the bottom right and confirm. Nothing is
ever ticked for you.

- **Clean up**: temporary files, PyInstaller `_MEI` folders, unpacked Flet clients, crash dumps, thumbnails, shader and
  browser caches, old logs, package caches and the Recycle Bin. Open a row with the arrow to see and tick single items, or to see what is
  in the Recycle Bin. The small print under each kind says what can go wrong.
- **Duplicates**: add folders or whole drives. Files are compared by contents. *Whole folders* lists folders in which every
  file is the same. *Tick for me* keeps the oldest, the newest or the shortest path and ticks the rest.
- **Empty folders**: folders with nothing in them, or only more empty folders.
- **Disk space**: pick a drive or folder. The tree lists every folder with its size; the pie shows the chosen folder. Click a
  slice or a row to go into it, the arrow to go up. Right-click a file, folder or slice to show it in Explorer, copy its path, move it to
  the Recycle Bin or delete it permanently. Windows, program and system folders can't be deleted here.
- **Uninstall**: installed programs with their size. The button starts the program's own uninstaller. When that is done the program leaves
  the list, and the app shows what it left behind: folders, shortcuts, registry settings, file types and right-click menu entries. Tick
  what should go. For a program you removed earlier, type its name and press *Look for leftovers*.
- **Startup**: what starts when you sign in. A switch turns it off the way Task Manager does; nothing is deleted.
- **Browsers**: history and cookies of Chrome, Edge, Brave, Vivaldi, Opera, Chromium, Firefox, LibreWolf, Waterfox and Zen. Bookmarks,
  saved passwords and open tabs stay. Close the browser first. This is permanent.
- **Registry**: only entries that point at a file that is surely gone. They are saved to a `.reg` file first; to undo, press *Backups* and
  double-click the newest file. It does not make a PC faster.

`F5` scans, `Esc` stops. The clock button opens the list of everything removed so far.

## What it will not do

- Remove anything you did not tick and confirm. Files go to the Recycle Bin unless you choose *Delete permanently*
  (Clean up and Disk space). Browser data is always deleted for good. If something does not fit in the bin, it stays.
- Free the space by itself: files in the Recycle Bin still take up room until you empty it. Emptying it is permanent.
- Touch files in use, follow junctions or symlinks, or remove the last copy of a file. Everything is checked again right
  before it goes; whatever changed since the scan stays.
- Call something a leftover when a program that is still installed uses that name or folder, or when the file it points at still exists.
- Look for duplicates or empty folders in Windows, Program Files, ProgramData, AppData, hidden folders, `.git`,
  `node_modules`, `venv` or Steam libraries.
- Tick anything for you. Think twice about the package caches (`.gradle`, `.cargo`, `.rustup`, pip, …): without them you can't build apps offline.

Some Windows folders, startup entries and registry entries can only be changed with *Run as administrator*; the app says where.

Settings, history and registry backups: `%LOCALAPPDATA%\Sablja Cleaner`.

## Work on it

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt pytest pyinstaller flet-cli==1.1.2
.venv\Scripts\python main.py             # run
.venv\Scripts\python tools\demo.py       # run on made-up files in build\demo
.venv\Scripts\python -m pytest -q        # tests; they only touch build\tests and a registry key of their own
.\build.ps1                              # build (needs Inno Setup 6); clears build\ first
```

Only `cleaner\remove.py` removes files, `cleaner\registry.py` registry entries (`cleaner\leftovers.py` decides what a program left behind), and `cleaner\browsers.py` cuts history out of Firefox's database.

## Licence

Free for personal, non-commercial use. See [LICENSE](LICENSE).
