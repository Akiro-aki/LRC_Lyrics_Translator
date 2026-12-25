"""Romanization pass (Japanese -> romaji, Chinese -> pinyin, Korean -> Latin).

Dependencies are imported lazily so the app works without them unless
--romanize is actually used on a CJK track.
"""

from __future__ import annotations

import re

from audio2lrc.models import TranslationError
from audio2lrc.translate.korean import HANGUL_RE, romanize_hangul

_CJK_RE = re.compile(r"[\u3000-\u30ff\u4e00-\u9fff\u3400-\u4dbf]")
# Hiragana + katakana, without the middle dot (U+30FB), which Chinese text also uses.
_HIRA_KATA_RE = re.compile(r"[\u3040-\u30fa\u30fc-\u30ff]")


def _load_ja() -> object:
    try:
        import pykakasi

        return pykakasi.kakasi()
    except ImportError as exc:
        raise TranslationError(
            "pykakasi is required for Japanese romanization; run: uv add pykakasi"
        ) from exc


def _load_zh() -> object:
    try:
        from pypinyin import lazy_pinyin

        return lazy_pinyin
    except ImportError as exc:
        raise TranslationError(
            "pypinyin is required for Chinese romanization; run: uv add pypinyin"
        ) from exc


def _romanize_ja(text: str, kakasi: object) -> str:
    parts: list[str] = []
    for item in kakasi.convert(text):
        parts.append(item["hepburn"] or item["kunrei"] or item["orig"])
    text = " ".join(" ".join(parts).split())
    return re.sub(r"(?<=[(\[]) | (?=[)\],.!?…])", "", text)


def _romanize_zh(text: str, lazy_pinyin: object) -> str:
    return " ".join(lazy_pinyin(text, errors=lambda s: s))


def romanize_lines(lines: list[str]) -> list[str]:
    """Romanize CJK and Korean text; other lines pass through unchanged.

    Japanese is romanized with pykakasi, Chinese with pypinyin. A line with only
    kanji could be either, so it follows the song: Japanese when at least half
    of the CJK lines contain kana.
    """
    cjk = [line for line in lines if _CJK_RE.search(line)]
    song_is_ja = 2 * sum(bool(_HIRA_KATA_RE.search(line)) for line in cjk) >= len(cjk)
    ja = zh = None
    out: list[str] = []
    for line in lines:
        line = HANGUL_RE.sub(lambda m: romanize_hangul(m[0]), line)
        if not _CJK_RE.search(line):
            out.append(line)
            continue
        if song_is_ja or _HIRA_KATA_RE.search(line):
            ja = ja if ja is not None else _load_ja()
            out.append(_romanize_ja(line, ja))
        else:
            zh = zh if zh is not None else _load_zh()
            out.append(_romanize_zh(line, zh))
    return out
