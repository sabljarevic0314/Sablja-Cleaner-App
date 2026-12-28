# Sablja Cleaner

Finds junk, duplicate files and empty folders on a Windows PC, and shows what takes up the space. Works fully offline: no account, no updates, no network use.

## Install

From [Releases](../../releases/latest):

- **`SabljaCleaner-Setup.exe`**: installer, adds it to the Start menu.
- **`SabljaCleaner-Portable.zip`**: unpack it anywhere and start `SabljaCleaner.exe`. Keep the folder together.

Windows may warn about an unknown publisher, because the app is not signed.

## Use

Pick a page on the left, press **Scan**, tick, look through the list, then press the button at the bottom right and confirm.

- **Clean up**: temporary files, PyInstaller `_MEI` folders, unpacked Flet clients, crash dumps, thumbnails, shader and
  browser caches, old logs, package caches and the Recycle Bin. Open a row with the arrow to see and untick single items, or to see what is
  in the Recycle Bin. The small print under each kind says what can go wrong.
- **Duplicates**: add folders or whole drives. Files are compared by contents. *Whole folders* lists folders in which every
  file is the same. *Tick for me* keeps the oldest, the newest or the shortest path and ticks the rest.
- **Empty folders**: folders with nothing in them, or only more empty folders.
- **Disk space**: pick a drive or folder. The tree lists every folder with its size; the pie shows the chosen folder. Click a
  slice or a row to go into it, the arrow to go up. This page only looks.

`F5` scans, `Esc` stops. The clock button opens the list of everything removed so far.

## What it will not do

- Remove anything you did not tick and confirm. Things go to the Recycle Bin unless you switch on *Delete permanently*,
  which exists only on the Clean up page and turns itself off again. If something does not fit in the bin, it stays.
- Free the space by itself: files in the Recycle Bin still take up room until you empty it. Emptying it is permanent.
- Touch files in use, follow junctions or symlinks, or remove the last copy of a file. Everything is checked again right
  before it goes; whatever changed since the scan stays.
- Look for duplicates or empty folders in Windows, Program Files, ProgramData, AppData, hidden folders, `.git`,
  `node_modules`, `venv` or Steam libraries.
- Tick the package caches (`.gradle`, `.cargo`, `.rustup`, pip, …) for you. Without them you can't build apps offline.

Some Windows folders can only be cleaned when the app is started with *Run as administrator*; the app says where.

Settings and history: `%LOCALAPPDATA%\Sablja Cleaner`.

## Work on it

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt pytest pyinstaller flet-cli==1.1.2
.venv\Scripts\python main.py             # run
.venv\Scripts\python tools\demo.py       # run on made-up files in build\demo
.venv\Scripts\python -m pytest -q        # tests; they only delete inside build\tests
.\build.ps1                              # build (needs Inno Setup 6); clears build\ first
```

`cleaner\remove.py` is the only file that removes anything.

## Licence

Free for personal, non-commercial use. See [LICENSE](LICENSE).
