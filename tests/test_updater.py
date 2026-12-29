"""The updater against a made-up GitHub on this PC."""

import functools
import hashlib
import http.server
import json
import shutil
import threading

import pytest

from cleaner import updater
from cleaner.fsutil import Cancelled, Progress
from conftest import SANDBOX

DATA = b"MZ installer" * 50_000


@pytest.fixture
def github(monkeypatch):
    """Serves a release; change `release` before asking for it."""
    root = SANDBOX / "github"
    shutil.rmtree(root, ignore_errors=True)
    file = root / "releases" / "download" / "v9.0.0" / updater.ASSET
    file.parent.mkdir(parents=True)
    file.write_bytes(DATA)

    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a):
            pass
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=str(root)))
    threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_port}"
    monkeypatch.setattr(updater, "REPO", base)
    monkeypatch.setattr(updater, "API", base + "/latest.json")
    monkeypatch.setattr(updater, "FOLDER", root / "update")

    def release(**change):
        asset = {"name": updater.ASSET, "size": len(DATA), "digest": "sha256:" + hashlib.sha256(DATA).hexdigest(),
                 "browser_download_url": f"{base}/releases/download/v9.0.0/{updater.ASSET}"} | change
        (root / "latest.json").write_text(json.dumps({"tag_name": "v9.0.0", "body": "New", "assets": [{"name": "x.zip"}, asset]}))
        return updater.latest()
    yield release
    server.shutdown()
    server.server_close()


def test_versions():
    assert updater.version_key("v1.4") == (1, 4, 0)
    assert updater.version_key("v1.10.0") > updater.version_key("1.9.9")
    assert updater.newer("v99.0") and not updater.newer("v" + updater.__version__) and not updater.newer("") and not updater.newer("v1.0.0")


def test_download(github):
    info, p = github(), Progress()
    assert updater.newer(info["tag"])
    path = updater.download(info, p)
    assert path.read_bytes() == DATA and p.done == p.total == len(DATA)
    updater.tidy()
    assert not updater.FOLDER.exists()


@pytest.mark.parametrize("change", [{"digest": "sha256:" + "0" * 64}, {"digest": None}, {"size": 5}, {"size": len(DATA) + 1},
                                    {"browser_download_url": "http://127.0.0.1:1/other.exe"}])
def test_bad_download_is_never_kept(github, change):
    with pytest.raises(RuntimeError):
        updater.download(github(**change), Progress())
    assert not updater.FOLDER.exists()


def test_stop(github):
    p = Progress()
    p.cancelled = True
    with pytest.raises(Cancelled):
        updater.download(github(), p)
    assert not updater.FOLDER.exists()


def test_source_code_never_installs():
    assert not updater.installed()
