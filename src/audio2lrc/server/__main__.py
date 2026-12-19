"""``audio2lrc-server``: run the web UI's server.

By default it binds 127.0.0.1 on a free port (or --port) and prints one line,
``AUDIO2LRC_READY http://127.0.0.1:<port>/``, once it accepts connections;
the Tauri shell waits for that line and opens a window on the URL.  With
--parent-pid it exits when that process is gone, so it never outlives the
app.

With --host set to a non-loopback address (the Docker image's web interface)
it serves the network, behind a password from WEB_PASSWORD or
WEB_PASSWORD_FILE.  Every option can also be set with a WEB_* variable.
"""

from __future__ import annotations

import argparse
import os
import secrets
import socket
import sys
import threading
import time

from platformdirs import user_data_dir

from audio2lrc import __version__
from audio2lrc.settings import APP_NAME, SettingsError, load_dotenv


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if sys.platform == "win32":
        import ctypes

        handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)  # QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        code = ctypes.c_ulong()
        ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
        ctypes.windll.kernel32.CloseHandle(handle)
        return code.value == 259  # STILL_ACTIVE
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _watch_parent(pid: int, server) -> None:
    while _pid_alive(pid):
        time.sleep(2)
    server.should_exit = True


LOOPBACK = {"127.0.0.1", "localhost", "::1"}


def _password() -> str | None:
    path = os.environ.get("WEB_PASSWORD_FILE")
    if path:
        with open(path, encoding="utf-8") as fh:
            return fh.read().strip() or None
    return os.environ.get("WEB_PASSWORD") or None


def main(argv: list[str] | None = None) -> int:
    env = os.environ.get
    p = argparse.ArgumentParser(prog="audio2lrc-server", description=__doc__.splitlines()[0])
    p.add_argument("--host", default=env("WEB_HOST", "127.0.0.1"),
                   help="address to listen on; anything but loopback serves the network and "
                        "needs WEB_PASSWORD (default: 127.0.0.1)")
    p.add_argument("--port", type=int, default=int(env("WEB_PORT", "0")),
                   help="port to listen on (default: any free port)")
    p.add_argument("--db", default=env("WEB_DB"), help="library index file (default: user data directory)")
    p.add_argument("--folder", action="append", default=None,
                   help="music folder to add and scan at start; repeatable "
                        f"(WEB_FOLDERS: separated by '{os.pathsep}')")
    p.add_argument("--rescan-minutes", type=float, default=float(env("WEB_RESCAN_MINUTES", "0")),
                   help="rescan the folders this often, to pick up lyrics written elsewhere "
                        "(default: 0, never)")
    p.add_argument("--allowed-hosts", default=env("WEB_ALLOWED_HOSTS"),
                   help="comma-separated host names the UI may be reached at (default: any)")
    p.add_argument("--no-auth", action="store_true", default=env("WEB_AUTH", "").lower() == "none",
                   help="serve the network without a password, for use behind a proxy that "
                        "signs people in (WEB_AUTH=none)")
    p.add_argument("--parent-pid", type=int, default=None, help="exit when this process exits")
    p.add_argument("--open", action="store_true", help="open the UI in the default browser")
    p.add_argument("--version", action="version", version=f"audio2lrc {__version__}")
    args = p.parse_args(argv)
    folders = args.folder or [f for f in env("WEB_FOLDERS", "").split(os.pathsep) if f.strip()]

    try:
        import uvicorn

        from audio2lrc.server.app import create_app
        from audio2lrc.server.library import Library
    except ImportError as exc:
        sys.stderr.write(f"error: the server needs extra packages ({exc.name}); "
                         "install them with: pip install 'audio2lrc[server]'\n")
        return 2

    from audio2lrc.server.remote import RemoteAccess

    load_dotenv()
    host = args.host.strip("[]")
    remote = None
    if host not in LOOPBACK:
        try:
            password = _password()
        except OSError as exc:
            sys.stderr.write(f"error: could not read WEB_PASSWORD_FILE: {exc}\n")
            return 2
        if password is None and not args.no_auth:
            sys.stderr.write(f"error: serving the network ({host}) needs a password: set "
                             "WEB_PASSWORD or WEB_PASSWORD_FILE (or WEB_AUTH=none behind a proxy "
                             "that signs people in)\n")
            return 2
        allowed = None
        if args.allowed_hosts:
            allowed = {h.strip().lower() for h in args.allowed_hosts.split(",") if h.strip()}
        remote = RemoteAccess(password=None if args.no_auth else password, allowed_hosts=allowed)

    db = args.db or os.path.join(user_data_dir(APP_NAME, appauthor=False), "library.db")
    try:
        library = Library(db)
        for folder in folders:
            try:
                library.add_folder(folder)
            except ValueError as exc:
                sys.stderr.write(f"warning: {exc}\n")
        app = create_app(library, token=os.environ.get("A2LRC_TOKEN") or secrets.token_urlsafe(32),
                         remote=remote, rescan_minutes=args.rescan_minutes,
                         scan_at_start=bool(folders))
    except SettingsError as exc:
        sys.stderr.write(f"error: {exc}\n")
        return 2

    family = socket.AF_INET6 if ":" in host else socket.AF_INET
    sock = socket.socket(family, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        sock.bind((host, args.port))
    except OSError as exc:
        sys.stderr.write(f"error: cannot listen on {host}:{args.port}: {exc}\n")
        return 2
    port = sock.getsockname()[1]
    url = f"http://{f'[{host}]' if ':' in host else host}:{port}/"

    config = uvicorn.Config(app, log_level="warning", access_log=False)
    server = uvicorn.Server(config)

    def announce() -> None:
        while not server.started:
            if server.should_exit:
                return
            time.sleep(0.05)
        print(f"AUDIO2LRC_READY {url}", flush=True)
        if remote is not None:
            auth = "password sign-in" if remote.password else "NO sign-in (WEB_AUTH=none)"
            print(f"audio2lrc web UI on port {port} of this machine, {auth}", flush=True)
        if args.open:
            import webbrowser

            webbrowser.open(url)

    threading.Thread(target=announce, daemon=True).start()
    if args.parent_pid:
        threading.Thread(target=_watch_parent, args=(args.parent_pid, server), daemon=True).start()
    try:
        server.run(sockets=[sock])
    finally:
        library.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
