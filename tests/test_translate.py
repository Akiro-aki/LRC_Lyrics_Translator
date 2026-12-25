"""Translation tests: batching, fallback, skipping, romanization."""

import json

import pytest

from audio2lrc.models import TranslationError
from audio2lrc.translate.base import translate_batched
from audio2lrc.translate.google import GoogleTranslator
from audio2lrc.translate.libretranslate import LibreTranslateTranslator
from audio2lrc.translate.japanese import spell_kana
from audio2lrc.translate.romanize import romanize_lines

LINES = ["first line", "[Chorus]", "", "second line"]


class FakeTranslator:
    def __init__(self, batch_result, detected="ja", single_result=None):
        self.batch_result = batch_result
        self.detected = detected
        self.single_result = single_result
        self.calls = []

    def translate(self, lines, source_lang, target_lang):
        self.calls.append(list(lines))
        if len(lines) == 1 and self.single_result is not None:
            return list(self.single_result), self.detected
        if self.batch_result is None:
            raise TranslationError("boom")
        return list(self.batch_result), self.detected


def test_batch_translate_all_lines():
    t = FakeTranslator(["uno", "dos", "tres", "cuatro"])
    result, detected = translate_batched(t, LINES, None, "es")
    assert result == ["uno", "dos", "tres", "cuatro"]
    assert detected == "ja"
    assert len(t.calls) == 1


def test_skipped_lines_pass_through_unchanged():
    t = FakeTranslator(["uno", "dos"])
    result, _ = translate_batched(t, LINES, None, "es", skip_indices={1, 2})
    assert result == ["uno", "[Chorus]", "", "dos"]
    assert t.calls == [["first line", "second line"]]


def test_count_mismatch_triggers_per_line_fallback():
    t = FakeTranslator(["too"], single_result=["uno"])  # batch: 1 result for 2 lines
    result, _ = translate_batched(t, LINES, None, "es", skip_indices={1, 2})
    assert result == ["uno", "[Chorus]", "", "uno"]
    assert len(t.calls) > 1


def test_backend_total_failure_raises():
    t = FakeTranslator(None)
    with pytest.raises(TranslationError):
        translate_batched(t, LINES, None, "es")


def test_partial_failure_keeps_originals_for_failed_lines():
    class PartialFake:
        calls = 0

        def translate(self, lines, source_lang, target_lang):
            PartialFake.calls += 1
            if PartialFake.calls == 1:
                raise TranslationError("boom")
            if PartialFake.calls == 2:
                return ["uno"], "ja"
            raise TranslationError("boom")

    result, detected = translate_batched(PartialFake(), LINES, None, "es")
    assert result == ["uno", "[Chorus]", "", "second line"]
    assert detected == "ja"


def test_all_lines_skipped_no_call():
    t = FakeTranslator([])
    result, _ = translate_batched(t, ["[Chorus]", "[Instrumental]"], None, "es",
                                  skip_indices={0, 1})
    assert result == ["[Chorus]", "[Instrumental]"]
    assert t.calls == []


class FakePost:
    def __init__(self, json_data):
        self._json = json_data
        self.kwargs = None

    def __call__(self, url, **kwargs):
        self.kwargs = kwargs
        return self

    def raise_for_status(self):
        pass

    def json(self):
        return self._json


def test_google_response_parsing(monkeypatch):
    fake = FakePost(
        [
            [["hola", "hi", None, None], "\n", ["mundo", "world", None, None]],
            None,
            [["es"]],
        ]
    )
    monkeypatch.setattr("audio2lrc.translate.google.requests.post", fake)
    t = GoogleTranslator()
    result, detected = t.translate(["hi", "world"], None, "es")
    assert result == ["hola", "mundo"]
    assert detected == "es"
    assert fake.kwargs["params"]["sl"] == "auto"
    assert fake.kwargs["params"]["tl"] == "es"


def test_google_failure_raises(monkeypatch):
    class Boom:
        def raise_for_status(self):
            raise RuntimeError("network down")

    def bad_post(url, **kwargs):
        return Boom()

    monkeypatch.setattr("audio2lrc.translate.google.requests.post", bad_post)
    with pytest.raises(TranslationError):
        GoogleTranslator().translate(["hi"], None, "es")


def test_libretranslate_response_parsing(monkeypatch):
    fake = FakePost(
        {"translatedText": "bonjour\nmonde", "detectedLanguage": {"language": "fr"}}
    )
    monkeypatch.setattr("audio2lrc.translate.libretranslate.requests.post", fake)
    t = LibreTranslateTranslator(url="http://localhost:5000")
    result, detected = t.translate(["hello", "world"], None, "fr")
    assert result == ["bonjour", "monde"]
    assert detected == "fr"
    assert fake.kwargs["json"]["target"] == "fr"


def test_openai_requires_key(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    from audio2lrc.translate.openai_backend import OpenAITranslator

    with pytest.raises(TranslationError):
        OpenAITranslator(api_key="")


def _gemini_ok(lines, detected="ja", total_tokens=50):
    text = json.dumps({"lines": lines, "detected_source": detected})
    return {
        "candidates": [{"content": {"parts": [{"text": text}]}}],
        "usageMetadata": {"totalTokenCount": total_tokens},
    }


class FakeGeminiResponse:
    def __init__(self, status=200, payload=None, headers=None):
        self.status_code = status
        self._payload = payload or {}
        self.headers = headers or {}

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def json(self):
        return self._payload


def test_gemini_requires_key(monkeypatch):
    from audio2lrc.translate.gemini import GeminiTranslator

    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    with pytest.raises(TranslationError):
        GeminiTranslator(api_key="")


def test_gemini_response_parsing(monkeypatch):
    from audio2lrc.translate.gemini import GeminiTranslator

    calls = []

    def fake_post(url, headers=None, json=None, timeout=None):
        calls.append({"url": url, "headers": headers})
        return FakeGeminiResponse(payload=_gemini_ok(["hola", "mundo"], detected="es"))

    monkeypatch.setattr("audio2lrc.translate.gemini.requests.post", fake_post)
    t = GeminiTranslator(api_key="k", tpm=100000)
    result, detected = t.translate(["hi", "world"], None, "es")
    assert result == ["hola", "mundo"]
    assert detected == "es"
    assert calls[0]["url"].endswith("/models/gemini-flash-lite-latest:generateContent")
    assert calls[0]["headers"]["x-goog-api-key"] == "k"


def test_gemini_parses_fenced_json(monkeypatch):
    from audio2lrc.translate.gemini import GeminiTranslator

    fenced = '```json\n{"lines": ["bonjour"], "detected_source": null}\n```'
    payload = {"candidates": [{"content": {"parts": [{"text": fenced}]}}]}

    monkeypatch.setattr(
        "audio2lrc.translate.gemini.requests.post",
        lambda *a, **k: FakeGeminiResponse(payload=payload),
    )
    result, detected = GeminiTranslator(api_key="k").translate(["hello"], None, "fr")
    assert result == ["bonjour"]
    assert detected is None


@pytest.mark.parametrize("given", [
    "Gemini 3.5 Flash Lite", "  models/gemini-3.5-flash-lite ", "gemini-3.5-flash-lite",
])
def test_gemini_accepts_display_names(monkeypatch, given):
    from audio2lrc.translate.gemini import GeminiTranslator

    urls: list[str] = []

    def fake_post(url, **k):
        urls.append(url)
        return FakeGeminiResponse(payload=_gemini_ok(["hola"]))

    monkeypatch.setattr("audio2lrc.translate.gemini.requests.post", fake_post)
    GeminiTranslator(api_key="k", model=given).translate(["hi"], None, "es")
    assert urls[0].endswith("/models/gemini-3.5-flash-lite:generateContent")


def test_gemini_bad_request_shows_api_message(monkeypatch):
    from audio2lrc.translate.gemini import GeminiTranslator

    calls: list[int] = []

    def fake_post(*a, **k):
        calls.append(1)
        return FakeGeminiResponse(status=400, payload={"error": {"message": "API key not valid."}})

    monkeypatch.setattr("audio2lrc.translate.gemini.requests.post", fake_post)
    with pytest.raises(TranslationError, match="API key not valid"):
        GeminiTranslator(api_key="k").translate(["hi"], None, "es")
    assert len(calls) == 1


def test_gemini_count_mismatch_raises(monkeypatch):
    from audio2lrc.translate.gemini import GeminiTranslator

    monkeypatch.setattr(
        "audio2lrc.translate.gemini.requests.post",
        lambda *a, **k: FakeGeminiResponse(payload=_gemini_ok(["only-one"])),
    )
    with pytest.raises(TranslationError):
        GeminiTranslator(api_key="k").translate(["a", "b"], None, "es")


def test_gemini_throttles_within_tpm(monkeypatch):
    from audio2lrc.translate import gemini as gemini_mod

    clock = {"now": 0.0}
    sleeps: list[float] = []
    monkeypatch.setattr(gemini_mod, "_monotonic", lambda: clock["now"])
    monkeypatch.setattr(gemini_mod, "_sleep", lambda s: sleeps.append(s) or clock.__setitem__("now", clock["now"] + s))
    monkeypatch.setattr(
        gemini_mod.requests,
        "post",
        lambda *a, **k: FakeGeminiResponse(payload=_gemini_ok(["x"], total_tokens=80)),
    )

    t = gemini_mod.GeminiTranslator(api_key="k", tpm=150)
    t.translate(["hello"], None, "es")
    assert sleeps == []  # first call fits in the empty window
    t.translate(["hello"], None, "es")
    assert sleeps and sleeps[-1] > 0  # second call must wait for window room


def test_gemini_throttles_within_rpm(monkeypatch):
    from audio2lrc.translate import gemini as gemini_mod

    clock = {"now": 0.0}
    sleeps: list[float] = []
    monkeypatch.setattr(gemini_mod, "_monotonic", lambda: clock["now"])
    monkeypatch.setattr(gemini_mod, "_sleep", lambda s: sleeps.append(s) or clock.__setitem__("now", clock["now"] + s))
    monkeypatch.setattr(
        gemini_mod.requests,
        "post",
        lambda *a, **k: FakeGeminiResponse(payload=_gemini_ok(["x"])),
    )

    t = gemini_mod.GeminiTranslator(api_key="k", tpm=100000, rpm=2)
    t.translate(["hello"], None, "es")
    t.translate(["hello"], None, "es")
    assert sleeps == []  # two requests fit inside rpm=2
    t.translate(["hello"], None, "es")
    assert sleeps and sleeps[-1] > 0  # third request must wait for RPM window room


def test_gemini_404_fails_fast_with_hint(monkeypatch):
    from audio2lrc.translate import gemini as gemini_mod

    calls = []
    monkeypatch.setattr(
        gemini_mod.requests,
        "post",
        lambda *a, **k: (calls.append(1), FakeGeminiResponse(status=404))[1],
    )
    sleeps: list[float] = []
    monkeypatch.setattr(gemini_mod, "_sleep", lambda s: sleeps.append(s))

    t = gemini_mod.GeminiTranslator(api_key="k")
    with pytest.raises(TranslationError) as excinfo:
        t.translate(["hi"], None, "es")
    assert "GEMINI_MODEL" in str(excinfo.value)
    assert len(calls) == 1 and sleeps == []


def test_gemini_404_live_translate_hint(monkeypatch):
    from audio2lrc.translate import gemini as gemini_mod

    monkeypatch.setattr(
        gemini_mod.requests,
        "post",
        lambda *a, **k: FakeGeminiResponse(status=404),
    )
    t = gemini_mod.GeminiTranslator(
        api_key="k", model="gemini-3.5-live-translate-preview"
    )
    with pytest.raises(TranslationError) as excinfo:
        t.translate(["hi"], None, "es")
    assert "audio only" in str(excinfo.value)


def test_gemini_retries_on_429(monkeypatch):
    from audio2lrc.translate import gemini as gemini_mod

    responses = [
        FakeGeminiResponse(status=429, headers={"Retry-After": "0.01"}),
        FakeGeminiResponse(payload=_gemini_ok(["hola"], detected="es")),
    ]
    seen = []

    def fake_post(*a, **k):
        seen.append(1)
        return responses.pop(0)

    sleeps: list[float] = []
    monkeypatch.setattr(gemini_mod, "_sleep", lambda s: sleeps.append(s))
    monkeypatch.setattr(gemini_mod.requests, "post", fake_post)

    result, detected = gemini_mod.GeminiTranslator(api_key="k").translate(
        ["hi"], None, "es"
    )
    assert result == ["hola"]
    assert detected == "es"
    assert len(seen) == 2 and len(sleeps) == 1


def test_build_output_lines_skips_identical_translations(monkeypatch):
    from audio2lrc.core import build_output_lines
    from audio2lrc.models import LyricLine

    lines = [LyricLine(12.34, "same text"), LyricLine(25.0, "hello")]
    monkeypatch.setattr(
        "audio2lrc.core.translate_batched",
        lambda *a, **k: (["same text", "hola"], "ja"),
    )
    out, detected, note, romanized = build_output_lines(
        lines, translate=True, romanize=False,
        source_lang=None, target_lang="es",
    )
    assert [l.text for l in out] == ["same text", "hello", "hola"]
    assert detected == "ja"
    assert not romanized


def test_romanize_passthrough_non_cjk():
    assert romanize_lines(["hello", "world"]) == ["hello", "world"]


def test_romanize_chinese():
    out = romanize_lines(["你好，世界"])
    assert out[0] and out[0] != "你好，世界"
    assert any(ch in "abcdefghijklmnopqrstuvwxyz" for ch in out[0].lower())


def test_romanize_japanese_puts_spaces_between_words():
    assert romanize_lines(["二人だけの空"]) == ["futari dake no sora"]


def test_romanize_japanese_keeps_punctuation_attached():
    out = romanize_lines(["「さよなら」だけだった", "ずっと…ねぇ!", "I love you なんて 言えない"])
    assert out == ["(sayonara) dake datta", "zutto… nee!", "I love you nante ienai"]


@pytest.mark.parametrize("japanese, expected", [
    ("君は僕の光", "kimi wa boku no hikari"),
    ("私は今日も歌っている", "watashi wa kyou mo utatte iru"),
    ("明日へ走り出す", "ashita e hashiridasu"),
    ("夢を見ていた", "yume o mite ita"),
    ("愛してるって言って", "aishiteru tte itte"),
    ("何も怖くない", "nani mo kowakunai"),
    ("世界中の誰よりも", "sekaijuu no dare yori mo"),
    ("電車に揺られながら", "densha ni yurarenagara"),
    ("コーヒーとチョコレート", "koohii to chokoreeto"),
])
def test_romanize_japanese(japanese, expected):
    assert romanize_lines([japanese]) == [expected]


@pytest.mark.parametrize("kana, expected", [
    ("シャツ", "shatsu"), ("きゃりー", "kyarii"), ("まっちゃ", "matcha"), ("ファイト", "faito"),
    ("ティー", "tii"), ("チェック", "chekku"), ("ウィンク", "winku"), ("ヴァイオリン", "vaiorin"),
    ("ツァー", "tsaa"), ("あっ", "a"), ("ー", ""),
])
def test_spell_kana(kana, expected):
    assert spell_kana(kana) == expected


def test_romanize_kanji_only_line_in_japanese_song_is_not_pinyin():
    assert romanize_lines(["夜に駆ける", "東京"])[1] == "toukyou"


def test_romanize_chinese_song_with_one_japanese_line_stays_pinyin():
    out = romanize_lines(["你好", "世界", "さよなら", "東京"])
    assert out == ["ni hao", "shi jie", "sayonara", "dong jing"]


def test_romanize_middle_dot_is_not_japanese():
    assert romanize_lines(["你・好"])[0].startswith("ni")


@pytest.mark.parametrize("korean, expected", [
    ("사랑해요", "saranghaeyo"),
    ("옷이", "osi"), ("밖에", "bakke"), ("없어", "eopseo"), ("앉아", "anja"),  # final moves on
    ("영원히", "yeongwonhi"), ("강아지", "gangaji"),
    ("같이", "gachi"), ("해돋이", "haedoji"), ("붙여", "buchyeo"), ("닫혀", "dachyeo"),
    ("좋아해", "joahae"), ("괜찮아", "gwaenchana"), ("싫어", "sireo"),  # silent h
    ("좋고", "joko"), ("그렇지", "geureochi"), ("많다", "manta"), ("좋소", "joso"),
    ("못해", "motae"), ("잡혀", "japyeo"), ("어떻게", "eotteoke"),
    ("입니다", "imnida"), ("있는", "inneun"), ("없는", "eomneun"), ("한국말", "hangungmal"),
    ("놓는", "nonneun"), ("많네", "manne"),
    ("신라", "silla"), ("설날", "seollal"), ("종로", "jongno"), ("독립", "dongnip"),
    ("왕십리", "wangsimni"), ("몰라", "molla"),
    ("값", "gap"), ("닭", "dak"), ("삶", "sam"), ("여덟", "yeodeol"), ("읽고", "ilgo"), ("꽃", "kkot"),
    ("밤하늘의 별", "bamhaneurui byeol"),
    ("Oh my 너를, baby!", "Oh my neoreul, baby!"),
    ("ㅋㅋ", "ㅋㅋ"),
])
def test_romanize_korean(korean, expected):
    assert romanize_lines([korean]) == [expected]


def test_romanize_korean_and_japanese_in_one_song():
    assert romanize_lines(["사랑해", "夜に", "東京"]) == ["saranghae", "yoru ni", "toukyou"]
