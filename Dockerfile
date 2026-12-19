# audio2lrc: the directory watcher (default), which writes .lrc files next to
# songs in /music, and the web UI (entrypoint audio2lrc-server, port 8080).

# The web UI is plain HTML/JS, the same on every platform: build it once, natively.
FROM --platform=$BUILDPLATFORM node:24-slim AS web
WORKDIR /web
RUN corepack enable
COPY web/package.json web/pnpm-lock.yaml ./
RUN pnpm install --frozen-lockfile
COPY web ./
# vite writes into ../src/audio2lrc/server/static
RUN pnpm build

FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /src
COPY pyproject.toml README.md LICENSE ./
COPY src ./src
COPY --from=web /src/audio2lrc/server/static ./src/audio2lrc/server/static
RUN pip install ".[server]" && rm -rf /src
COPY docker/healthcheck.py /usr/local/bin/audio2lrc-healthcheck

# Everything kept between runs lives in /config: lyrics cache, watcher state,
# the web UI's library index, config.toml.
ENV HOME=/config \
    XDG_CACHE_HOME=/config/cache \
    A2LRC_CONFIG=/config/config.toml \
    WATCH_STATE=/config/watch-state.json \
    WATCH_HEARTBEAT=/tmp/audio2lrc-heartbeat \
    MUSIC_DIR=/music \
    LYRICS_PROVIDER=auto \
    WEB_HOST=0.0.0.0 \
    WEB_PORT=8080 \
    WEB_DB=/config/library.db \
    WEB_FOLDERS=/music \
    WEB_RESCAN_MINUTES=10

RUN mkdir -p /config /music && chmod 0777 /config
VOLUME ["/config"]
WORKDIR /config
EXPOSE 8080

# Any UID works (compose `user:`); it needs write access to /music and /config.
USER 1000:1000

HEALTHCHECK --interval=60s --timeout=5s --start-period=30s --retries=3 \
    CMD ["python", "/usr/local/bin/audio2lrc-healthcheck"]

ENTRYPOINT ["audio2lrc-watch"]
