"""Parse Apple-style TTML lyrics into LyricLine lists.

Each ``<p>`` is a line with ``begin``/``end`` times.  With word timing
(``itunes:timing="Word"``) every ``<span begin end>`` inside it is a word or
a syllable: whitespace between spans separates words, adjacent spans are
syllables of one word.  Background vocals (``ttm:role="x-bg"``) are kept in
parentheses.  Line-timed documents have plain text in each ``<p>``.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET

from audio2lrc.lrc.writer import render_line
from audio2lrc.models import LyricLine, Word

_TTM = "http://www.w3.org/ns/ttml#metadata"
_CLOCK_RE = re.compile(r"^(?:(\d+):)?(?:(\d+):)?(\d+(?:\.\d+)?)$")
_OFFSET_RE = re.compile(r"^(\d+(?:\.\d+)?)(h|m|s|ms)$")
_OFFSET_UNIT = {"h": 3600.0, "m": 60.0, "s": 1.0, "ms": 0.001}


class TTMLError(ValueError):
    """The document is not TTML we can read."""


def parse_time(value: str | None) -> float | None:
    """TTML time expression to seconds: ``12.5``, ``1:02.5``, ``0:01:02.5``, ``12.5s``, ``500ms``."""
    if not value:
        return None
    value = value.strip()
    m = _OFFSET_RE.match(value)
    if m:
        return float(m.group(1)) * _OFFSET_UNIT[m.group(2)]
    m = _CLOCK_RE.match(value)
    if not m:
        return None
    a, b, secs = m.groups()
    parts = [int(x) for x in (a, b) if x is not None]
    total = float(secs)
    for i, part in enumerate(reversed(parts)):
        total += part * (60 ** (i + 1))
    return total


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _is_background(el: ET.Element) -> bool:
    return el.get(f"{{{_TTM}}}role") == "x-bg"


def _collect_words(el: ET.Element, words: list[Word], fallback: float) -> None:
    """Append the timed spans under ``el`` to ``words`` (spaces kept on the previous word)."""

    def add_text(text: str | None, time: float | None) -> None:
        if not text:
            return
        if time is not None and text.strip():
            words.append(Word(time, text))
        elif words:
            words[-1] = Word(words[-1].time, words[-1].text + text)

    add_text(el.text if el.text and el.text.strip() else None, fallback)
    if el.text and not el.text.strip() and words:
        add_text(" ", None)
    for child in el:
        if _local(child.tag) != "span":
            continue
        if _is_background(child):
            start = len(words)
            if words and not words[-1].text.endswith(" "):
                add_text(" ", None)
            _collect_words(child, words, parse_time(child.get("begin")) or fallback)
            if len(words) > start:
                words[start] = Word(words[start].time, "(" + words[start].text.lstrip())
                words[-1] = Word(words[-1].time, words[-1].text.rstrip() + ")")
        elif len(child):
            _collect_words(child, words, parse_time(child.get("begin")) or fallback)
        else:
            add_text(child.text, parse_time(child.get("begin")) or fallback)
        tail = child.tail or ""
        if tail:
            if tail.strip():
                add_text(tail, None)
            elif words and not words[-1].text.endswith(" "):
                add_text(" ", None)


def parse_ttml(text: str) -> tuple[list[LyricLine], float | None]:
    """Return (lines, document duration in seconds)."""
    lines, _keys, duration, _root = _parse(text)
    return lines, duration


def parse_ttml_layers(text: str) -> tuple[list[LyricLine], list[str | None], list[str | None]]:
    """Lines plus each line's romanization and translation (None where absent).

    Reads the ``<transliteration>`` / ``<translation>`` entries that are keyed
    to the lines with ``itunes:key``, as audio2lrc and Apple Music write them.
    """
    lines, keys, _duration, root = _parse(text)
    layers: dict[str, dict[str, str]] = {"translation": {}, "transliteration": {}}
    for el in root.iter():
        kind = _local(el.tag)
        if kind not in layers:
            continue
        for item in el.iter():
            key = item.get("for")
            if _local(item.tag) == "text" and key:
                content = "".join(item.itertext()).strip()
                if content:
                    layers[kind].setdefault(key, content)
    roman = [layers["transliteration"].get(k) if k else None for k in keys]
    trans = [layers["translation"].get(k) if k else None for k in keys]
    return lines, roman, trans


def _parse(text: str) -> tuple[list[LyricLine], list[str | None], float | None, ET.Element]:
    if "<!DOCTYPE" in text or "<!ENTITY" in text:
        raise TTMLError("TTML with a DOCTYPE or entities is not accepted")
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise TTMLError(f"invalid TTML: {exc}") from None
    if _local(root.tag) != "tt":
        raise TTMLError("not a TTML document")

    duration: float | None = None
    lines: list[LyricLine] = []
    keys: list[str | None] = []
    key_attr = "{http://music.apple.com/lyric-ttml-internal}key"
    for el in root.iter():
        tag = _local(el.tag)
        if tag == "body":
            duration = parse_time(el.get("dur"))
        if tag != "p":
            continue
        begin = parse_time(el.get("begin"))
        end = parse_time(el.get("end"))
        has_spans = any(_local(c.tag) == "span" for c in el)
        if not has_spans:
            content = "".join(el.itertext()).strip()
            if content:
                lines.append(LyricLine(begin, content, None, end))
                keys.append(el.get(key_attr))
            continue
        words: list[Word] = []
        _collect_words(el, words, begin or 0.0)
        if not words:
            continue
        words[-1] = Word(words[-1].time, words[-1].text.rstrip())
        content = "".join(w.text for w in words).strip()
        line_time = begin if begin is not None else words[0].time
        lines.append(LyricLine(line_time, content, words, end))
        keys.append(el.get(key_attr))

    if duration is None:
        ends = [l.end for l in lines if l.end is not None]
        duration = max(ends) if ends else None
    return lines, keys, duration, root


def ttml_to_lrc(text: str) -> tuple[str, float | None]:
    """TTML to LRC text (Enhanced LRC when the TTML has word timing)."""
    lines, duration = parse_ttml(text)
    out = []
    for line in lines:
        if line.time is None:
            out.append(line.text)
        else:
            out.append(render_line(line, word_timing=True))
    return "\n".join(out) + ("\n" if out else ""), duration


# -- writing -------------------------------------------------------------------

_DEFAULT_LINE_SECONDS = 5.0  # end of a last line whose end is unknown


def own_header(
    *,
    source: str | None,
    target_lang: str | None,
    romanized: bool,
    credit: str | None = None,
    keep: bool = False,
) -> str:
    """The comment that marks a .ttml file as written by audio2lrc."""
    parts = [f"source={source or 'unknown'}", f"target-lang={target_lang or '-'}",
             f"romanized={'true' if romanized else 'false'}"]
    if keep:
        parts.append("keep=true")
    if credit:
        parts.append(f"credit={credit}")
    # "--" is not allowed inside an XML comment.
    return "audio2lrc: " + "; ".join(p.replace("--", "- -") for p in parts)


def _clock(seconds: float) -> str:
    seconds = max(0.0, seconds)
    minutes, secs = divmod(seconds, 60.0)
    if minutes >= 60:
        hours, minutes = divmod(minutes, 60.0)
        return f"{int(hours)}:{int(minutes):02d}:{secs:06.3f}"
    return f"{int(minutes)}:{secs:06.3f}"


def _esc(text: str) -> str:
    return (text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace('"', "&quot;"))


def render_ttml(
    lines: list[LyricLine],
    *,
    translations: list[str | None] | None = None,
    romanizations: list[str | None] | None = None,
    source_lang: str | None = None,
    target_lang: str | None = None,
    header: str | None = None,
) -> str:
    """Write synced lines as Apple-style TTML.

    Word-synced lines get one ``<span>`` per word.  Translations and
    romanizations go in ``<iTunesMetadata>`` as ``<translation>`` and
    ``<transliteration>`` entries keyed to each line, which Navidrome 0.63+
    serves as separate "translation" and "pronunciation" lyrics.  Lines
    without a time (section markers) are left out.
    """
    timed = [(i, l) for i, l in enumerate(lines) if l.time is not None]
    word_timed = any(l.words for _, l in timed)
    lang = source_lang or "und"

    body: list[str] = []
    trans: list[str] = []
    roman: list[str] = []
    for n, (i, line) in enumerate(timed):
        key = f"L{n + 1}"
        start = line.time or 0.0
        if line.end is not None and line.end > start:
            end = line.end
        elif n + 1 < len(timed):
            end = max(start, timed[n + 1][1].time or start)
        else:
            end = start + _DEFAULT_LINE_SECONDS
        if line.words:
            spans = []
            for w, word in enumerate(line.words):
                w_end = line.words[w + 1].time if w + 1 < len(line.words) else end
                text = word.text.rstrip()
                gap = " " if word.text != text else ""
                spans.append(f'<span begin="{_clock(word.time)}" end="{_clock(max(word.time, w_end))}">'
                             f"{_esc(text)}</span>{gap}")
            content = "".join(spans).rstrip()
        else:
            content = _esc(line.text)
        body.append(f'<p begin="{_clock(start)}" end="{_clock(end)}" itunes:key="{key}">{content}</p>')
        if translations is not None and translations[i]:
            trans.append(f'<text for="{key}">{_esc(translations[i])}</text>')
        if romanizations is not None and romanizations[i]:
            roman.append(f'<text for="{key}">{_esc(romanizations[i])}</text>')

    meta: list[str] = []
    if trans:
        meta.append(f'<translations><translation type="replacement" xml:lang="{_esc(target_lang or "und")}">'
                    + "".join(trans) + "</translation></translations>")
    if roman:
        meta.append(f'<transliterations><transliteration xml:lang="{_esc(lang)}-Latn">'
                    + "".join(roman) + "</transliteration></transliterations>")
    head = ""
    if meta:
        head = ('<head><metadata><iTunesMetadata xmlns="http://music.apple.com/lyric-ttml-internal">'
                + "".join(meta) + "</iTunesMetadata></metadata></head>")
    last_end = _clock(_end_of(timed)) if timed else "0:00.000"

    out = ['<?xml version="1.0" encoding="UTF-8"?>']
    if header:
        out.append(f"<!-- {header} -->")
    out.append(
        '<tt xmlns="http://www.w3.org/ns/ttml" xmlns:itunes="http://music.apple.com/lyric-ttml-internal" '
        f'xmlns:ttm="http://www.w3.org/ns/ttml#metadata" itunes:timing="{"Word" if word_timed else "Line"}" '
        f'xml:lang="{_esc(lang)}">'
        + head
        + f'<body dur="{last_end}"><div>'
    )
    out.extend(body)
    out.append("</div></body></tt>")
    return "\n".join(out) + "\n"


def _end_of(timed: list[tuple[int, LyricLine]]) -> float:
    line = timed[-1][1]
    start = line.time or 0.0
    return line.end if line.end is not None and line.end > start else start + _DEFAULT_LINE_SECONDS


# -- recognising our own files -------------------------------------------------

_TTML_HEADER_RE = re.compile(r"<!--\s*audio2lrc:\s*(.*?)\s*-->", re.S)
_LRC_HEADER_RE = re.compile(r"^#X-([A-Z-]+):\s*(.*)$")


def read_own_header(path: str) -> dict[str, str] | None:
    """Settings an audio2lrc-written .lrc or .ttml was made with; None if not ours.

    Keys: ``source``, ``target-lang`` (``-`` when not translated) and
    ``romanized`` (``true``/``false``), plus ``keep`` (``true``) when someone
    chose the file in the app, so the watcher must not redo it.
    """
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            head = fh.read(4096)
    except OSError:
        return None
    if path.lower().endswith(".ttml"):
        m = _TTML_HEADER_RE.search(head)
        if not m:
            return None
        info = {}
        for part in m.group(1).split(";"):
            key, _, value = part.strip().partition("=")
            if key:
                info[key] = value
        return info
    found: dict[str, str] = {}
    for raw in head.lstrip("\ufeff").splitlines()[:40]:
        m = _LRC_HEADER_RE.match(raw.strip())
        if m:
            found[m.group(1).lower()] = m.group(2).strip()
    if "source" not in found:
        return None
    return {
        "source": found["source"],
        "target-lang": found.get("target-lang", "-"),
        "romanized": "true" if found.get("romanized") == "true" else "false",
        **({"keep": "true"} if found.get("keep") == "true" else {}),
    }
