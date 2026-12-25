"""The desktop app's library index: one SQLite row per song.

It records each song's tags and lyrics state (missing, plain, synced, word
synced; which file; written by audio2lrc or not) so the app can list and
filter a large library instantly.  A rescan only reads files whose
modification time or size changed.
"""

from __future__ import annotations

import os
import sqlite3
import threading
import time
from dataclasses import dataclass
from typing import Any, Callable, Iterator

from mutagen import MutagenError

from audio2lrc.audio.tags import read_track
from audio2lrc.core import iter_audio_files
from audio2lrc.lrc.parser import parse_lrc
from audio2lrc.lrc.ttml import TTMLError, parse_ttml, parse_ttml_layers, read_own_header
from audio2lrc.models import LyricLine, sync_level

LYRIC_EXTS = (".ttml", ".elrc", ".lrc")  # the order Navidrome prefers them in

SCHEMA = """
CREATE TABLE IF NOT EXISTS folders (
    id INTEGER PRIMARY KEY,
    path TEXT NOT NULL UNIQUE,
    url TEXT                                    -- network address, e.g. smb://nas/music
);
CREATE TABLE IF NOT EXISTS tracks (
    id INTEGER PRIMARY KEY,
    folder_id INTEGER NOT NULL REFERENCES folders(id) ON DELETE CASCADE,
    path TEXT NOT NULL UNIQUE,
    mtime INTEGER NOT NULL,
    size INTEGER NOT NULL,
    title TEXT, artist TEXT, album TEXT, duration REAL,
    embedded TEXT NOT NULL DEFAULT 'none',      -- none | plain | synced
    lyrics_file TEXT,                           -- path of the lyrics file in use
    lyrics_owner TEXT,                          -- ours | user
    lyrics_sync TEXT,                           -- word | line | plain
    lyrics_source TEXT,                         -- e.g. lrclib.net (our files)
    target_lang TEXT,                           -- translation in our file
    status TEXT NOT NULL,                       -- has-lyrics | embedded | missing | error
    error TEXT,
    lyrics_mtime INTEGER,
    updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS tracks_status ON tracks(status);
CREATE INDEX IF NOT EXISTS tracks_folder ON tracks(folder_id);
"""

TRACK_FIELDS = (
    "id", "folder_id", "path", "title", "artist", "album", "duration", "embedded",
    "lyrics_file", "lyrics_owner", "lyrics_sync", "lyrics_source", "target_lang",
    "status", "error", "updated_at",
)

STATUSES = ("has-lyrics", "embedded", "missing", "error")

# How good a song's lyrics are: none, plain text, synced in the audio file, line by line, word by word.
_LEVEL = ("CASE WHEN status = 'embedded' THEN 2 WHEN status = 'missing' THEN 0 "
          "ELSE CASE lyrics_sync WHEN 'word' THEN 4 WHEN 'line' THEN 3 WHEN 'plain' THEN 1 ELSE 0 END END")
_BY_ARTIST = "artist COLLATE NOCASE, album COLLATE NOCASE, path"
SORTS = {  # unreadable files come last, except in the artist orders
    "artist": _BY_ARTIST,
    "artist-desc": _BY_ARTIST.replace("artist COLLATE NOCASE", "artist COLLATE NOCASE DESC"),  # albums stay in order
    "lyrics-worst": f"status = 'error', {_LEVEL}, {_BY_ARTIST}",
    "lyrics-best": f"status = 'error', {_LEVEL} DESC, {_BY_ARTIST}",
    "translated": f"status = 'error', target_lang IS NULL, target_lang, {_BY_ARTIST}",
    "untranslated": f"status = 'error', target_lang IS NOT NULL, {_LEVEL} DESC, {_BY_ARTIST}",
}

LYRICS = {  # what kind of lyrics a song has; songs without any match none of these
    "word": "lyrics_sync = 'word'",
    "line": "lyrics_sync = 'line'",
    "plain": "lyrics_sync = 'plain'",
    "translated": "target_lang IS NOT NULL",
    "untranslated": "status IN ('has-lyrics', 'embedded') AND target_lang IS NULL",
}


@dataclass
class ScanProgress:
    total: int = 0
    done: int = 0
    changed: int = 0
    removed: int = 0
    current: str | None = None


def find_lyrics_file(audio: str) -> str | None:
    stem = os.path.splitext(audio)[0]
    for ext in LYRIC_EXTS:
        if os.path.exists(stem + ext):
            return stem + ext
    return None


def read_lyrics_file(path: str, *, layers: bool = False) -> list[LyricLine]:
    """Lines of a .lrc/.elrc/.ttml file.

    With ``layers``, a TTML file's romanization and translation follow each
    line at the same time, the way a stacked .lrc shows them.
    """
    with open(path, encoding="utf-8", errors="replace") as fh:
        text = fh.read(4 * 1024 * 1024)
    if not path.lower().endswith(".ttml"):
        return parse_lrc(text)
    try:
        if not layers:
            return parse_ttml(text)[0]
        lines, roman, trans = parse_ttml_layers(text)
    except TTMLError:
        return []
    out: list[LyricLine] = []
    for line, r, t in zip(lines, roman, trans):
        out.append(line)
        out.extend(LyricLine(line.time, extra) for extra in (r, t) if extra)
    return out


def describe_lyrics_file(path: str) -> dict[str, Any]:
    """owner, sync level, source and translation of a lyrics file."""
    header = read_own_header(path) if not path.lower().endswith(".elrc") else None
    try:
        lines = read_lyrics_file(path)
    except OSError:
        lines = []
    synced = any(l.time is not None for l in lines)
    info: dict[str, Any] = {
        "lyrics_owner": "ours" if header else "user",
        "lyrics_sync": sync_level(lines, synced) if lines else None,
        "lyrics_source": header.get("source") if header else None,
        "target_lang": None,
    }
    if header and header.get("target-lang", "-") != "-":
        info["target_lang"] = header["target-lang"]
    return info


class Library:
    """Thread-safe access to the index database."""

    def __init__(self, path: str):
        self.path = path
        if path != ":memory:":
            os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA foreign_keys = ON")
        self._db.execute("PRAGMA journal_mode = WAL")
        self._db.executescript(SCHEMA)
        if "url" not in [r["name"] for r in self._db.execute("PRAGMA table_info(folders)")]:
            self._db.execute("ALTER TABLE folders ADD COLUMN url TEXT")  # made before 0.6
        self._lock = threading.RLock()

    def close(self) -> None:
        with self._lock:
            self._db.close()

    # -- folders ---------------------------------------------------------------

    def folders(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._db.execute(
                "SELECT f.id, f.path, f.url, COUNT(t.id) AS tracks, "
                "SUM(t.status = 'missing') AS missing "
                "FROM folders f LEFT JOIN tracks t ON t.folder_id = f.id "
                "GROUP BY f.id ORDER BY f.path"
            ).fetchall()
        return [{"id": r["id"], "path": r["path"], "url": r["url"], "tracks": r["tracks"] or 0,
                 "missing": r["missing"] or 0} for r in rows]

    def subfolders(self, folder_id: int) -> list[dict[str, Any]]:
        """Every folder with songs under a music folder, parents first; counts include deeper ones."""
        with self._lock:
            rows = self._db.execute(
                "SELECT t.path, t.status, f.path AS root FROM tracks t JOIN folders f ON f.id = t.folder_id "
                "WHERE f.id = ?", (folder_id,)).fetchall()
        found: dict[tuple[str, ...], dict[str, Any]] = {}
        for r in rows:
            parts = os.path.dirname(os.path.relpath(r["path"], r["root"])).split(os.sep)
            for depth in range(1, len(parts) + 1 if parts[0] else 1):
                node = found.setdefault(tuple(parts[:depth]), {"tracks": 0, "missing": 0})
                node["tracks"] += 1
                node["missing"] += r["status"] == "missing"
        ordered = sorted(found.items(), key=lambda kv: [(p.casefold(), p) for p in kv[0]])
        return [{"path": "/".join(parts), **node} for parts, node in ordered]

    def add_folder(self, path: str, url: str | None = None) -> dict[str, Any]:
        path = os.path.abspath(os.path.expanduser(path))
        if not os.path.isdir(path):
            raise ValueError(f"not a folder: {path}")
        with self._lock, self._db:
            self._db.execute(
                "INSERT INTO folders(path, url) VALUES (?, ?) "
                "ON CONFLICT(path) DO UPDATE SET url = COALESCE(excluded.url, url)", (path, url))
            row = self._db.execute("SELECT id, path FROM folders WHERE path = ?", (path,)).fetchone()
        return {"id": row["id"], "path": row["path"]}

    def remove_folder(self, folder_id: int) -> bool:
        with self._lock, self._db:
            cur = self._db.execute("DELETE FROM folders WHERE id = ?", (folder_id,))
        return cur.rowcount > 0

    # -- tracks ----------------------------------------------------------------

    def _row(self, row: sqlite3.Row) -> dict[str, Any]:
        return {k: row[k] for k in TRACK_FIELDS}

    def _where(self, status: str | None, folder_id: int | None, subfolder: str | None,
               query: str | None = None, lyrics: str | None = None) -> tuple[str, list[Any]]:
        where, args = [], []
        if lyrics:
            where.append(LYRICS[lyrics])
        if status:
            where.append("status = ?")
            args.append(status)
        if folder_id is not None:
            where.append("folder_id = ?")
            args.append(folder_id)
        if subfolder:
            root = next((f["path"] for f in self.folders() if f["id"] == folder_id), None)
            if root is None:
                raise ValueError("a subfolder needs the music folder it is in")
            prefix = os.path.join(root, *subfolder.split("/"), "")
            where.append("substr(path, 1, ?) = ?")  # not LIKE: names may contain % and _
            args += [len(prefix), prefix]
        if query:
            where.append("(title LIKE ? OR artist LIKE ? OR album LIKE ? OR path LIKE ?)")
            args += [f"%{query}%"] * 4
        return ("WHERE " + " AND ".join(where)) if where else "", args

    def tracks(
        self,
        *,
        status: str | None = None,
        query: str | None = None,
        folder_id: int | None = None,
        subfolder: str | None = None,
        lyrics: str | None = None,
        sort: str = "artist",
        offset: int = 0,
        limit: int = 200,
    ) -> tuple[list[dict[str, Any]], int]:
        clause, args = self._where(status, folder_id, subfolder, query, lyrics)
        with self._lock:
            total = self._db.execute(f"SELECT COUNT(*) FROM tracks {clause}", args).fetchone()[0]
            rows = self._db.execute(
                f"SELECT * FROM tracks {clause} "
                f"ORDER BY {SORTS[sort]} "
                "LIMIT ? OFFSET ?",
                [*args, max(1, min(limit, 1000)), max(0, offset)],
            ).fetchall()
        return [self._row(r) for r in rows], total

    def track(self, track_id: int) -> dict[str, Any] | None:
        with self._lock:
            row = self._db.execute("SELECT * FROM tracks WHERE id = ?", (track_id,)).fetchone()
        return self._row(row) if row else None

    def ids(self, *, status: str | None = None, folder_id: int | None = None,
            subfolder: str | None = None) -> list[int]:
        clause, args = self._where(status, folder_id, subfolder)
        with self._lock:
            return [r[0] for r in self._db.execute(f"SELECT id FROM tracks {clause} ORDER BY path", args)]

    def counts(self) -> dict[str, int]:
        with self._lock:
            rows = self._db.execute("SELECT status, COUNT(*) FROM tracks GROUP BY status").fetchall()
        counts = {s: 0 for s in STATUSES}
        counts.update({r[0]: r[1] for r in rows})
        counts["all"] = sum(counts[s] for s in STATUSES)
        return counts

    # -- scanning --------------------------------------------------------------

    def _inspect(self, path: str, st: os.stat_result) -> dict[str, Any]:
        info: dict[str, Any] = {
            "mtime": int(st.st_mtime), "size": st.st_size,
            "title": None, "artist": None, "album": None, "duration": None,
            "embedded": "none", "lyrics_file": None, "lyrics_owner": None,
            "lyrics_sync": None, "lyrics_source": None, "target_lang": None,
            "error": None, "lyrics_mtime": None,
        }
        try:
            meta, embedded = read_track(path)
            info.update(title=meta.title, artist=meta.artist, album=meta.album,
                        duration=meta.duration)
            if embedded and embedded.text:
                info["embedded"] = "synced" if embedded.synced else "plain"
        except (OSError, ValueError, MutagenError) as exc:
            info["error"] = str(exc)
        info.update(self._lyrics_state(path))
        if info["error"]:
            info["status"] = "error"
        elif info["lyrics_file"]:
            info["status"] = "has-lyrics"
        elif info["embedded"] == "synced":
            info["status"] = "embedded"
        else:
            info["status"] = "missing"
        return info

    @staticmethod
    def _lyrics_state(path: str) -> dict[str, Any]:
        lyrics = find_lyrics_file(path)
        if not lyrics:
            return {"lyrics_file": None, "lyrics_owner": None, "lyrics_sync": None,
                    "lyrics_source": None, "target_lang": None, "lyrics_mtime": None}
        state = describe_lyrics_file(lyrics)
        state["lyrics_file"] = lyrics
        try:
            state["lyrics_mtime"] = int(os.stat(lyrics).st_mtime)
        except OSError:
            state["lyrics_mtime"] = None
        return state

    def _upsert(self, folder_id: int, path: str, info: dict[str, Any]) -> None:
        cols = ["folder_id", "path", *info.keys(), "updated_at"]
        vals = [folder_id, path, *info.values(), time.time()]
        updates = ", ".join(f"{c} = excluded.{c}" for c in cols if c != "path")
        self._db.execute(
            f"INSERT INTO tracks({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))}) "
            f"ON CONFLICT(path) DO UPDATE SET {updates}",
            vals,
        )

    def refresh_track(self, track_id: int) -> dict[str, Any] | None:
        """Re-read one song and its lyrics file (after writing lyrics)."""
        track = self.track(track_id)
        if not track:
            return None
        try:
            st = os.stat(track["path"])
        except OSError:
            with self._lock, self._db:
                self._db.execute("DELETE FROM tracks WHERE id = ?", (track_id,))
            return None
        info = self._inspect(track["path"], st)
        with self._lock, self._db:
            self._upsert(track["folder_id"], track["path"], info)
        return self.track(track_id)

    def scan(
        self,
        folder_id: int | None = None,
        progress: Callable[[ScanProgress], None] | None = None,
        stop: threading.Event | None = None,
    ) -> ScanProgress:
        """Index every song under the folder(s); only changed files are read."""
        state = ScanProgress()
        folders = [f for f in self.folders() if folder_id is None or f["id"] == folder_id]
        for folder in folders:
            if not os.path.isdir(folder["path"]):
                continue
            files = iter_audio_files(folder["path"], recursive=True)
            state.total += len(files)
            with self._lock:
                known = {
                    r["path"]: (r["mtime"], r["size"], r["lyrics_file"], r["lyrics_mtime"])
                    for r in self._db.execute(
                        "SELECT path, mtime, size, lyrics_file, lyrics_mtime FROM tracks "
                        "WHERE folder_id = ?", (folder["id"],))
                }
            batch = 0
            for path in files:
                if stop is not None and stop.is_set():
                    return state
                state.current = path
                try:
                    st = os.stat(path)
                except OSError:
                    state.done += 1
                    continue
                old = known.get(path)
                if old and old[0] == int(st.st_mtime) and old[1] == st.st_size \
                        and self._lyrics_unchanged(path, old[2], old[3]):
                    state.done += 1
                    continue
                info = self._inspect(path, st)
                with self._lock:
                    self._upsert(folder["id"], path, info)
                batch += 1
                state.changed += 1
                state.done += 1
                if batch >= 100:
                    with self._lock:
                        self._db.commit()
                    batch = 0
                if progress:
                    progress(state)
            if not os.path.isdir(folder["path"]):
                continue  # disconnected during the scan: its songs are not gone
            present = set(files)
            gone = [p for p in known if p not in present]
            with self._lock, self._db:
                self._db.executemany("DELETE FROM tracks WHERE path = ?", [(p,) for p in gone])
            state.removed += len(gone)
            if progress:
                progress(state)
        state.current = None
        return state

    @staticmethod
    def _lyrics_unchanged(path: str, old_file: str | None, old_mtime: int | None) -> bool:
        current = find_lyrics_file(path)
        if current != old_file:
            return False
        if current is None:
            return True
        try:
            return int(os.stat(current).st_mtime) == old_mtime
        except OSError:
            return False

    def iter_paths(self, ids: list[int]) -> Iterator[tuple[int, str]]:
        for track_id in ids:
            track = self.track(track_id)
            if track:
                yield track_id, track["path"]
