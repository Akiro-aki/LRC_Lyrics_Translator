"""Serialize LyricLine lists back to .lrc text."""

from __future__ import annotations

from audio2lrc.models import LyricLine, TrackMetadata


def format_timestamp(seconds: float) -> str:
    if seconds < 0:
        seconds = 0.0
    minutes = int(seconds // 60)
    secs = int(seconds % 60)
    centis = int(round((seconds - int(seconds)) * 100))
    if centis == 100:
        centis = 0
        secs += 1
        if secs == 60:
            secs = 0
            minutes += 1
    return f"[{minutes:02d}:{secs:02d}.{centis:02d}]"


def format_word_timestamp(seconds: float) -> str:
    return "<" + format_timestamp(seconds)[1:-1] + ">"


def render_line(line: LyricLine, *, word_timing: bool = False) -> str:
    """One timed line; with word_timing, word-synced lines use Enhanced LRC."""
    assert line.time is not None
    if not (word_timing and line.words):
        return f"{format_timestamp(line.time)}{line.text}"
    body = "".join(f"{format_word_timestamp(w.time)}{w.text}" for w in line.words)
    if line.end is not None:
        sep = "" if body.endswith(" ") else " "
        body += f"{sep}{format_word_timestamp(line.end)}"
    return f"{format_timestamp(line.time)}{body}"


def render_lrc(
    meta: TrackMetadata,
    lines: list[LyricLine],
    *,
    source: str | None = None,
    unsynced: bool = False,
    translated_from: str | None = None,
    target_lang: str | None = None,
    romanized: bool = False,
    note: str | None = None,
    attribution: str | None = None,
    word_timing: bool = False,
    keep: bool = False,
) -> str:
    """Render a complete .lrc document.

    For unsynced tracks every line is written with a [00:00.00] timestamp
    (real timing is not expected) and #X-UNSYNCED: true is emitted.

    word_timing writes word-synced lines as Enhanced LRC (``<mm:ss.xx>`` word
    tags).  Off by default: players without Enhanced LRC support show the
    tags as text.
    """
    out: list[str] = []

    if meta.title:
        out.append(f"[ti:{meta.title}]")
    if meta.artist:
        out.append(f"[ar:{meta.artist}]")
    if meta.album:
        out.append(f"[al:{meta.album}]")

    if source:
        out.append(f"#X-SOURCE: {source}")
    if keep:
        out.append("#X-KEEP: true")
    if unsynced:
        out.append("#X-UNSYNCED: true")
    if translated_from:
        out.append(f"#X-TRANSLATED-FROM: {translated_from}")
    if target_lang:
        out.append(f"#X-TARGET-LANG: {target_lang}")
    if romanized:
        out.append("#X-ROMANIZED: true")
    if note:
        out.append(f"#X-NOTE: {note}")
    if attribution:
        out.append(f"#X-CREDIT: {attribution}")
    if word_timing and any(l.words for l in lines):
        out.append("#X-WORD-SYNCED: true")

    for line in lines:
        if line.time is not None:
            out.append(render_line(line, word_timing=word_timing))
        elif unsynced:
            out.append(f"[00:00.00]{line.text}")
        else:
            out.append(line.text)

    return "\n".join(out) + "\n"