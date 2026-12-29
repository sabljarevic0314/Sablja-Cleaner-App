"""The Updates window: check, read what is new, download and install (the work is in updater.py)."""

import asyncio
import time
import webbrowser

import flet as ft

from . import APP_NAME, __version__, store, updater
from .ui import CARD_HI, muted


class Updates:
    def __init__(self, app):
        self.app, self.checking, self.dialog = app, False, None
        self.status = muted("", 13)

    def say(self, text):
        self.status.value = text
        self.app.page.update()

    async def at_start(self):
        await asyncio.to_thread(updater.tidy)
        s = self.app.settings
        if s["update_auto"] and not 0 <= time.time() - s["update_checked"] < updater.DAY:
            await asyncio.sleep(3)
            await self.check(quiet=True)

    async def check(self, e=None, quiet=False):
        """Quiet: say nothing unless there is a new version."""
        if self.checking:
            return
        self.checking = True
        self.say("Checking GitHub…")
        try:
            info = await asyncio.to_thread(updater.latest)
        except Exception as ex:
            self.say(f"Couldn't check: {ex}")
            return
        finally:
            self.checking = False
        self.app.settings["update_checked"] = time.time()
        store.save(self.app.settings)
        if not updater.newer(info["tag"]):
            self.say("You have the newest version.")
            return
        self.say(f"Version {info['tag'].lstrip('v')} is available.")
        while quiet and self.app.progress:         # not in the middle of a scan
            await asyncio.sleep(1)
        if self.dialog:
            self.dialog.open = False               # the Updates window makes way
        self.offer(info)

    def page_button(self, main=False):
        def go(e):
            webbrowser.open(updater.REPO + "/releases/latest")
        return (ft.FilledButton if main else ft.TextButton)("Open release page", on_click=go)

    def window(self, e=None):
        def switch(e):
            self.app.settings["update_auto"] = e.control.value
            store.save(self.app.settings)
        self.dialog = ft.AlertDialog(
            title=ft.Text("Updates", size=20),
            content=ft.Column([
                ft.Text(f"Installed version: {__version__}", size=14), self.status,
                ft.Switch(label="Check once a day when the app starts", value=self.app.settings["update_auto"], on_change=switch),
                muted("This is the only time the app uses the internet. It asks GitHub for the newest version; nothing about you, "
                      "your files or this PC's contents is sent. Nothing is installed without your OK.")], tight=True, width=480, spacing=10),
            actions=[ft.TextButton("Close", on_click=lambda e: self.app.page.pop_dialog()), self.page_button(),
                     ft.FilledButton("Check now", icon=ft.Icons.REFRESH, on_click=self.check)])
        self.app.page.show_dialog(self.dialog)

    def offer(self, info):
        page, can = self.app.page, updater.installed() and bool(info["asset"])

        async def install(e):
            page.pop_dialog()
            await self.install(info)
        note = (f"{APP_NAME} downloads the installer, checks it, closes and opens again. Your settings and history stay." if can else
                "This copy was not made by the installer, so it can't update itself. Download the new one from the release page.")
        page.show_dialog(ft.AlertDialog(
            title=ft.Text(f"Version {info['tag'].lstrip('v')} is available", size=20),
            content=ft.Column([
                muted(f"You have {__version__}."),
                ft.Container(ft.Column([ft.Markdown(info["notes"] or "See the release page for what is new.", selectable=True)],
                                       scroll=ft.ScrollMode.AUTO), height=260, padding=12, bgcolor=CARD_HI, border_radius=10),
                muted(note)], tight=True, width=560, spacing=10),
            actions=[ft.TextButton("Later", on_click=lambda e: page.pop_dialog()), self.page_button(main=not can),
                     *([ft.FilledButton("Update now", icon=ft.Icons.DOWNLOAD, on_click=install)] if can else [])]))
        page.update()

    async def install(self, info):
        if self.app.progress:
            self.app.toast("Wait until the current work is done, then try again.")
            return
        path = await self.app.work("Downloading the update", lambda p: updater.download(info, p))
        if not path:
            return                                 # stopped or failed; work() has said so
        try:
            updater.install(path)
        except OSError as ex:
            self.app.toast(f"Couldn't start the installer: {ex}", error=True)
            return
        await self.app.page.window.close()
