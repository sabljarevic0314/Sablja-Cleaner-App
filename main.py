"""Sablja Cleaner - entry point.   Run:  .venv\\Scripts\\python main.py"""

import os
import sys
from pathlib import Path

# The build carries Flet's window engine unpacked in client\\, so it leaves no copy of it in ~\\.flet\\client.
CLIENT = Path(sys.executable).parent / "client"
if getattr(sys, "frozen", False) and CLIENT.is_dir():
    os.environ["FLET_VIEW_PATH"] = str(CLIENT)

import flet as ft  # noqa: E402

from cleaner.ui import main  # noqa: E402

if __name__ == "__main__":
    ft.run(main)
