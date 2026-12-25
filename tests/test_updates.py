"""The desktop app's "update available" notice."""

import pytest

pytest.importorskip("fastapi")
import requests  # noqa: E402

from audio2lrc.server import updates  # noqa: E402
from test_server import client, library  # noqa: E402,F401


class Reply:
    def __init__(self, data, status=200):
        self.data, self.status = data, status

    def raise_for_status(self):
        if self.status >= 400:
            raise requests.HTTPError(str(self.status))

    def json(self):
        if isinstance(self.data, Exception):
            raise self.data
        return self.data


@pytest.mark.parametrize("current, tag, expected", [
    ("0.5.1", "v0.6.0", "0.6.0"),
    ("0.9.0", "v0.10.0", "0.10.0"),  # numbers, not text
    ("0.6.0", "v0.6.0", None),
    ("0.7.0", "v0.6.0", None),  # a development build
    ("0.5.1", "nightly", None),
])
def test_newer_version(monkeypatch, current, tag, expected):
    monkeypatch.setattr(updates, "__version__", current)
    monkeypatch.setattr(updates.requests, "get", lambda *a, **k: Reply({"tag_name": tag}))
    assert updates.newer_version() == expected


@pytest.mark.parametrize("reply", [
    Reply({}, status=403), Reply(ValueError("not json")), Reply({}), Reply([]), Reply({"tag_name": None}),
])
def test_a_failed_check_is_silent(monkeypatch, reply):
    monkeypatch.setattr(updates.requests, "get", lambda *a, **k: reply)
    assert updates.newer_version() is None


def test_offline_is_silent(monkeypatch):
    def offline(*a, **k):
        raise requests.ConnectionError("offline")
    monkeypatch.setattr(updates.requests, "get", offline)
    assert updates.newer_version() is None


def test_setting_turns_the_check_off(client, monkeypatch):  # noqa: F811
    calls = []
    monkeypatch.setattr(updates, "newer_version", lambda: calls.append(1) or "9.9.9")
    assert client.get("/api/update").json() == {"version": "9.9.9"}
    assert client.put("/api/settings", json={"check_updates": False}).status_code == 200
    assert client.get("/api/update").json() == {"version": None}
    assert len(calls) == 1
