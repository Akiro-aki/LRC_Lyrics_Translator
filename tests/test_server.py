"""Library index and the desktop app's local API."""

import os
import time

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from conftest import SYNCED_LRC, _minimal_mp3_bytes, tag_mp3  # noqa: E402

from audio2lrc.core import ProcessResult  # noqa: E402
from audio2lrc.lrc.writer import render_lrc  # noqa: E402
from audio2lrc.models import LyricLine, ResolvedLyrics, TrackMetadata, Word  # noqa: E402
from audio2lrc.server.app import create_app  # noqa: E402
from audio2lrc.server.library import Library  # noqa: E402
from audio2lrc.settings import Settings  # noqa: E402

TOKEN = "test-token"


def song(root, rel, **tags):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(_minimal_mp3_bytes())
    tag_mp3(path, **tags)
    return path


@pytest.fixture
def music(tmp_path):
    root = tmp_path / "music"
    song(root, "A/01 Missing.mp3", title="Missing", artist="Artist")
    song(root, "A/02 Embedded.mp3", title="Embedded", artist="Artist", synced_text=SYNCED_LRC)
    user = song(root, "B/03 User.mp3", title="User", artist="Other")
    user.with_suffix(".lrc").write_text("[00:01.00]hand made\n")
    ours = song(root, "B/04 Ours.mp3", title="Ours", artist="Other")
    ours.with_suffix(".lrc").write_text(render_lrc(
        TrackMetadata(), [LyricLine(1.0, "x")], source="kugou.com", target_lang="en"))
    return root


@pytest.fixture
def library(tmp_path):
    lib = Library(str(tmp_path / "library.db"))
    yield lib
    lib.close()


@pytest.fixture
def client(library, tmp_path):
    app = create_app(library, token=TOKEN, config_path=str(tmp_path / "config.toml"),
                     settings=Settings(cache_dir=str(tmp_path / "cache")), static_dir=None)
    with TestClient(app, base_url="http://127.0.0.1:8765") as c:
        c.headers["x-audio2lrc-token"] = TOKEN
        yield c


def wait_job(client, job_id):
    for _ in range(200):
        job = client.get(f"/api/jobs/{job_id}").json()
        if job["state"] in ("done", "failed", "cancelled"):
            return job
        time.sleep(0.02)
    raise AssertionError("job did not finish")


# -- library ---------------------------------------------------------------------

def test_scan_classifies_songs(library, music):
    library.add_folder(str(music))
    result = library.scan()
    assert (result.total, result.changed) == (4, 4)
    items, total = library.tracks()
    by_title = {t["title"]: t for t in items}
    assert total == 4
    assert by_title["Missing"]["status"] == "missing"
    assert by_title["Embedded"]["status"] == "embedded" and by_title["Embedded"]["embedded"] == "synced"
    assert by_title["User"]["lyrics_owner"] == "user" and by_title["User"]["lyrics_sync"] == "line"
    assert by_title["Ours"]["lyrics_owner"] == "ours"
    assert by_title["Ours"]["lyrics_source"] == "kugou.com" and by_title["Ours"]["target_lang"] == "en"
    assert library.counts() == {"has-lyrics": 2, "embedded": 1, "missing": 1, "error": 0, "all": 4}


def test_rescan_reads_only_changes(library, music):
    library.add_folder(str(music))
    library.scan()
    assert library.scan().changed == 0
    (music / "A" / "01 Missing.lrc").write_text("[00:01.00]new\n")  # lyrics appeared
    (music / "B" / "03 User.mp3").unlink()                          # song deleted
    result = library.scan()
    assert result.changed == 1 and result.removed == 1
    assert library.counts()["missing"] == 0 and library.counts()["all"] == 3


def test_filters_and_search(library, music):
    library.add_folder(str(music))
    library.scan()
    assert [t["title"] for t in library.tracks(status="missing")[0]] == ["Missing"]
    assert {t["title"] for t in library.tracks(query="other")[0]} == {"User", "Ours"}
    assert library.tracks(limit=1)[1] == 4 and len(library.tracks(limit=1)[0]) == 1


def test_subfolders_are_counted_and_filter_the_songs(client, library, music):
    song(music, "A/Live 100%/05 Deep.mp3", title="Deep", artist="Artist")
    song(music, "A/Live 100x/06 Near.mp3", title="Near", artist="Artist")
    song(music, "AB/07 Other.mp3", title="Not in A", artist="Artist")
    song(music, "08 Top.mp3", title="Top", artist="Artist")
    folder = library.add_folder(str(music))["id"]
    library.scan()
    assert client.get(f"/api/folders/{folder}/subfolders").json() == [
        {"path": "A", "tracks": 4, "missing": 3},
        {"path": "A/Live 100%", "tracks": 1, "missing": 1},
        {"path": "A/Live 100x", "tracks": 1, "missing": 1},
        {"path": "AB", "tracks": 1, "missing": 1},
        {"path": "B", "tracks": 2, "missing": 0},
    ]
    titles = lambda sub: {t["title"] for t in client.get(  # noqa: E731
        "/api/tracks", params={"folder_id": folder, "subfolder": sub}).json()["items"]}
    assert titles("A") == {"Missing", "Embedded", "Deep", "Near"}
    assert titles("A/Live 100%") == {"Deep"}
    assert client.get("/api/tracks", params={"subfolder": "A"}).status_code == 422


def test_batch_stays_inside_the_chosen_subfolder(client, library, music, monkeypatch):
    song(music, "C/05 Elsewhere.mp3", title="Elsewhere", artist="Artist")
    folder = library.add_folder(str(music))["id"]
    library.scan()
    seen = []
    monkeypatch.setattr("audio2lrc.server.app.process_file", lambda path, options: seen.append(
        os.path.basename(path)) or ProcessResult(ok=False, input=path, error="none"))
    job = client.post("/api/batch", json={"status": "missing", "folder_id": folder, "subfolder": "A"}).json()
    done = wait_job(client, job["id"])
    assert (done["state"], done["total"]) == ("done", 1) and seen == ["01 Missing.mp3"]
    assert client.post("/api/batch", json={"status": "missing", "subfolder": "A"}).status_code == 422


def test_sort_by_lyrics_and_translation(client, library, music):
    song(music, "C/05 Plain.mp3", title="Plain", artist="Zed").with_suffix(".lrc").write_text("just words\n")
    song(music, "C/06 Words.mp3", title="Words", artist="Zed").with_suffix(".lrc").write_text(
        "[00:01.00]<00:01.00>two <00:02.00>words\n")
    (music / "C" / "07 Broken.mp3").write_bytes(b"not audio")
    library.add_folder(str(music))
    library.scan()
    titles = lambda sort: [t["title"] for t in client.get(  # noqa: E731
        "/api/tracks", params={"sort": sort}).json()["items"]]
    assert titles("lyrics-worst") == ["Missing", "Plain", "Embedded", "User", "Ours", "Words", None]
    assert titles("lyrics-best") == ["Words", "User", "Ours", "Embedded", "Plain", "Missing", None]
    assert titles("translated")[0] == "Ours"
    assert titles("untranslated")[0] == "Words" and titles("untranslated")[-2:] == ["Ours", None]
    assert client.get("/api/tracks", params={"sort": "path; DROP"}).status_code == 422

    def kind(lyrics, **more):
        return {t["title"] for t in client.get("/api/tracks", params={"lyrics": lyrics, **more}).json()["items"]}
    assert (kind("word"), kind("line"), kind("plain")) == ({"Words"}, {"User", "Ours"}, {"Plain"})
    assert kind("translated") == {"Ours"}
    assert kind("untranslated") == {"Words", "User", "Plain", "Embedded"}
    assert kind("untranslated", status="embedded") == {"Embedded"}
    assert client.get("/api/tracks", params={"lyrics": "1=1"}).status_code == 422


def test_sort_by_artist_both_ways(client, library, tmp_path):
    for artist, title in (("abba", "1"), ("abba", "2"), ("Zoe", "3")):
        song(tmp_path / "az", f"{artist}/{title}.mp3", title=title, artist=artist, album="Album")
    library.add_folder(str(tmp_path / "az"))
    library.scan()
    titles = lambda sort: [t["title"] for t in client.get(  # noqa: E731
        "/api/tracks", params={"sort": sort}).json()["items"]]
    assert titles("artist") == ["1", "2", "3"]
    assert titles("artist-desc") == ["3", "1", "2"]


def test_bad_folder_and_folder_removal(library, music, tmp_path):
    with pytest.raises(ValueError):
        library.add_folder(str(tmp_path / "nope"))
    folder = library.add_folder(str(music))
    library.scan()
    assert library.remove_folder(folder["id"])
    assert library.counts()["all"] == 0


# -- security ------------------------------------------------------------------------

def test_token_required(client):
    assert client.get("/api/health").status_code == 200
    assert client.get("/api/tracks", headers={"x-audio2lrc-token": "wrong"}).status_code == 401
    del client.headers["x-audio2lrc-token"]
    assert client.get("/api/tracks").status_code == 401


def test_foreign_host_rejected(client):
    """A page on evil.example that resolves to 127.0.0.1 (DNS rebinding) is refused."""
    assert client.get("/api/health", headers={"host": "evil.example:8765"}).status_code == 403
    assert client.get("/api/health", headers={"host": "localhost:8765"}).status_code == 200


def test_index_injects_token(library, tmp_path):
    static = tmp_path / "static"
    static.mkdir()
    (static / "index.html").write_text("<!doctype html><html><head><title>x</title></head></html>")
    app = create_app(library, token="abc", settings=Settings(), static_dir=str(static))
    with TestClient(app, base_url="http://127.0.0.1") as c:
        html = c.get("/").text
    assert '<meta name="audio2lrc-token" content="abc">' in html


# -- API -------------------------------------------------------------------------------

def test_add_folder_scans_and_lists(client, music):
    r = client.post("/api/folders", json={"path": str(music)})
    assert r.status_code == 200
    wait_job(client, r.json()["job"]["id"])
    data = client.get("/api/tracks", params={"status": "missing"}).json()
    assert data["total"] == 1 and data["counts"]["all"] == 4
    assert client.get("/api/folders").json()[0]["missing"] == 1
    assert client.post("/api/folders", json={"path": "/definitely/not/here"}).status_code == 422


def test_track_detail_shows_current_lyrics(client, music):
    wait_job(client, client.post("/api/folders", json={"path": str(music)}).json()["job"]["id"])
    user = next(t for t in client.get("/api/tracks").json()["items"] if t["title"] == "User")
    detail = client.get(f"/api/tracks/{user['id']}").json()
    assert detail["lines"] == [{"time": 1.0, "text": "hand made"}]
    assert client.get("/api/tracks/9999").status_code == 404


def _fake_lookup(monkeypatch):
    words = [Word(1.0, "Word "), Word(1.5, "synced")]
    best = ResolvedLyrics(source="betterlyrics", lines=[LyricLine(1.0, "Word synced", words, 2.0)],
                          confidence=0.9, attribution="Lyrics via X")
    from audio2lrc.models import Alternative

    best.alternatives = [Alternative(source="lrclib.net", lines=[LyricLine(1.0, "Line synced")],
                                     sync="line", confidence=0.95)]

    def fake(audio, options=None):
        from audio2lrc.core import LookupResult

        return LookupResult(input=audio, meta=TrackMetadata(title="Missing", artist="Artist"),
                            resolved=best)

    monkeypatch.setattr("audio2lrc.server.app.lookup_file", fake)


def test_lookup_then_apply_alternative(client, music, monkeypatch):
    _fake_lookup(monkeypatch)
    wait_job(client, client.post("/api/folders", json={"path": str(music)}).json()["job"]["id"])
    missing = client.get("/api/tracks", params={"status": "missing"}).json()["items"][0]

    assert client.post(f"/api/tracks/{missing['id']}/apply", json={"index": 0}).status_code == 409

    alts = client.post(f"/api/tracks/{missing['id']}/lookup").json()["alternatives"]
    assert [(a["source"], a["sync"]) for a in alts] == [("betterlyrics", "word"), ("lrclib.net", "line")]
    assert alts[0]["lines"][0]["words"][1] == {"time": 1.5, "text": "synced"}

    track = client.post(f"/api/tracks/{missing['id']}/apply", json={"index": 1}).json()
    assert track["status"] == "has-lyrics" and track["lyrics_owner"] == "ours"
    assert track["lyrics_source"] == "lrclib.net"
    assert "[00:01.00]Line synced" in (music / "A" / "01 Missing.lrc").read_text()


def test_apply_ttml_replaces_our_lrc(client, music, monkeypatch):
    _fake_lookup(monkeypatch)
    monkeypatch.setattr("audio2lrc.core.translate_batched",
                        lambda tr, texts, s, t: ([f"T:{x}" for x in texts], "en"))
    wait_job(client, client.post("/api/folders", json={"path": str(music)}).json()["job"]["id"])
    ours = next(t for t in client.get("/api/tracks").json()["items"] if t["title"] == "Ours")
    client.post(f"/api/tracks/{ours['id']}/lookup")
    r = client.post(f"/api/tracks/{ours['id']}/apply",
                    json={"index": 0, "options": {"target_lang": "de", "format": "ttml"}})
    assert r.status_code == 200, r.text
    track = r.json()
    assert track["lyrics_file"].endswith(".ttml") and track["target_lang"] == "de"
    assert not (music / "B" / "04 Ours.lrc").exists()
    lines = client.get(f"/api/tracks/{ours['id']}").json()["lines"]
    assert [(l["time"], l["text"]) for l in lines] == [(1.0, "Word synced"), (1.0, "T:Word synced")]


def test_user_lyrics_protected_unless_overwrite(client, music):
    wait_job(client, client.post("/api/folders", json={"path": str(music)}).json()["job"]["id"])
    user = next(t for t in client.get("/api/tracks").json()["items"] if t["title"] == "User")
    body = {"text": "[00:02.00]pasted line"}
    assert client.post(f"/api/tracks/{user['id']}/manual", json=body).status_code == 409
    r = client.post(f"/api/tracks/{user['id']}/manual", json={**body, "options": {"overwrite": True}})
    assert r.status_code == 200 and r.json()["lyrics_source"] == "manual"
    assert "[00:02.00]pasted line" in (music / "B" / "03 User.lrc").read_text()


def test_manual_rejects_empty(client, music):
    wait_job(client, client.post("/api/folders", json={"path": str(music)}).json()["job"]["id"])
    missing = client.get("/api/tracks", params={"status": "missing"}).json()["items"][0]
    assert client.post(f"/api/tracks/{missing['id']}/manual", json={"text": "<tt>broken"}).status_code == 422


def test_batch_skips_user_files_and_reports(client, music, monkeypatch):
    calls = []

    def fake_process(audio, options=None, on_event=None):
        from audio2lrc.core import ProcessResult

        calls.append(os.path.basename(audio))
        assert options.effective_provider == "auto"  # every source, like "Find lyrics"
        return ProcessResult(ok=False, input=audio, error=f"{audio}: no lyrics found", failure="no-lyrics")

    monkeypatch.setattr("audio2lrc.server.app.process_file", fake_process)
    wait_job(client, client.post("/api/folders", json={"path": str(music)}).json()["job"]["id"])
    job = wait_job(client, client.post("/api/batch", json={}).json()["id"])
    assert job["state"] == "done" and job["total"] == 4
    assert job["skipped"] == 1 and job["failed"] == 3
    assert "03 User.mp3" not in calls


def test_batch_takes_only_the_selected_songs(client, library, music, monkeypatch):
    seen = []
    monkeypatch.setattr("audio2lrc.server.app.process_file", lambda path, options: seen.append(
        os.path.basename(path)) or ProcessResult(ok=False, input=path, error="none"))
    library.add_folder(str(music))
    library.scan()
    ids = {os.path.basename(t["path"]): t["id"] for t in library.tracks()[0]}
    user = ids.pop("03 User.mp3")
    first, ours = ids["01 Missing.mp3"], next(t["id"] for t in library.tracks()[0] if t["lyrics_owner"] == "ours")
    job = wait_job(client, client.post("/api/batch", json={"ids": [first, ours, user]}).json()["id"])
    assert (job["total"], job["skipped"], len(seen)) == (3, 1, 2) and "03 User.mp3" not in seen
    seen.clear()
    wait_job(client, client.post("/api/batch", json={"ids": [user], "options": {"overwrite": True}}).json()["id"])
    assert seen == ["03 User.mp3"]


def test_settings_round_trip(client, tmp_path):
    s = client.get("/api/settings").json()
    assert s["lyrics_provider"] == "lrclib"
    r = client.put("/api/settings", json={"lyrics_provider": "auto", "providers": ["kugou", "lrclib"]})
    assert r.status_code == 200 and r.json()["providers"] == ["kugou", "lrclib"]
    assert 'lyrics_provider = "auto"' in (tmp_path / "config.toml").read_text()
    assert client.put("/api/settings", json={"providers": ["nope"]}).status_code == 422
    assert [p["key"] for p in client.get("/api/providers").json()][:2] == ["lrclib", "betterlyrics"]
