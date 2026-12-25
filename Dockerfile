# audio2lrc directory watcher: writes .lrc files next to songs in /music.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /src
COPY pyproject.toml README.md LICENSE ./
COPY src ./src
RUN pip install . && rm -rf /src
# The image as a whole is GPL, because pykakasi and mutagen are (licenses/BUNDLES.md).
LABEL org.opencontainers.image.licenses="GPL-3.0-or-later"
COPY LICENSE licenses/ /usr/share/licenses/audio2lrc/

# Everything the watcher keeps lives in /config: lyrics cache, state, config.toml.
ENV HOME=/config \
    XDG_CACHE_HOME=/config/cache \
    A2LRC_CONFIG=/config/config.toml \
    WATCH_STATE=/config/watch-state.json \
    WATCH_HEARTBEAT=/tmp/audio2lrc-heartbeat \
    MUSIC_DIR=/music \
    LYRICS_PROVIDER=auto

RUN mkdir -p /config /music && chmod 0777 /config
VOLUME ["/config"]
WORKDIR /config

# Any UID works (compose `user:`); it needs write access to /music and /config.
USER 1000:1000

# Healthy while the heartbeat is fresh (it is touched at least every 30s).
HEALTHCHECK --interval=60s --timeout=5s --start-period=30s --retries=3 \
    CMD python -c "import os,sys,time; sys.exit(0 if time.time()-os.path.getmtime(os.environ['WATCH_HEARTBEAT'])<300 else 1)"

ENTRYPOINT ["audio2lrc-watch"]
