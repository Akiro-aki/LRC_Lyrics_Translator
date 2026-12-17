"""KuGou Music lyrics provider (line-synced LRC, strong for CJK music).

Flow: search songs by keyword, verify each result with the shared matcher,
then ask KuGou's lyric index for that song (by its hash and duration) and
download the best lyric record as base64-encoded LRC.
"""

from __future__ import annotations

import base64
import binascii
import os
import re
from typing import Any

import requests

from audio2lrc.models import LyricsNotFoundError, ProviderResult, TrackMetadata
from audio2lrc.providers.cache import cache_path, cached_lookup, default_cache_dir
from audio2lrc.providers.http import USER_AGENT
from audio2lrc.providers.matching import (
    Candidate,
    default_min_confidence,
    rank,
    select_lyrics,
    to_result,
)

# mobilecdn.kugou.com serves a certificate that does not match its name, so
# the song search (title/artist keywords only) has to use plain HTTP.  Lyric
# lookup and download use HTTPS.
SEARCH_URL = os.environ.get("KUGOU_SEARCH_URL", "http://mobilecdn.kugou.com/api/v3/search/song")
LYRIC_SEARCH_URL = os.environ.get("KUGOU_LYRIC_SEARCH_URL", "https://krcs.kugou.com/search")
LYRIC_DOWNLOAD_URL = os.environ.get("KUGOU_LYRIC_DOWNLOAD_URL", "https://lyrics.kugou.com/download")
_TIMEOUT = 15
_HEADERS = {"User-Agent": USER_AGENT}

_ARTIST_SEP_RE = re.compile(r"\s*[、/&]\s*")


def _get(url: str, params: dict | None = None) -> Any:
    resp = requests.get(url, params=params, headers=_HEADERS, timeout=_TIMEOUT)
    if resp.status_code == 429:
        raise requests.HTTPError("429 Too Many Requests from KuGou", response=resp)
    resp.raise_for_status()
    return resp.json()


def _candidate(song: dict) -> Candidate:
    singers = song.get("singername") or ""
    duration = song.get("duration")
    return Candidate(
        provider=KuGouProvider.name,
        id=song.get("hash"),
        title=song.get("songname") or "",
        artists=[a for a in _ARTIST_SEP_RE.split(singers) if a],
        album=song.get("album_name") or None,
        duration=float(duration) if isinstance(duration, (int, float)) and duration > 0 else None,
        raw=song,
    )


def _search(query: str) -> list[dict]:
    params = {"format": "json", "keyword": query, "page": "1", "pagesize": "20", "showtype": "1"}
    resp = _get(SEARCH_URL, params)
    if not isinstance(resp, dict) or resp.get("status") != 1:
        return []
    return ((resp.get("data") or {}).get("info")) or []


def _decode_content(content: str) -> str | None:
    try:
        return base64.b64decode(content).decode("utf-8", "replace").lstrip("\ufeff")
    except (binascii.Error, ValueError):
        return None


def _fetch_candidate(c: Candidate) -> tuple[str | None, str | None, bool]:
    """Find and download the LRC for one verified song."""
    params = {
        "ver": "1", "man": "yes", "client": "mobi", "keyword": "",
        "duration": str(int((c.duration or 0) * 1000)), "hash": str(c.id),
    }
    resp = _get(LYRIC_SEARCH_URL, params)
    records = resp.get("candidates") or [] if isinstance(resp, dict) else []
    for record in records[:3]:
        if not record.get("id") or not record.get("accesskey"):
            continue
        lrc = _get(LYRIC_DOWNLOAD_URL, {
            "ver": "1", "client": "pc", "id": str(record["id"]),
            "accesskey": str(record["accesskey"]), "fmt": "lrc", "charset": "utf8",
        })
        if not isinstance(lrc, dict) or not lrc.get("content"):
            continue
        text = _decode_content(lrc["content"])
        if text and text.strip():
            return text, None, False
    return None, None, False


class KuGouProvider:
    """Fetch line-synced lyrics from KuGou Music (kugou.com)."""

    name = "kugou.com"
    max_sync = "line"

    def fetch_lyrics(
        self,
        meta: TrackMetadata,
        cache_dir: str | None = None,
        min_confidence: float | None = None,
    ) -> ProviderResult:
        query = meta.search_query()
        if not query:
            raise LyricsNotFoundError(
                "cannot query KuGou: no title available (tags missing and filename not parseable)"
            )
        min_conf = default_min_confidence() if min_confidence is None else min_confidence
        path = cache_path(cache_dir or default_cache_dir(), "kugou", meta, SEARCH_URL)

        def compute() -> dict:
            candidates = [_candidate(s) for s in _search(query) if s.get("hash")]
            matches, closest = rank(candidates, meta, min_conf)
            return select_lyrics(matches, _fetch_candidate, meta, closest)

        try:
            data = cached_lookup(path, min_conf, compute, "KuGou")
        except (requests.RequestException, OSError, ValueError) as exc:
            raise LyricsNotFoundError(
                f"KuGou request failed ({exc}); check your network connection"
            ) from exc
        return to_result(data, meta)


kugou = KuGouProvider()
