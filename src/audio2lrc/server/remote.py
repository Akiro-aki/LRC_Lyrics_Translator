"""Serving the web UI over the network (the Docker image's web interface).

The desktop app's server only answers this computer.  In network mode it
answers other machines too, so it asks for a password first: signing in sets
an HttpOnly, SameSite=Strict session cookie, and only a signed-in browser is
given index.html with the API token in it.  API calls need both the cookie
and the token header, so another website can neither read the token nor make
the browser send a working request.
"""

from __future__ import annotations

import hmac
import html
import secrets
import threading
import time
from dataclasses import dataclass, field

SESSION_COOKIE = "audio2lrc_session"
SESSION_DAYS = 30
FAIL_LIMIT = 5          # failed sign-ins from one address ...
FAIL_WINDOW = 300.0     # ... within this many seconds ...
LOCKOUT = 300.0         # ... lock that address out for this long


@dataclass
class RemoteAccess:
    """How the server is reached from the network.

    password None means no sign-in at all: only for a server that sits behind
    a proxy which does its own authentication.  allowed_hosts None accepts any
    Host header (the password is what keeps other sites out).
    """

    password: str | None
    allowed_hosts: set[str] | None = None


@dataclass
class Sessions:
    """Signed-in browsers, in memory: a restart signs everyone out."""

    lifetime: float = SESSION_DAYS * 86400
    _ids: dict[str, float] = field(default_factory=dict)
    _fails: dict[str, list[float]] = field(default_factory=dict)
    _locked: dict[str, float] = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def create(self) -> str:
        sid = secrets.token_urlsafe(32)
        with self._lock:
            now = time.time()
            self._ids = {k: v for k, v in self._ids.items() if v > now}
            self._ids[sid] = now + self.lifetime
        return sid

    def valid(self, sid: str | None) -> bool:
        if not sid:
            return False
        with self._lock:
            expires = self._ids.get(sid)
            if expires is None:
                return False
            if expires <= time.time():
                del self._ids[sid]
                return False
            return True

    def end(self, sid: str | None) -> None:
        if sid:
            with self._lock:
                self._ids.pop(sid, None)

    # -- brute-force guard ---------------------------------------------------

    def locked_out(self, addr: str) -> bool:
        with self._lock:
            until = self._locked.get(addr)
            if until and until > time.time():
                return True
            self._locked.pop(addr, None)
            return False

    def failed(self, addr: str) -> None:
        with self._lock:
            now = time.time()
            recent = [t for t in self._fails.get(addr, []) if now - t < FAIL_WINDOW]
            recent.append(now)
            if len(recent) >= FAIL_LIMIT:
                self._locked[addr] = now + LOCKOUT
                recent = []
            self._fails[addr] = recent

    def succeeded(self, addr: str) -> None:
        with self._lock:
            self._fails.pop(addr, None)


def password_ok(given: str, expected: str) -> bool:
    return hmac.compare_digest(given.encode("utf-8"), expected.encode("utf-8"))


def login_page(error: str | None = None) -> str:
    message = f'<p class="error" role="alert">{html.escape(error)}</p>' if error else ""
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Sign in · audio2lrc</title>
<link rel="icon" href="/favicon.svg" type="image/svg+xml">
<style>
  :root {{ color-scheme: light dark; --paper:#e6eae3; --raised:#f1f3ef; --ink:#1e2b2f;
          --soft:#4e5d60; --rule:#c5ccc3; --warn:#a4462f; }}
  @media (prefers-color-scheme: dark) {{
    :root {{ --paper:#172124; --raised:#1d2a2e; --ink:#dce4e0; --soft:#a3b1ae;
            --rule:#33423f; --warn:#e3876c; }}
  }}
  * {{ box-sizing: border-box; }}
  body {{ margin:0; min-height:100vh; display:grid; place-items:center; background:var(--paper);
         color:var(--ink); font:16px/1.45 system-ui, sans-serif; }}
  form {{ width:min(340px, 90vw); display:flex; flex-direction:column; gap:12px; padding:28px;
         background:var(--raised); border:1px solid var(--rule); border-radius:10px; }}
  h1 {{ margin:0 0 4px; font-size:1.4rem; letter-spacing:-0.01em; }}
  label {{ font-size:.9rem; color:var(--soft); }}
  input {{ font:inherit; padding:8px 10px; border:1px solid var(--rule); border-radius:6px;
          background:var(--paper); color:var(--ink); }}
  button {{ font:inherit; font-weight:600; padding:8px 10px; border:0; border-radius:6px;
           background:var(--ink); color:var(--paper); cursor:pointer; }}
  .error {{ margin:0; color:var(--warn); font-size:.9rem; }}
</style>
</head>
<body>
<form method="post" action="/login">
  <h1>audio2lrc</h1>
  {message}
  <label for="password">Password</label>
  <input id="password" name="password" type="password" autocomplete="current-password" autofocus required>
  <button type="submit">Sign in</button>
</form>
</body>
</html>"""
