"""The front-end independent core API: events and results, no printing."""

from conftest import SYNCED_LRC, tag_mp3

from audio2lrc.core import (
    ProcessOptions,
    iter_audio_files,
    process_batch,
    process_file,
    process_link,
)
from audio2lrc.settings import Settings


def _collect():
    events = []
    return events, events.append


def test_process_file_returns_result_and_events(mp3_path, capsys):
    tag_mp3(mp3_path, synced_text=SYNCED_LRC)
    events, on_event = _collect()
    result = process_file(str(mp3_path), ProcessOptions(), on_event)

    assert result.ok and result.error is None
    assert result.out_path == str(mp3_path.with_suffix(".lrc"))
    assert result.resolved.source == "embedded"
    assert "[00:01.00]First line" in result.lrc
    assert mp3_path.with_suffix(".lrc").read_text(encoding="utf-8") == result.lrc
    assert any(e.message.startswith("source: embedded") for e in events)
    assert all(e.path == str(mp3_path) for e in events)
    assert capsys.readouterr() == ("", "")  # the core never prints


def test_process_file_without_writing(mp3_path):
    tag_mp3(mp3_path, synced_text=SYNCED_LRC)
    result = process_file(str(mp3_path), ProcessOptions(write=False))
    assert result.ok and result.lrc and result.out_path is None
    assert not mp3_path.with_suffix(".lrc").exists()


def test_process_file_translate_needs_target(mp3_path):
    tag_mp3(mp3_path, synced_text=SYNCED_LRC)
    events, on_event = _collect()
    result = process_file(str(mp3_path), ProcessOptions(translate=True), on_event)
    assert not result.ok
    assert "target language" in result.error
    assert events[-1].level == "error"


def test_process_file_unreadable(tmp_path):
    bad = tmp_path / "broken.mp3"
    bad.write_bytes(b"not audio")
    result = process_file(str(bad))
    assert not result.ok and result.error.startswith(str(bad))


def test_provider_comes_from_settings(mp3_path, tmp_path):
    tag_mp3(mp3_path, title="Song", artist="Artist")  # no lyrics at all
    settings = Settings(lyrics_provider="bogus", cache_dir=str(tmp_path / "c"))
    result = process_file(str(mp3_path), ProcessOptions(settings=settings, write=False))
    assert not result.ok and "unknown lyrics provider" in result.error


def test_process_link_rejects_bad_url():
    result = process_link("https://example.com/nope")
    assert not result.ok and "not a valid LRCLIB link" in result.error


def test_batch_ignores_out_and_counts(tmp_path):
    import conftest

    d = tmp_path / "music"
    (d / "sub").mkdir(parents=True)
    good = d / "a.mp3"
    good.write_bytes(conftest._minimal_mp3_bytes())
    tag_mp3(good, synced_text=SYNCED_LRC)
    nested = d / "sub" / "b.mp3"
    nested.write_bytes(conftest._minimal_mp3_bytes())
    tag_mp3(nested, synced_text=SYNCED_LRC)
    (d / "notes.txt").write_text("x")

    assert iter_audio_files(str(d)) == [str(good)]
    files = iter_audio_files(str(d), recursive=True)
    assert files == [str(good), str(nested)]

    events, on_event = _collect()
    batch = process_batch(files, ProcessOptions(out=str(tmp_path / "x.lrc")), on_event)
    assert (batch.ok, batch.failed) == (2, 0)
    assert good.with_suffix(".lrc").exists() and nested.with_suffix(".lrc").exists()
    assert not (tmp_path / "x.lrc").exists()
    assert events[-1].message == "batch done: 2 ok, 0 failed"
