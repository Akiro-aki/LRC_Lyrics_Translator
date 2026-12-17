"""The directory watcher behind the Docker image."""

import os
import time

import pytest

from conftest import SYNCED_LRC, _minimal_mp3_bytes, tag_mp3

from audio2lrc.core import ProcessOptions, ProcessResult
from audio2lrc.models import ResolvedLyrics
from audio2lrc.watch import Watcher, WatchOptions, main


class FakeLookup:
    """Stands in for core.process_file: writes a .lrc unless told the song has none."""

    def __init__(self, missing=()):
        self.calls = []
        self.missing = set(missing)

    def __call__(self, audio, options=None, on_event=None):
        self.calls.append(audio)
        if os.path.basename(audio) in self.missing:
            return ProcessResult(ok=False, input=audio, error=f"{audio}: no lyrics found")
        out = os.path.splitext(audio)[0] + ".lrc"
        with open(out, "w") as fh:
            fh.write("[00:01.00]x\n")
        return ProcessResult(ok=True, input=audio, out_path=out,
                             resolved=ResolvedLyrics(source="lrclib.net", lines=[]))


@pytest.fixture
def music(tmp_path):
    root = tmp_path / "music"
    (root / "Artist" / "Album").mkdir(parents=True)
    return root


def song(root, rel, **tags):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(_minimal_mp3_bytes())
    tag_mp3(path, **tags)
    return path


@pytest.fixture
def make_watcher(tmp_path, monkeypatch):
    def make(root, lookup=None, clock=time.time, process=None, **kw):
        lookup = lookup or FakeLookup()
        monkeypatch.setattr("audio2lrc.watch.process_file", lookup)
        kw.setdefault("settle", 0)
        kw.setdefault("delay", 0)
        kw.setdefault("state_path", str(tmp_path / "state.json"))
        w = Watcher(WatchOptions(root=str(root), **kw), process or ProcessOptions(), clock=clock)
        return w, lookup

    return make


def test_writes_lyrics_once(music, make_watcher):
    a = song(music, "Artist/Album/01 One.mp3")
    w, lookup = make_watcher(music)
    stats = w.scan()
    assert lookup.calls == [str(a)] and stats.written == 1
    assert a.with_suffix(".lrc").exists()
    assert w.scan().written == 0 and len(lookup.calls) == 1


@pytest.mark.parametrize("ext", [".lrc", ".elrc", ".ttml"])
def test_existing_lyrics_file_is_left_alone(music, make_watcher, ext):
    a = song(music, "Artist/Album/01 One.mp3")
    a.with_suffix(ext).write_text("keep me")
    w, lookup = make_watcher(music)
    w.scan()
    assert lookup.calls == [] and a.with_suffix(ext).read_text() == "keep me"


def test_overwrite(music, make_watcher):
    a = song(music, "Artist/Album/01 One.mp3")
    a.with_suffix(".lrc").write_text("old")
    w, lookup = make_watcher(music, overwrite=True)
    w.scan()
    assert lookup.calls == [str(a)] and a.with_suffix(".lrc").read_text() != "old"
    w.scan()
    assert len(lookup.calls) == 1  # unchanged since: not rewritten every scan


def test_deleted_lrc_is_looked_up_again(music, make_watcher):
    a = song(music, "Artist/Album/01 One.mp3")
    w, lookup = make_watcher(music)
    w.scan()
    a.with_suffix(".lrc").unlink()
    w.scan()
    assert len(lookup.calls) == 2


def test_no_lyrics_retried_after_retry_period(music, make_watcher):
    song(music, "Artist/Album/01 One.mp3")
    now = [time.time()]
    w, lookup = make_watcher(music, FakeLookup(missing={"01 One.mp3"}),
                             clock=lambda: now[0], retry_after=3600)
    assert w.scan().no_lyrics == 1
    now[0] += 1800
    w.scan()
    assert len(lookup.calls) == 1
    now[0] += 3600
    w.scan()
    assert len(lookup.calls) == 2


def test_changed_song_without_lyrics_is_retried_at_once(music, make_watcher):
    a = song(music, "Artist/Album/01 One.mp3")
    w, lookup = make_watcher(music, FakeLookup(missing={"01 One.mp3"}), retry_after=3600)
    w.scan()
    tag_mp3(a, title="Fixed Title")  # user fixed the tags
    os.utime(a, (time.time() + 5, time.time() + 5))
    w.scan()
    assert len(lookup.calls) == 2


def test_waits_for_files_to_settle(music, make_watcher):
    song(music, "Artist/Album/01 One.mp3")
    now = [time.time()]
    w, lookup = make_watcher(music, clock=lambda: now[0], settle=30)
    assert w.scan().skipped == 1 and lookup.calls == []
    now[0] += 31
    w.scan()
    assert len(lookup.calls) == 1


def test_future_mtime_does_not_block(music, make_watcher):
    a = song(music, "Artist/Album/01 One.mp3")
    future = time.time() + 86400
    os.utime(a, (future, future))
    w, lookup = make_watcher(music, settle=30)
    w.scan()
    assert lookup.calls == [str(a)]


def test_embedded_synced_lyrics_skipped_unless_translating(music, make_watcher):
    a = song(music, "Artist/Album/01 One.mp3", synced_text=SYNCED_LRC)
    w, lookup = make_watcher(music)
    w.scan()
    w.scan()
    assert lookup.calls == []
    w2, lookup2 = make_watcher(music, process=ProcessOptions(romanize=True),
                               state_path=str(music.parent / "other-state.json"))
    w2.scan()
    assert lookup2.calls == [str(a)]


def test_state_survives_restart_and_forgets_deleted_songs(music, make_watcher, tmp_path):
    a = song(music, "Artist/Album/01 One.mp3")
    b = song(music, "Artist/Album/02 Two.mp3")
    w, _ = make_watcher(music, FakeLookup(missing={"02 Two.mp3"}))
    w.scan()
    w2, lookup2 = make_watcher(music, FakeLookup(missing={"02 Two.mp3"}))
    w2.scan()
    assert lookup2.calls == []  # both remembered
    b.unlink()
    w2.scan()
    assert list(w2.state.entries) == [str(a)]


def test_corrupt_state_file_is_ignored(music, make_watcher, tmp_path):
    (tmp_path / "state.json").write_text("{not json")
    song(music, "Artist/Album/01 One.mp3")
    w, lookup = make_watcher(music)
    assert w.scan().written == 1


def test_run_once_and_heartbeat(music, make_watcher, tmp_path):
    song(music, "Artist/Album/01 One.mp3")
    beat = tmp_path / "beat"
    w, _ = make_watcher(music, interval=0, heartbeat_path=str(beat))
    assert w.run() == 0
    assert abs(int(beat.read_text()) - time.time()) < 5


def test_missing_directory(tmp_path, make_watcher):
    w, _ = make_watcher(tmp_path / "nope", interval=0)
    assert w.run() == 2


def test_stop_ends_the_loop(music, make_watcher):
    song(music, "Artist/Album/01 One.mp3")
    w, _ = make_watcher(music, interval=3600)
    w.stop.set()
    assert w.run() == 0


def test_main_end_to_end_with_env(music, tmp_path, monkeypatch, capsys):
    """Real pipeline, no network: embedded lyrics plus romanize forces a write."""
    a = song(music, "Artist/Album/01 One.mp3", synced_text=SYNCED_LRC)
    old = time.time() - 120
    os.utime(a, (old, old))
    monkeypatch.setenv("ROMANIZE", "true")
    monkeypatch.setenv("WATCH_STATE", str(tmp_path / "s.json"))
    monkeypatch.setenv("WATCH_DELAY", "0")
    monkeypatch.chdir(tmp_path)
    assert main([str(music), "--once"]) == 0
    assert "[00:01.00]First line" in a.with_suffix(".lrc").read_text()
    err = capsys.readouterr().err
    assert "wrote" in err and "scan done: 1 songs, 1 new .lrc" in err
    assert (tmp_path / "s.json").exists()


def test_main_rejects_bad_number(monkeypatch):
    monkeypatch.setenv("WATCH_INTERVAL", "often")
    with pytest.raises(SystemExit, match="WATCH_INTERVAL"):
        main(["--once"])
