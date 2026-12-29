"""The pages Startup, Uninstall (with the leftovers of a program), Browsers and Registry."""

import asyncio
import os

import flet as ft

from . import browsers, leftovers, programs, reg, registry, startup, store
from .fsutil import human
from .ui import (BOLD, CARD, ELLIPSIS, MUTED, PRIMARY, View, ask_first, blank, count, muted, open_button, path_text, restart_as_admin,
                 small_print)


def admin_note(text):
    """A line with a button, only when the app has no administrator rights."""
    return [] if reg.is_admin() else [ft.Row([ft.Icon(ft.Icons.LOCK_OUTLINE, size=16, color=MUTED), muted(text, expand=True),
                                              ft.TextButton("Restart as administrator", on_click=restart_as_admin)], spacing=8)]


class ListPage:
    """A page with a plain list that loads by itself the first time it is opened."""
    TITLE = RISK = ""
    AUTO = True

    def __init__(self, app):
        self.app, self.found = app, None
        self.body = ft.Container(expand=True)
        self.control = ft.Column([*self.top(), self.body, small_print(self.RISK)], spacing=12, expand=True)

    def top(self):
        return []

    def show_list(self, rows):
        self.body.content = ft.Container(ft.ListView(rows, spacing=2, expand=True), bgcolor=CARD, border_radius=16, padding=10)
        self.app.page.update()


class StartupView(ListPage):
    TITLE = "Startup"
    RISK = ("Low risk, and you can switch everything on again. A program that is off still works when you open it yourself, but its "
            "updates, sync or notifications may wait until then. Leave Windows Security and your sound driver on.")

    def top(self):
        return [ft.Row([muted("Programs that start when you sign in to Windows. Switch off what you don't need; nothing is deleted.", 13, expand=True),
                        ft.TextButton("Store apps…", tooltip="Apps from the Microsoft Store are only listed in Windows Settings",
                                      on_click=lambda e: os.startfile("ms-settings:startupapps"))]),
                *admin_note("Entries with a lock are for all users of this PC and need administrator rights to change.")]

    async def scan(self, e=None):
        res = await self.app.work("Reading the startup list", lambda p: startup.scan(p, self.app.env))
        if res is not None:
            self.found = res
            self.draw()

    def draw(self):
        if not self.found:
            self.body.content = blank(ft.Icons.ROCKET_LAUNCH, "Nothing starts with Windows", "The list is empty.")
            self.app.page.update()
            return
        on = sum(e.on for e in self.found)
        self.show_list([ft.Container(ft.Text(f"{on} of {len(self.found)} are on", size=13, weight=BOLD), padding=ft.Padding.only(left=8, bottom=4)),
                        *[self.row(e) for e in self.found]])

    def row(self, entry):
        note = [x for x in ("all users" if entry.everyone else "", "its program is missing; see the Registry page" if entry.gone else "") if x]
        exe = entry.command if os.path.isabs(entry.source) else reg.split_command(entry.command)[0]
        return ft.Container(ft.Row([
            ft.Icon(ft.Icons.HELP_OUTLINE if entry.gone else ft.Icons.ROCKET_LAUNCH, size=18, color=PRIMARY if entry.on and not entry.gone else MUTED),
            ft.Column([ft.Row([ft.Text(entry.name, size=14, weight=BOLD, no_wrap=True, overflow=ELLIPSIS), *([muted(", ".join(note), 11)] if note else [])],
                              spacing=8), ft.Row([path_text(entry.command, color=MUTED)])], spacing=0, expand=True),
            open_button(exe) if os.path.isabs(exe) and not entry.gone else ft.Container(width=32),
            ft.Icon(ft.Icons.LOCK_OUTLINE, size=16, color=ft.Colors.TRANSPARENT if entry.allowed else MUTED),
            ft.Switch(value=entry.on, disabled=not entry.allowed, tooltip=None if entry.allowed else "Needs administrator rights",
                      on_change=lambda e: self.flip(entry))], spacing=12), padding=ft.Padding.symmetric(horizontal=8, vertical=4))

    def flip(self, entry):
        why = startup.switch(entry, not entry.on)
        self.app.toast(f"Not changed: {why}." if why else f"{entry.name} {'starts' if entry.on else 'no longer starts'} with Windows.", error=bool(why))
        self.draw()


SORTS = {"size": "Biggest first", "name": "By name", "date": "Newest first"}


class UninstallView(ListPage):
    TITLE = "Uninstall"
    RISK = ("The program is removed for good, not to the Recycle Bin, and its uninstaller may delete its settings or saved games too. "
            "Don't remove drivers or Visual C++ and .NET packages: other programs need them.")

    def __init__(self, app):
        super().__init__(app)
        self.waiting, self.left = set(), None          # keys whose uninstaller is open; the leftovers page while it is open
        self.page_of_programs = self.control
        self.control = ft.Container(self.page_of_programs, expand=True)

    def top(self):
        self.find = ft.TextField(hint_text="Find a program", prefix_icon=ft.Icons.SEARCH, dense=True, width=280, on_change=lambda e: self.draw(),
                                 tooltip="Type the name of a program you removed earlier to look for what it left behind")
        self.sort = ft.Dropdown(value="size", options=[ft.DropdownOption(k, v) for k, v in SORTS.items()], dense=True, width=170,
                                on_select=lambda e: self.draw())
        self.total = muted("", 13, expand=True)
        self.past = ft.Column(spacing=6, visible=False)
        return [ft.Row([self.find, self.sort, self.total,
                        ft.TextButton("Store apps…", tooltip="Apps from the Microsoft Store are only listed in Windows Settings",
                                      on_click=lambda e: os.startfile("ms-settings:appsfeatures"))], spacing=12), self.past]

    async def scan(self, e=None):
        if self.left:
            await self.left.scan()
            return
        res = await self.app.work("Reading installed programs", programs.scan)
        if res is not None:
            self.found = res
            self.draw()

    def shown(self):
        """The page is opened again: programs that went away in the meantime leave the list."""
        if not self.left and not self.app.progress:
            self.forget_gone()
            self.draw()

    def forget_gone(self):
        self.found = [p for p in self.found or [] if reg.exists(p.key)]

    def draw(self):
        typed = (self.find.value or "").strip()
        words = typed.lower().split()
        some = [p for p in self.found or [] if all(w in f"{p.name} {p.publisher}".lower() for w in words)]
        some.sort(key={"size": lambda p: -p.size, "name": lambda p: p.name.lower(), "date": lambda p: -int(p.date or 0)}[self.sort.value])
        self.total.value = f"{count(len(some), 'program')}, {human(sum(p.size for p in some))}"
        self.draw_past()
        none = [muted("No program with that name is installed.", 13)]
        if len(typed) > 2:
            none.append(ft.Row([ft.OutlinedButton(f"Look for leftovers of “{typed}”", icon=ft.Icons.SEARCH, on_click=lambda e:
                                                  self.app.page.run_task(self.look, leftovers.Gone(typed)))]))
        self.show_list([self.row(p) for p in some] or none)

    # ----- what was uninstalled here -----
    def noted(self):
        """Programs uninstalled here whose leftovers were not dealt with; kept in the settings, so a restart doesn't lose them."""
        return [leftovers.Gone(**g) for g in self.app.settings["uninstalled"]]

    def note(self, gone, keep=True):
        old = [g for g in self.app.settings["uninstalled"] if g["name"].lower() != gone.name.lower()]
        self.app.settings["uninstalled"] = ([vars(gone)] if keep else []) + old[:4]
        store.save(self.app.settings)

    def draw_past(self):
        def drop(g):
            self.note(g, keep=False)
            self.draw()
        gone = [g for g in self.noted() if not (g.key and reg.exists(g.key))]
        self.past.controls = [ft.Container(ft.Row([
            ft.Icon(ft.Icons.CHECK_CIRCLE_OUTLINE, size=18, color=PRIMARY),
            ft.Text(f"{g.name} is uninstalled. It may have left something behind.", size=13, expand=True, no_wrap=True, overflow=ELLIPSIS),
            ft.FilledButton("Leftovers…", on_click=lambda e, g=g: self.app.page.run_task(self.look, g)),
            ft.IconButton(ft.Icons.CLOSE, icon_size=16, tooltip="Don't show this again", on_click=lambda e, g=g: drop(g))], spacing=12),
            bgcolor=CARD, border_radius=16, padding=ft.Padding.symmetric(horizontal=14, vertical=6)) for g in gone]
        self.past.visible = bool(gone)

    async def look(self, gone):
        """Open the leftovers of a program. A typed name of one that was uninstalled here gets its folder and maker too."""
        gone = next((g for g in self.noted() if g.name.lower() == gone.name.lower()), gone)
        page = LeftoversView(self.app, self, gone)
        if await page.scan() is None:
            return
        if not page.any():
            self.note(gone, keep=False)
            self.draw()
            self.app.tell(f"No leftovers of {gone.name}", page.nothing())
            return
        self.note(gone)
        self.left, self.control.content = page, page.control
        self.app.page.update()

    def back(self, e=None):
        self.left, self.control.content = None, self.page_of_programs
        self.forget_gone()
        self.draw()

    def row(self, p):
        about = " · ".join(x for x in (p.publisher, p.version, f"installed {p.date[6:]}.{p.date[4:6]}.{p.date[:4]}" if p.date else "") if x)
        if p.key in self.waiting:
            about = "Its uninstaller is open. This row goes away when it is done."
        return ft.Container(ft.Row([
            ft.Column([ft.Text(p.name, size=14, weight=BOLD, no_wrap=True, overflow=ELLIPSIS, tooltip=p.name),
                       muted(about, 11, no_wrap=True, overflow=ELLIPSIS)], spacing=0, expand=True),
            ft.Container(ft.Text(human(p.size) if p.size else "?", size=13, tooltip=None if p.size else "The program doesn't say"), width=80,
                         alignment=ft.Alignment.CENTER_RIGHT),
            open_button(p.folder) if p.folder else ft.Container(width=32),
            ft.OutlinedButton("Uninstall…", on_click=lambda e: self.app.page.run_task(self.ask, p))], spacing=12),
            padding=ft.Padding.symmetric(horizontal=8, vertical=4))

    async def ask(self, p):
        if not await ask_first(self.app, f"Uninstall {p.name}?", [
                "This opens the program's own uninstaller, which may ask more questions. It can't be undone; you would have to install it again.",
                "When it is done, you can look at what it left behind."],
                [(p.folder or p.name, p.size)], "Uninstall", danger=True):
            return
        why = await asyncio.to_thread(programs.uninstall, p)
        if why:
            self.app.toast(f"Not uninstalled: {why}.", error=True)
            if not reg.exists(p.key):
                self.forget_gone()
                self.draw()
            return
        self.note(leftovers.Gone(p.name, p.publisher, p.places, p.key))
        self.app.toast(f"Finish it in the window of {p.name}.")
        if p.key not in self.waiting:
            self.waiting.add(p.key)
            self.draw()
            await self.wait_for(p)

    async def wait_for(self, p):
        """Most uninstallers go on in a second process, so the program's entry in Windows is what tells that it is done."""
        while True:
            await asyncio.sleep(1)
            if not reg.exists(p.key):
                await asyncio.sleep(3)                 # it may still be deleting, or an update may put the entry back
                if not reg.exists(p.key):
                    break
        self.waiting.discard(p.key)
        while self.app.progress:
            await asyncio.sleep(0.5)
        self.forget_gone()
        if self.left:
            return                                     # looking at another one; this one waits in the list above the programs
        self.draw()
        if self.app.views[self.app.cur] is self:
            await self.look(next((g for g in self.noted() if g.key == p.key), leftovers.Gone(p.name, p.publisher, p.places, p.key)))
        else:
            self.app.toast(f"{p.name} is uninstalled. The Uninstall page shows what it left behind.")


class TickView(View):
    """Groups with a tick for each entry. Nothing is ticked at first."""
    EMPTY = START = ("", "")
    ICON = ft.Icons.CHECK

    def draw(self):
        self.ticked, self.open = set(), set()
        self.fill()

    def why_not(self, item):
        """Why an entry can't be ticked now, or ""."""
        return ""

    def can(self, g):
        return [i for i in g.items if not self.why_not(i)]

    def fill(self):
        groups = [g for g in self.found or [] if g.items]
        if not groups:
            self.body.content = blank(self.ICON, *(self.START if self.found is None else self.EMPTY))
        else:
            self.body.content = ft.ListView([self.card(g) for g in groups], spacing=8, expand=True, padding=ft.Padding.only(right=12))
        self.refresh()

    def tick(self, items, on):
        for i in items:
            (self.ticked.add if on else self.ticked.discard)(i.id)
        self.fill()

    def picked(self):
        return [(g, i) for g in self.found or [] for i in g.items if i.id in self.ticked and not self.why_not(i)]

    def refresh(self):
        n = len(self.picked())
        self.info.value = self.total(n) if n else "Nothing selected"
        self.sub.value = self.HOW if n else ""
        self.go.disabled = not n
        self.app.page.update()


class BrowserView(TickView):
    TITLE, REMOVE, HOW = "Browsers", "Clear…", "deleted for good"
    ICON = ft.Icons.PUBLIC
    START = ("Clear history and cookies", "Press Scan. Close a browser first if you want to clear it.")
    EMPTY = ("Nothing to clear", "No browser on this PC has any history or cookies.")
    RISK = ("Permanent. Without cookies you have to sign in to websites again, so have your passwords ready. Bookmarks, saved passwords and "
            "open tabs stay. If your browser syncs with an account, that account can still have the history and bring it back.")

    def why_not(self, item):
        return f"Close {item.browser} first, then scan again" if item.busy else ""

    def total(self, n):
        return f"{human(sum(i.size for _, i in self.picked()))} selected"

    def card(self, g):
        rows = []
        for i in g.items:
            title, one, hint = browsers.NAMES[i.kind]
            why = self.why_not(i)
            rows.append(ft.Row([
                ft.Checkbox(value=i.id in self.ticked, disabled=bool(why), on_change=lambda e, i=i: self.tick([i], e.control.value)),
                ft.Column([ft.Text(title, size=13), muted(why or hint, 11)], spacing=0, expand=True),
                muted(count(i.count, one) if i.count is not None else ""),
                ft.Container(muted(human(i.size)), width=70, alignment=ft.Alignment.CENTER_RIGHT)], spacing=8))
        return ft.Container(ft.Column([ft.Row([ft.Icon(ft.Icons.PUBLIC, size=18, color=PRIMARY), ft.Text(g.title, size=15, weight=BOLD)]), *rows],
                                      spacing=4), bgcolor=CARD, border_radius=16, padding=ft.Padding.symmetric(horizontal=14, vertical=10))

    async def scan(self, e=None):
        res = await self.app.work("Looking for browsers", lambda p: browsers.scan(p, self.app.env))
        if res is not None:
            self.found = res
            self.draw()

    async def ask(self, e=None):
        picked = self.picked()
        lines = ["This cannot be undone."]
        if any(i.kind == "cookies" for _, i in picked):
            lines.append("You will be signed out of most websites in these browsers.")
        shown = [(f"{g.title}: {browsers.NAMES[i.kind][0].lower()}" + (f", {count(i.count, browsers.NAMES[i.kind][1])}" if i.count else ""), i.size)
                 for g, i in picked]
        if await self.confirm("Clear this for good?", lines, shown, True):
            self.finished(await self.app.work("Clearing", lambda p: browsers.clean([i for _, i in picked], p), removing=True), "Deleted permanently")
            await self.scan()


class RegistryView(TickView):
    TITLE, REMOVE, HOW = "Registry", "Remove…", "saved to a backup file first"
    ICON = ft.Icons.APP_REGISTRATION
    START = ("Find dead registry entries", "Press Scan. Only entries that point at a program or file that no longer exists are listed.")
    EMPTY = ("No dead entries", "Every entry this page looks at points at something that exists.")
    RISK = ("Cleaning the registry doesn't make a PC faster, and a wrong entry can break a program. To undo, open Backups, "
            "double-click the newest file and say yes.")

    def top(self):
        return admin_note("Entries with a lock are for all users of this PC and need administrator rights to remove.")

    def options(self):
        return [ft.TextButton("Backups", icon=ft.Icons.FOLDER_OPEN, on_click=self.backups, tooltip="Everything removed here so far, to put it back")]

    def backups(self, e):
        if registry.BACKUPS.is_dir():
            os.startfile(registry.BACKUPS)
        else:
            self.app.toast("No backups yet. The first one is made when you remove something.")

    def why_not(self, item):
        return "" if item.allowed else "Needs administrator rights"

    def total(self, n):
        return count(n, "entry", "entries") + " selected"

    def card(self, g):
        can, opened = self.can(g), g.id in self.open
        on = sum(i.id in self.ticked for i in can)
        rows = []
        if opened:
            rows = [ft.Container(ft.ListView([self.row(i) for i in g.items[:1000]], spacing=0), height=min(320, 32 * len(g.items) + 4),
                                 padding=ft.Padding.only(left=8))]
            if len(g.items) > 1000:
                rows.append(muted(f"The first 1,000 of {len(g.items):,} are listed; the tick above covers all of them."))

        def toggle(e):
            self.open ^= {g.id}
            self.fill()
        return ft.Container(ft.Column([ft.Row([
            ft.Checkbox(value=(True if on == len(can) else None) if on else False, tristate=0 < on < len(can), disabled=not can,
                        on_change=lambda e: self.tick(can, not on)),
            ft.Icon(getattr(ft.Icons, g.icon), color=PRIMARY),
            ft.Column([ft.Text(g.title, size=15, weight=BOLD), muted(g.hint), small_print(g.risk)], spacing=1, expand=True),
            muted(count(len(g.items), "entry", "entries")), ft.IconButton(ft.Icons.EXPAND_LESS if opened else ft.Icons.EXPAND_MORE,
                                                                        tooltip="Hide the list" if opened else "See every entry", on_click=toggle)],
            spacing=12), *rows], spacing=8), bgcolor=CARD, border_radius=16, padding=ft.Padding.symmetric(horizontal=14, vertical=10))

    def row(self, i):
        why = self.why_not(i)
        return ft.Row([ft.Checkbox(value=i.id in self.ticked, disabled=bool(why), on_change=lambda e: self.tick([i], e.control.value)),
                       path_text(i.label), ft.Text(f"missing: {i.gone}", size=12, color=MUTED, no_wrap=True, overflow=ELLIPSIS, expand=True,
                                                   tooltip=f"{reg.full(i.key)}\nmissing: {i.gone}"),
                       ft.Icon(ft.Icons.LOCK_OUTLINE, size=16, color=MUTED, tooltip=why) if why else ft.Container(width=16)], height=32, spacing=8)

    async def scan(self, e=None):
        res = await self.app.work("Looking through the registry", registry.scan)
        if res is not None:
            self.found = res
            self.draw()

    async def ask(self, e=None):
        picked = [(g.id, i) for g, i in self.picked()]
        if await self.confirm(f"Remove {count(len(picked), 'registry entry', 'registry entries')}?", [
                "They are saved to a backup file first. Each one is checked again; if its file is back, it stays."],
                [(i.gone if i.label == i.gone else f"{i.label}, missing: {i.gone}", None) for _, i in picked], yes="Remove"):
            self.finished(await self.app.work("Removing entries", lambda p: registry.clean(picked, p), removing=True), "Removed from the registry")
            await self.scan()


class LeftoversView(RegistryView):
    """Opened from the Uninstall page, in its place."""
    REMOVE, HOW = "Remove…", "folders to the Recycle Bin, registry entries to a backup file"
    RISK = ("Look at a folder before you tick it: it can hold saved games, projects or settings you want to keep. "
            "To undo, restore folders from the Recycle Bin and double-click the newest file in Backups.")

    def __init__(self, app, owner, gone):
        self.owner, self.gone, self.still = owner, gone, []
        self.warn = muted("", 12)
        super().__init__(app)

    def top(self):
        return [ft.Row([ft.TextButton("Programs", icon=ft.Icons.ARROW_BACK, on_click=self.owner.back),
                        ft.Text(f"Left behind by {self.gone.name}", size=16, weight=BOLD, expand=True, no_wrap=True, overflow=ELLIPSIS)]),
                self.warn, *admin_note("Entries with a lock need administrator rights to remove. After the restart, open Uninstall again.")]

    def any(self):
        return any(g.items for g in self.found or [])

    def nothing(self):
        return ("No folders, shortcuts, registry settings or file types with its name were found." +
                (f" Only part of the search was possible, because this is still installed: {', '.join(self.still[:3])}." if self.still else ""))

    def total(self, n):
        size = sum(i.size for _, i in self.picked())
        return count(n, "item") + " selected" + (f", {human(size)}" if size else "")

    def row(self, i):
        why = self.why_not(i)
        return ft.Row([ft.Checkbox(value=i.id in self.ticked, disabled=bool(why), on_change=lambda e: self.tick([i], e.control.value)),
                       path_text(i.label), ft.Container(muted(i.detail, no_wrap=True, overflow=ELLIPSIS, tooltip=i.detail), width=230),
                       ft.Container(muted(human(i.size) if i.size else ""), width=70, alignment=ft.Alignment.CENTER_RIGHT),
                       open_button(i.path) if i.path else ft.Container(width=32),
                       ft.Icon(ft.Icons.LOCK_OUTLINE, size=16, color=MUTED, tooltip=why) if why else ft.Container(width=16)], height=32, spacing=8)

    async def scan(self, e=None):
        res = await self.app.work(f"Looking for leftovers of {self.gone.name}", lambda p: leftovers.find(self.gone, p, self.app.env))
        if res is None:
            return None
        self.found, self.still = res
        self.warn.value = (f"Still installed: {', '.join(self.still[:3])}. Things that could belong to it are not listed."
                           if self.still else "Nothing is ticked for you. Tick what should go, then press Remove.")
        self.draw()
        return True

    def draw(self):
        super().draw()
        few = [g.id for g in self.found or [] if len(g.items) <= 6]
        if few:                                        # short lists are open at once
            self.open = set(few)
            self.fill()

    async def ask(self, e=None):
        picked = [i for _, i in self.picked()]
        if not await self.confirm(f"Remove {count(len(picked), 'leftover')} of {self.gone.name}?", [
                "Folders and shortcuts go to the Recycle Bin. Registry entries are saved to a backup file first."],
                [(i.label, i.size or None) for i in picked], yes="Remove"):
            return
        self.finished(await self.app.work("Removing leftovers", lambda p: leftovers.clean(self.gone, picked, p, self.app.env), removing=True),
                      "Removed")
        await self.scan()
        if not self.any():
            self.owner.note(self.gone, keep=False)
            self.owner.back()
