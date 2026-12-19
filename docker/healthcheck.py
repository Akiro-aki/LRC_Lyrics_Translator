"""Docker health check for both ways of running the image.

The directory watcher touches a heartbeat file at least every 30 seconds, so
it is healthy while that file is fresh.  The web UI (audio2lrc-server) has no
heartbeat file: it is healthy while /api/health answers.
"""

import os
import sys
import time
import urllib.request

heartbeat = os.environ.get("WATCH_HEARTBEAT", "")
if heartbeat and os.path.exists(heartbeat):
    sys.exit(0 if time.time() - os.path.getmtime(heartbeat) < 300 else 1)

port = os.environ.get("WEB_PORT")
if not port:
    sys.exit(1)
try:
    with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=4) as res:
        sys.exit(0 if res.status == 200 else 1)
except OSError:
    sys.exit(1)
