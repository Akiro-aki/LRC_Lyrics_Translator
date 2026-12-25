# Docker

The Docker image runs `audio2lrc-watch`, which does one thing: it watches a
music folder and writes a `.lrc` file next to every song that doesn't have one.
No web interface, no database. [Navidrome](https://www.navidrome.org) 0.63 or
newer reads `.lrc` files next to the audio, so the lyrics show up after its
next library scan. Jellyfin and other players that read `.lrc` sidecars work
the same way.

```bash
docker run -d --name audio2lrc --restart unless-stopped \
  --user "$(id -u):$(id -g)" \
  -v /path/to/music:/music \
  -v ./audio2lrc-config:/config \
  ghcr.io/akiro-aki/audio2lrc:latest
```

Or use [`docker-compose.yml`](../docker-compose.yml), which runs it next to
Navidrome. You can also build the image yourself with `docker build -t audio2lrc .`.

How it behaves:
- Scans `/music` (including subfolders) at start and then every 60 seconds,
  by comparing file times and sizes. This also works on network shares,
  where file-change events don't arrive.
- Leaves a song alone when it already has a `.lrc`, `.elrc` or `.ttml` file,
  or has synced lyrics embedded (unless you translate or romanize). Existing
  files are never replaced unless `OVERWRITE_LRC=true`.
- Waits until a file has stopped changing for 30 seconds, so songs still
  being copied are skipped until the next scan.
- Remembers what it did in `/config/watch-state.json`. Songs without lyrics
  are retried after 7 days, or right away when the file changes (for
  example, after you fix its tags). Delete a `.lrc` to have it looked up again.
- Lyric sources default to `auto` over LRCLIB, Better Lyrics, NetEase, QQ
  Music and KuGou. All the settings in [configuration.md](configuration.md) work as environment
  variables, or in `/config/config.toml`.
- Stops cleanly on `docker stop`, and has a health check.

## Translation in Docker

Set `TARGET_LANG` (for example `en`), and optionally `ROMANIZE=true`. The
translator is chosen with `TRANSLATOR_BACKEND` and its keys, as described in
[Configuration](configuration.md). The free `google`
backend is the default.

- **Two file formats** (`TRANSLATION_FORMAT`):
  - `lrc` (default): the translation and romanization are extra lines with the
    same timestamp, under each original line. Every player shows these, but
    as ordinary lyric lines.
  - `ttml`: writes `song.ttml`, with the translation and romanization as
    separate layers keyed to each line, plus word timing when the source has
    it. Navidrome 0.63+ reads them as "translation" and "pronunciation"
    lyrics, and prefers `.ttml` over `.lrc`. Players that understand these
    layers show the translation under each line; players that don't show the
    original only.
- **Changing settings later:** audio2lrc marks the files it writes. When you
  turn translation on, change the language or switch the format, it redoes
  *its own* files on the next scans, and removes its old file in the other
  format so a player never picks a stale one. Lyrics files that audio2lrc did
  not write are never changed (unless `OVERWRITE_LRC=true`).
- **Failed translations** (for example, when the free endpoint rate-limits a
  big library) write nothing. The song is tried again after
  `TRANSLATION_RETRY_HOURS` (default 1), not after the 7 days used for songs
  without lyrics.

## One song at a time

Pass a song instead of a folder to process just that song, right away. It
doesn't wait for the file to settle or for a retry timer, and it redoes
audio2lrc's own lyrics file for it. It uses the same settings as the
running container:

```bash
docker exec audio2lrc audio2lrc-watch "/music/Artist/Album/01 Song.flac"
```

Lyrics files audio2lrc didn't write are still left alone unless you add
`--overwrite`.

## Settings

| Variable | Default | Meaning |
|---|---|---|
| `WATCH_INTERVAL` | `60` | Seconds between scans |
| `WATCH_ONCE` | `false` | Scan once and exit (for cron) |
| `RETRY_AFTER_DAYS` | `7` | Look again for songs that had no lyrics |
| `WATCH_SETTLE_SECONDS` | `30` | Only read files unchanged for this long |
| `WATCH_DELAY` | `0.5` | Pause between songs, to go easy on the free APIs |
| `OVERWRITE_LRC` | `false` | Replace existing `.lrc` files |
| `TARGET_LANG` | | Also translate into this language (backend: `TRANSLATOR_BACKEND`) |
| `ROMANIZE` | `false` | Add romanized lines (Japanese, Chinese, Korean) |
| `TRANSLATION_FORMAT` | `lrc` | `lrc` (stacked lines) or `ttml` (separate layers, Navidrome 0.63+) |
| `TRANSLATION_RETRY_HOURS` | `1` | Try a song again this long after its translation failed |
| `LRC_WORD_TIMING` | `false` | Write Enhanced LRC word timing (Navidrome 0.63+ reads it) |
| `WATCH_VERBOSE` | `false` | Log every step |

The container needs write access to the music folder, because that's where
the `.lrc` files go. Set `--user` / `user:` to the folder's owner. Without
Docker, the same watcher is available as `audio2lrc-watch /path/to/music`.
