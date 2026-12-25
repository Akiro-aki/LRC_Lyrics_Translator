"""Japanese -> romaji: SudachiPy finds the words and readings, a table spells them."""

from __future__ import annotations

import re
from functools import lru_cache
from typing import Any

_JA_RE = re.compile(r"[\u3005\u3040-\u30fa\u30fc-\u30ff\u3400-\u4dbf\u4e00-\u9fff]")

_KANA = dict(zip(
    "アイウエオカキクケコサシスセソタチツテトナニヌネノハヒフヘホマミムメモヤユヨラリルレロワヰヱヲン"
    "ガギグゲゴザジズゼゾダヂヅデドバビブベボパピプペポヴァィゥェォャュョヮヵヶ",
    "a i u e o ka ki ku ke ko sa shi su se so ta chi tsu te to na ni nu ne no ha hi fu he ho "
    "ma mi mu me mo ya yu yo ra ri ru re ro wa i e o n "
    "ga gi gu ge go za ji zu ze zo da ji zu de do ba bi bu be bo pa pi pu pe po vu "
    "a i u e o ya yu yo wa ka ke".split()))
_SMALL = "ァィゥェォャュョヮ"
_PUNCTUATION = str.maketrans("「」『』（）【】、。！？・　", "()()()[],.!?  ")

# The dictionary's first reading is formal or rare; these are the ones people sing.
_READINGS = {"私": "ワタシ", "明日": "アシタ", "一度": "イチド", "風": "カゼ"}
_PARTICLES = {"は": "ワ", "へ": "エ", "を": "オ"}
_INFLECTED = ("動詞", "形容詞", "助動詞", "接尾辞")
_SEPARATE = ("だろう", "だろ", "でしょう", "でしょ", "です", "らしい", "みたい", "よう")


@lru_cache(maxsize=1)
def _dictionary() -> Any:
    from sudachipy import Dictionary

    return Dictionary(dict="small")


def spell_kana(text: str) -> str:
    """Hepburn romaji for kana; long vowels are written out (toukyou, koohii)."""
    out = ""
    double = False
    for ch in text:
        if "ぁ" <= ch <= "ゖ":
            ch = chr(ord(ch) + 0x60)
        if ch == "ッ":
            double = True
            continue
        if ch == "ー":
            out += out[-1:] if out[-1:] in tuple("aiueo") else ""
            continue
        roman = _KANA.get(ch, ch)
        if ch in _SMALL and out[-1:] in tuple("iueo"):
            if ch in "ャュョ" and out.endswith(("shi", "chi", "ji")):
                out, roman = out[:-1], roman[1:]  # しゃ sha
            elif ch in "ャュョ" and out.endswith("i"):
                out = out[:-1]  # きゃ kya
            elif ch in "ァィゥェォ" and out.endswith(("fu", "vu", "tsu", "shi", "chi", "ji", "te", "de")):
                out = out[:-1]  # ファ fa, ティ ti
            elif ch in "ィェォ" and out.endswith("u") and out[-2:-1] in ("", " "):
                out, roman = out[:-1], "w" + roman  # ウィ wi
        if double and roman[:1].isalpha() and roman[0] not in "aiueon":
            out += "t" if roman.startswith("ch") else roman[0]
        double = False
        out += roman
    return out


def _words(text: str) -> list[str]:
    """Kana reading of each word, with verb endings joined to their verb."""
    words: list[str] = []
    before = form = ""  # part of speech and inflection of the previous token
    tokens = list(_dictionary().tokenizer().tokenize(text))
    for token, after in zip(tokens, [*(t.surface() for t in tokens[1:]), ""]):
        surface, (pos, kind) = token.surface(), token.part_of_speech()[:2]
        if not _JA_RE.search(surface) or pos.endswith("記号"):
            reading = surface
        elif pos == "助詞" and surface in _PARTICLES:
            reading = _PARTICLES[surface]
        elif surface == "何" and after in ("も", "が", "を", "か"):
            reading = "ナニ"
        elif surface == "中" and pos == "接尾辞":
            reading = "ジュウ"  # 世界中, 一日中
        elif re.fullmatch(r"[ぁ-ゖァ-ヺー]+", surface):
            reading = surface
        else:
            reading = _READINGS.get(surface) or token.reading_form() or surface
        ending = before in _INFLECTED and (
            pos == "助動詞" and surface not in _SEPARATE
            or kind == "接続助詞" and surface in ("て", "で", "ば", "ちゃ", "じゃ", "たり", "だり", "ながら")
            or surface.startswith("な") and before == "形容詞" and token.dictionary_form() == "ない"
            or pos == "動詞" == before and form.startswith("連用形")  # 走り出す
        )
        if words and (ending or pos == "接尾辞" or words[-1].endswith(("ッ", "っ"))
                      or surface.startswith(tuple("ぁぃぅぇぉゃゅょァィゥェォャュョー"))):
            words[-1] += reading
        else:
            words.append(reading)
        before, form = pos, token.part_of_speech()[5]
    return words


def romanize_japanese(text: str) -> str:
    """Romaji with spaces between words; text in other scripts stays as it is."""
    words = _words(text.translate(_PUNCTUATION))
    text = " ".join(" ".join(spell_kana(word) for word in words).split())
    return re.sub(r"(?<=[(\[]) | (?=[)\],.!?…])", "", text)
