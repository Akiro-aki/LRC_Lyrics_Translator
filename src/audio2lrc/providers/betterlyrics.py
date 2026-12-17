"""BetterLyrics provider: word-synced TTML from the Better Lyrics API.

``GET /getLyrics?s=<title>&a=<artist>&al=<album>&d=<seconds>`` returns
``{"ttml": "...", "score": 0..1}``.  The server does the search and returns
one result, so the shared matcher can only check what that result reveals:
its duration (from the TTML) against the file's.  ``score`` is the server's
own match confidence and caps ours.

Without an API key the server answers only from its cache (popular songs);
a cache miss is ``401``.  Set ``BETTERLYRICS_API_KEY`` to look up any song.
Rate limits: about 15 requests per window per IP without a key; ``429`` with
``Retry-After`` when exceeded.
"""

from __future__ import annotations

import os
import time
from typing import Any

import requests

from audio2lrc.lrc.ttml import TTMLError, ttml_to_lrc
from audio2lrc.models import LyricsNotFoundError, ProviderResult, TrackMetadata
from audio2lrc.providers.cache import cache_path, cached_lookup, default_cache_dir
from audio2lrc.providers.http import USER_AGENT
from audio2lrc.providers.matching import (
    STRONG_CONFIDENCE,
    Candidate,
    default_min_confidence,
    score_candidate,
    select_lyrics,
    to_result,
)

API_BASE = os.environ.get("BETTERLYRICS_URL", "https://lyrics-api.boidu.dev")
CREDIT = "Lyrics via the Better Lyrics API (lyrics-api.boidu.dev)"
_TIMEOUT = 15
# A cache miss without an API key is re-checked after this long: the song may
# have been added to the server's cache by then.
_UNCACHED_RETRY = 7 * 24 * 3600


class _NotCached(Exception):
    """401: not in the server cache and no API key was sent."""


def _get(url: str, params: dict, api_key: str | None) -> Any:
    headers = {"User-Agent": USER_AGENT}
    if api_key:
        headers["X-API-Key"] = api_key
    resp = requests.get(url, params=params, headers=headers, timeout=_TIMEOUT)
    if resp.status_code == 404:
        return None
    if resp.status_code == 401:
        if api_key:
            raise requests.HTTPError("401 from Better Lyrics: the API key was not accepted", response=resp)
        raise _NotCached()
    if resp.status_code == 429:
        retry = resp.headers.get("Retry-After")
        raise requests.HTTPError(
            "429 Too Many Requests from Better Lyrics"
            + (f" (retry after {retry}s)" if retry else ""),
            response=resp,
        )
    resp.raise_for_status()
    return resp.json()


class BetterLyricsProvider:
    """Fetch word-synced lyrics from the Better Lyrics API."""

    name = "betterlyrics"
    max_sync = "word"

    def __init__(self, api_key: str | None = None, api_base: str | None = None):
        self.api_key = api_key
        self.api_base = (api_base or API_BASE).rstrip("/")

    def _key(self) -> str | None:
        return self.api_key or os.environ.get("BETTERLYRICS_API_KEY") or None

    def fetch_lyrics(
        self,
        meta: TrackMetadata,
        cache_dir: str | None = None,
        min_confidence: float | None = None,
    ) -> ProviderResult:
        if not meta.title or not meta.artist:
            raise LyricsNotFoundError("cannot query Better Lyrics: it needs both a title and an artist")
        min_conf = default_min_confidence() if min_confidence is None else min_confidence
        api_key = self._key()
        variant = f"{self.api_base}|key={'yes' if api_key else 'no'}"
        path = cache_path(cache_dir or default_cache_dir(), "betterlyrics", meta, variant)

        params: dict[str, str] = {"s": meta.title, "a": meta.artist}
        if meta.album:
            params["al"] = meta.album
        if meta.duration and int(meta.duration) > 0:
            params["d"] = str(int(meta.duration))

        def compute() -> dict:
            try:
                data = _get(f"{self.api_base}/getLyrics", params, api_key)
            except _NotCached:
                return {
                    "rejected": "not in the Better Lyrics cache; set BETTERLYRICS_API_KEY "
                                "to look up songs it has not seen",
                    "expires": time.time() + _UNCACHED_RETRY,
                }
            if not isinstance(data, dict) or not data.get("ttml"):
                return {}
            try:
                lrc, duration = ttml_to_lrc(data["ttml"])
            except TTMLError as exc:
                return {"rejected": f"unreadable response: {exc}"}
            candidate = Candidate(
                provider=self.name,
                id=None,
                title=meta.title or "",
                artists=[meta.artist] if meta.artist else [],
                album=meta.album,
                duration=duration,
            )
            match = score_candidate(candidate, meta)
            score = data.get("score")
            if isinstance(score, (int, float)):
                cap = float(score)
            else:
                # Cached answers carry no score, and the response does not say
                # which title/artist it matched: only the duration is checked.
                cap = STRONG_CONFIDENCE
            match.confidence = min(match.confidence, cap)
            if match.rejected is not None:
                return {"rejected": f"{candidate.describe()}: {match.rejected}"}
            if match.confidence < min_conf:
                return {"rejected": f"{candidate.describe()}: low confidence "
                                    f"({match.confidence:.2f} < {min_conf:.2f})"}
            return select_lyrics([match], lambda c: (lrc, None, False, CREDIT), meta)

        try:
            data = cached_lookup(path, min_conf, compute, "Better Lyrics")
        except (requests.RequestException, OSError, ValueError) as exc:
            raise LyricsNotFoundError(f"Better Lyrics request failed ({exc})") from exc
        return to_result(data, meta)


betterlyrics = BetterLyricsProvider()
