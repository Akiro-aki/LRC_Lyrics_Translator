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

Files audio2lrc wrote itself (recognised by their header) are redone when
the translation settings change; anyone else's lyrics files are never
touched unless ``--overwrite`` is given.  Files someone saved in the app or
the web interface are left alone too.  With WEB_PASSWORD set, that web
interface runs beside the watcher.  Pointing the command at a single
song instead of a directory processes just that song, right away.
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
from audio2lrc.core import (
    Event,
    ProcessOptions,
    is_audio_file,
    iter_audio_files,
    normalize_lang,
    process_file,
    remove_stale_own_files,
    song_lock,
)
from audio2lrc.lrc.ttml import read_own_header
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


def _sidecar(audio: str, ext: str) -> str:
    return os.path.splitext(audio)[0] + ext


@dataclass
class WatchOptions:
    root: str
    interval: float = 60.0  # seconds between scans; 0 = scan once
    retry_after: float = 7 * 24 * 3600.0  # seconds before retrying a song without lyrics
    translation_retry: float = 3600.0  # seconds before retrying a failed translation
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
    translation_failed: int = 0
    skipped: int = 0  # already has lyrics, embedded lyrics, or waiting to settle
    remembered: int = 0  # unchanged since an earlier scan

    def summary(self) -> str:
        text = (f"scan done: {self.seen} songs, {self.written} lyrics files written, "
                f"{self.no_lyrics} without lyrics")
        if self.translation_failed:
            text += f", {self.translation_failed} translation failed"
        return text + f", {self.remembered + self.skipped} unchanged/skipped"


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

    def record(
        self,
        audio: str,
        signature: list,
        status: str,
        detail: str | None = None,
        profile: str | None = None,
        at: float | None = None,
    ) -> None:
        entry: dict = {"sig": signature, "status": status, "at": time.time() if at is None else at}
        if detail:
            entry["detail"] = detail
        if profile:
            entry["profile"] = profile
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

    # -- what a song needs --------------------------------------------------

    @property
    def translating(self) -> bool:
        return self.process.translate or self.process.romanize

    @property
    def target_ext(self) -> str:
        return "." + self.process.output_format

    @property
    def profile(self) -> str:
        """The settings a written file reflects; a change means "redo our files"."""
        target = normalize_lang(self.process.target_lang) if self.process.translate else None
        return (f"{self.process.output_format}|{target or '-'}|"
                f"{'romanize' if self.process.romanize else '-'}")

    def _header_matches(self, header: dict[str, str]) -> bool:
        target = normalize_lang(self.process.target_lang) if self.process.translate else None
        return (header.get("target-lang", "-") == (target or "-")
                and header.get("romanized") == ("true" if self.process.romanize else "false"))

    def _inspect(self, audio: str) -> tuple[str, str | None]:
        """What to do with a song: process, user (their own lyrics file),
        kept (our file, but chosen by a person in the app),
        current (our file is up to date) or embedded (synced lyrics in tags)."""
        current = False
        for ext in LYRIC_SIDECARS:
            path = _sidecar(audio, ext)
            if not os.path.exists(path):
                continue
            header = read_own_header(path) if ext in (".lrc", ".ttml") else None
            if header is None:
                if not self.options.overwrite:
                    return "user", "has a lyrics file not written by audio2lrc"
                continue
            if header.get("keep") == "true":
                return "kept", "was saved in the app"
            if ext == self.target_ext and self._header_matches(header):
                current = True
        if current:
            return "current", "up to date"
        if not self.translating and not self.process.prefer_external:
            try:
                _, embedded = read_track(audio)
            except (OSError, ValueError, MutagenError):
                return "process", None  # let process_file report the problem
            if embedded and embedded.synced:
                return "embedded", "has synced lyrics embedded"
        return "process", None

    def _remove_stale(self, audio: str, written: str) -> None:
        """Delete our own files in the other format, so players don't pick a stale one."""
        for path in remove_stale_own_files(audio, written):
            _log(f"removed old {path}")

    def _remembered(self, entry: dict | None, signature: list, audio: str, now: float) -> bool:
        if not entry or entry.get("sig") != signature:
            return False
        status = entry.get("status")
        same_profile = entry.get("profile") == self.profile
        age = now - entry.get("at", 0)
        if status == "written":
            # A deleted file means "look again".
            return same_profile and os.path.exists(_sidecar(audio, self.target_ext))
        if status == "embedded":
            return same_profile
        if status == "no-lyrics":
            return age < self.options.retry_after
        if status == "translation-failed":
            return same_profile and age < self.options.translation_retry
        return False

    def _process(self, audio: str) -> tuple[bool, object]:
        on_event = self._print_event if self.options.verbose else None
        result = process_file(audio, self.process, on_event)
        if result.ok:
            source = result.resolved.source if result.resolved else "?"
            sync = result.resolved.sync if result.resolved else "?"
            _log(f"wrote {result.out_path} ({source}, {sync})")
            self._remove_stale(audio, result.out_path or "")
        else:
            first_line = (result.error or "unknown error").splitlines()[0]
            prefix = "translation failed" if result.failure == "translation" else "no lyrics"
            _log(f"{prefix}: {first_line}")
        return result.ok, result

    # -- one song in a scan ----------------------------------------------------

    def _handle(self, audio: str, stats: ScanStats) -> None:
        try:
            st = os.stat(audio)
        except OSError:
            return
        signature = [int(st.st_mtime), st.st_size]
        now = self.clock()

        if self._remembered(self.state.entries.get(audio), signature, audio, now):
            stats.remembered += 1
            return

        if 0 <= now - st.st_mtime < self.options.settle:
            stats.skipped += 1  # still being written; next scan
            return

        action, reason = self._inspect(audio)
        if action != "process":
            stats.skipped += 1
            # User and kept files are checked on every scan (cheap); the rest is
            # remembered until the song or the settings change.
            if action == "current":
                self.state.record(audio, signature, "written", reason, self.profile, now)
            elif action == "embedded":
                self.state.record(audio, signature, "embedded", reason, self.profile, now)
            if self.options.verbose:
                _log(f"skip {audio}: {reason}")
            return

        ok, result = self._process(audio)
        if ok:
            stats.written += 1
            self.state.record(audio, signature, "written", result.resolved.source if result.resolved else None,
                              self.profile, now)
        elif result.failure == "translation":
            stats.translation_failed += 1
            self.state.record(audio, signature, "translation-failed",
                              (result.error or "").splitlines()[0], self.profile, now)
        else:
            stats.no_lyrics += 1
            self.state.record(audio, signature, "no-lyrics",
                              (result.error or "").splitlines()[0], self.profile, now)
        if self.state.dirty >= 25:
            self.state.save()
        self._beat()

    # -- a single song, on request ---------------------------------------------

    def process_one(self, audio: str) -> int:
        """Process one song now: no waiting, no state, redo our own file.

        Lyrics files written by someone else are still left alone unless
        ``overwrite`` is set.
        """
        if not os.path.isfile(audio):
            _log(f"error: song not found: {audio}")
            return 2
        if not is_audio_file(audio):
            _log(f"error: not an audio file: {audio}")
            return 2
        action, reason = self._inspect(audio)
        if action == "user":
            _log(f"skipped {audio}: {reason} (use --overwrite to replace it)")
            return 1
        ok, _ = self._process(audio)
        return 0 if ok else 1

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
            looked_up = stats.written + stats.no_lyrics + stats.translation_failed
            with song_lock(audio):
                self._handle(audio, stats)
            if self.options.delay and looked_up != stats.written + stats.no_lyrics + stats.translation_failed:
                self.stop.wait(self.options.delay)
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
                   help="music directory to watch (default: MUSIC_DIR env or /music), "
                        "or one song to process right away")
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
    p.add_argument("--format", choices=["lrc", "ttml"],
                   default=(os.environ.get("TRANSLATION_FORMAT") or "lrc").strip().lower(),
                   help="file format when translating or romanizing: lrc (lines stacked under "
                        "each original line) or ttml (separate translation/romanization layers, "
                        "for Navidrome 0.63+) (env TRANSLATION_FORMAT, default lrc)")
    p.add_argument("--translation-retry-hours", type=float,
                   default=_env_float("TRANSLATION_RETRY_HOURS", 1.0), metavar="HOURS",
                   help="when translating fails, try that song again after this many hours "
                        "(env TRANSLATION_RETRY_HOURS, default 1)")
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
        translation_retry=max(0.0, args.translation_retry_hours) * 3600,
        settle=max(0.0, args.settle),
        delay=max(0.0, args.delay),
        overwrite=args.overwrite,
        state_path=args.state or _default_state_path(),
        heartbeat_path=args.heartbeat,
        verbose=args.verbose,
    )
    if args.format not in ("lrc", "ttml"):
        _log(f"error: TRANSLATION_FORMAT must be lrc or ttml, got {args.format!r}")
        return 2
    translating = bool(args.translate_to) or args.romanize
    process = ProcessOptions(
        settings=settings,
        translate=bool(args.translate_to),
        target_lang=args.translate_to,
        romanize=args.romanize,
        # The layered format only matters when there are layers to write.
        output_format=args.format if translating else "lrc",
    )
    watcher = Watcher(watch, process)
    if os.path.isfile(watch.root):
        return watcher.process_one(watch.root)

    def on_signal(signum, _frame):
        _log("stopping after the current song")
        watcher.stop.set()

    stop_web = None
    password = os.environ.get("WEB_PASSWORD", "")
    if password and watch.interval and os.path.isdir(watch.root):
        try:
            from audio2lrc.server import web

            port, stop_web = web.start(watch.root, settings, password=password,
                                       db=os.path.join(os.path.dirname(watch.state_path or ""), "library.db"))
        except ImportError as exc:
            _log(f"error: the web interface needs extra packages ({exc.name}); "
                 "install them with: pip install 'audio2lrc[server]'")
            return 2
        except (OSError, ValueError) as exc:
            _log(f"error: cannot start the web interface: {exc}")
            return 2
        _log(f"web interface on port {port}")

    previous = {sig: signal.signal(sig, on_signal) for sig in (signal.SIGTERM, signal.SIGINT)}
    try:
        return watcher.run()
    finally:
        if stop_web:
            stop_web()
        for sig, handler in previous.items():
            signal.signal(sig, handler)


if __name__ == "__main__":
    sys.exit(main())
