"""Network folders: turn an address such as smb://nas/music into a local path.

The operating system makes the connection and asks for the password, so
audio2lrc never sees one. Songs are then read through the normal file system.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import threading
import time
from urllib.parse import quote, unquote

SIGN_IN_SECONDS = 50  # the app's web view may drop a request after 60
POLL_SECONDS = 1.0

_SERVER_RE = re.compile(r"(?:[\w.\-;]+@)?\w[\w.\-]*(?::\d+)?")


def _schemes() -> tuple[str, ...]:
    return ("smb", "sftp", "dav", "davs") if sys.platform.startswith("linux") else ("smb",)


def parse_address(text: str) -> str | None:
    """The address in normal form, or None when ``text`` is an ordinary path."""
    text = text.strip()
    if text.startswith("\\\\"):
        text = "smb:" + text.replace("\\", "/")
    scheme, sep, rest = text.partition("://")
    if not sep:
        return None
    scheme = scheme.lower()
    if scheme not in _schemes():
        raise ValueError("the address must start with " + " or ".join(f"{s}://" for s in _schemes()))
    server, _, path = rest.partition("/")
    if ":" in server.rpartition("@")[0]:
        raise ValueError("leave the password out of the address; your system asks for it")
    if not _SERVER_RE.fullmatch(server):
        raise ValueError(f"not a valid server name: {server or '(empty)'}")
    path = unquote(path).strip("/")
    if ".." in path.split("/"):
        raise ValueError("the address can't contain ..")
    if scheme == "smb" and not path:
        raise ValueError(f"add the name of the share, for example smb://{server}/music")
    return f"{scheme}://{server}/{quote(path)}"


def _run(args: list[str], timeout: float) -> str | None:
    """Output of a system command, or None when it fails."""
    env = {**os.environ, "LC_ALL": "C"}
    # The bundled app points these at its own libraries; system tools need theirs.
    if getattr(sys, "frozen", False):
        original = env.pop("LD_LIBRARY_PATH_ORIG", None)
        env.pop("LD_LIBRARY_PATH", None)
        if original:
            env["LD_LIBRARY_PATH"] = original
    if "APPIMAGE" in env:
        for name in ("LD_LIBRARY_PATH", "GIO_MODULE_DIR", "GIO_EXTRA_MODULES"):
            env.pop(name, None)
    try:
        done = subprocess.run(args, env=env, stdin=subprocess.DEVNULL, capture_output=True,
                              text=True, errors="replace", timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return done.stdout if done.returncode == 0 else None


def _local_path(url: str) -> str | None:
    """Where the address is in the file system, if it is connected."""
    server, _, path = url.partition("://")[2].partition("/")
    host, path = server.rpartition("@")[2], unquote(path)
    found = None
    if sys.platform == "win32":
        found = f"\\\\{host}\\" + path.replace("/", "\\")
    elif sys.platform == "darwin":
        share, _, inside = path.partition("/")
        for line in (_run(["mount"], 10) or "").splitlines():
            m = re.match(r"//(?:[^@/]*@)?([^/]+)/(.+?) on (.+) \(smbfs", line)
            if m and (m[1].lower(), unquote(m[2]).lower()) == (host.lower(), share.lower()):
                found = os.path.join(m[3], inside)
    else:
        for line in (_run(["gio", "info", url], 20) or "").splitlines():
            if line.startswith("local path: "):
                found = line.removeprefix("local path: ")
    return found if found and os.path.isdir(found) else None


def _ask_to_sign_in(url: str) -> None:
    """Have the system connect, showing its own sign-in window if it needs one."""
    if sys.platform == "win32":
        server, _, path = url.partition("://")[2].partition("/")
        share = unquote(path).partition("/")[0]
        try:
            os.startfile(f"\\\\{server.rpartition('@')[2]}\\{share}")
        except OSError:
            pass  # reported as not connected after the wait
    elif sys.platform == "darwin":
        _run(["osascript", "-e", "on run argv", "-e", "mount volume (item 1 of argv)",
              "-e", "end run", url], SIGN_IN_SECONDS)
    else:
        _run(["gdbus", "call", "--session", "--dest", "org.freedesktop.FileManager1",
              "--object-path", "/org/freedesktop/FileManager1",
              "--method", "org.freedesktop.FileManager1.ShowFolders", f"['{url}']", ""], 20)


def connect(url: str, stop: threading.Event | None = None) -> str:
    """Local path of a network address, connecting first if needed."""
    path = _local_path(url)
    if path is None and sys.platform.startswith("linux"):
        # Enough when no password is needed or the keyring has it.
        _run(["gio", "mount", url], 20)
        path = _local_path(url)
    if path is None:
        stop = stop or threading.Event()
        deadline = time.monotonic() + SIGN_IN_SECONDS
        _ask_to_sign_in(url)
        while (path := _local_path(url)) is None and time.monotonic() < deadline:
            if stop.wait(POLL_SECONDS):
                break
    if path is None:
        raise ValueError(f"could not open {url}. Check the address, open it once in your "
                         "file manager to sign in, then try again.")
    return path
