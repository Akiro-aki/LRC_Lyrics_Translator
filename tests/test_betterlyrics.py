"""Better Lyrics provider: TTML in, word-synced lines out, API key and limits."""

import time

import pytest

from audio2lrc.models import LyricsNotFoundError, TrackMetadata
from audio2lrc.providers.betterlyrics import BetterLyricsProvider

META = TrackMetadata(title="Night Run", artist="Duo Name", album="First", duration=60.0)


def ttml(dur="1:00.000"):
    lines = "".join(
        f'<p begin="{t}" end="{t + 2}"><span begin="{t}" end="{t + 1}">Made</span> '
        f'<span begin="{t + 1}" end="{t + 2}">up{i}</span></p>'
        for i, t in enumerate(range(5, 45, 8))
    )
    return (f'<tt xmlns="http://www.w3.org/ns/ttml" xmlns:itunes="http://music.apple.com/lyric-ttml-internal" '
            f'itunes:timing="Word"><body dur="{dur}"><div>{lines}</div></body></tt>')


class FakeResponse:
    def __init__(self, status, data=None, headers=None):
        self.status_code = status
        self._data = data
        self.headers = headers or {}

    def json(self):
        return self._data

    def raise_for_status(self):
        if self.status_code >= 400:
            import requests

            raise requests.HTTPError(f"{self.status_code}", response=self)


@pytest.fixture
def fake_api(monkeypatch):
    calls = []

    def install(*responses):
        queue = list(responses)

        def fake_get(url, params=None, headers=None, timeout=None):
            calls.append({"url": url, "params": params, "headers": headers})
            return queue.pop(0) if len(queue) > 1 else queue[0]

        monkeypatch.setattr("audio2lrc.providers.betterlyrics.requests.get", fake_get)
        return calls

    return install


def test_word_synced_result_with_credit(fake_api, tmp_path):
    calls = fake_api(FakeResponse(200, {"ttml": ttml(), "score": 0.97}))
    r = BetterLyricsProvider().fetch_lyrics(META, str(tmp_path))
    assert r.sync == "word"
    assert [l.text for l in r.synced][:2] == ["Made up0", "Made up1"]
    assert r.synced[0].words[1].time == 6.0
    assert r.confidence == pytest.approx(0.97)  # capped by the server's score
    assert "Better Lyrics" in r.attribution
    assert calls[0]["params"] == {"s": "Night Run", "a": "Duo Name", "al": "First", "d": "60"}
    assert "X-API-Key" not in calls[0]["headers"]


def test_cached_answer_without_score_is_capped_at_strong(fake_api, tmp_path):
    fake_api(FakeResponse(200, {"ttml": ttml()}))
    r = BetterLyricsProvider().fetch_lyrics(META, str(tmp_path))
    assert r.confidence == pytest.approx(0.9)


def test_duration_mismatch_is_rejected(fake_api, tmp_path):
    fake_api(FakeResponse(200, {"ttml": ttml(dur="4:30.000")}))
    r = BetterLyricsProvider().fetch_lyrics(META, str(tmp_path))
    assert not r.synced and r.rejected


def test_uncached_without_key_expires_and_key_bypasses_it(fake_api, tmp_path, monkeypatch):
    calls = fake_api(FakeResponse(401, {"error": "API key required"}))
    r = BetterLyricsProvider().fetch_lyrics(META, str(tmp_path))
    assert "BETTERLYRICS_API_KEY" in r.rejected

    # Cached as a miss for a while, not forever.
    import json, os

    (cached,) = [json.load(open(tmp_path / f)) for f in os.listdir(tmp_path)]
    assert time.time() < cached["expires"] < time.time() + 8 * 24 * 3600
    BetterLyricsProvider().fetch_lyrics(META, str(tmp_path))
    assert len(calls) == 1

    # A key changes the cache key, so the song is looked up again, with the key.
    fake_api(FakeResponse(200, {"ttml": ttml()}))
    r = BetterLyricsProvider(api_key="secret").fetch_lyrics(META, str(tmp_path))
    assert r.synced and calls[-1]["headers"]["X-API-Key"] == "secret"


def test_rejected_key_and_rate_limit_are_errors(fake_api, tmp_path):
    fake_api(FakeResponse(401, {"error": "bad key"}))
    with pytest.raises(LyricsNotFoundError, match="key was not accepted"):
        BetterLyricsProvider(api_key="wrong").fetch_lyrics(META, str(tmp_path))
    fake_api(FakeResponse(429, {"error": "slow down"}, {"Retry-After": "1"}))
    with pytest.raises(LyricsNotFoundError, match="429"):
        BetterLyricsProvider().fetch_lyrics(META, str(tmp_path / "other"))


def test_not_found(fake_api, tmp_path):
    fake_api(FakeResponse(404, {"error": "Lyrics not found"}))
    r = BetterLyricsProvider().fetch_lyrics(META, str(tmp_path))
    assert not r.synced and not r.plain


def test_needs_title_and_artist():
    with pytest.raises(LyricsNotFoundError, match="title and an artist"):
        BetterLyricsProvider().fetch_lyrics(TrackMetadata(title="Only title"))
