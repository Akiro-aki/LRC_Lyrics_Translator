"""The known lyrics providers, by settings key, in default priority order."""

from __future__ import annotations

from audio2lrc.providers import LyricsProvider
from audio2lrc.providers.betterlyrics import BetterLyricsProvider
from audio2lrc.providers.kugou import kugou
from audio2lrc.providers.lrclib import lrclib
from audio2lrc.providers.netease import netease
from audio2lrc.providers.qqmusic import qqmusic

# Default order for "auto".  Word-synced sources sit right after LRCLIB so a
# strong line-synced hit can still be beaten by word timing; the CJK-focused
# sources come after.
DEFAULT_ORDER: tuple[str, ...] = ("lrclib", "betterlyrics", "netease", "qqmusic", "kugou")
PROVIDER_KEYS: tuple[str, ...] = DEFAULT_ORDER


def build_providers(*, betterlyrics_api_key: str | None = None) -> dict[str, LyricsProvider]:
    """Provider instances keyed by settings name."""
    return {
        "lrclib": lrclib,
        "betterlyrics": BetterLyricsProvider(api_key=betterlyrics_api_key),
        "netease": netease,
        "qqmusic": qqmusic,
        "kugou": kugou,
    }


def max_sync(provider: LyricsProvider) -> str:
    """The best sync level a provider can return ("word" or "line")."""
    return getattr(provider, "max_sync", "line")
