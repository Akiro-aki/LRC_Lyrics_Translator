"""Network folders: addresses, connecting through the system, and reconnecting."""

import sqlite3
import subprocess

import pytest

pytest.importorskip("fastapi")

from audio2lrc.server import network  # noqa: E402
from audio2lrc.server.library import Library  # noqa: E402
from test_server import client, library, music, song, wait_job  # noqa: E402,F401


@pytest.fixture(autouse=True)
def on_linux(monkeypatch):
    monkeypatch.setattr(network.sys, "platform", "linux")


@pytest.mark.parametrize("typed, url", [
    ("smb://nas/music", "smb://nas/music"),
    (" SMB://nas.local/My Music/J-Pop/ ", "smb://nas.local/My%20Music/J-Pop"),
    ("smb://nas/My%20Music", "smb://nas/My%20Music"),
    ("smb://nas/Mix #1", "smb://nas/Mix%20%231"),
    ("smb://ann@nas/it's", "smb://ann@nas/it%27s"),
    (r"\\nas\music\rock", "smb://nas/music/rock"),
    ("sftp://nas:2222/srv/music", "sftp://nas:2222/srv/music"),
    ("/home/me/Music", None),
    (r"C:\Music", None),
])
def test_parse_address(typed, url):
    assert network.parse_address(typed) == url


@pytest.mark.parametrize("typed, message", [
    ("smb://nas", "share"),
    ("smb:///music", "server"),
    ("smb://ann:secret@nas/music", "password"),
    ("smb://nas/music/../../etc", ".."),
    ("smb://-x'y/music", "server"),
    ("file:///etc", "smb://"),
])
def test_parse_address_rejects(typed, message):
    with pytest.raises(ValueError, match=message.replace(".", r"\.")) as err:
        network.parse_address(typed)
    assert "secret" not in str(err.value)


def test_only_smb_outside_linux(monkeypatch):
    monkeypatch.setattr(network.sys, "platform", "darwin")
    with pytest.raises(ValueError, match="smb://"):
        network.parse_address("sftp://nas/music")


def fake_run(monkeypatch, outputs):
    calls = []

    def run(args, **kwargs):
        calls.append(args)
        out = outputs(args)
        return subprocess.CompletedProcess(args, 0 if out is not None else 1, out or "", "")
    monkeypatch.setattr(network.subprocess, "run", run)
    return calls


def test_linux_waits_for_sign_in(monkeypatch, tmp_path):
    monkeypatch.setattr(network, "POLL_SECONDS", 0)
    checks = []

    def outputs(args):
        if args[:2] == ["gio", "info"]:
            checks.append(1)
            return f"uri: x\nlocal path: {tmp_path}\n" if len(checks) == 5 else None
        return None
    calls = fake_run(monkeypatch, outputs)
    assert network.connect("smb://nas/music") == str(tmp_path)
    assert ["gio", "mount", "smb://nas/music"] in calls
    assert any(c[0] == "gdbus" and "['smb://nas/music']" in c for c in calls)


def test_connect_gives_up(monkeypatch):
    monkeypatch.setattr(network, "SIGN_IN_SECONDS", 0)
    fake_run(monkeypatch, lambda args: None)
    with pytest.raises(ValueError, match="could not open smb://nas/music"):
        network.connect("smb://nas/music")


def test_macos_finds_the_mounted_share(monkeypatch, tmp_path):
    monkeypatch.setattr(network.sys, "platform", "darwin")
    (tmp_path / "rock").mkdir()
    fake_run(monkeypatch, lambda args: (
        "/dev/disk1 on / (apfs, local)\n"
        f"//ann@NAS/My%20Music on {tmp_path} (smbfs, nodev, nosuid, mounted by ann)\n"))
    assert network.connect("smb://nas/My%20Music/rock") == str(tmp_path / "rock")


def test_windows_uses_the_unc_path(monkeypatch):
    monkeypatch.setattr(network.sys, "platform", "win32")
    monkeypatch.setattr(network.os.path, "isdir", lambda p: p == r"\\nas\My Music\rock")
    assert network.connect("smb://ann@nas/My%20Music/rock") == r"\\nas\My Music\rock"


def test_add_network_folder_and_reconnect(client, music, tmp_path, monkeypatch):  # noqa: F811
    gone = tmp_path / "gone"
    calls = []

    def connect(url, stop=None):
        calls.append(url)
        if gone.exists():
            gone.rename(music)
        return str(music)
    monkeypatch.setattr(network, "connect", connect)

    r = client.post("/api/folders", json={"path": "smb://nas/music"})
    assert r.status_code == 200
    wait_job(client, r.json()["job"]["id"])
    folder = client.get("/api/folders").json()[0]
    assert (folder["url"], folder["path"], folder["tracks"]) == ("smb://nas/music", str(music), 4)

    music.rename(gone)  # the share is disconnected
    job = wait_job(client, client.post("/api/scan", json={}).json()["id"])
    assert job["state"] == "done"
    assert calls == ["smb://nas/music"] * 2
    assert client.get("/api/folders").json()[0]["tracks"] == 4


def test_unreachable_share_fails_the_scan_but_keeps_songs(client, music, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(network, "connect", lambda url, stop=None: str(music))
    wait_job(client, client.post("/api/folders", json={"path": "smb://nas/music"}).json()["job"]["id"])
    music.rename(tmp_path / "gone")

    def refuse(url, stop=None):
        raise ValueError(f"could not open {url}")
    monkeypatch.setattr(network, "connect", refuse)
    job = wait_job(client, client.post("/api/scan", json={}).json()["id"])
    assert job["state"] == "failed" and "smb://nas/music" in job["error"]
    assert client.get("/api/folders").json()[0]["tracks"] == 4


def test_bad_address_is_a_422(client):  # noqa: F811
    r = client.post("/api/folders", json={"path": "smb://nas"})
    assert r.status_code == 422 and "share" in r.json()["detail"]


def test_share_lost_during_a_scan_keeps_songs(library, music, tmp_path, monkeypatch):  # noqa: F811
    library.add_folder(str(music))
    library.scan()

    def drop(root, recursive):
        music.rename(tmp_path / "gone")
        return []
    monkeypatch.setattr("audio2lrc.server.library.iter_audio_files", drop)
    assert library.scan().removed == 0
    assert library.tracks()[1] == 4


def test_old_library_gets_the_url_column(tmp_path):
    path = str(tmp_path / "old.db")
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE folders (id INTEGER PRIMARY KEY, path TEXT NOT NULL UNIQUE)")
        db.execute("INSERT INTO folders(path) VALUES ('/music')")
    for _ in range(2):  # opening it twice must also work
        lib = Library(path)
        assert lib.folders()[0]["url"] is None
        lib.close()
