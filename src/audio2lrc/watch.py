"""Watch a music directory and write .lrc files next to songs that need them.

This is what the Docker image runs.  It scans the directory (recursively),
then rescans every ``--interval`` seconds by comparing file modification
times and sizes, so it works on bind mounts and network shares where
filesystem events do not arrive.

A song is processed when it has no lyrics file next to it yet (``.lrc``,
``.elrc`` or ``.ttml``, the sidecar formats Navidrome reads) and has not
changed for ``--settle`` seconds, so files still being copied are left
alone.  Results are remembered in a state file: songs that got lyrics are
not looked at again until they change, and songs without lyrics are retried
after ``--retry-days``.
"""

from __future__ import annotations

import argparse
import json
import os
import signal
import sys
import threading
import time
from dataclasses import dataclass, field
from typing import Callable

from mutagen import MutagenError
from platformdirs import user_state_dir

from audio2lrc import __version__
from audio2lrc.audio.tags import read_track
from audio2lrc.core import Event, ProcessOptions, iter_audio_files, process_file
from audio2lrc.settings import APP_NAME, Settings, SettingsError, load_dotenv

LYRIC_SIDECARS = (".lrc", ".elrc", ".ttml")
STATE_VERSION = 1


def _log(message: str) -> None:
    stamp = time.strftime("%Y-%m-%d %H:%M:%S")
    sys.stderr.write(f"{stamp} [audio2lrc] {message}\n")
    sys.stderr.flush()


def has_lyrics_file(audio: str) -> bool:
    stem, _ = os.path.splitext(audio)
    return any(os.path.exists(stem + ext) for ext in LYRIC_SIDECARS)


@dataclass
class WatchOptions:
    root: str
    interval: float = 60.0  # seconds between scans; 0 = scan once
    retry_after: float = 7 * 24 * 3600.0  # seconds before retrying a song without lyrics
    settle: float = 30.0  # a file must be unchanged this long before it is read
    delay: float = 0.5  # pause between songs, to go easy on the free lyrics APIs
    overwrite: bool = False  # replace existing .lrc files
    state_path: str | None = None
    heartbeat_path: str | None = None
    verbose: bool = False


@dataclass
class ScanStats:
    seen: int = 0
    written: int = 0
    no_lyrics: int = 0
    skipped: int = 0  # already has lyrics, embedded lyrics, or waiting to settle
    remembered: int = 0  # unchanged since an earlier scan

    def summary(self) -> str:
        return (f"scan done: {self.seen} songs, {self.written} new .lrc, "
                f"{self.no_lyrics} without lyrics, {self.remembered + self.skipped} unchanged/skipped")


@dataclass
class State:
    """What earlier scans found, keyed by audio path."""

    path: str | None
    entries: dict[str, dict] = field(default_factory=dict)
    dirty: int = 0

    @classmethod
    def load(cls, path: str | None) -> "State":
        if not path:
            return cls(None)
        try:
            with open(path, encoding="utf-8") as fh:
                data = json.load(fh)
        except FileNotFoundError:
            return cls(path)
        except (OSError, json.JSONDecodeError) as exc:
            _log(f"warning: ignoring unreadable state file {path}: {exc}")
            return cls(path)
        if not isinstance(data, dict) or data.get("version") != STATE_VERSION:
            return cls(path)
        entries = data.get("files")
        return cls(path, entries if isinstance(entries, dict) else {})

    def save(self) -> None:
        if not self.path or not self.dirty:
            return
        tmp = self.path + ".tmp"
        try:
            os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump({"version": STATE_VERSION, "files": self.entries}, fh, ensure_ascii=False)
            os.replace(tmp, self.path)
            self.dirty = 0
        except OSError as exc:
            _log(f"warning: could not save state to {self.path}: {exc}")

    def record(self, audio: str, signature: list, status: str, detail: str | None = None) -> None:
        entry = {"sig": signature, "status": status, "at": time.time()}
        if detail:
            entry["detail"] = detail
        self.entries[audio] = entry
        self.dirty += 1

    def forget_missing(self, present: set[str]) -> None:
        gone = [p for p in self.entries if p not in present]
        for p in gone:
            del self.entries[p]
        self.dirty += len(gone)


class Watcher:
    def __init__(
        self,
        options: WatchOptions,
        process: ProcessOptions,
        *,
        clock: Callable[[], float] = time.time,
    ):
        self.options = options
        self.process = process
        self.clock = clock
        self.state = State.load(options.state_path)
        self.stop = threading.Event()

    # -- one song ------------------------------------------------------------

    def _needs_lyrics(self, audio: str) -> tuple[bool, str | None]:
        """Whether to look up lyrics; the reason when not."""
        if has_lyrics_file(audio) and not self.options.overwrite:
            return False, "has a lyrics file"
        translating = self.process.translate or self.process.romanize
        if not translating and not self.process.prefer_external:
            try:
                _, embedded = read_track(audio)
            except (OSError, ValueError, MutagenError):
                return True, None  # let process_file report the problem
            if embedded and embedded.synced:
                return False, "has synced lyrics embedded"
        return True, None

    def _handle(self, audio: str, stats: ScanStats) -> None:
        try:
            st = os.stat(audio)
        except OSError:
            return
        signature = [int(st.st_mtime), st.st_size]
        now = self.clock()

        previous = self.state.entries.get(audio)
        if previous and previous.get("sig") == signature:
            status = previous.get("status")
            # A deleted .lrc means "look again", so "written" needs the file.
            if status == "written" and has_lyrics_file(audio):
                stats.remembered += 1
                return
            if status == "embedded":
                stats.remembered += 1
                return
            if status == "no-lyrics" and now - previous.get("at", 0) < self.options.retry_after:
                stats.remembered += 1
                return

        if 0 <= now - st.st_mtime < self.options.settle:
            stats.skipped += 1  # still being written; next scan
            return

        needed, reason = self._needs_lyrics(audio)
        if not needed:
            # Lyrics files are checked on every scan (cheap); embedded lyrics
            # are remembered so tags are not re-read until the file changes.
            if reason and "embedded" in reason:
                self.state.record(audio, signature, "embedded", reason)
            stats.skipped += 1
            if self.options.verbose:
                _log(f"skip {audio}: {reason}")
            return

        on_event = self._print_event if self.options.verbose else None
        result = process_file(audio, self.process, on_event)
        if result.ok:
            stats.written += 1
            source = result.resolved.source if result.resolved else "?"
            sync = result.resolved.sync if result.resolved else "?"
            _log(f"wrote {result.out_path} ({source}, {sync})")
            self.state.record(audio, signature, "written", source)
        else:
            stats.no_lyrics += 1
            first_line = (result.error or "unknown error").splitlines()[0]
            _log(f"no lyrics: {first_line}")
            self.state.record(audio, signature, "no-lyrics", first_line)
        if self.state.dirty >= 25:
            self.state.save()
        self._beat()
        if self.options.delay:
            self.stop.wait(self.options.delay)

    @staticmethod
    def _print_event(event: Event) -> None:
        if event.level != "error":  # errors are summarised by _handle
            _log(f"  {event.message}")

    # -- scans ---------------------------------------------------------------

    def _beat(self) -> None:
        if not self.options.heartbeat_path:
            return
        try:
            with open(self.options.heartbeat_path, "w", encoding="utf-8") as fh:
                fh.write(str(int(time.time())))
        except OSError:
            pass

    def scan(self) -> ScanStats:
        stats = ScanStats()
        self._beat()
        files = iter_audio_files(self.options.root, recursive=True)
        for audio in files:
            if self.stop.is_set():
                break
            stats.seen += 1
            self._handle(audio, stats)
        if not self.stop.is_set():
            self.state.forget_missing(set(files))
        self.state.save()
        return stats

    def run(self) -> int:
        if not os.path.isdir(self.options.root):
            _log(f"error: music directory not found: {self.options.root}")
            return 2
        _log(f"audio2lrc {__version__} watching {self.options.root}"
             + ("" if self.options.interval else " (one scan)"))
        while not self.stop.is_set():
            stats = self.scan()
            if stats.written or stats.no_lyrics or self.options.verbose or not self.options.interval:
                _log(stats.summary())
            if not self.options.interval:
                break
            # Sleep in short steps so the heartbeat stays fresh.
            deadline = time.monotonic() + self.options.interval
            while not self.stop.is_set() and time.monotonic() < deadline:
                self._beat()
                self.stop.wait(min(30.0, max(0.0, deadline - time.monotonic())))
        self.state.save()
        return 0


# -- command line --------------------------------------------------------------


def _env_bool(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name, "").strip().lower()
    if not raw:
        return default
    return raw in ("1", "true", "yes", "on")


def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError:
        raise SystemExit(f"error: {name} must be a number, got {raw!r}") from None


def _default_state_path() -> str:
    return os.path.join(user_state_dir(APP_NAME, appauthor=False), "watch-state.json")


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="audio2lrc-watch",
        description="Watch a music directory and write a .lrc file next to every song "
                    "that has no lyrics file yet. Lyrics settings (LYRICS_PROVIDER, "
                    "LYRICS_PROVIDERS, ...) come from the environment or config file.",
    )
    p.add_argument("directory", nargs="?", default=os.environ.get("MUSIC_DIR", "/music"),
                   help="music directory to watch (default: MUSIC_DIR env or /music)")
    p.add_argument("--once", action="store_true", default=_env_bool("WATCH_ONCE"),
                   help="scan once and exit (env WATCH_ONCE)")
    p.add_argument("--interval", type=float, default=_env_float("WATCH_INTERVAL", 60.0),
                   metavar="SECONDS", help="seconds between scans (env WATCH_INTERVAL, default 60)")
    p.add_argument("--retry-days", type=float, default=_env_float("RETRY_AFTER_DAYS", 7.0),
                   metavar="DAYS",
                   help="look again for songs that had no lyrics after this many days "
                        "(env RETRY_AFTER_DAYS, default 7)")
    p.add_argument("--settle", type=float, default=_env_float("WATCH_SETTLE_SECONDS", 30.0),
                   metavar="SECONDS",
                   help="only read files unchanged for this long, so copies can finish "
                        "(env WATCH_SETTLE_SECONDS, default 30)")
    p.add_argument("--delay", type=float, default=_env_float("WATCH_DELAY", 0.5),
                   metavar="SECONDS", help="pause between songs (env WATCH_DELAY, default 0.5)")
    p.add_argument("--overwrite", action="store_true", default=_env_bool("OVERWRITE_LRC"),
                   help="replace existing .lrc files (env OVERWRITE_LRC)")
    p.add_argument("--translate-to", metavar="LANG", default=os.environ.get("TARGET_LANG") or None,
                   help="also translate lyrics into this language (env TARGET_LANG)")
    p.add_argument("--romanize", action="store_true", default=_env_bool("ROMANIZE"),
                   help="add romanized lines for Japanese/Chinese (env ROMANIZE)")
    p.add_argument("--state", metavar="PATH", default=os.environ.get("WATCH_STATE") or None,
                   help="state file (env WATCH_STATE; default in the user state directory)")
    p.add_argument("--heartbeat", metavar="PATH", default=os.environ.get("WATCH_HEARTBEAT") or None,
                   help="file touched while the watcher is alive, for health checks "
                        "(env WATCH_HEARTBEAT)")
    p.add_argument("--verbose", "-v", action="store_true", default=_env_bool("WATCH_VERBOSE"),
                   help="log every step (env WATCH_VERBOSE)")
    p.add_argument("--version", action="version", version=f"audio2lrc {__version__}")
    return p


def main(argv: list[str] | None = None) -> int:
    load_dotenv()
    args = _build_parser().parse_args(argv)
    try:
        settings = Settings.load()
    except SettingsError as exc:
        _log(f"error: {exc}")
        return 2

    watch = WatchOptions(
        root=os.path.abspath(args.directory),
        interval=0.0 if args.once else max(1.0, args.interval),
        retry_after=max(0.0, args.retry_days) * 24 * 3600,
        settle=max(0.0, args.settle),
        delay=max(0.0, args.delay),
        overwrite=args.overwrite,
        state_path=args.state or _default_state_path(),
        heartbeat_path=args.heartbeat,
        verbose=args.verbose,
    )
    process = ProcessOptions(
        settings=settings,
        translate=bool(args.translate_to),
        target_lang=args.translate_to,
        romanize=args.romanize,
    )
    watcher = Watcher(watch, process)

    def on_signal(signum, _frame):
        _log("stopping after the current song")
        watcher.stop.set()

    previous = {sig: signal.signal(sig, on_signal) for sig in (signal.SIGTERM, signal.SIGINT)}
    try:
        return watcher.run()
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)


if __name__ == "__main__":
    sys.exit(main())
