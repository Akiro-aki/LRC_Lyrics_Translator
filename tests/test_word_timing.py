"""Enhanced LRC and TTML: word-by-word timing in, out, and round trip."""

import pytest

from audio2lrc.lrc.parser import parse_lrc
from audio2lrc.lrc.ttml import TTMLError, parse_time, parse_ttml, ttml_to_lrc
from audio2lrc.lrc.writer import render_lrc
from audio2lrc.models import LyricLine, TrackMetadata, Word, sync_level

ENHANCED = (
    "[00:01.00]<00:01.00>Hel<00:01.20>lo <00:01.50>bright <00:02.00>world <00:02.80>\n"
    "[00:03.00]<00:03.00>Second <00:03.40>line\n"
)


def test_parse_enhanced_lrc_words_and_end():
    lines = parse_lrc(ENHANCED)
    assert [l.text for l in lines] == ["Hello bright world", "Second line"]
    first = lines[0]
    assert first.words == [
        Word(1.0, "Hel"), Word(1.2, "lo "), Word(1.5, "bright "), Word(2.0, "world"),
    ]
    assert first.end == 2.8
    assert lines[1].end is None and lines[1].words[-1] == Word(3.4, "line")
    assert sync_level(lines) == "word"


def test_plain_lrc_has_no_words():
    lines = parse_lrc("[00:01.00]Just a line\n")
    assert lines[0].words is None
    assert sync_level(lines) == "line"
    assert sync_level(lines, synced=False) == "plain"


def test_bom_and_provider_tags_are_dropped():
    text = "\ufeff[id:$00000000]\n[hash:abc123]\n[total:261041]\n[sign:]\n[00:01.00]Real line\n"
    assert [l.text for l in parse_lrc(text)] == ["Real line"]


def test_own_header_comments_are_not_lyrics():
    text = "#X-SOURCE: lrclib.net\n#X-CREDIT: Someone\n[00:01.00]Line\n"
    assert [l.text for l in parse_lrc(text)] == ["Line"]


def test_section_markers_still_kept():
    assert parse_lrc("[Chorus]\n[00:01.00]x")[0] == LyricLine(None, "[Chorus]")
    assert parse_lrc("[Chorus: Some Artist]\n[00:01.00]x")[0] == LyricLine(None, "[Chorus: Some Artist]")


def test_enhanced_round_trip_and_default_plain_output():
    lines = parse_lrc(ENHANCED)
    meta = TrackMetadata(title="T")
    enhanced = render_lrc(meta, lines, word_timing=True)
    assert "[00:01.00]<00:01.00>Hel<00:01.20>lo <00:01.50>bright <00:02.00>world <00:02.80>" in enhanced
    assert "#X-WORD-SYNCED: true" in enhanced
    assert parse_lrc(enhanced)[0].words == lines[0].words

    plain = render_lrc(meta, lines)
    assert "[00:01.00]Hello bright world" in plain
    assert "<" not in plain and "#X-WORD-SYNCED" not in plain


def test_credit_line():
    out = render_lrc(TrackMetadata(), [LyricLine(1.0, "x")], attribution="Lyrics via Example")
    assert "#X-CREDIT: Lyrics via Example" in out


# -- TTML ----------------------------------------------------------------------

WORD_TTML = """<tt xmlns="http://www.w3.org/ns/ttml" xmlns:itunes="http://music.apple.com/lyric-ttml-internal"
  xmlns:ttm="http://www.w3.org/ns/ttml#metadata" itunes:timing="Word" xml:lang="en">
<head><metadata><ttm:agent type="person" xml:id="v1"/></metadata></head>
<body dur="3:05.500">
<div begin="1.000" end="6.000">
<p begin="1.000" end="2.800" itunes:key="L1" ttm:agent="v1"><span begin="1.000" end="1.200">Hel</span><span begin="1.200" end="1.500">lo</span> <span begin="1.500" end="2.000">bright</span> <span begin="2.000" end="2.800">world</span></p>
<p begin="0:03.000" end="0:05.000" itunes:key="L2"><span begin="3.000" end="3.400">Main</span> <span begin="3.400" end="4.000">voice</span><span ttm:role="x-bg"><span begin="4.000" end="4.500">echo</span> <span begin="4.500" end="5.000">back</span></span></p>
</div></body></tt>"""

LINE_TTML = """<tt xmlns="http://www.w3.org/ns/ttml" xmlns:itunes="http://music.apple.com/lyric-ttml-internal" itunes:timing="Line">
<body><div><p begin="00:00:01.500" end="00:00:04.000">A whole line</p><p begin="5s" end="7s">Next one</p></div></body></tt>"""


@pytest.mark.parametrize("value,seconds", [
    ("9.731", 9.731), ("1:02.5", 62.5), ("0:01:02.5", 62.5), ("01:00:00", 3600.0),
    ("12.5s", 12.5), ("500ms", 0.5), ("2m", 120.0), ("", None), ("soon", None),
])
def test_parse_time(value, seconds):
    assert parse_time(value) == pytest.approx(seconds) if seconds is not None else parse_time(value) is None


def test_word_ttml():
    lines, duration = parse_ttml(WORD_TTML)
    assert duration == pytest.approx(185.5)
    assert [l.text for l in lines] == ["Hello bright world", "Main voice (echo back)"]
    assert [w.text for w in lines[0].words] == ["Hel", "lo ", "bright ", "world"]
    assert [w.time for w in lines[0].words] == [1.0, 1.2, 1.5, 2.0]
    assert lines[0].end == 2.8
    assert lines[1].time == 3.0
    assert [w.text for w in lines[1].words] == ["Main ", "voice ", "(echo ", "back)"]


def test_line_ttml_and_duration_fallback():
    lines, duration = parse_ttml(LINE_TTML)
    assert [(l.time, l.text, l.words) for l in lines] == [(1.5, "A whole line", None), (5.0, "Next one", None)]
    assert duration == 7.0  # no body dur: last line end


def test_ttml_to_lrc_round_trips_through_the_lrc_parser():
    lrc, _ = ttml_to_lrc(WORD_TTML)
    back = parse_lrc(lrc)
    lines, _ = parse_ttml(WORD_TTML)
    assert [l.text for l in back] == [l.text for l in lines]
    assert [[(round(w.time, 2), w.text) for w in l.words] for l in back] == \
           [[(round(w.time, 2), w.text) for w in l.words] for l in lines]


@pytest.mark.parametrize("doc", [
    "not xml at all",
    "<html><body/></html>",
    '<!DOCTYPE tt [<!ENTITY a "aaaa">]><tt xmlns="http://www.w3.org/ns/ttml">&a;</tt>',
])
def test_bad_ttml_is_rejected(doc):
    with pytest.raises(TTMLError):
        parse_ttml(doc)
