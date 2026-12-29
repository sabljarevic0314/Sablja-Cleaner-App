"""The Disk space page: a folder tree with sizes on the left, a pie of the chosen folder on the right."""

import math
import os

import flet as ft
import flet.canvas as cv

from . import space, store
from .fsutil import canonical, human, measure, norm
from .remove import PERMANENT, RECYCLE, Target, remove
from .ui import (BOLD, CARD, CARD_HI, ELLIPSIS, MUTED, PALETTES, PRIMARY, ask_first, blank, count, muted, path_text, reveal, small_print)

# Checked for colour blindness in this order, on the card colour of each theme; the last one is for "smaller items".
COLORS = {"Black": ["#338ced", "#e76624", "#00a888", "#d28e05", "#e24d8b", "#0aac23", "#9887ef", "#5b606b"],
          "White": ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#a9aeb8"]}
PIE, SHOWN, INDENT = 236, 100, 18            # pie size; rows shown per folder; indent per level


def percent(part, whole):
    p = 100 * part / whole if whole else 0
    return f"{p:.0f}%" if p >= 9.95 else f"{p:.1f}%" if p >= 0.05 else "<0.1%" if part else "0%"


class SpaceView:
    TITLE = "Disk space"

    def __init__(self, app):
        self.app, self.root, self.cur, self.open, self.rows = app, None, None, set(), {}
        self.places = ft.Row(wrap=True, spacing=10, run_spacing=10)
        self.body = ft.Container(expand=True)
        self.tree = ft.ListView(expand=True, spacing=0, item_extent=30)
        self.where = ft.Text("", size=14, weight=BOLD, no_wrap=True, overflow=ELLIPSIS, expand=True)
        self.total = muted("", 12)
        self.up = ft.IconButton(ft.Icons.ARROW_UPWARD, icon_size=18, tooltip="One folder up", on_click=lambda e: self.pick(self.cur.parent))
        self.canvas = cv.Canvas(width=PIE, height=PIE, content=ft.GestureDetector(
            on_tap_up=self.tap, on_secondary_tap_down=self.pie_menu, on_hover=self.hover, on_exit=lambda e: self.point(None), hover_interval=40,
            mouse_cursor=ft.MouseCursor.CLICK))
        self.legend = ft.Column(spacing=0, scroll=ft.ScrollMode.AUTO, expand=True)
        side = ft.Container(ft.Column([
            ft.Row([self.up, ft.Column([ft.Row([self.where]), self.total], spacing=0, expand=True)], spacing=4),
            ft.Container(self.canvas, alignment=ft.Alignment.CENTER), self.legend], spacing=8),
            width=350, bgcolor=CARD, border_radius=16, padding=14)
        head = ft.Row([ft.Text("Folder", size=12, color=MUTED, expand=True), *[
            ft.Container(muted(t), width=w, alignment=ft.Alignment.CENTER_RIGHT) for t, w in
            (("Part of folder above", 152), ("Size", 70), ("Files", 70))], ft.Container(width=32)], spacing=8)
        self.found = ft.Row([ft.Container(ft.Column([head, self.tree], spacing=4), expand=True, bgcolor=CARD, border_radius=16,
                                          padding=ft.Padding.only(left=12, right=10, top=10, bottom=10)), side],
                            spacing=12, expand=True, vertical_alignment=ft.CrossAxisAlignment.STRETCH)
        self.menu = ft.ContextMenu(self.body, expand=True, on_select=self.chosen)
        self.control = ft.Column([self.places, self.menu, small_print(
            "Right-click a file or folder to delete it. The app can't know what your own files are worth, so look before you delete, and use "
            "the Recycle Bin when unsure. Windows and program folders can't be deleted here; use the Uninstall page.")], spacing=12, expand=True)
        self.body.content = blank(ft.Icons.PIE_CHART_OUTLINE, "See which folders use the space",
                                  "Pick a drive or a folder above. A big drive takes from a few seconds to a few minutes.")
        self.draw_places()

    # ----- what to look at -----
    def draw_places(self):
        target = self.app.settings.get("space")

        def tile(path, icon, title, sub, meter=None):
            on = path is not None and target == path
            return ft.Container(ft.Row([ft.Icon(icon, color=PRIMARY), ft.Column([
                ft.Text(title, size=13, weight=BOLD, no_wrap=True, overflow=ELLIPSIS), *([ft.ProgressBar(value=meter, width=170, border_radius=3)]
                                                                                        if meter is not None else []), muted(sub, 11, no_wrap=True, overflow=ELLIPSIS, tooltip=sub)],
                spacing=3, tight=True, width=180)], spacing=10, tight=True), padding=ft.Padding.symmetric(horizontal=14, vertical=10),
                bgcolor=ft.Colors.SECONDARY_CONTAINER if on else CARD, border_radius=14, ink=True,
                on_click=self.browse if path is None else lambda e: self.start(path))
        self.places.controls = [tile(d, ft.Icons.STORAGE, d[:2], f"{human(free)} free of {human(total)}", 1 - free / total)
                                for d, total, free in space.drives()]
        if target and os.path.dirname(target) != target:
            self.places.controls.append(tile(target, ft.Icons.FOLDER, os.path.basename(target), os.path.dirname(target)))
        self.places.controls.append(tile(None, ft.Icons.CREATE_NEW_FOLDER_OUTLINED, "Other folder…", "Look at one folder only"))

    def browse(self, e=None):
        async def ask():
            path = await self.app.picker.get_directory_path(dialog_title="Folder to measure")
            if path:
                await self.look(canonical(path))
        self.app.page.run_task(ask)

    def start(self, path):
        self.app.page.run_task(self.look, path)

    async def look(self, path):
        self.app.settings["space"] = path
        store.save(self.app.settings)
        self.draw_places()
        await self.scan()

    async def scan(self, e=None):
        path = self.app.settings.get("space")
        if not path:
            self.app.toast("Pick a drive or a folder first.")
            return
        root = await self.app.work("Measuring folders", lambda p: space.scan(path, p))
        if root:
            self.root, self.open = root, {root}
            self.body.content = self.found
            self.draw_places()
            self.pick(root)

    # ----- tree -----
    def draw_tree(self):
        self.rows, out = {}, []

        def add(node, depth):
            out.append(self.row(node, depth))
            if node not in self.open:
                return
            kids = node.children()
            for k in kids[:SHOWN]:
                add(k, depth + 1)
            n = len(kids) - SHOWN if len(kids) > SHOWN else 0
            if n or node.rest[0]:
                left = sum(k.size for k in kids[SHOWN:]) + node.rest[1]
                out.append(self.line(None, depth + 1, f"{n + node.rest[0]:,} smaller items", left, node.size, ""))
        add(self.root, 0)
        self.tree.controls = out

    def line(self, node, depth, name, size, whole, files):
        is_dir = node is not None and node.dirs is not None
        can_open = is_dir and bool(node.dirs or node.files)
        arrow = (ft.IconButton(ft.Icons.KEYBOARD_ARROW_DOWN if node in self.open else ft.Icons.KEYBOARD_ARROW_RIGHT, icon_size=18, width=24,
                               height=24, padding=0, on_click=lambda e: self.toggle(node)) if can_open else ft.Container(width=24))
        icon = ft.Icons.MORE_HORIZ if node is None else ft.Icons.LOCK_OUTLINE if node.blocked else \
            ft.Icons.FOLDER if is_dir else ft.Icons.INSERT_DRIVE_FILE_OUTLINED
        line = ft.Container(ft.Row([
            ft.Container(width=INDENT * depth), arrow, ft.Icon(icon, size=16, color=PRIMARY if is_dir and not node.blocked else MUTED),
            path_text(name) if node is None or not node.blocked else ft.Text(f"{name}  (locked)", tooltip="Needs administrator rights", size=12, color=MUTED,
                                                                             no_wrap=True, overflow=ELLIPSIS, expand=True),
            ft.ProgressBar(value=size / whole if whole else 0, width=96, bar_height=8, border_radius=3, bgcolor=CARD_HI),
            ft.Container(muted(percent(size, whole)), width=48, alignment=ft.Alignment.CENTER_RIGHT),
            ft.Container(ft.Text(human(size), size=12), width=70, alignment=ft.Alignment.CENTER_RIGHT),
            ft.Container(muted(files), width=70, alignment=ft.Alignment.CENTER_RIGHT),
            ft.IconButton(ft.Icons.FOLDER_OPEN, icon_size=16, width=32, height=28, padding=0, tooltip="Show in Explorer",
                          on_click=lambda e: reveal(node.path)) if node is not None else ft.Container(width=32)], spacing=8),
            height=30, border_radius=8, bgcolor=CARD_HI if node is not None and node is self.cur else None,
            on_click=(lambda e: self.pick(node if is_dir else node.parent)) if node is not None else None)
        return self.clickable(line, node)

    def row(self, node, depth):
        whole = node.parent.size if node.parent else node.size
        files = f"{node.count:,}" if node.dirs is not None else ""
        self.rows[node] = self.line(node, depth, node.name, node.size, whole, files)
        return self.rows[node]

    def toggle(self, node):
        self.open ^= {node}
        self.draw_tree()
        self.app.page.update()

    def pick(self, node):
        """Show this folder in the pie and open the tree down to it."""
        if node is None:
            return
        self.cur = node
        self.open.add(node)
        up = node.parent
        while up:
            self.open.add(up)
            up = up.parent
        self.draw_tree()
        self.draw_pie()
        self.app.page.update()

    # ----- pie -----
    def draw_pie(self):
        """Biggest first, clockwise from the top. The list below gives every slice its name, share and size."""
        node, theme = self.cur, "White" if self.app.settings["theme"] == "White" else "Black"
        self.parts = space.slices(node)
        self.up.disabled = node.parent is None
        self.where.value, self.where.tooltip = os.path.basename(node.name) or node.name, node.path
        self.base = f"{human(node.size)} in {count(node.count, 'file')}"
        if node.parent is None and (unseen := space.used(node.path) - node.size) > 1024 ** 3:
            self.base += f". {human(unseen)} more is only visible to an administrator"
        self.total.value = self.base
        colors, r, angle, shapes, gaps = COLORS[theme], PIE / 2, -math.pi / 2, [], []
        self.legend.controls, self.ends, self.lines = [], [], []
        for i, (kid, label, size) in enumerate(self.parts):
            color = colors[-1] if kid is None else colors[i]
            sweep = 2 * math.pi * size / node.size
            shapes.append(cv.Arc(0, 0, PIE, PIE, angle, sweep, use_center=True, paint=ft.Paint(color=color, style=ft.PaintingStyle.FILL)))
            gaps.append(cv.Line(r, r, r + r * math.cos(angle), r + r * math.sin(angle),
                                paint=ft.Paint(color=PALETTES[theme]["card"], stroke_width=2)))
            angle += sweep
            self.ends.append(angle)
            go = kid is not None and kid.dirs is not None
            entry = ft.Container(ft.Row([
                ft.Container(width=12, height=12, border_radius=3, bgcolor=color), path_text(label), muted(percent(size, node.size)),
                ft.Container(ft.Text(human(size), size=12), width=62, alignment=ft.Alignment.CENTER_RIGHT),
                ft.Icon(ft.Icons.CHEVRON_RIGHT, size=16, color=MUTED if go else ft.Colors.TRANSPARENT)], spacing=8),
                height=28, padding=ft.Padding.symmetric(horizontal=6), border_radius=8, ink=go,
                on_click=(lambda e, k=kid: self.pick(k)) if go else None)
            self.lines.append(entry)
            self.legend.controls.append(self.clickable(entry, kid))
        self.canvas.shapes = shapes + (gaps if len(gaps) > 1 else [])
        if not self.parts:
            self.legend.controls = [muted("Nothing in this folder takes up space.", 13)]

    def at(self, pos):
        """Index of the slice under the mouse, or None."""
        dx, dy = pos.x - PIE / 2, pos.y - PIE / 2
        if not self.cur or math.hypot(dx, dy) > PIE / 2:
            return None
        a = (math.atan2(dy, dx) + math.pi / 2) % (2 * math.pi) - math.pi / 2
        return next((i for i, end in enumerate(self.ends) if a <= end), None)

    def tap(self, e):
        i = self.at(e.local_position)
        kid = self.parts[i][0] if i is not None else None
        if kid is not None and kid.dirs is not None:
            self.pick(kid)

    def hover(self, e):
        self.point(self.at(e.local_position))

    def point(self, i):
        """Name the slice under the mouse and mark it in the list."""
        if not self.cur:
            return
        text = self.base
        if i is not None:
            _, label, size = self.parts[i]
            text = f"{label}: {human(size)}, {percent(size, self.cur.size)}"
        if self.total.value != text:
            self.total.value = text
            for n, c in enumerate(self.lines):
                c.bgcolor = CARD_HI if n == i else None
            self.app.page.update()

    # ----- right click -----
    def clickable(self, control, node):
        return control if node is None else ft.GestureDetector(
            control, on_secondary_tap_down=lambda e: self.app.page.run_task(self.open_menu, node, e.global_position))

    def pie_menu(self, e):
        i = self.at(e.local_position)
        if i is not None and self.parts[i][0]:
            self.app.page.run_task(self.open_menu, self.parts[i][0], e.global_position)

    async def open_menu(self, node, where):
        path, no = node.path, space.forbidden(node.path)

        def item(text, icon, job, *args):
            return ft.PopupMenuItem(text, icon=icon, height=38, data=(job, args))

        async def copy():
            await ft.Clipboard().set(path)
            self.app.toast("Path copied.")

        async def show():
            reveal(path)
        items = [ft.PopupMenuItem(f"{node.name}, {human(node.size)}", disabled=True, height=34),
                 item("Show in Explorer", ft.Icons.FOLDER_OPEN, show), item("Copy path", ft.Icons.CONTENT_COPY, copy), ft.PopupMenuItem()]
        if no:
            items.append(ft.PopupMenuItem(ft.Container(muted(f"Can't be deleted here. {no}"), width=230), icon=ft.Icons.LOCK_OUTLINE, disabled=True, height=64))
        else:
            items += [item("Move to Recycle Bin…", ft.Icons.DELETE_OUTLINE, self.delete, node, RECYCLE),
                      item("Delete permanently…", ft.Icons.DELETE_FOREVER_OUTLINED, self.delete, node, PERMANENT)]
        self.menu.items = items
        self.app.page.update()
        await self.menu.open(global_position=where)

    async def chosen(self, e):
        job, args = e.item.data                        # a ContextMenu does not pass clicks on to its items
        await job(*args)

    async def delete(self, node, mode):
        path, forever = node.path, mode == PERMANENT
        no = space.forbidden(path)
        if no:
            self.app.toast(f"Can't be deleted here. {no}", error=True)
            return
        now = await self.app.work("Looking inside", lambda p: measure(path, p))
        if now is None:
            return
        if not os.path.lexists(path):
            self.app.toast("It is already gone. Scan again to refresh the sizes.")
            return
        if now.links or now.errors:
            self.app.tell("This one can't be deleted here", "It contains links to other places, and deleting through them could hit other files. "
                          "Use Explorer for it." if now.links else "Some of it can't be read without administrator rights.", [path])
            return
        lines = [path, f"{human(now.size)} in {count(len(now.files), 'file')}. " + ("This cannot be undone." if forever else
                 "You can restore it from the Recycle Bin; the space is free once you empty that.")]
        if extra := space.warning(path):
            lines.append(extra)
        files = sorted(((f, size) for f, size, _ in now.files), key=lambda f: -f[1])
        if not await ask_first(self.app, f"Delete {node.name} permanently?" if forever else f"Move {node.name} to the Recycle Bin?", lines,
                               files or [(path, 0)], "Delete permanently" if forever else "Move to Recycle Bin", forever):
            return
        seen = {norm(f): (size, when) for f, size, when in now.files}
        target = Target(path, os.path.dirname(path), atomic=True, expect=seen)
        report = await self.app.work("Deleting", lambda p: remove([target], mode, p), removing=True)
        how = "Deleted permanently" if forever else "Moved to the Recycle Bin"
        store.log(report, how)
        if report.removed:
            here = self.cur
            while here and here is not node:
                here = here.parent
            space.detach(node)
            self.draw_places()
            self.pick(node.parent if here else self.cur)
        self.app.show_report(report, how)

    def recolor(self):
        if self.cur:
            self.draw_pie()
