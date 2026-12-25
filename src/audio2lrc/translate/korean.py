"""Korean -> Latin letters: Revised Romanization of the standard pronunciation."""

from __future__ import annotations

import re

HANGUL_RE = re.compile(r"[가-힣]+")

# Unicode orders syllables by initial, vowel, final; these follow that order.
_INITIALS = "ㄱㄲㄴㄷㄸㄹㅁㅂㅃㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎ"
_VOWELS = "a ae ya yae eo e yeo ye o wa wae oe yo u wo we wi yu eu ui i".split()
_FINALS = " ㄱㄲㄳㄴㄵㄶㄷㄹㄺㄻㄼㄽㄾㄿㅀㅁㅂㅄㅅㅆㅇㅈㅊㅋㅌㅍㅎ"

_ONSET = dict(zip(_INITIALS, "g kk n d tt r m b pp s ss _ j jj ch k t p h".split())) | {"ㅇ": ""}
_CODA = {
    final: latin
    for latin, finals in {
        "k": "ㄱㄲㅋㄳㄺ", "n": "ㄴㄵㄶ", "t": "ㄷㅅㅆㅈㅊㅌㅎ", "l": "ㄹㄼㄽㄾㅀ",
        "m": "ㅁㄻ", "p": "ㅂㅍㅄㄿ", "ng": "ㅇ", "": " ",
    }.items()
    for final in finals
}
_CLUSTERS = {
    "ㄳ": "ㄱㅅ", "ㄵ": "ㄴㅈ", "ㄶ": "ㄴㅎ", "ㄺ": "ㄹㄱ", "ㄻ": "ㄹㅁ", "ㄼ": "ㄹㅂ",
    "ㄽ": "ㄹㅅ", "ㄾ": "ㄹㅌ", "ㄿ": "ㄹㅍ", "ㅀ": "ㄹㅎ", "ㅄ": "ㅂㅅ",
}
_ASPIRATED = {"ㄱ": "ㅋ", "ㄷ": "ㅌ", "ㅂ": "ㅍ", "ㅈ": "ㅊ"}
_NASAL = {"k": "ng", "t": "n", "p": "m"}


def _join(final: str, initial: str, vowel: str) -> tuple[str, str]:
    """How a final consonant and the next syllable's initial sound together."""
    keep, last = _CLUSTERS.get(final, " " + final)
    if initial == "ㅇ" and final not in " ㅇ":
        if last == "ㅎ":  # silent before a vowel; a consonant before it moves over
            keep, last = " ", keep if keep != " " else "ㅇ"
        elif last in "ㄷㅌ" and vowel in ("i", "yeo"):
            last = "ㅈ" if last == "ㄷ" else "ㅊ"
        return _CODA[keep], _ONSET[last]
    if last == "ㅎ" and initial in _ASPIRATED:
        return _CODA[keep], _ONSET[_ASPIRATED[initial]]
    if last == "ㅎ" and initial == "ㅅ":
        return _CODA[keep], "s"
    if initial == "ㅎ":
        if last == "ㄷ" and vowel in ("i", "yeo"):
            return _CODA[keep], "ch"
        base = last if last in _ASPIRATED else "ㄷ" if _CODA[final] == "t" else None
        if base:
            return _CODA[keep], _ONSET[_ASPIRATED[base]]
    if final == "ㄺ" and initial == "ㄱ":
        return "l", "g"

    coda, onset = _CODA[final], _ONSET[initial]
    if onset == "r" and coda in ("k", "t", "p", "m", "ng"):
        onset = "n"
    if onset in ("n", "m"):
        coda = _NASAL.get(coda, coda)
    if (coda, onset) in (("n", "r"), ("l", "n"), ("l", "r")):
        return "l", "l"
    return coda, onset


def romanize_hangul(word: str) -> str:
    """Romanize a run of Hangul syllables with no spaces in it."""
    codes = [ord(char) - ord("가") for char in word]
    syllables = [
        (_INITIALS[c // 588], _VOWELS[c % 588 // 28], _FINALS[c % 28]) for c in codes
    ]
    out = _ONSET[syllables[0][0]]
    for i, (_, vowel, final) in enumerate(syllables):
        out += vowel
        if i + 1 < len(syllables):
            out += "".join(_join(final, *syllables[i + 1][:2]))
        else:
            out += _CODA[final]
    return out
