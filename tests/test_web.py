"""Docker's web interface: the password, the fixed folder, and sharing songs with the watcher."""

import threading
import time
import urllib.error
import urllib.request

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from conftest import _minimal_mp3_bytes, tag_mp3  # noqa: E402

from audio2lrc.core import ProcessOptions, ProcessResult, song_lock, write_lyrics  # noqa: E402
from audio2lrc.lrc.ttml import read_own_header  # noqa: E402
from audio2lrc.models import LyricLine, ResolvedLyrics, TrackMetadata  # noqa: E402
from audio2lrc.server import web  # noqa: E402
from audio2lrc.server.app import create_app  # noqa: E402
from audio2lrc.server.library import Library  # noqa: E402
from audio2lrc.settings import Settings  # noqa: E402
from audio2lrc.watch import Watcher, WatchOptions, main  # noqa: E402

PASSWORD = "correct hörse"
AUTH = ("anyone", PASSWORD.encode())


def song(root, name):
    root.mkdir(exist_ok=True)
    path = root / name
    path.write_bytes(_minimal_mp3_bytes())
    tag_mp3(path, title=path.stem, artist="Artist")
    return path


def until(check):
    for _ in range(300):
        found = check()
        if found:
            return found
        time.sleep(0.02)
    raise AssertionError("timed out")


@pytest.fixture
def music(tmp_path):
    song(tmp_path / "music", "One.mp3")
    return tmp_path / "music"


@pytest.fixture
def client(tmp_path, music, monkeypatch):
    monkeypatch.setattr("asyncio.sleep", lambda s, _real=__import__("asyncio").sleep: _real(0))
    static = tmp_path / "static"
    static.mkdir()
    (static / "index.html").write_text("<html><head></head></html>")
    library = Library(str(tmp_path / "library.db"))
    old = tmp_path / "old"
    old.mkdir()
    library.add_folder(str(old))
    app = create_app(library, token="t", settings=Settings(cache_dir=str(tmp_path / "cache"), gemini_api_key="secret"),
                     static_dir=str(static), password=PASSWORD, music_dir=str(music), rescan_seconds=0.05)
    with TestClient(app, base_url="http://nas.local:8765") as c:
        yield c
    library.close()


def test_everything_needs_the_password(client):
    for path in ("/", "/favicon.svg", "/api/tracks", "/api/settings"):
        r = client.get(path, headers={"x-audio2lrc-token": "t"})
        assert r.status_code == 401 and r.headers["www-authenticate"].startswith("Basic")
        assert "content" not in r.text
    for bad in ("Basic !!!", "Basic", "Bearer t", "Basic b25seXVzZXI="):
        assert client.get("/", headers={"authorization": bad}).status_code == 401
    assert client.get("/", auth=("anyone", "wrong")).status_code == 401
    page = client.get("/", auth=AUTH)
    assert page.status_code == 200 and 'content="t"' in page.text and page.headers["x-frame-options"] == "DENY"
    assert client.get("/api/health").json()["managed"] is True


def test_password_alone_does_not_allow_calls_from_other_sites(client):
    assert client.get("/api/tracks", auth=AUTH).status_code == 401
    assert client.post("/api/scan", json={}, auth=AUTH).status_code == 401


def test_folder_and_settings_are_fixed_and_the_list_stays_fresh(client, music):
    client.auth, client.headers["x-audio2lrc-token"] = AUTH, "t"
    assert [f["path"] for f in client.get("/api/folders").json()] == [str(music)]
    folder = client.get("/api/folders").json()[0]["id"]
    assert client.post("/api/folders", json={"path": "/"}).status_code == 403
    assert client.delete(f"/api/folders/{folder}").status_code == 403
    settings = client.get("/api/settings")
    assert settings.status_code == 403 and "secret" not in settings.text
    assert client.put("/api/settings", json={}).status_code == 403
    until(lambda: client.get("/api/tracks").json()["total"] == 1)
    two = song(music, "Two.mp3")
    until(lambda: client.get("/api/tracks").json()["total"] == 2)
    two.with_suffix(".lrc").write_text("[00:01.00]x\n")
    until(lambda: client.get("/api/tracks").json()["counts"]["has-lyrics"] == 1)


@pytest.mark.parametrize("fmt", ["lrc", "ttml"])
def test_watcher_never_redoes_a_file_saved_in_the_app(client, music, monkeypatch, fmt):
    client.auth, client.headers["x-audio2lrc-token"] = AUTH, "t"
    track = until(lambda: client.get("/api/tracks").json()["items"])[0]
    options = {"romanize": True, "format": fmt}
    r = client.post(f"/api/tracks/{track['id']}/manual", json={"text": "[00:01.00]mine", "options": options})
    assert r.status_code == 200
    saved = music / f"One.{fmt}"
    assert read_own_header(str(saved))["keep"] == "true"
    text, calls = saved.read_text(), []
    monkeypatch.setattr("audio2lrc.watch.process_file", lambda *a: calls.append(a))
    # Different settings would normally make the watcher redo its own files.
    watcher = Watcher(WatchOptions(root=str(music), settle=0, delay=0),
                      ProcessOptions(translate=True, target_lang="de"))
    watcher.scan()
    assert not calls and saved.read_text() == text


def test_watcher_files_are_not_marked(tmp_path, music):
    write_lyrics(str(music / "One.mp3"), TrackMetadata(), ResolvedLyrics(source="s", lines=[LyricLine(1.0, "x")]))
    assert "keep" not in read_own_header(str(music / "One.lrc"))


def test_batch_leaves_lyrics_that_appeared_meanwhile(tmp_path, music, monkeypatch):
    library = Library(str(tmp_path / "l.db"))
    app = create_app(library, token="t", settings=Settings(), static_dir=None)
    calls = []
    monkeypatch.setattr("audio2lrc.server.app.process_file",
                        lambda path, options: calls.append(path) or ProcessResult(ok=False, input=path, error="none"))
    with TestClient(app, base_url="http://127.0.0.1", headers={"x-audio2lrc-token": "t"}) as c:
        library.add_folder(str(music))
        library.scan()
        (music / "One.lrc").write_text("[00:01.00]hand made\n")
        for body in ({"status": "missing"}, {"ids": library.ids()}):
            job = c.post("/api/batch", json=body).json()
            until(lambda: c.get(f"/api/jobs/{job['id']}").json()["state"] == "done")
    assert not calls and (music / "One.lrc").read_text() == "[00:01.00]hand made\n"
    library.close()


def test_song_lock_holds_one_song_only():
    order = []

    def other():
        with song_lock("a"):
            order.append("second")

    with song_lock("a"):
        t = threading.Thread(target=other)
        t.start()
        with song_lock("b"):  # another song is free
            time.sleep(0.05)
        order.append("first")
    t.join(2)
    assert order == ["first", "second"]


def test_serves_and_stops(tmp_path, music):
    port, stop = web.start(str(music), Settings(), password=PASSWORD, db=str(tmp_path / "c" / "library.db"),
                           host="127.0.0.1", port=0)
    url = f"http://127.0.0.1:{port}/api/health"
    assert urllib.request.urlopen(url, timeout=5).status == 200  # queued until the server is up
    stop()
    with pytest.raises(urllib.error.URLError):
        urllib.request.urlopen(url, timeout=1)


def test_short_password_is_refused(music, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("WEB_PASSWORD", "short")
    assert main([str(music), "--state", str(tmp_path / "s.json")]) == 2
    assert "at least 8 characters" in capsys.readouterr().err
