"""Settings layering: defaults < config file < env < overrides."""

import pytest

from audio2lrc.settings import Settings, SettingsError


def _load(tmp_path, toml="", env=None, overrides=None):
    cfg = tmp_path / "config.toml"
    cfg.write_text(toml, encoding="utf-8")
    return Settings.load(overrides, config_path=str(cfg), env=env or {})


def test_defaults(tmp_path):
    s = _load(tmp_path)
    assert s.lyrics_provider == "lrclib"
    assert s.translator_backend == "google"
    assert s.min_confidence is None


def test_config_file_then_env_then_overrides(tmp_path):
    toml = 'lyrics-provider = "netease"\ntranslator_backend = "openai"\nmin_confidence = 0.7\n'
    s = _load(tmp_path, toml)
    assert (s.lyrics_provider, s.translator_backend, s.min_confidence) == ("netease", "openai", 0.7)

    s = _load(tmp_path, toml, env={"LYRICS_PROVIDER": "QQMusic"})
    assert s.lyrics_provider == "qqmusic"
    assert s.translator_backend == "openai"

    s = _load(tmp_path, toml, env={"LYRICS_PROVIDER": "qqmusic"},
              overrides={"lyrics_provider": "auto", "min_confidence": None})
    assert s.lyrics_provider == "auto"
    assert s.min_confidence == 0.7  # None override keeps the lower layer


def test_blank_env_means_unset(tmp_path):
    s = _load(tmp_path, env={"OPENAI_API_KEY": "", "TRANSLATOR_BACKEND": " "})
    assert s.openai_api_key is None
    assert s.translator_backend == "google"


def test_cache_dir_expands_user(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    s = _load(tmp_path, env={"CACHE_DIR": "~/lyrics-cache"})
    assert s.cache_dir == str(tmp_path / "lyrics-cache")


@pytest.mark.parametrize("env", [
    {"LYRICS_MIN_CONFIDENCE": "1.5"},
    {"LYRICS_MIN_CONFIDENCE": "high"},
    {"TRANSLATOR_BACKEND": "babelfish"},
])
def test_invalid_values_name_the_variable(tmp_path, env):
    with pytest.raises(SettingsError) as exc:
        _load(tmp_path, env=env)
    assert next(iter(env)) in str(exc.value)


def test_broken_config_file(tmp_path):
    with pytest.raises(SettingsError):
        _load(tmp_path, "this is = = not toml")


def test_missing_config_file_is_empty(tmp_path):
    s = Settings.load(config_path=str(tmp_path / "nope.toml"), env={})
    assert s.lyrics_provider == "lrclib"


def test_provider_order_from_env(tmp_path):
    s = _load(tmp_path, env={"LYRICS_PROVIDERS": "KuGou, betterlyrics,kugou lrclib"})
    assert s.providers == ["kugou", "betterlyrics", "lrclib"]  # repeats dropped


def test_provider_defaults_include_new_sources(tmp_path):
    s = _load(tmp_path)
    assert s.providers == ["lrclib", "betterlyrics", "netease", "qqmusic", "kugou"]
    assert (s.provider_timeout, s.provider_concurrency, s.word_timing) == (20.0, 3, False)


def test_word_timing_and_key_from_env(tmp_path):
    s = _load(tmp_path, env={"LRC_WORD_TIMING": "true", "BETTERLYRICS_API_KEY": "k"})
    assert s.word_timing is True and s.betterlyrics_api_key == "k"


@pytest.mark.parametrize("env,var", [
    ({"LYRICS_PROVIDERS": "lrclib,megalobiz"}, "LYRICS_PROVIDERS"),
    ({"LYRICS_PROVIDER": "nope"}, "LYRICS_PROVIDER"),
    ({"LYRICS_PROVIDER_CONCURRENCY": "0"}, "LYRICS_PROVIDER_CONCURRENCY"),
    ({"LYRICS_PROVIDER_TIMEOUT": "-1"}, "LYRICS_PROVIDER_TIMEOUT"),
])
def test_invalid_provider_settings(tmp_path, env, var):
    with pytest.raises(SettingsError, match=var):
        _load(tmp_path, env=env)


def test_save_config_round_trip(tmp_path):
    from audio2lrc.settings import save_config

    path = tmp_path / "sub" / "config.toml"
    s = Settings(lyrics_provider="auto", providers=["kugou", "lrclib"], min_confidence=0.7,
                 gemini_api_key='k"ey\\x', word_timing=True)
    save_config(s, str(path))
    text = path.read_text()
    assert "translator_backend" not in text  # defaults are left out
    assert oct(path.stat().st_mode & 0o777) == "0o600"
    loaded = Settings.load(config_path=str(path), env={})
    assert loaded == s
