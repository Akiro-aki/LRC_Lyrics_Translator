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
