"""Try the whole app without risk: a made-up user folder in build/demo with fake junk, copies, browsers and programs, and a
registry branch of its own (HKEY_CURRENT_USER\\Software\\SabljaCleanerDemo).

    .venv\\Scripts\\python tools\\demo.py          a window
    .venv\\Scripts\\python tools\\demo.py --web    in a browser at http://localhost:8559 (needs flet-web==1.1.2)
"""

import json
import os
import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEMO = ROOT / "build" / "demo"
sys.path[:0] = [str(ROOT), str(ROOT / "tools")]
os.environ["SABLJA_DATA_DIR"] = str(DEMO / "data")

ENV = {"LOCALAPPDATA": "Local", "APPDATA": "Roaming", "USERPROFILE": "Home", "SystemRoot": "Win", "ProgramData": "PD",
       "ProgramFiles": "PF", "ProgramFiles(x86)": "PF86"}
ENV = {k: str(DEMO / v) for k, v in ENV.items()} | {"TEMP": str(DEMO / "Local" / "Temp")}


def fill():
    if DEMO.exists():
        shutil.rmtree(DEMO)
    then = time.time() - 40 * 86400

    def put(name, size, seed="x"):
        p = DEMO / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes((seed.encode() * (size // len(seed) + 1))[:size])
        os.utime(p, (then, then))
    for n in range(12):
        put(f"Local/Temp/setup{n}.tmp", 200_000 * n)
    put("Local/Temp/_MEI000027fc2/python314.dll", 6_000_000)
    put("Local/Microsoft/Windows/Explorer/thumbcache_96.db", 900_000)
    put("Local/CrashDumps/app.exe.1234.dmp", 3_000_000)
    put("Local/pip/cache/http/abc", 5_000_000)
    put("Home/.gradle/caches/modules-2/lib.jar", 7_000_000)
    put("Roaming/discord/Local State", 10)
    put("Roaming/discord/Cache/data_0", 2_000_000)
    put("Local/App/logs/app.log", 40_000)
    for album in ("Photos/Summer", "Backup/Summer copy", "Backup/Summer copy (2)"):
        for n in range(4):
            put(f"Files/{album}/IMG_{n}.jpg", 700_000 + n, f"photo{n}")
    put("Files/Photos/Summer/only here.txt", 100, "one")
    put("Files/Books/novel.epub", 400_000, "novel")
    put("Files/Downloads/novel (1).epub", 400_000, "novel")
    for d in ("Files/New folder", "Files/Old/a/b/c", "Files/Photos/Empty"):
        (DEMO / d).mkdir(parents=True)
    for d in sorted((p for p in DEMO.rglob("*") if p.is_dir()), reverse=True):
        os.utime(d, (then, then))
    (DEMO / "data").mkdir()
    import fakes
    from cleaner import reg, startup
    reg.SANDBOX = r"Software\SabljaCleanerDemo"
    for hive in ("HKCU", "HKLM"):
        if reg.exists(hive + "\\Software"):
            reg.drop_key(hive + "\\Software")
    fakes.windows(os.path.join(os.environ["SystemRoot"], "System32", "cmd.exe"), str(DEMO / "Files"))
    fakes.leftovers(ENV)
    zamp = f"{fakes.UNINSTALL}\\Zamp"             # uninstalling it takes four seconds and leaves things behind
    for name, data in (("DisplayName", "Zamp"), ("Publisher", "Zed Sounds"), ("DisplayVersion", "5.9"), ("InstallLocation", ENV["ProgramFiles(x86)"] + "\\Zamp"),
                       ("UninstallString", rf'cmd.exe /c ping -n 5 127.0.0.1 & reg delete "{reg.full(zamp)}" /f')):
        reg.put(zamp, name, data)
    fakes.firefox(DEMO / "Roaming/librewolf/Profiles/abc.default")
    fakes.chromium(DEMO / "Local/BraveSoftware/Brave-Browser/User Data/Default")
    put(f"Roaming/{startup.FOLDER}/Note.lnk", 100)
    files = str(DEMO / "Files")
    (DEMO / "data" / "settings.json").write_text(json.dumps({"space": files, "dupes": [files], "empty": [files], "update_auto": False}), encoding="utf-8")


if __name__ == "__main__":
    fill()
    import flet as ft

    from cleaner.ui import main
    web = "--web" in sys.argv
    if web:
        os.environ.setdefault("FLET_FORCE_WEB_SERVER", "true")
    if "--old" in sys.argv:                        # pretend to be an old version, to see the update window
        import cleaner.update_view
        cleaner.__version__ = cleaner.updater.__version__ = cleaner.update_view.__version__ = "0.9.0"
    ft.run(lambda page: main(page, ENV), **(dict(view=ft.AppView.WEB_BROWSER, port=8559) if web else {}))
