"""The web interface of the Docker image: the app's server, reachable from other
computers and protected by a password.  It runs beside the folder watcher."""

from __future__ import annotations

import os
import socket
import threading
from typing import Callable

from audio2lrc.settings import Settings

PORT = 8765
MIN_PASSWORD = 8


def start(music_dir: str, settings: Settings, *, password: str, db: str,
          host: str = "0.0.0.0", port: int = PORT) -> tuple[int, Callable[[], None]]:
    """Serve in the background; returns the port and a function that stops it.

    Raises ValueError for a weak password, OSError when the port is taken and
    ImportError without the ``server`` extra.
    """
    if len(password) < MIN_PASSWORD:
        raise ValueError(f"WEB_PASSWORD needs at least {MIN_PASSWORD} characters")

    import secrets

    import uvicorn

    from audio2lrc.server.app import create_app
    from audio2lrc.server.library import Library

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind((host, port))
        sock.listen()  # early visitors wait instead of being refused
        os.makedirs(os.path.dirname(db) or ".", exist_ok=True)
        library = Library(db)
    except BaseException:
        sock.close()
        raise
    app = create_app(library, token=secrets.token_urlsafe(32), settings=settings,
                     password=password, music_dir=music_dir)
    server = uvicorn.Server(uvicorn.Config(app, log_level="warning", access_log=False,
                                           timeout_graceful_shutdown=5))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, name="web", daemon=True)
    thread.start()

    def stop() -> None:
        server.should_exit = True
        thread.join(timeout=8)

    return sock.getsockname()[1], stop
