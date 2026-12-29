"""Settings (theme, picked folders) and a plain-text history of everything that was removed."""

import json
import os
from datetime import datetime
from pathlib import Path

from . import APP_NAME

DATA = Path(os.environ.get("SABLJA_DATA_DIR") or Path(os.environ["LOCALAPPDATA"]) / APP_NAME)
SETTINGS, HISTORY = DATA / "settings.json", DATA / "history.txt"


def load():
    s = {"theme": "Black", "dupes": [], "empty": [], "min_size": 1, "update_auto": True, "update_checked": 0, "uninstalled": []}
    try:
        s.update(json.loads(SETTINGS.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        pass
    return s


def save(settings):
    DATA.mkdir(parents=True, exist_ok=True)
    tmp = SETTINGS.with_suffix(".tmp")
    tmp.write_text(json.dumps(settings, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, SETTINGS)


def log(report, how):
    if not report.removed:
        return
    DATA.mkdir(parents=True, exist_ok=True)
    with open(HISTORY, "a", encoding="utf-8") as f:
        f.write(f"\n{datetime.now():%Y-%m-%d %H:%M}  {how}, {len(report.removed)} items, {report.size} bytes\n")
        f.writelines(f"  {size:>14}  {path}\n" for path, size in report.removed)
