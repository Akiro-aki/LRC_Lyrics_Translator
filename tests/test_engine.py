"""The concurrent provider engine: ranking, early stop, timeouts, alternatives."""

import threading
import time

import pytest

from audio2lrc.models import (
    EmbeddedLyrics,
    LyricLine,
    LyricsNotFoundError,
    ProviderResult,
    TrackMetadata,
    Word,
)
from audio2lrc.resolve import resolve

META = TrackMetadata(title="Song", artist="Artist", duration=120.0)
LINE = [LyricLine(1.0, "line synced")]
WORD = [LyricLine(1.0, "word synced", [Word(1.0, "word "), Word(1.5, "synced")])]
PLAIN = [LyricLine(None, "plain text")]


class Fake:
    def __init__(self, name, result=None, *, max_sync="line", delay=0.0, error=None):
        self.name = name
        self.max_sync = max_sync
        self.result = result
        self.delay = delay
        self.error = error
        self.calls = 0
        self.started = threading.Event()

    def fetch_lyrics(self, meta, cache_dir=None, min_confidence=None):
        self.calls += 1
        self.started.set()
        time.sleep(self.delay)
        if self.error:
            raise LyricsNotFoundError(self.error)
        return self.result or ProviderResult()


def ok(lines, confidence=0.95, **kw):
    synced = lines if lines[0].time is not None else None
    return ProviderResult(synced=synced, plain=None if synced else lines, confidence=confidence, **kw)


def run(*fakes, **kw):
    providers = {f.name: f for f in fakes}
    kw.setdefault("concurrency", 3)
    return resolve(META, kw.pop("embedded", None), provider="auto", providers=providers,
                   order=[f.name for f in fakes], **kw)


def test_word_sync_beats_stronger_line_sync():
    a = Fake("a", ok(LINE, 0.99))
    b = Fake("b", ok(WORD, 0.8), max_sync="word")
    r = run(a, b)
    assert r.source == "b" and r.sync == "word"
    assert [(alt.source, alt.sync) for alt in r.alternatives] == [("a", "line")]


def test_line_beats_plain_and_priority_breaks_strong_ties():
    plain = Fake("plain", ok(PLAIN, 0.99))
    first = Fake("first", ok(LINE, 0.92))
    second = Fake("second", ok(LINE, 0.99))
    r = run(plain, first, second)
    assert r.source == "first"  # both strong: earlier provider wins


def test_confidence_decides_below_strong():
    a = Fake("a", ok(LINE, 0.7))
    b = Fake("b", ok(LINE, 0.85))
    assert run(a, b).source == "b"


def test_strong_line_hit_waits_for_word_provider_but_skips_line_only():
    lrclib = Fake("lrclib", ok(LINE, 0.95))
    word = Fake("word", None, max_sync="word")
    line_only = Fake("line_only", ok(LINE, 0.99))
    r = run(lrclib, word, line_only, concurrency=1)
    assert r.source == "lrclib"
    assert word.calls == 1 and line_only.calls == 0


def test_strong_word_hit_stops_everything_after_it():
    word = Fake("word", ok(WORD, 0.95), max_sync="word")
    later = Fake("later", ok(WORD, 0.99), max_sync="word")
    r = run(word, later, concurrency=1)
    assert r.source == "word" and later.calls == 0


def test_exhaustive_asks_everyone():
    word = Fake("word", ok(WORD, 0.95), max_sync="word")
    later = Fake("later", ok(LINE, 0.99))
    r = run(word, later, concurrency=1, exhaustive=True)
    assert r.source == "word" and later.calls == 1
    assert [a.source for a in r.alternatives] == ["later"]


def test_providers_run_concurrently():
    slow = [Fake(f"p{i}", ok(LINE, 0.7), delay=0.3) for i in range(3)]
    t0 = time.monotonic()
    run(*slow, concurrency=3)
    assert time.monotonic() - t0 < 0.8  # sequential would take 0.9s+
    assert all(p.calls == 1 for p in slow)


def test_slow_provider_times_out_without_blocking():
    slow = Fake("slow", ok(WORD, 0.99), max_sync="word", delay=2.0)
    fast = Fake("fast", ok(LINE, 0.95))
    t0 = time.monotonic()
    r = run(slow, fast, timeout=0.3)
    assert r.source == "fast"
    assert time.monotonic() - t0 < 1.5


def test_timeout_reported_when_nothing_found():
    slow = Fake("slow", delay=2.0)
    with pytest.raises(LyricsNotFoundError, match="no answer within 0.2s"):
        run(slow, timeout=0.2)


def test_errors_do_not_stop_other_providers():
    broken = Fake("broken", error="boom")
    good = Fake("good", ok(LINE))
    assert run(broken, good).source == "good"


def test_attribution_is_carried_through():
    p = Fake("p", ok(WORD, attribution="Lyrics via Example"), max_sync="word")
    assert run(p).attribution == "Lyrics via Example"


def test_embedded_lyrics_offered_as_alternative():
    p = Fake("p", ok(LINE))
    r = run(p, embedded=EmbeddedLyrics(text="plain embedded", synced=False))
    assert r.source == "p"
    assert r.alternatives[-1].source == "embedded" and r.alternatives[-1].sync == "plain"


def test_strong_instrumental_stops_lower_priority_providers():
    inst = Fake("inst", ProviderResult(instrumental=True, confidence=0.95))
    later = Fake("later", ok(LINE))
    with pytest.raises(LyricsNotFoundError, match="instrumental"):
        run(inst, later, concurrency=1)
    assert later.calls == 0


def test_unknown_provider_in_order():
    with pytest.raises(LyricsNotFoundError, match="unknown lyrics provider: 'nope'"):
        resolve(META, None, provider="auto", providers={}, order=["nope"])
