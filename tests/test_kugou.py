"""KuGou provider: search -> verify -> lyric index -> base64 LRC download.

Response shapes follow KuGou's live API (fields trimmed); lyrics are made up.
"""

import base64

import pytest

from audio2lrc.models import LyricsNotFoundError, TrackMetadata
from audio2lrc.providers.kugou import KuGouProvider

META = TrackMetadata(title="Night Run", artist="Duo Name", album="First", duration=261.0)

LRC = (
    "\ufeff[id:$00000000]\n[ar:Duo Name]\n[ti:Night Run]\n[hash:546c900c]\n[total:261041]\n"
    "[offset:0]\n[00:00.06]Duo Name - Night Run\n[00:12.00]First made-up line\n"
    "[00:15.50]Second made-up line\n[00:19.00]Third made-up line\n[00:23.00]Fourth made-up line\n"
)


def song(hash_, name, singer="Duo Name", duration=261, album="First"):
    return {"hash": hash_, "songname": name, "singername": singer, "album_name": album, "duration": duration}


@pytest.fixture
def fake_kugou(monkeypatch):
    calls = []

    def install(songs, lyric_records=None, content=LRC):
        def fake_get(url, params=None):
            calls.append((url, dict(params or {})))
            if "search/song" in url:
                return {"status": 1, "errcode": 0, "data": {"info": songs}}
            if "krcs" in url:
                recs = lyric_records if lyric_records is not None else [
                    {"id": "260678224", "accesskey": "89B2", "duration": 261041, "score": 60}]
                return {"status": 200, "candidates": recs}
            if "download" in url:
                return {"status": 200, "fmt": "lrc",
                        "content": base64.b64encode(content.encode()).decode()}
            raise AssertionError(url)

        monkeypatch.setattr("audio2lrc.providers.kugou._get", fake_get)
        return calls

    return install


def test_match_downloads_and_cleans(fake_kugou, tmp_path):
    calls = fake_kugou([song("aaa", "Night Run")])
    r = KuGouProvider().fetch_lyrics(META, str(tmp_path))
    assert [l.text for l in r.synced] == [
        "First made-up line", "Second made-up line", "Third made-up line", "Fourth made-up line"]
    assert r.sync == "line" and r.confidence > 0.9
    krcs = next(p for u, p in calls if "krcs" in u)
    assert krcs["hash"] == "aaa" and krcs["duration"] == "261000"
    download = next(p for u, p in calls if "download" in u)
    assert (download["id"], download["accesskey"], download["fmt"]) == ("260678224", "89B2", "lrc")


def test_cached_second_lookup(fake_kugou, tmp_path):
    calls = fake_kugou([song("aaa", "Night Run")])
    KuGouProvider().fetch_lyrics(META, str(tmp_path))
    n = len(calls)
    KuGouProvider().fetch_lyrics(META, str(tmp_path))
    assert len(calls) == n


def test_live_version_rejected_and_studio_chosen(fake_kugou, tmp_path):
    calls = fake_kugou([
        song("live", "Night Run - From THE FIRST TAKE", duration=248),
        song("studio", "Night Run"),
    ])
    r = KuGouProvider().fetch_lyrics(META, str(tmp_path))
    assert r.synced
    assert next(p for u, p in calls if "krcs" in u)["hash"] == "studio"


def test_artist_split_on_kugou_separator(fake_kugou, tmp_path):
    fake_kugou([song("aaa", "Night Run", singer="Duo Name、Guest")])
    assert KuGouProvider().fetch_lyrics(META, str(tmp_path)).synced


def test_no_lyric_records(fake_kugou, tmp_path):
    fake_kugou([song("aaa", "Night Run")], lyric_records=[])
    r = KuGouProvider().fetch_lyrics(META, str(tmp_path))
    assert not r.synced and "no lyrics available" in r.rejected


def test_needs_title():
    with pytest.raises(LyricsNotFoundError, match="no title"):
        KuGouProvider().fetch_lyrics(TrackMetadata())


def test_network_error_is_reported(tmp_path):
    with pytest.raises(LyricsNotFoundError, match="KuGou request failed"):
        KuGouProvider().fetch_lyrics(META, str(tmp_path))  # network is disabled in tests
