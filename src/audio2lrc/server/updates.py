"""Look for a newer audio2lrc release on GitHub."""

from __future__ import annotations

import re

import requests

from audio2lrc import __version__
from audio2lrc.providers.http import USER_AGENT

_LATEST = "https://api.github.com/repos/Akiro-aki/audio2lrc/releases/latest"


def _numbers(version: str) -> tuple[int, ...] | None:
    m = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", version)
    return tuple(map(int, m.groups())) if m else None


def newer_version() -> str | None:
    """The latest release if it is newer than this one; None if not, or if the check fails."""
    try:
        resp = requests.get(_LATEST, timeout=10, headers={"User-Agent": USER_AGENT})
        resp.raise_for_status()
        tag = resp.json()["tag_name"]
        latest, current = _numbers(tag), _numbers(__version__)
    except (requests.RequestException, ValueError, KeyError, TypeError):
        return None
    return tag.removeprefix("v") if latest and current and latest > current else None
