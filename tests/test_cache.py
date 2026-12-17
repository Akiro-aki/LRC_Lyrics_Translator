"""Provider cache: settings fingerprints, expiry, clearing."""

import json
import time

from audio2lrc.models import TrackMetadata
from audio2lrc.providers.cache import cache_path, cached_lookup, clear_cache

META = TrackMetadata(title="T", artist="A")


def test_variant_changes_the_key(tmp_path):
    a = cache_path(str(tmp_path), "p", META)
    b = cache_path(str(tmp_path), "p", META, "https://other.example")
    assert a != b and a == cache_path(str(tmp_path), "p", META)


def test_expired_entry_is_recomputed(tmp_path):
    path = cache_path(str(tmp_path), "p", META)
    calls = []

    def compute():
        calls.append(1)
        return {"rejected": "miss", "expires": time.time() - 1}

    cached_lookup(path, 0.6, compute, "p")
    cached_lookup(path, 0.6, compute, "p")
    assert len(calls) == 2

    with open(path, "w") as fh:
        json.dump({"rejected": "miss", "expires": time.time() + 60, "min_confidence": 0.6}, fh)
    cached_lookup(path, 0.6, compute, "p")
    assert len(calls) == 2


def test_clear_cache_by_provider(tmp_path):
    for prefix in ("kugou", "kugou", "lrclib"):
        p = cache_path(str(tmp_path), prefix, TrackMetadata(title=str(time.monotonic_ns())))
        with open(p, "w") as fh:
            fh.write("{}")
    assert clear_cache(str(tmp_path), "kugou") == 2
    assert clear_cache(str(tmp_path)) == 1
    assert clear_cache(str(tmp_path / "missing")) == 0
