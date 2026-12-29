"""The window with its nav rail, and the pages Clean up, Duplicates and Empty. Same look as the other Sablja apps."""

import asyncio
import os
import subprocess
import sys
import webbrowser
from collections import Counter
from datetime import datetime
from pathlib import Path

import flet as ft

from . import APP_NAME, __version__, dupes, empty, junk, programs, store
from .fsutil import Cancelled, Progress, canonical, human, norm, protected
from .remove import PERMANENT, RECYCLE

ASSETS = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1])) / "assets"
ACCENT = "#7ee2b4"
KOFI = "https://ko-fi.com/sabljarevic"
PALETTES = {
    "Black": dict(bg="#000000", surface="#000000", card="#0e0f11", card_hi="#1c1e22", line="#26282d", text="#e7e9ed",
                  muted="#9298a3"),
    "White": dict(bg="#eef0f3", surface="#f7f8fa", card="#ffffff", card_hi="#e3e6eb", line="#d4d8de", text="#1f2126",
                  muted="#5f6570"),
}
MUTED, PRIMARY = ft.Colors.ON_SURFACE_VARIANT, ft.Colors.PRIMARY
CARD, CARD_HI = ft.Colors.SURFACE_CONTAINER_LOW, ft.Colors.SURFACE_CONTAINER_HIGH
BOLD, ELLIPSIS = ft.FontWeight.BOLD, ft.TextOverflow.ELLIPSIS
WARN = ft.Colors.AMBER_700
RAIL_W, PAGE = 96, 100                       # PAGE: how many groups or rows a list draws at once


def apply_theme(page, name):
    dark = name != "White"
    p = PALETTES["Black" if dark else "White"]
    scheme = ft.ColorScheme(
        primary=ACCENT if dark else "#4a35a8", on_primary="#0b2b1d" if dark else "#ffffff",
        secondary_container="#21443a" if dark else "#ddd7f7", on_secondary_container=p["text"],
        surface=p["surface"], on_surface=p["text"], on_surface_variant=p["muted"], surface_container_lowest=p["bg"], surface_tint=p["bg"],
        surface_container_low=p["card"], surface_container=p["card"], surface_container_high=p["card_hi"],
        surface_container_highest=p["card_hi"], outline_variant=p["line"])
    page.theme = page.dark_theme = ft.Theme(
        color_scheme_seed=ACCENT, color_scheme=scheme, popup_menu_theme=ft.PopupMenuTheme(color=p["card_hi"], menu_padding=6))
    page.theme_mode = ft.ThemeMode.DARK if dark else ft.ThemeMode.LIGHT
    page.bgcolor = p["bg"]


def muted(text, size=12, **kw):
    return ft.Text(text, size=size, color=MUTED, **kw)


def blank(icon, title, text):
    return ft.Container(ft.Column([ft.Icon(icon, size=44, color=MUTED), ft.Text(title, size=18, weight=BOLD),
                                   ft.Container(muted(text, 13, text_align=ft.TextAlign.CENTER), width=520)],
                                  horizontal_alignment=ft.CrossAxisAlignment.CENTER, alignment=ft.MainAxisAlignment.CENTER,
                                  spacing=8), alignment=ft.Alignment.CENTER, expand=True, padding=40)


def small_print(text):
    """What can go wrong."""
    return ft.Row([ft.Icon(ft.Icons.WARNING_AMBER_ROUNDED, size=13, color=WARN), muted(text, 11, expand=True)], spacing=5)


def count(n, one, many=None):
    return f"{n:,} {one if n == 1 else many or one + 's'}"


def when(ts):
    return f"{datetime.fromtimestamp(ts):%d.%m.%Y}" if ts else ""


def reveal(path):
    subprocess.Popen(f'explorer /select,"{path}"')


def path_text(path, **kw):
    return ft.Text(path, size=12, no_wrap=True, overflow=ELLIPSIS, tooltip=path, expand=True, **kw)


def open_bin():
    subprocess.Popen(["explorer", "shell:RecycleBinFolder"])


def open_button(path):
    return ft.IconButton(ft.Icons.FOLDER_OPEN, icon_size=16, tooltip="Show in Explorer", on_click=lambda e: reveal(path),
                         width=32, height=32, padding=0)


async def ask_first(app, title, lines, paths, yes, danger=False):
    """The last question before anything is removed. Shows what goes: [(text, size or None)]."""
    answer = asyncio.get_running_loop().create_future()

    def close(ok):
        if not answer.done():
            answer.set_result(ok)
            app.page.pop_dialog()
    shown = ft.ListView([ft.Row([path_text(p), muted("" if s is None else human(s))]) for p, s in paths[:500]], spacing=4, expand=True)
    more = [muted(f"… and {len(paths) - 500:,} more")] if len(paths) > 500 else []
    red = dict(bgcolor=ft.Colors.RED_700, color=ft.Colors.WHITE) if danger else {}
    app.page.show_dialog(ft.AlertDialog(
        modal=True, scrollable=True, title=ft.Text(title, size=20),
        content=ft.Column([*[ft.Text(x, size=13) for x in lines],
                           ft.Container(shown, height=min(220, 26 * len(paths) + 24), padding=10, bgcolor=CARD_HI, border_radius=10), *more],
                          tight=True, width=680, spacing=8),
        actions=[ft.TextButton("Cancel", on_click=lambda e: close(False)), ft.FilledButton(yes, **red, on_click=lambda e: close(True))]))
    app.page.update()
    return await answer


def restart_as_admin(e):
    """Windows asks first; when the answer is no, this window simply stays."""
    args = [] if getattr(sys, "frozen", False) else sys.argv
    if programs.launch(sys.executable, subprocess.list2cmdline(args), "runas") is None:
        e.page.run_task(e.page.window.close)


class View:
    """A screen: its controls on top, a list in the middle and a bar with the selection at the bottom."""

    TITLE = REMOVE = RISK = ""

    def __init__(self, app):
        self.app = app
        self.found = None                     # result of the last scan
        self.body = ft.Container(expand=True)
        self.info = ft.Text("", size=14, weight=BOLD)
        self.sub = muted("")
        self.go = ft.FilledButton(self.REMOVE, icon=ft.Icons.DELETE_OUTLINE, on_click=self.ask, disabled=True)
        self.control = ft.Column([*self.top(), self.body, *([small_print(self.RISK)] if self.RISK else []), ft.Container(ft.Row(
            [ft.Column([self.info, self.sub], spacing=0, expand=True), *self.options(), self.go], spacing=14),
            padding=ft.Padding.symmetric(horizontal=18, vertical=12), bgcolor=CARD, border_radius=16)], spacing=12, expand=True)
        self.draw()

    def top(self):
        return []

    def options(self):
        return []

    async def confirm(self, title, lines, paths, permanent=False, yes=None):
        return await ask_first(self.app, title, lines, paths, yes or ("Delete permanently" if permanent else "Move to Recycle Bin"), permanent)

    def finished(self, report, how):
        store.log(report, how)
        self.app.show_report(report, how)


# ----- Clean up -----
class CleanView(View):
    TITLE, REMOVE = "Clean up", "Clean…"

    def options(self):
        self.forever = ft.Switch(label="Delete permanently", value=False, on_change=lambda e: self.refresh(),
                                 tooltip="Off: everything goes to the Recycle Bin and can be restored")
        return [self.forever]

    def draw(self):
        self.off, self.open = set(), set()     # unticked items; opened categories
        if self.found is None:
            self.body.content = blank(ft.Icons.CLEANING_SERVICES, "See what is taking up space",
                                      "Press Scan. Nothing is removed until you tick it, look at the list and confirm.")
        else:
            self.off = {i.path for c in self.found for i in c.items}        # you tick, never the app
            self.body.content = self.list = ft.ListView(spacing=8, expand=True, padding=ft.Padding.only(right=12))
            self.cards = {}
            for c in sorted(self.found, key=lambda c: not c.items):
                self.cards[c.id] = ft.Container(bgcolor=CARD, border_radius=16, padding=ft.Padding.symmetric(horizontal=14, vertical=10))
                self.list.controls.append(self.cards[c.id])
                self.fill(c)
        self.refresh()

    def on(self, c):
        return [i for i in c.items if i.path not in self.off]

    def fill(self, c):
        """(Re)draw one category card."""
        on, some = self.on(c), bool(c.items)
        note = [f"{c.recent:,} skipped: changed recently"] if c.recent else []
        note += [f"{c.unread:,} need administrator rights"] if c.unread else []
        tick = ft.Checkbox(value=(True if len(on) == len(c.items) else None) if on else False,
                           tristate=0 < len(on) < len(c.items),
                           disabled=not some, on_change=lambda e: self.tick_all(c))
        opened = c.id in self.open
        head = ft.Row([tick, ft.Icon(getattr(ft.Icons, c.icon), color=PRIMARY if some else MUTED), ft.Column([
            ft.Text(c.title, size=15, weight=BOLD), muted(c.hint), *([small_print(c.risk)] if some else []),
            *([muted(" · ".join(note), 11, italic=True)] if note else [])], spacing=1, expand=True),
            ft.Column([ft.Text(human(c.size) if some else "Nothing", size=15, weight=BOLD, color=None if some else MUTED),
                       muted(count(sum(i.files for i in c.items) if c.id == junk.BIN else len(c.items), "item") if some else "")], spacing=0,
                      horizontal_alignment=ft.CrossAxisAlignment.END),
            ft.IconButton(ft.Icons.EXPAND_LESS if opened else ft.Icons.EXPAND_MORE, disabled=not some,
                          tooltip="Hide the list" if opened else "See every item", on_click=lambda e: self.toggle(c))], spacing=12)
        rows = []
        if opened:
            rows = [ft.Container(ft.ListView([self.row(c, i) for i in c.items[:1000]], spacing=0),
                                 height=min(320, 32 * len(c.items) + 4), padding=ft.Padding.only(left=8))]
            if len(c.items) > 1000:
                rows.append(muted(f"The 1,000 biggest of {len(c.items):,} are listed; the tick above covers all of them."))
        if opened and c.id == junk.BIN:
            rows.append(self.inside(c))
        self.cards[c.id].content = ft.Column([head, *rows], spacing=8)

    def inside(self, c):
        """What is in the Recycle Bin: names, where they were and when they were deleted."""
        things = [x for i in c.items for x in i.inside]
        lines = [ft.Row([ft.Text(os.path.basename(p) or p, size=12, no_wrap=True, overflow=ELLIPSIS, tooltip=p, expand=2),
                         muted("from " + os.path.dirname(p), no_wrap=True, overflow=ELLIPSIS, tooltip=p, expand=3),
                         muted(f"deleted {when(t)}"), ft.Container(muted(human(s)), width=70, alignment=ft.Alignment.CENTER_RIGHT)],
                        height=28, spacing=12) for p, s, t in things[:1000]]
        if len(things) > 1000:
            lines.append(muted(f"… and {len(things) - 1000:,} smaller ones"))
        return ft.Container(ft.Column([
            ft.Row([ft.Text(f"In it now: {count(len(things), 'thing')}", size=13, weight=BOLD), muted("To keep one, open the Recycle Bin, "
                    "right-click it and choose Restore. Then scan again.", expand=True),
                    ft.OutlinedButton("Open Recycle Bin", icon=ft.Icons.DELETE_OUTLINE, on_click=lambda e: open_bin())]),
            ft.Container(ft.ListView(lines, spacing=0), height=min(290, 28 * len(lines) + 4))], spacing=6),
            bgcolor=CARD_HI, border_radius=10, padding=12)
    def row(self, c, i):
        def change(e):
            (self.off.discard if e.control.value else self.off.add)(i.path)
            self.fill(c)
            self.refresh()
        return ft.Row([ft.Checkbox(value=i.path not in self.off, on_change=change), path_text(i.name or i.path),
                       muted(when(i.newest)), ft.Container(muted(human(i.size)), width=70, alignment=ft.Alignment.CENTER_RIGHT),
                       ft.Container(width=32) if c.id == junk.BIN else open_button(i.path)], height=32, spacing=8)

    def tick_all(self, c):
        paths = {i.path for i in c.items}
        self.off = self.off | paths if self.on(c) else self.off - paths
        self.fill(c)
        self.refresh()

    def toggle(self, c):
        self.open ^= {c.id}
        self.fill(c)
        self.app.page.update()

    def refresh(self):
        picked = [i for c in self.found or [] for i in self.on(c)]
        self.info.value = f"{human(sum(i.size for i in picked))} selected" if picked else "Nothing selected"
        self.sub.value = count(len(picked), "item") + (", deleted for good" if self.forever.value else ", to the Recycle Bin") if picked else ""
        self.go.disabled = not picked
        self.app.page.update()

    async def scan(self, e=None):
        env = self.app.env
        res = await self.app.work("Looking for junk", lambda p: junk.scan(p, env))
        if res is not None:
            self.found = res
            self.draw()

    async def ask(self, e=None):
        cats = [(c, self.on(c)) for c in self.found]
        cats = [(c, on) for c, on in cats if on]
        picked = [(c, i) for c, on in cats for i in on]
        forever = self.forever.value
        lines = [f"{c.title}: {human(sum(i.size for i in on))}, {count(len(on), 'item')}" for c, on in cats]
        bin_too = any(c.id == junk.BIN for c, _ in cats)
        only_bin = bin_too and len(cats) == 1
        size = human(sum(i.size for _, i in picked))
        if only_bin:
            title = f"Empty the Recycle Bin ({size})?"
        else:
            title = f"Delete {size} permanently?" if forever else f"Move {size} to the Recycle Bin?"
        if bin_too:
            lines.append("What is in the Recycle Bin now will be deleted permanently. This cannot be undone.")
        elif forever:
            lines.append("This cannot be undone.")
        shown = [x for c, i in picked for x in ([(f"In the bin: {p}", s) for p, s, _ in i.inside] if c.id == junk.BIN
                                                else [(i.path, i.size)])]
        if not await self.confirm(title, lines, shown, forever or bin_too):
            return
        mode = PERMANENT if forever else RECYCLE
        report = await self.app.work("Cleaning", lambda p: junk.clean(picked, mode, p), removing=True)
        self.finished(report, "Deleted permanently" if forever or only_bin else "Moved to the Recycle Bin")
        self.forever.value = False
        await self.scan()


# ----- views that work on folders the user picks -----
class FolderView(View):
    KEY = ""

    def top(self):
        self.chips = ft.Row(wrap=True, spacing=8, run_spacing=8, expand=True)
        self.draw_chips()
        return [ft.Row([ft.OutlinedButton("Add folder", icon=ft.Icons.CREATE_NEW_FOLDER_OUTLINED, on_click=self.add),
                        self.chips], vertical_alignment=ft.CrossAxisAlignment.START, spacing=12), *self.tools()]

    def tools(self):
        return []

    @property
    def folders(self):
        return self.app.settings[self.KEY]

    def draw_chips(self):
        self.chips.controls = [ft.Chip(ft.Text(f, size=12), on_delete=lambda e, f=f: self.drop(f)) for f in self.folders]
        if not self.folders:
            self.chips.controls = [ft.Container(muted("No folders yet. Pick the ones to look in, for example a whole drive "
                                                      "or your pictures.", 13), padding=ft.Padding.only(top=8))]

    def changed(self):
        store.save(self.app.settings)
        self.draw_chips()
        self.app.page.update()

    def drop(self, f):
        self.folders.remove(f)
        self.changed()

    async def add(self, e=None):
        path = await self.app.picker.get_directory_path(dialog_title="Folder to look in")
        if not path:
            return
        path = canonical(path)
        if protected(path):
            self.app.toast("Windows, Program Files and AppData are off limits here.", error=True)
        elif norm(path) not in [norm(f) for f in self.folders]:
            self.folders.append(path)
            self.changed()

    def ready(self):
        if not self.folders:
            self.app.toast("Add a folder first.")
        return bool(self.folders)


class EmptyView(FolderView):
    TITLE, REMOVE, KEY = "Empty folders", "Remove…", "empty"
    RISK = ("Low risk. Now and then a program expects its empty folder to be there; most make it again. If something complains, "
            "restore the folder from the Recycle Bin.")

    def draw(self):
        self.ticked, self.limit = set(), PAGE * 5
        self.fill()

    def fill(self):
        if not self.found:
            self.body.content = blank(ft.Icons.FOLDER_OFF, "No empty folders" if self.found == [] else "Find empty folders",
                                      "Folders with nothing inside, or only more empty folders. Windows, Program Files, "
                                      "AppData, hidden folders and the insides of code projects' tools are left alone.")
        else:
            every = ft.Checkbox(label=f"Tick all {len(self.found):,}", value=len(self.ticked) == len(self.found), on_change=self.tick_all)
            rows = [self.row(p) for p, _ in self.found[:self.limit]]
            if len(self.found) > self.limit:
                rows.append(ft.TextButton(f"Show more ({len(self.found) - self.limit:,} left)", on_click=self.more))
            self.body.content = ft.Column([every, ft.Container(ft.ListView(rows, spacing=0, expand=True), expand=True, bgcolor=CARD,
                                                               border_radius=16, padding=10)], expand=True, spacing=4)
        self.refresh()

    def row(self, p):
        def change(e):
            (self.ticked.add if e.control.value else self.ticked.discard)(p)
            self.refresh()
        return ft.Row([ft.Checkbox(value=p in self.ticked, on_change=change), path_text(p), open_button(p)], height=32, spacing=8)

    def more(self, e):
        self.limit += PAGE * 5
        self.fill()

    def tick_all(self, e):
        self.ticked = {p for p, _ in self.found} if e.control.value else set()
        self.fill()

    def refresh(self):
        n = len(self.ticked)
        self.info.value = count(n, "folder") + " selected" if n else "Nothing selected"
        self.sub.value = "to the Recycle Bin" if n else ""
        self.go.disabled = not n
        self.app.page.update()

    async def scan(self, e=None):
        if self.ready():
            res = await self.app.work("Looking for empty folders", lambda p: empty.scan(list(self.folders), p))
            if res is not None:
                self.found = res
                self.draw()

    async def ask(self, e=None):
        picked = [x for x in self.found if x[0] in self.ticked]
        if await self.confirm(f"Move {count(len(picked), 'empty folder')} to the Recycle Bin?",
                              ["Each one is checked again first; if something appeared in it, it stays."], [(p, 0) for p, _ in picked]):
            self.finished(await self.app.work("Removing empty folders", lambda p: empty.clean(picked, p), removing=True),
                          "Moved to the Recycle Bin")
            await self.scan()


SIZES = {"1": "any size", "102400": "over 100 KB", "1048576": "over 1 MB", "10485760": "over 10 MB", "104857600": "over 100 MB"}
RULES = [("Keep the oldest, tick the rest", lambda r: (r[1], len(r[0]), r[0])),
         ("Keep the newest, tick the rest", lambda r: (-r[1], len(r[0]), r[0])),
         ("Keep the shortest path, tick the rest", lambda r: (len(r[0]), r[0]))]


class DupesView(FolderView):
    TITLE, REMOVE, KEY = "Duplicates", "Remove copies…", "dupes"
    RISK = ("Some risk. The same contents does not mean a copy is useless: one on another drive may be your backup, and a program, "
            "playlist or project may need its copy exactly where it is.")

    def tools(self):
        self.kind = ft.SegmentedButton([ft.Segment("files", label=ft.Text("Files")), ft.Segment("folders", label=ft.Text("Whole folders"))],
                                       selected=["files"], show_selected_icon=False, on_change=self.switch)
        self.min = ft.Dropdown(value=str(self.app.settings["min_size"]), options=[ft.DropdownOption(k, f"Files {v}") for k, v in SIZES.items()],
                               dense=True, width=190, on_select=self.set_min)
        self.auto = ft.PopupMenuButton(content=ft.Row([ft.Icon(ft.Icons.AUTO_FIX_HIGH, size=18, color=PRIMARY), ft.Text("Tick for me")],
                                                      tight=True), items=[ft.PopupMenuItem(t, on_click=lambda e, k=k: self.tick_by(k)) for t, k in RULES]
                                       + [ft.PopupMenuItem("Untick everything", on_click=lambda e: self.tick_by(None))])
        self.summary = muted("", 13, expand=True, no_wrap=True, overflow=ELLIPSIS)
        return [ft.Row([self.kind, self.min, self.summary, self.auto], spacing=14)]

    @property
    def folders_on(self):
        return "folders" in self.kind.selected

    def draw(self):
        self.files, self.dirs, self.limit = set(), set(), PAGE
        self.fill()

    @property
    def groups(self):
        return (self.found.folders if self.folders_on else self.found.files) if self.found else []

    def members(self, g):
        """[(path, date)] of a group."""
        if isinstance(g, dupes.FolderGroup):
            return [(p, max((r.mtime_ns for r in self.found.under[norm(p)]), default=0) / 1e9) for p, _ in g.folders]
        return [(r.path, r.mtime_ns / 1e9) for r in g.files]

    @property
    def ticked(self):
        return self.dirs if self.folders_on else self.files

    def switch(self, e):
        self.limit = PAGE
        self.fill()

    def set_min(self, e):
        self.app.settings["min_size"] = int(self.min.value)
        store.save(self.app.settings)

    def fill(self):
        self.auto.disabled = not self.groups
        if self.found:
            r = self.found
            self.summary.value = (f"{r.scanned:,} files compared. {count(len(r.files), 'set')} of equal files, "
                                  f"{human(sum(g.wasted for g in r.files))} in extra copies" + (f"; {r.unread:,} could not be read" if r.unread else ""))
        if not self.groups:
            what = "folders" if self.folders_on else "files"
            self.body.content = blank(ft.Icons.CONTENT_COPY, f"No duplicate {what}" if self.found else "Find duplicates",
                                      "Files are compared by their contents, not their names. Folders are listed when every file in "
                                      "them is the same. One copy always stays. Hidden, system and program folders are left alone.")
        else:
            cards = [self.card(g) for g in self.groups[:self.limit]]
            if len(self.groups) > self.limit:
                cards.append(ft.TextButton(f"Show more ({len(self.groups) - self.limit:,} left)", on_click=self.more))
            self.body.content = ft.ListView(cards, spacing=8, expand=True, padding=ft.Padding.only(right=12))
        self.refresh()

    def more(self, e):
        self.limit += PAGE
        self.fill()

    def card(self, g):
        members = self.members(g)
        if isinstance(g, dupes.FolderGroup):
            icon = ft.Icons.FOLDER_COPY
            title = f"{len(members)} folders, {count(g.count, 'file')}, {human(g.size)} each"
            if not g.same_names:
                title += " (same contents, file names differ)"
        else:
            icon, title = ft.Icons.CONTENT_COPY, f"{len(members)} copies, {human(g.size)} each"
        boxes = {}

        def change(e, path):
            on = self.ticked
            (on.add if e.control.value else on.discard)(path)
            if all(p in on for p, _ in members):
                on.discard(path)
                e.control.value = False
                self.app.toast("One copy has to stay.")
            self.refresh()
        rows = []
        for p, ts in members:
            boxes[p] = ft.Checkbox(value=p in self.ticked, on_change=lambda e, p=p: change(e, p))
            rows.append(ft.Row([boxes[p], path_text(p), muted(when(ts)), open_button(p)], height=32, spacing=8))
        return ft.Container(ft.Column([ft.Row([ft.Icon(icon, size=16, color=PRIMARY), ft.Text(title, weight=BOLD, size=13, expand=True),
                                               muted(f"{human(g.wasted)} extra")], spacing=8), *rows], spacing=2),
                            bgcolor=CARD, border_radius=16, padding=ft.Padding.symmetric(horizontal=14, vertical=10))

    def tick_by(self, key):
        self.ticked.clear()
        if key:
            for g in self.groups:
                keep, *rest = sorted(self.members(g), key=key)
                self.ticked.update(p for p, _ in rest)
        self.fill()

    def refresh(self):
        n, d = len(self.files), len(self.dirs)
        self.info.value = f"{human(dupes.freed(self.found, self.files, self.dirs))} selected" if n or d else "Nothing selected"
        parts = [count(k, w) for k, w in ((n, "file"), (d, "folder")) if k]
        self.sub.value = " and ".join(parts) + ", to the Recycle Bin" if parts else ""
        self.go.disabled = not (n or d)
        self.app.page.update()

    async def scan(self, e=None):
        if self.ready():
            size = self.app.settings["min_size"]
            res = await self.app.work("Looking for duplicates", lambda p: dupes.scan(list(self.folders), p, size))
            if res is not None:
                self.found = res
                self.draw()

    async def ask(self, e=None):
        files, dirs = sorted(self.files), sorted(self.dirs)
        bad = await asyncio.to_thread(dupes.conflicts, self.found, files, dirs)
        if bad:
            self.app.tell("Some files would lose their last copy", f"Every copy of {count(len(bad), 'file')} is ticked, counting the "
                          "ones inside ticked folders. Untick at least one copy of each:", [" = ".join(b) for b in bad])
            return
        sizes = {r.path: r.size for g in self.found.files for r in g.files}
        paths = [(p, sum(r.size for r in self.found.under[norm(p)])) for p in dirs] + [(p, sizes[p]) for p in files]
        if await self.confirm(f"Move {human(dupes.freed(self.found, files, dirs))} of copies to the Recycle Bin?",
                              ["Before each one goes, the copy that stays is checked again."], paths):
            found = self.found
            self.finished(await self.app.work("Removing copies", lambda p: dupes.clean(found, files, dirs, p), removing=True),
                          "Moved to the Recycle Bin")
            await self.scan()


# ----- the window -----
VIEWS = [(CleanView, ft.Icons.CLEANING_SERVICES_OUTLINED, ft.Icons.CLEANING_SERVICES),
         (DupesView, ft.Icons.CONTENT_COPY_OUTLINED, ft.Icons.CONTENT_COPY),
         (EmptyView, ft.Icons.FOLDER_OFF_OUTLINED, ft.Icons.FOLDER_OFF)]


def all_views():
    from .space_view import SpaceView              # these use the helpers above
    from .tools_view import BrowserView, RegistryView, StartupView, UninstallView
    return [*VIEWS, (SpaceView, ft.Icons.PIE_CHART_OUTLINE, ft.Icons.PIE_CHART),
            (UninstallView, ft.Icons.DELETE_SWEEP_OUTLINED, ft.Icons.DELETE_SWEEP),
            (StartupView, ft.Icons.ROCKET_LAUNCH_OUTLINED, ft.Icons.ROCKET_LAUNCH),
            (BrowserView, ft.Icons.PUBLIC, ft.Icons.PUBLIC),
            (RegistryView, ft.Icons.APP_REGISTRATION, ft.Icons.APP_REGISTRATION)]


def button_style(close=False):
    """A plain icon that gets a clearly visible box under the mouse, red for close."""
    over, down = (("#E81123", "#B00D1B") if close else
                  (ft.Colors.with_opacity(0.24, ft.Colors.ON_SURFACE), ft.Colors.with_opacity(0.36, ft.Colors.ON_SURFACE)))
    state, ink = ft.ControlState, ft.Colors.ON_SURFACE
    hot = ft.Colors.WHITE if close else ink
    return ft.ButtonStyle(shape=ft.RoundedRectangleBorder(radius=8), overlay_color=ft.Colors.TRANSPARENT, padding=0,
                          bgcolor={state.PRESSED: down, state.HOVERED: over, state.DEFAULT: ft.Colors.TRANSPARENT},
                          icon_color={state.PRESSED: hot, state.HOVERED: hot, state.DEFAULT: ink})


class App:
    def __init__(self, page, env=None):
        self.page, self.env = page, env
        self.settings, self.progress = store.load(), None
        self.picker = ft.FilePicker()
        page.title, page.padding, page.spacing = APP_NAME, 0, 0
        apply_theme(page, self.settings["theme"])
        from .update_view import Updates
        self.updates = Updates(self)
        views = all_views()
        self.views = [V(self) for V, _, _ in views]
        self.cur = 0
        self.rail = ft.NavigationRail(
            selected_index=0, label_type=ft.NavigationRailLabelType.ALL, min_width=RAIL_W, bgcolor=ft.Colors.TRANSPARENT, expand=True,
            scrollable=True, destinations=[ft.NavigationRailDestination(icon=i, selected_icon=s, label={"Empty folders": "Empty"}.get(V.TITLE, V.TITLE)) for V, i, s in views],
            on_change=lambda e: self.show(e.control.selected_index),
            leading=ft.Container(ft.Image(src=(ASSETS / "icon.png").read_bytes(), width=48, height=48), padding=ft.Padding.only(top=10, bottom=6)))
        self.title = ft.Text("", size=22, weight=BOLD)
        self.scan_b = ft.FilledButton("Scan", icon=ft.Icons.SEARCH, on_click=self.scan)
        self.what = ft.Text("", size=13, weight=BOLD)
        self.where = muted("", no_wrap=True, overflow=ELLIPSIS, expand=True)
        self.bar = ft.ProgressBar(value=None, border_radius=4)
        self.stop_b = ft.TextButton("Stop", icon=ft.Icons.STOP_CIRCLE_OUTLINED, on_click=self.stop)
        self.busy = ft.Container(ft.Column([ft.Row([self.what, self.where, self.stop_b], spacing=10), self.bar], spacing=4),
                                 visible=False, bgcolor=CARD, border_radius=16, padding=ft.Padding.symmetric(horizontal=16, vertical=8))
        self.body = ft.Container(expand=True)
        header = ft.Row([ft.WindowDragArea(ft.Container(self.title, padding=ft.Padding.symmetric(vertical=6)), expand=True), self.scan_b,
                         ft.IconButton(ft.Icons.HISTORY, tooltip="What was removed so far", on_click=self.history),
                         # donate, updates, light or dark: the same three, in this order, in every Sablja app
                         ft.IconButton(ft.Icons.FAVORITE, icon_color="#ff5e5b", tooltip="Donate on Ko-fi (opens your browser)",
                                       on_click=lambda e: webbrowser.open(KOFI)),
                         ft.IconButton(ft.Icons.SYSTEM_UPDATE_ALT, tooltip="Updates", on_click=self.updates.window),
                         ft.IconButton(ft.Icons.CONTRAST, tooltip="Light or dark", on_click=self.flip), *self.window_buttons()])
        page.add(ft.Row([ft.Container(ft.Column([self.rail, muted(f"v{__version__}", 10)], horizontal_alignment=ft.CrossAxisAlignment.CENTER),
                                      width=RAIL_W, padding=ft.Padding.only(bottom=8)), ft.VerticalDivider(width=1),
                         ft.Container(ft.Column([header, self.busy, self.body], spacing=12, expand=True), expand=True,
                                      padding=ft.Padding.only(left=18, right=14, top=12, bottom=14))], spacing=0, expand=True))
        page.on_keyboard_event = self.on_key
        self.show(0)
        page.run_task(self.updates.at_start)

    def window_buttons(self):
        """Minimize, maximize and close: the Windows title bar is hidden because it would stay white."""
        w = self.page.window
        if self.page.web:
            return []

        def mini(e):
            w.minimized = True
            self.page.update()

        def zoom(e):
            w.maximized = not w.maximized
            self.page.update()

        async def close(e):
            await w.close()
        return [ft.Container(width=1, height=22, bgcolor=ft.Colors.OUTLINE_VARIANT),
                *[ft.IconButton(icon, icon_size=18, tooltip=tip, on_click=fn, width=40, height=36, style=button_style(tip == "Close"))
                  for icon, tip, fn in ((ft.Icons.REMOVE, "Minimize", mini), (ft.Icons.CROP_SQUARE, "Maximize", zoom),
                                        (ft.Icons.CLOSE, "Close", close))]]

    def show(self, n):
        self.cur = self.rail.selected_index = n
        self.title.value, self.body.content = self.views[n].TITLE, self.views[n].control
        self.page.update()
        if getattr(self.views[n], "AUTO", False) and self.views[n].found is None:
            self.page.run_task(self.scan)
        elif hasattr(self.views[n], "shown"):
            self.views[n].shown()

    async def scan(self, e=None):
        await self.views[self.cur].scan()

    async def on_key(self, e):
        if e.key == "F5" and not self.progress:
            await self.scan()
        elif e.key == "Escape":
            self.stop()

    def stop(self, e=None):
        if self.progress:
            self.progress.cancelled = True

    async def work(self, title, job, removing=False):
        """Run job(progress) on a thread, showing where it is. None when it was stopped or failed."""
        if self.progress:
            return None
        p = self.progress = Progress()
        self.what.value, self.where.value, self.bar.value = title, "", None
        self.busy.visible, self.scan_b.disabled, self.body.disabled, self.rail.disabled = True, True, True, True
        self.page.update()
        task = asyncio.create_task(asyncio.to_thread(job, p))
        try:
            while not task.done():
                await asyncio.wait([task], timeout=0.15)
                self.where.value = p.text
                self.bar.value = p.done / p.total if p.total else None
                self.page.update()
            return task.result()
        except Cancelled:
            self.toast("Stopped.")
        except Exception as ex:
            if removing:
                raise
            self.toast(f"Something went wrong: {ex}", error=True)
        finally:
            self.progress = None
            self.busy.visible, self.scan_b.disabled, self.body.disabled, self.rail.disabled = False, False, False, False
            self.page.update()
        return None

    def toast(self, msg, error=False):
        self.page.show_dialog(ft.SnackBar(ft.Text(msg, color=ft.Colors.WHITE if error else None), bgcolor=ft.Colors.RED_700 if error else None,
                                          duration=3000, behavior=ft.SnackBarBehavior.FLOATING, width=460, persist=False))

    def tell(self, title, text, rows=()):
        more = [ft.Container(ft.ListView([path_text(r) for r in rows[:500]], spacing=4), height=min(280, 24 * len(rows) + 24),
                             padding=10, bgcolor=CARD_HI, border_radius=10)] if rows else []
        self.page.show_dialog(ft.AlertDialog(title=ft.Text(title, size=20), content=ft.Column([ft.Text(text, size=13), *more], tight=True, width=680),
                                             actions=[ft.TextButton("Close", on_click=lambda e: self.page.pop_dialog())]))
        self.page.update()

    def show_report(self, r, how):
        why = Counter(reason for _, reason in r.skipped)
        text = f"{how}: {count(len(r.removed), 'item')}" + (f", {human(r.size)}." if r.size else ".")
        if r.cancelled:
            text += " Stopped before the end."
        if how.startswith("Moved") and r.size:
            text += " The space is free once you empty the Recycle Bin."
        if why:
            text += "\n\nLeft in place: " + ", ".join(f"{n:,} {w}" for w, n in why.most_common()) + "."
        self.tell("Done" if r.removed else "Nothing was removed", text, [f"{w}: {p}" for p, w in r.skipped])

    def history(self, e=None):
        if store.HISTORY.exists():
            os.startfile(store.HISTORY)
        else:
            self.toast("Nothing has been removed yet.")

    def flip(self, e=None):
        self.settings["theme"] = "White" if self.settings["theme"] != "White" else "Black"
        store.save(self.settings)
        apply_theme(self.page, self.settings["theme"])
        for v in self.views:
            if hasattr(v, "recolor"):
                v.recolor()
        self.page.update()


def main(page: ft.Page, env=None):
    w = page.window
    w.min_width, w.min_height, w.width, w.height = 900, 600, 1180, 820
    w.title_bar_hidden = w.title_bar_buttons_hidden = True
    w.icon = str(ASSETS / "icon.ico")
    App(page, env)
