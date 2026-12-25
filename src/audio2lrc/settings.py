"""Application settings shared by the CLI, TUI and (later) the server.

Values are layered, later layers winning:

1. built-in defaults
2. a TOML config file (``$A2LRC_CONFIG`` or ``<user config dir>/audio2lrc/config.toml``)
3. environment variables (including a ``.env`` file loaded by :func:`load_dotenv`)
4. explicit overrides passed to :meth:`Settings.load` (CLI flags, UI input)
"""

from __future__ import annotations

import os
import sys
from typing import Any, Literal

from platformdirs import user_config_dir
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from audio2lrc.providers.registry import DEFAULT_ORDER, PROVIDER_KEYS

if sys.version_info >= (3, 11):
    import tomllib
else:  # pragma: no cover - exercised on 3.10 only
    import tomli as tomllib

APP_NAME = "audio2lrc"

TranslatorBackend = Literal["google", "libretranslate", "openai", "gemini"]

# Settings field -> environment variable.  Kept explicit so existing .env files
# keep working unchanged.
ENV_VARS: dict[str, str] = {
    "lyrics_provider": "LYRICS_PROVIDER",
    "providers": "LYRICS_PROVIDERS",
    "provider_timeout": "LYRICS_PROVIDER_TIMEOUT",
    "provider_concurrency": "LYRICS_PROVIDER_CONCURRENCY",
    "betterlyrics_api_key": "BETTERLYRICS_API_KEY",
    "word_timing": "LRC_WORD_TIMING",
    "min_confidence": "LYRICS_MIN_CONFIDENCE",
    "cache_dir": "CACHE_DIR",
    "translator_backend": "TRANSLATOR_BACKEND",
    "libretranslate_url": "LIBRETRANSLATE_URL",
    "libretranslate_api_key": "LIBRETRANSLATE_API_KEY",
    "openai_api_key": "OPENAI_API_KEY",
    "openai_base_url": "OPENAI_BASE_URL",
    "openai_model": "OPENAI_MODEL",
    "gemini_api_key": "GEMINI_API_KEY",
    "gemini_model": "GEMINI_MODEL",
    "gemini_base_url": "GEMINI_BASE_URL",
    "gemini_tpm": "GEMINI_TPM",
    "gemini_rpm": "GEMINI_RPM",
    "theme": "A2LRC_THEME",
}


class SettingsError(ValueError):
    """Raised when the config file or environment holds an invalid value."""


class Settings(BaseModel):
    model_config = ConfigDict(extra="ignore", validate_assignment=True)

    # Lyrics lookup
    lyrics_provider: str = "lrclib"  # one provider key, or "auto"
    providers: list[str] = Field(default_factory=lambda: list(DEFAULT_ORDER))  # "auto" order
    provider_timeout: float = Field(default=20.0, gt=0)
    provider_concurrency: int = Field(default=3, ge=1, le=16)
    betterlyrics_api_key: str | None = None
    min_confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    cache_dir: str | None = None

    # Output
    word_timing: bool = False  # write Enhanced LRC word tags when available

    # Translation
    translator_backend: TranslatorBackend = "google"
    libretranslate_url: str | None = None
    libretranslate_api_key: str | None = None
    openai_api_key: str | None = None
    openai_base_url: str | None = None
    openai_model: str | None = None
    gemini_api_key: str | None = None
    gemini_model: str | None = None
    gemini_base_url: str | None = None
    gemini_tpm: int | None = None
    gemini_rpm: int | None = None

    # TUI
    theme: str | None = None

    # Desktop app
    check_updates: bool = True  # ask GitHub for the latest release at start

    @field_validator("lyrics_provider", "translator_backend", mode="before")
    @classmethod
    def _lower(cls, value: Any) -> Any:
        return value.strip().lower() if isinstance(value, str) else value

    @field_validator("*", mode="before")
    @classmethod
    def _blank_is_unset(cls, value: Any) -> Any:
        # An empty env var (``OPENAI_API_KEY=``) means "not set".
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("providers", mode="before")
    @classmethod
    def _split_providers(cls, value: Any) -> Any:
        if isinstance(value, str):
            value = [p for p in value.replace(" ", ",").split(",") if p]
        if isinstance(value, (list, tuple)):
            return [str(p).strip().lower() for p in value]
        return value

    @field_validator("providers")
    @classmethod
    def _known_providers(cls, value: list[str]) -> list[str]:
        unknown = [p for p in value if p not in PROVIDER_KEYS]
        if unknown:
            raise ValueError(
                f"unknown provider {unknown[0]!r} (known: {', '.join(PROVIDER_KEYS)})"
            )
        if not value:
            raise ValueError("at least one provider is needed")
        return list(dict.fromkeys(value))  # drop repeats, keep order

    @field_validator("lyrics_provider")
    @classmethod
    def _known_provider(cls, value: str) -> str:
        if value != "auto" and value not in PROVIDER_KEYS:
            raise ValueError(f"unknown provider {value!r} (known: auto, {', '.join(PROVIDER_KEYS)})")
        return value

    @field_validator("cache_dir")
    @classmethod
    def _expand(cls, value: str | None) -> str | None:
        return os.path.expanduser(value) if value else value

    @classmethod
    def load(
        cls,
        overrides: dict[str, Any] | None = None,
        *,
        config_path: str | None = None,
        env: dict[str, str] | None = None,
    ) -> "Settings":
        env = os.environ if env is None else env
        data: dict[str, Any] = {}
        data.update(read_config_file(config_path or env.get("A2LRC_CONFIG") or default_config_path()))
        for field, var in ENV_VARS.items():
            if env.get(var, "").strip():
                data[field] = env[var]
        data.update({k: v for k, v in (overrides or {}).items() if v is not None})
        # Empty values mean "use the default".
        data = {k: v for k, v in data.items() if not (isinstance(v, str) and not v.strip())}
        try:
            return cls(**data)
        except ValidationError as exc:
            raise SettingsError(_describe(exc)) from None


def default_config_path() -> str:
    return os.path.join(user_config_dir(APP_NAME, appauthor=False), "config.toml")


def read_config_file(path: str) -> dict[str, Any]:
    """Read a TOML config file; a missing file is an empty config."""
    try:
        with open(path, "rb") as fh:
            data = tomllib.load(fh)
    except FileNotFoundError:
        return {}
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise SettingsError(f"cannot read config file {path}: {exc}") from None
    return {k.replace("-", "_"): v for k, v in data.items()}


def load_dotenv(paths: tuple[str, ...] | None = None) -> None:
    """Load ``KEY=value`` lines into ``os.environ`` without overriding it."""
    for path in paths or (".env", os.path.expanduser("~/.env")):
        try:
            with open(path, encoding="utf-8") as fh:
                for raw in fh:
                    line = raw.strip()
                    if not line or line.startswith("#") or "=" not in line:
                        continue
                    key, _, value = line.partition("=")
                    key, value = key.strip(), value.strip().strip("\"'")
                    os.environ.setdefault(key, value)
        except OSError:
            continue


def _describe(exc: ValidationError) -> str:
    parts = []
    for err in exc.errors():
        field = ".".join(str(p) for p in err["loc"])
        source = ENV_VARS.get(field)
        name = f"{field} ({source})" if source else field
        parts.append(f"invalid setting {name}: {err['msg']}")
    return "; ".join(parts)


def _toml_value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return repr(value)
    if isinstance(value, (list, tuple)):
        return "[" + ", ".join(_toml_value(v) for v in value) + "]"
    text = str(value)
    escaped = text.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
    return f'"{escaped}"'


def save_config(settings: Settings, path: str | None = None) -> str:
    """Write the settings that differ from the defaults to a TOML config file.

    The file is written atomically and readable only by its owner, because
    it can hold API keys.  Returns the path written.
    """
    path = path or os.environ.get("A2LRC_CONFIG") or default_config_path()
    defaults = Settings()
    lines = ["# audio2lrc settings (written by the app; safe to edit)"]
    for name in Settings.model_fields:
        value = getattr(settings, name)
        if value is None or value == getattr(defaults, name):
            continue
        lines.append(f"{name} = {_toml_value(value)}")
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    os.replace(tmp, path)
    return path
