"""What an uninstalled program leaves behind. Folders are made up in build/tests, the registry is a branch of its own."""

import os
import shutil
import subprocess
import sys
import uuid

import pytest
from conftest import SANDBOX, junction, put

sys.path.insert(0, str(SANDBOX.parent.parent / "tools"))
import fakes  # noqa: E402
from test_tools import APP, tree, windows  # noqa: E402, F401

from cleaner import leftovers, programs, reg, registry, remove  # noqa: E402
from cleaner.fsutil import Progress  # noqa: E402
from cleaner.leftovers import Gone  # noqa: E402


@pytest.fixture
def pc(windows, monkeypatch):  # noqa: F811
    """A PC from which "Zamp" was uninstalled. Things go for good instead of to the real Recycle Bin."""
    root = SANDBOX / f"left-{uuid.uuid4().hex[:8]}"
    env = {"ProgramFiles": "PF", "ProgramFiles(x86)": "PF86", "ProgramData": "PD", "LOCALAPPDATA": "U/Local", "APPDATA": "U/Roaming", "USERPROFILE": "U"}
    env = {k: str(root / v) for k, v in env.items()}
    fakes.leftovers(env)
    monkeypatch.setattr(remove, "RECYCLE", remove.PERMANENT)
    yield root, env
    shutil.rmtree(root)


def find(gone, env):
    groups, still = leftovers.find(gone, Progress(), env)
    return {g.id: sorted(i.label for i in g.items) for g in groups}, still


def zamp(env):
    return Gone("Zamp", "Zed Sounds", [os.path.join(env["ProgramFiles(x86)"], "Zamp")], f"{fakes.UNINSTALL}\\Zamp")


def expected(root):
    return {"folders": sorted(str(root / p) for p in ("PF86/Zamp", "U/Roaming/Zamp", "U/Local/Zed Sounds/Zamp")),
            "links": [str(root / "U/Desktop/Zamp.lnk"), str(root / "U/Roaming/Microsoft/Windows/Start Menu/Programs/Zamp")],
            "settings": sorted([r"HKCU\Software\Zamp", r"HKLM\Software\Zed Sounds\Zamp", rf"{registry.APP_PATHS[0]}\zamp.exe",
                                rf"{registry.RUNS[0]} : Zamp Agent"]),
            "types": sorted([r"HKLM\Software\Classes\Zamp.File.MP3", r"HKLM\Software\Classes\Zamp.File.OGG", r"HKCU\Software\Classes\Applications\zamp.exe",
                             r"HKLM\Software\Classes\Directory\shell\Zamp.Play", r"HKLM\Software\Classes\feed\shell\open",
                             r"HKLM\Software\Classes\.mp3\OpenWithProgids : Zamp.File.MP3"])}


def test_everything_of_the_program_and_nothing_else_is_listed(pc):
    root, env = pc
    assert find(zamp(env), env) == (expected(root), [])


def test_a_typed_name_is_enough_without_the_publisher(pc):
    root, env = pc
    want = expected(root)
    want["folders"].remove(str(root / "U/Local/Zed Sounds/Zamp"))
    want["settings"].remove(r"HKLM\Software\Zed Sounds\Zamp")
    assert find(Gone("zamp"), env) == (want, [])


def test_removing_takes_only_what_was_picked_and_can_be_undone(pc):
    root, env = pc
    whole = ("HKCU\\Software", "HKLM\\Software")
    before = [tree(k) for k in whole]
    items = [i for g in leftovers.find(zamp(env), Progress(), env)[0] for i in g.items]
    some = [i for i in items if i.key or i.path.endswith("Desktop\\Zamp.lnk")]
    r = leftovers.clean(zamp(env), some, Progress(), env)
    assert not r.skipped and len(r.removed) == len(some)
    assert (root / "U/Roaming/Zamp/settings.ini").exists() and not (root / "U/Desktop/Zamp.lnk").exists()
    left, _ = find(zamp(env), env)
    assert left["settings"] == left["types"] == [] and left["folders"] == expected(root)["folders"]
    assert reg.exists(r"HKLM\Software\Classes\.mp3") and reg.get(r"HKLM\Software\Classes\.mp3\OpenWithProgids", "Other.mp3") is not None
    [file] = registry.BACKUPS.iterdir()
    subprocess.run(["reg", "import", str(file)], check=True, capture_output=True)
    assert [tree(k) for k in whole] == before
    r = leftovers.clean(zamp(env), items, Progress(), env)
    assert find(zamp(env), env)[0] == {"folders": [], "links": [], "settings": [], "types": []}
    assert (root / "PF/Zampler/x.dll").exists() and (root / "U/Local/Zed Sounds/Other/x").exists()


def test_what_came_back_since_the_search_stays(pc):
    root, env = pc
    items = [i for g in leftovers.find(zamp(env), Progress(), env)[0] for i in g.items]
    put(root / "PF86/Zamp/zamp.exe")                                        # installed again
    reg.put(f"{fakes.UNINSTALL}\\Zamp2", "DisplayName", "Zamp")
    reg.put(f"{fakes.UNINSTALL}\\Zamp2", "InstallLocation", str(root / "PF86/Zamp"))
    r = leftovers.clean(zamp(env), items, Progress(), env)
    assert not r.removed and len(r.skipped) == len(items) and not registry.BACKUPS.exists()


@pytest.mark.parametrize("name", ["Zamp", "Zamp 6", "Zamp Remote", "The Zamp Player (x64)"])
def test_an_installed_program_with_that_name_protects_it(pc, name):
    root, env = pc
    reg.put(f"{fakes.UNINSTALL}\\Another", "DisplayName", name)
    found, still = find(Gone("Zamp"), env)
    assert still == [name] and not any(found.values())


def test_a_folder_shared_with_an_installed_program_stays(pc):
    root, env = pc
    reg.put(f"{fakes.UNINSTALL}\\Plugin", "DisplayName", "Something")
    reg.put(f"{fakes.UNINSTALL}\\Plugin", "UninstallString", f'"{root}\\PF86\\Zamp\\Plugins\\un.exe" /x')
    assert str(root / "PF86/Zamp") not in find(zamp(env), env)[0]["folders"]


@pytest.mark.parametrize("name", ["Classes", "Microsoft", "Windows", "Temp", "Programs", "Common Files", "Policies", "Za", "2048", "", "..", "*", "Microsoft Windows"])
def test_names_that_belong_to_windows_find_nothing(pc, name):
    root, env = pc
    for d in ("U/Local/Temp", "U/Local/Programs", "U/Roaming/Microsoft", "PF/Common Files", "PF/Windows", "U/Local/2048"):
        put(root / d / "keep")
    reg.put(r"HKCU\Software\Policies", "x", "y")
    assert not any(find(Gone(name), env)[0].values())


def test_install_folder_elsewhere_counts_only_with_the_program_name(pc):
    root, env = pc
    put(root / "Games/save.dat")
    put(root / "D/Zamp/save.dat")
    gone = Gone("Zamp", "", [str(root / "Games"), str(root / "D/Zamp"), str(root), env["ProgramFiles"], r"C:\Windows\System32"])
    folders = find(gone, env)[0]["folders"]
    assert str(root / "D/Zamp") in folders and not {str(root / "Games"), str(root), env["ProgramFiles"]} & set(folders)


def test_start_menu_folder_with_other_files_is_not_a_shortcut_leftover(pc):
    root, env = pc
    folder = root / "U/Roaming/Microsoft/Windows/Start Menu/Programs/Zamp"
    put(folder / "keep.txt")
    found, _ = find(zamp(env), env)
    assert str(folder) not in found["links"]
    assert (folder / "keep.txt").exists()


def test_start_menu_folder_without_shortcuts_is_not_a_shortcut_leftover(pc):
    root, env = pc
    folder = root / "U/Roaming/Microsoft/Windows/Start Menu/Programs/Zamp"
    for link in folder.glob("*.lnk"):
        link.unlink()
    found, _ = find(zamp(env), env)
    assert str(folder) not in found["links"]


def test_links_are_not_followed(pc):
    root, env = pc
    put(root / "mine/photo.jpg")
    junction(root / "PD/Zamp", root / "mine")
    try:
        assert str(root / "PD/Zamp") not in find(zamp(env), env)[0]["folders"]
    finally:
        os.rmdir(root / "PD/Zamp")
    assert (root / "mine/photo.jpg").exists()


def test_names():
    assert [leftovers._short(n) for n in ("7-Zip 24.08 (x64)", "Mozilla Firefox (x64 en-US)", "Python 3.12.1 (64-bit)", "2048", "Notepad++ v8.6", "Foo version 1.2")] \
        == ["7-Zip", "Mozilla Firefox", "Python", "2048", "Notepad++", "Foo"]
    assert "notepad" not in leftovers._names(Gone("Notepad++"))
    assert leftovers._in_publisher(Gone("Google Chrome", "Google LLC")) == ({"google", "googlellc"}, {"googlechrome": "google chrome", "chrome": "google chrome"})


def test_target_of_a_real_shortcut(tmp_path):
    old = put(tmp_path / "Žamp" / "z.exe")                                  # it existed when the shortcut was made
    for n, to in enumerate((APP, str(old))):
        link = tmp_path / f"{n}.lnk"
        env = os.environ | {"LNK": str(link), "TO": to}
        subprocess.run(["powershell", "-NoProfile", "-Command", "$l=(New-Object -ComObject WScript.Shell).CreateShortcut($env:LNK);"
                        "$l.TargetPath=$env:TO;$l.Save()"], check=True, env=env)
        if n:
            old.unlink()
        assert leftovers.target(str(link)).lower() == to.lower()
    put(tmp_path / "bad.lnk", b"L\0\0\0")
    assert leftovers.target(str(tmp_path / "bad.lnk")) == ""


def test_places_are_known_even_when_the_folder_is_gone(windows):  # noqa: F811
    found = {p.name: p for p in programs.scan(Progress())}
    assert found["Dead program"].places == [r"C:\No Such Folder 7f3a\App"] and found["Dead program"].folder == ""
