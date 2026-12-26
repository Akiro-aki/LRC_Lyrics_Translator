# audio2lrc directory watcher: writes .lrc files next to songs in /music.
# With WEB_PASSWORD set it also serves the web interface on port 8765.
FROM --platform=$BUILDPLATFORM node:24-slim AS web
WORKDIR /src/web
COPY web/package.json web/pnpm-lock.yaml ./
RUN corepack enable && pnpm install --frozen-lockfile
COPY web ./
RUN pnpm build
# The licenses of what ends up in the built pages.
RUN mkdir /licenses \
    && cp node_modules/svelte/LICENSE.md /licenses/svelte.txt \
    && cp node_modules/@fontsource-variable/literata/LICENSE /licenses/literata.txt \
    && cp node_modules/@fontsource-variable/recursive/LICENSE /licenses/recursive.txt

FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /src
COPY pyproject.toml README.md LICENSE ./
COPY src ./src
COPY --from=web /src/src/audio2lrc/server/static ./src/audio2lrc/server/static
RUN pip install ".[server]" && rm -rf /src
# The image as a whole is GPL, because mutagen is (licenses/BUNDLES.md).
LABEL org.opencontainers.image.licenses="GPL-3.0-or-later"
COPY LICENSE licenses/ /usr/share/licenses/audio2lrc/
COPY --from=web /licenses /usr/share/licenses/audio2lrc/web/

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

EXPOSE 8765

# Any UID works (compose `user:`); it needs write access to /music and /config.
USER 1000:1000

# Healthy while the heartbeat is fresh (it is touched at least every 30s).
HEALTHCHECK --interval=60s --timeout=5s --start-period=30s --retries=3 \
    CMD python -c "import os,sys,time; sys.exit(0 if time.time()-os.path.getmtime(os.environ['WATCH_HEARTBEAT'])<300 else 1)"

ENTRYPOINT ["audio2lrc-watch"]
