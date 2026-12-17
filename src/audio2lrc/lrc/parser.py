"""Parse LRC text (plain or Enhanced LRC) into LyricLine lists."""

from __future__ import annotations

import re

from audio2lrc.models import LyricLine, Word

# [mm:ss.xx], [mm:ss.xxx], [mm:ss.x], [m:ss.xx]
_TIMESTAMP_RE = re.compile(r"\[(\d{1,3}):(\d{1,2})(?:[.:](\d{1,3}))?\]")

# Enhanced LRC word timestamps: <mm:ss.xx>
_WORD_RE = re.compile(r"<(\d{1,3}):(\d{1,2})(?:[.:](\d{1,3}))?>")

# ID tags such as [ti:...], [ar:...], [offset:+500], and provider extras like
# KuGou's [hash:...] / [total:...].  Keys are lowercase letters, so neither
# a timestamp ([00:12.34]) nor a section marker ([Chorus: Artist]) matches.
_META_RE = re.compile(r"^\[[a-z][a-z_#-]*:[^\]]*\]$")

# audio2lrc's own header comments (#X-SOURCE: ..., #X-CREDIT: ...)
_OWN_HEADER_RE = re.compile(r"^#X-[A-Z-]+:")

# Section markers such as [Chorus], [Instrumental], [Verse 1]
_MARKER_RE = re.compile(r"^\[([^:\]]+)\]$")


def _to_seconds(m: str, s: str, frac: str | None) -> float:
    secs = int(m) * 60 + int(s)
    if not frac:
        return float(secs)
    digits = frac
    if len(digits) == 1:
        return secs + int(digits) / 10  # tenths
    if len(digits) == 2:
        return secs + int(digits) / 100  # centiseconds
    return secs + int(digits) / 1000  # milliseconds


def _parse_words(rest: str) -> tuple[str, list[Word] | None, float | None]:
    """Split Enhanced LRC text into (plain text, words, end time)."""
    parts = _WORD_RE.split(rest)
    if len(parts) == 1:
        return rest, None, None
    # parts = [before, m, s, f, text, m, s, f, text, ...]
    lead = parts[0]
    words: list[Word] = []
    end: float | None = None
    for i in range(1, len(parts), 4):
        t = _to_seconds(*parts[i:i + 3])
        text = parts[i + 3]
        if text:
            words.append(Word(t, text))
        else:
            end = t  # a trailing tag with no text marks when the line ends
    if lead.strip():
        words.insert(0, Word(words[0].time if words else 0.0, lead))
    text = "".join(w.text for w in words).strip()
    if not words:
        return text, None, end
    # A word's own time is a better end time than an earlier trailing tag.
    if end is not None and end < words[-1].time:
        end = None
    words[-1] = Word(words[-1].time, words[-1].text.rstrip())
    return text, words, end


def parse_lrc(text: str) -> list[LyricLine]:
    """Parse LRC text into LyricLine objects.

    Metadata tags ([ti:], [ar:], ...) are dropped. Section markers
    ([Chorus], ...) are kept with time=None so they can be passed through
    untouched. Lines with several timestamps produce one LyricLine each.
    Enhanced LRC word tags (``<mm:ss.xx>``) become ``LyricLine.words``.
    """
    lines: list[LyricLine] = []
    for raw in text.lstrip("\ufeff").splitlines():
        line = raw.strip()
        if not line or _META_RE.match(line) or _OWN_HEADER_RE.match(line):
            continue

        if _MARKER_RE.match(line) and not _TIMESTAMP_RE.search(line):
            lines.append(LyricLine(None, line))
            continue

        times = [_to_seconds(*t) for t in _TIMESTAMP_RE.findall(line)]
        rest = _TIMESTAMP_RE.sub("", line).strip()
        rest, words, end = _parse_words(rest)
        if times and rest:
            for t in times:
                lines.append(LyricLine(t, rest, words if len(times) == 1 else None, end))
        elif not times and rest:
            # Plain unsynced text line (e.g. embedded Vorbis lyrics).
            lines.append(LyricLine(None, rest))

    return lines


def looks_synced(text: str) -> bool:
    """True if the text contains LRC-style timestamps."""
    return bool(_TIMESTAMP_RE.search(text))
