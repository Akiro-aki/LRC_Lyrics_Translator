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


def test_unknown_provider_override(mp3_path, tmp_path):
    tag_mp3(mp3_path, title="Song", artist="Artist")  # no lyrics at all
    settings = Settings(cache_dir=str(tmp_path / "c"))
    options = ProcessOptions(settings=settings, provider="bogus", write=False)
    result = process_file(str(mp3_path), options)
    assert not result.ok and "unknown lyrics provider" in result.error


def test_provider_order_comes_from_settings(mp3_path, tmp_path, monkeypatch):
    tag_mp3(mp3_path, title="Song", artist="Artist")
    seen = {}

    def fake_resolve(meta, embedded, **kwargs):
        seen.update(kwargs)
        raise __import__("audio2lrc.models").models.LyricsNotFoundError("stop")

    monkeypatch.setattr("audio2lrc.core.resolve", fake_resolve)
    settings = Settings(lyrics_provider="auto", providers=["kugou", "lrclib"],
                        provider_timeout=5, provider_concurrency=2)
    process_file(str(mp3_path), ProcessOptions(settings=settings, write=False))
    assert seen["provider"] == "auto"
    assert seen["order"] == ["kugou", "lrclib"]
    assert (seen["timeout"], seen["concurrency"]) == (5, 2)
    assert set(seen["providers"]) >= {"kugou", "lrclib", "betterlyrics"}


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


def _word_synced_resolve(meta, embedded, **kwargs):
    from audio2lrc.models import LyricLine, ResolvedLyrics, Word

    line = LyricLine(1.0, "Made up", [Word(1.0, "Made "), Word(1.5, "up")], 2.0)
    return ResolvedLyrics(source="betterlyrics", lines=[line], confidence=0.95,
                          matched='"Song"', attribution="Lyrics via Example")


def test_word_timing_output_and_credit(mp3_path, monkeypatch):
    tag_mp3(mp3_path, title="Song", artist="Artist")
    monkeypatch.setattr("audio2lrc.core.resolve", _word_synced_resolve)
    events, on_event = _collect()

    plain = process_file(str(mp3_path), ProcessOptions(write=False), on_event)
    assert "[00:01.00]Made up" in plain.lrc and "<00:01.00>" not in plain.lrc
    assert "#X-CREDIT: Lyrics via Example" in plain.lrc
    assert any("--word-timing" in e.message for e in events)

    enhanced = process_file(str(mp3_path), ProcessOptions(write=False, word_timing=True))
    assert "[00:01.00]<00:01.00>Made <00:01.50>up <00:02.00>" in enhanced.lrc

    from_settings = process_file(
        str(mp3_path), ProcessOptions(settings=Settings(word_timing=True), write=False))
    assert from_settings.lrc == enhanced.lrc


def test_ttml_output_with_translation_layer(mp3_path, monkeypatch):
    tag_mp3(mp3_path, synced_text=SYNCED_LRC)
    monkeypatch.setattr("audio2lrc.core.translate_batched",
                        lambda tr, texts, src, tgt: ([f"T:{t}" for t in texts], "en"))
    r = process_file(str(mp3_path), ProcessOptions(translate=True, target_lang="de",
                                                   output_format="ttml"))
    assert r.ok and r.format == "ttml"
    assert r.out_path == str(mp3_path.with_suffix(".ttml"))
    text = mp3_path.with_suffix(".ttml").read_text()
    assert '<translation type="replacement" xml:lang="de"><text for="L1">T:First line</text>' in text
    assert "target-lang=de" in text and 'xml:lang="en"' in text
    assert not mp3_path.with_suffix(".lrc").exists()


def test_translation_failure_is_reported_as_such(mp3_path, monkeypatch):
    from audio2lrc.models import TranslationError

    tag_mp3(mp3_path, synced_text=SYNCED_LRC)

    def boom(*a, **k):
        raise TranslationError("429 Too Many Requests")

    monkeypatch.setattr("audio2lrc.core.translate_batched", boom)
    r = process_file(str(mp3_path), ProcessOptions(translate=True, target_lang="de"))
    assert not r.ok and r.failure == "translation"
    assert not mp3_path.with_suffix(".lrc").exists()


def test_ttml_falls_back_to_lrc_for_unsynced(mp3_path):
    tag_mp3(mp3_path, plain_text="just\nplain words")
    events, on_event = _collect()
    r = process_file(str(mp3_path), ProcessOptions(romanize=True, output_format="ttml"), on_event)
    assert r.ok and r.format == "lrc" and r.out_path.endswith(".lrc")
    assert any("TTML needs synced lyrics" in e.message for e in events)


def test_failure_kinds(tmp_path, mp3_path):
    bad = tmp_path / "broken.mp3"
    bad.write_bytes(b"x")
    assert process_file(str(bad)).failure == "read"
    tag_mp3(mp3_path, title="Song", artist="Artist")
    r = process_file(str(mp3_path), ProcessOptions(settings=Settings(cache_dir=str(tmp_path / "c")),
                                                   write=False))
    assert r.failure == "no-lyrics"


def test_explicit_out_path_kept_for_ttml(mp3_path, tmp_path):
    tag_mp3(mp3_path, synced_text=SYNCED_LRC)
    out = tmp_path / "custom.lyrics"
    r = process_file(str(mp3_path), ProcessOptions(romanize=True, output_format="ttml", out=str(out)))
    assert r.ok and r.out_path == str(out) and out.read_text().startswith("<?xml")
