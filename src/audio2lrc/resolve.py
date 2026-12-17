"""Lyrics resolution: embedded vs external providers.

External providers are queried concurrently (bounded) in priority order and
every verified result is ranked:

1. sync level: word-synced > line-synced > plain
2. match confidence, counted up to STRONG_CONFIDENCE
3. priority order (earlier providers win ties)

A strong result ends the search as soon as no provider still waiting or
running could beat it, so a strong line-synced LRCLIB hit still waits for
the word-synced sources but never queries the line-only ones behind them.
Results that were not chosen are kept as ``ResolvedLyrics.alternatives``.
"""

from __future__ import annotations

import time
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from dataclasses import dataclass
from typing import Mapping, Sequence

from audio2lrc.lrc.parser import parse_lrc
from audio2lrc.models import (
    Alternative,
    EmbeddedLyrics,
    LyricsNotFoundError,
    ProviderResult,
    ResolvedLyrics,
    TrackMetadata,
)
from audio2lrc.links import parse_lrclib_url
from audio2lrc.providers import LyricsProvider
from audio2lrc.providers.lrclib import lrclib, _parse_lyrics
from audio2lrc.providers.matching import STRONG_CONFIDENCE, default_min_confidence
from audio2lrc.providers.registry import DEFAULT_ORDER, PROVIDER_KEYS, build_providers, max_sync

PROVIDER_CHOICES = (*PROVIDER_KEYS, "auto")
AUTO_ORDER = DEFAULT_ORDER
DEFAULT_TIMEOUT = 20.0  # seconds one provider may take (several requests)
DEFAULT_CONCURRENCY = 3

_SYNC_RANK = {"word": 3, "line": 2, "plain": 1}


def resolve_from_url(url: str) -> tuple[ResolvedLyrics, TrackMetadata]:
    """Resolve lyrics from an LRCLIB link, e.g. ``https://lrclib.net/song/123``.

    This bypasses audio-tag matching entirely and fetches the record directly
    by its LRCLIB track ID. Returns (ResolvedLyrics, TrackMetadata) where the
    metadata comes from the fetched record (track/artist/album).
    """
    track_id = parse_lrclib_url(url)
    if track_id is None:
        raise LyricsNotFoundError(
            f"not a valid LRCLIB link: {url!r} "
            "(expected something like https://lrclib.net/song/<id> or .../tracks/<id>)"
        )
    data = lrclib.fetch_by_id(track_id)
    if data.get("instrumental"):
        raise LyricsNotFoundError(
            "LRCLIB reports this track as instrumental (no lyrics exist for it)"
        )
    synced = _parse_lyrics(data.get("syncedLyrics"))
    plain = _parse_lyrics(data.get("plainLyrics"))
    lines = synced or plain or []
    if not lines:
        raise LyricsNotFoundError(f"LRCLIB: no lyrics found for track id {track_id}")
    meta = TrackMetadata(
        title=data.get("trackName") or data.get("name"),
        artist=data.get("artistName"),
        album=data.get("albumName"),
        duration=data.get("duration"),
    )
    resolved = ResolvedLyrics(source="lrclib.net:link", lines=lines, unsynced=not synced)
    return resolved, meta


@dataclass
class _Outcome:
    key: str
    provider: LyricsProvider
    index: int  # priority, 0 = highest
    result: ProviderResult | None = None
    error: str | None = None

    @property
    def has_lyrics(self) -> bool:
        return self.result is not None and bool(self.result.synced or self.result.plain)

    def rank_key(self) -> tuple:
        r = self.result
        assert r is not None
        return (_SYNC_RANK[r.sync], min(r.confidence or 0.0, STRONG_CONFIDENCE), -self.index)


def _strong(o: _Outcome) -> bool:
    return o.result is not None and (o.result.confidence or 0.0) >= STRONG_CONFIDENCE


def _beats_everything_after(best: _Outcome | None, index: int, provider: LyricsProvider) -> bool:
    """True when provider ``index`` cannot produce anything better than ``best``."""
    if best is None or not _strong(best):
        return False
    level = _SYNC_RANK[best.result.sync]  # type: ignore[union-attr]
    possible = _SYNC_RANK[max_sync(provider)]
    return possible < level or (possible == level and index > best.index)


def _query_providers(
    entries: list[tuple[str, LyricsProvider]],
    meta: TrackMetadata,
    cache_dir: str | None,
    min_conf: float,
    timeout: float | None,
    concurrency: int,
    exhaustive: bool = False,
) -> list[_Outcome]:
    """Ask providers concurrently, stopping once the best result can't be beaten."""
    outcomes = [_Outcome(key, p, i) for i, (key, p) in enumerate(entries)]
    finished: set[int] = set()
    best: _Outcome | None = None
    strong_instrumental: _Outcome | None = None

    def beaten(i: int) -> bool:
        if exhaustive:
            return False
        if strong_instrumental is not None and i > strong_instrumental.index:
            return True
        return _beats_everything_after(best, i, outcomes[i].provider)

    def record(o: _Outcome) -> None:
        nonlocal best, strong_instrumental
        finished.add(o.index)
        if o.has_lyrics:
            if best is None or o.rank_key() > best.rank_key():
                best = o
        elif o.result is not None and o.result.instrumental and _strong(o):
            if strong_instrumental is None or o.index < strong_instrumental.index:
                strong_instrumental = o

    pool = ThreadPoolExecutor(max_workers=max(1, concurrency), thread_name_prefix="lyrics")
    running: dict[Future, tuple[_Outcome, float]] = {}
    next_index = 0
    try:
        while True:
            while len(running) < max(1, concurrency) and next_index < len(outcomes):
                o = outcomes[next_index]
                next_index += 1
                if beaten(o.index):
                    finished.add(o.index)  # skipped: it could not win
                    continue
                future = pool.submit(o.provider.fetch_lyrics, meta, cache_dir, min_conf)
                running[future] = (o, time.monotonic())
            if not running:
                break
            wait_for = None
            if timeout is not None:
                first_deadline = min(start for _, start in running.values()) + timeout
                wait_for = max(0.0, first_deadline - time.monotonic())
            done, _ = wait(list(running), timeout=wait_for, return_when=FIRST_COMPLETED)
            for future in done:
                o, _start = running.pop(future)
                try:
                    o.result = future.result()
                except LyricsNotFoundError as exc:
                    o.error = str(exc)
                record(o)
            if timeout is not None:
                now = time.monotonic()
                for future, (o, start) in list(running.items()):
                    if now - start >= timeout:
                        running.pop(future)
                        o.error = f"{o.provider.name}: no answer within {timeout:g}s"
                        record(o)
            unfinished = [o.index for o in outcomes if o.index not in finished]
            if unfinished and all(beaten(i) for i in unfinished):
                break
    finally:
        # Requests still in flight finish in the background; their results
        # are only used to fill the cache.
        pool.shutdown(wait=False, cancel_futures=True)
    return outcomes


def resolve(
    meta: TrackMetadata,
    embedded: EmbeddedLyrics | None,
    *,
    prefer_embedded: bool = False,
    prefer_external: bool = False,
    provider: str = "lrclib",
    cache_dir: str | None = None,
    min_confidence: float | None = None,
    providers: Mapping[str, LyricsProvider] | None = None,
    order: Sequence[str] | None = None,
    timeout: float | None = DEFAULT_TIMEOUT,
    concurrency: int = DEFAULT_CONCURRENCY,
    exhaustive: bool = False,
) -> ResolvedLyrics:
    """Decide where lyrics come from.

    Priority (default): embedded-synced > best external result >
    embedded-unsynced > error.  ``prefer_embedded`` moves embedded ahead of
    any external result; ``prefer_external`` does the reverse.

    provider: a key of ``providers`` (``lrclib``, ``betterlyrics``,
    ``netease``, ``qqmusic``, ``kugou``) or ``auto``, which asks the
    providers in ``order`` and keeps the best verified match.  Results below
    ``min_confidence`` are never used.
    """
    embedded_lines = parse_lrc(embedded.text) if embedded and embedded.text else []
    embedded_synced = bool(embedded and embedded.synced and embedded_lines)

    def use_embedded() -> ResolvedLyrics:
        return ResolvedLyrics(
            source="embedded", lines=embedded_lines, unsynced=not embedded_synced
        )

    if prefer_embedded and embedded_lines:
        return use_embedded()
    if embedded_synced and not prefer_external:
        return use_embedded()

    registry = dict(providers) if providers is not None else build_providers()
    if provider == "auto":
        keys = list(order or DEFAULT_ORDER)
    else:
        keys = [provider]
    unknown = [k for k in keys if k not in registry]
    if unknown:
        raise LyricsNotFoundError(f"unknown lyrics provider: {unknown[0]!r}")
    entries = [(k, registry[k]) for k in keys]

    min_conf = default_min_confidence() if min_confidence is None else min_confidence
    outcomes = _query_providers(entries, meta, cache_dir, min_conf, timeout, concurrency, exhaustive)

    found = sorted((o for o in outcomes if o.has_lyrics), key=_Outcome.rank_key, reverse=True)
    rejections = [f"{o.provider.name}: {o.result.rejected}" for o in outcomes
                  if o.result is not None and o.result.rejected]
    errors = [o.error for o in outcomes if o.error]

    def alternative(o: _Outcome) -> Alternative:
        r = o.result
        assert r is not None
        return Alternative(
            source=o.provider.name,
            lines=r.synced or r.plain or [],
            sync=r.sync,
            confidence=r.confidence,
            matched=r.matched,
            attribution=r.attribution,
        )

    if found:
        best, rest = found[0], found[1:]
        r = best.result
        assert r is not None
        alternatives = [alternative(o) for o in rest]
        if embedded_lines:
            alternatives.append(Alternative(
                source="embedded", lines=embedded_lines,
                sync="line" if embedded_synced else "plain",
            ))
        return ResolvedLyrics(
            source=best.provider.name,
            lines=r.synced or r.plain or [],
            unsynced=not r.synced,
            confidence=r.confidence,
            matched=r.matched,
            attribution=r.attribution,
            alternatives=alternatives,
        )

    instrumental = [o for o in outcomes if o.result is not None and o.result.instrumental]
    if instrumental:
        o = max(instrumental, key=lambda o: (o.result.confidence or 0.0, -o.index))  # type: ignore[union-attr]
        r = o.result
        assert r is not None
        raise LyricsNotFoundError(
            f"{o.provider.name} reports this track as instrumental (no lyrics exist for it)"
            + (f"; matched {r.matched}" if r.matched else "")
        )

    if embedded_lines:
        fallback = use_embedded()
        fallback.notes = [f"rejected {r}" for r in rejections] + errors
        return fallback

    if errors and not rejections:
        raise LyricsNotFoundError(errors[-1])

    provider_names = " / ".join(p.name for _, p in entries)
    message = (
        "no lyrics found: no embedded lyrics and no verified match from "
        f"{provider_names} for "
        f"{meta.artist or 'unknown artist'} - {meta.title or 'unknown title'}"
    )
    if rejections:
        message += "\n  rejected: " + "\n  rejected: ".join(rejections)
    if errors:
        message += "\n  errors: " + "; ".join(errors)
    raise LyricsNotFoundError(message)
