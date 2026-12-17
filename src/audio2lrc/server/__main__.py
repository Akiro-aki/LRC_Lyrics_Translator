"""``audio2lrc-server``: run the desktop app's local server.

Binds 127.0.0.1 on a free port (or --port) and prints one line,
``AUDIO2LRC_READY http://127.0.0.1:<port>/``, once it accepts connections;
the Tauri shell waits for that line and opens a window on the URL.  With
--parent-pid it exits when that process is gone, so it never outlives the
app.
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


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="audio2lrc-server", description=__doc__.splitlines()[0])
    p.add_argument("--port", type=int, default=0, help="port on 127.0.0.1 (default: any free port)")
    p.add_argument("--db", default=None, help="library index file (default: user data directory)")
    p.add_argument("--parent-pid", type=int, default=None, help="exit when this process exits")
    p.add_argument("--open", action="store_true", help="open the UI in the default browser")
    p.add_argument("--version", action="version", version=f"audio2lrc {__version__}")
    args = p.parse_args(argv)

    try:
        import uvicorn

        from audio2lrc.server.app import create_app
        from audio2lrc.server.library import Library
    except ImportError as exc:
        sys.stderr.write(f"error: the server needs extra packages ({exc.name}); "
                         "install them with: pip install 'audio2lrc[server]'\n")
        return 2

    load_dotenv()
    db = args.db or os.path.join(user_data_dir(APP_NAME, appauthor=False), "library.db")
    try:
        library = Library(db)
        app = create_app(library, token=os.environ.get("A2LRC_TOKEN") or secrets.token_urlsafe(32))
    except SettingsError as exc:
        sys.stderr.write(f"error: {exc}\n")
        return 2

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind(("127.0.0.1", args.port))
    port = sock.getsockname()[1]
    url = f"http://127.0.0.1:{port}/"

    config = uvicorn.Config(app, log_level="warning", access_log=False)
    server = uvicorn.Server(config)

    def announce() -> None:
        while not server.started:
            if server.should_exit:
                return
            time.sleep(0.05)
        print(f"AUDIO2LRC_READY {url}", flush=True)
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
