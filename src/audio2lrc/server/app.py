"""The local API behind the desktop app and Docker's web interface (FastAPI).

For the desktop app it only serves this computer: requests must name 127.0.0.1/localhost as the
host (which defeats DNS-rebinding pages), and every /api call except
/api/health needs the per-launch token.  The token is handed to the web UI
inside index.html; other websites can't read that page, so they can't learn
it.

With a ``password`` (Docker) it answers any host, but every page and call except
/api/health needs that password (HTTP Basic), and /api calls still need the
token, so another website can't act for a signed-in browser.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import os
import secrets
import sys
import threading
from contextlib import asynccontextmanager
from dataclasses import replace
from typing import Any, Literal

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, ValidationError

from audio2lrc import __version__
from audio2lrc.core import (
    ProcessOptions,
    lookup_file,
    process_file,
    remove_stale_own_files,
    song_lock,
    write_lyrics,
)
from audio2lrc.lrc.parser import looks_synced, parse_lrc
from audio2lrc.lrc.ttml import TTMLError, parse_ttml
from audio2lrc.models import ResolvedLyrics, TrackMetadata, LyricLine
from audio2lrc.providers.registry import DEFAULT_ORDER, build_providers, max_sync
from audio2lrc.server import network, updates
from audio2lrc.server.jobs import Job, JobManager
from audio2lrc.server.library import LYRICS, SORTS, STATUSES, Library, read_lyrics_file
from audio2lrc.settings import Settings, SettingsError, save_config

LOCAL_HOSTS = {"127.0.0.1", "localhost", "[::1]"}
TOKEN_HEADER = "x-audio2lrc-token"
STATIC_DIR = os.path.join(os.path.dirname(__file__), "static")


class WriteOptions(BaseModel):
    target_lang: str | None = None
    romanize: bool = False
    format: Literal["lrc", "ttml"] = "lrc"
    word_timing: bool | None = None
    overwrite: bool = False  # replace lyrics files audio2lrc did not write


class FolderIn(BaseModel):
    path: str


class ScanIn(BaseModel):
    folder_id: int | None = None


class ApplyIn(BaseModel):
    index: int = Field(ge=0)
    options: WriteOptions = WriteOptions()


class ManualIn(BaseModel):
    text: str = Field(min_length=1, max_length=1_000_000)
    options: WriteOptions = WriteOptions()


class BatchIn(BaseModel):
    ids: list[int] | None = None
    status: str | None = None
    folder_id: int | None = None
    subfolder: str | None = None  # inside folder_id, with / between names
    options: WriteOptions = WriteOptions()


def _line(line: LyricLine) -> dict[str, Any]:
    out: dict[str, Any] = {"time": line.time, "text": line.text}
    if line.words:
        out["words"] = [{"time": w.time, "text": w.text} for w in line.words]
    if line.end is not None:
        out["end"] = line.end
    return out


def _host_name(host: str) -> str:
    if host.startswith("["):
        return host.split("]")[0] + "]"
    return host.rsplit(":", 1)[0] if ":" in host else host


def _password_ok(header: str, password: str) -> bool:
    """Check an ``Authorization: Basic`` header; any user name will do."""
    scheme, _, value = header.partition(" ")
    if scheme.lower() != "basic":
        return False
    try:
        given = base64.b64decode(value, validate=True).partition(b":")[2]
    except (binascii.Error, ValueError):
        return False
    return secrets.compare_digest(given, password.encode())


def create_app(
    library: Library,
    *,
    token: str,
    config_path: str | None = None,
    settings: Settings | None = None,
    static_dir: str | None = STATIC_DIR,
    password: str | None = None,
    music_dir: str | None = None,  # Docker: the one folder, set outside the app like the settings
    rescan_seconds: float = 60.0,
) -> FastAPI:
    jobs = JobManager()

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        stop = threading.Event()
        if music_dir:
            folder = library.add_folder(music_dir)
            for old in library.folders():
                if old["id"] != folder["id"]:
                    library.remove_folder(old["id"])
            first = start_scan(folder["id"])
            threading.Thread(target=keep_fresh, args=(folder["id"], first, stop), daemon=True).start()
        yield
        stop.set()
        jobs.shutdown()

    app = FastAPI(title="audio2lrc", version=__version__, docs_url=None, redoc_url=None,
                  openapi_url=None, lifespan=lifespan)
    state: dict[str, Any] = {
        "settings": settings or Settings.load(config_path=config_path),
        "lookups": {},  # track id -> (meta, [ResolvedLyrics per alternative])
    }
    lookups_lock = threading.Lock()

    # -- guards ----------------------------------------------------------------

    @app.middleware("http")
    async def guard(request: Request, call_next):
        path = request.url.path
        if password:
            sent = request.headers.get("authorization", "")
            if path != "/api/health" and not _password_ok(sent, password):
                if sent:
                    await asyncio.sleep(1)  # slows down guessing
                return JSONResponse({"detail": "wrong password"}, status_code=401, headers={
                    "WWW-Authenticate": 'Basic realm="audio2lrc", charset="UTF-8"'})
        elif _host_name(request.headers.get("host", "")) not in LOCAL_HOSTS:
            return JSONResponse({"detail": "forbidden host"}, status_code=403)
        if path.startswith("/api/") and path != "/api/health":
            if request.headers.get(TOKEN_HEADER) != token:
                return JSONResponse({"detail": "missing or wrong token"}, status_code=401)
        response = await call_next(request)
        response.headers["X-Frame-Options"] = "DENY"
        return response

    def not_managed() -> None:
        if music_dir:
            raise HTTPException(403, "this is set in the container's configuration")

    def keep_fresh(folder_id: int, first: Job, stop: threading.Event) -> None:
        """Pick up songs and lyrics files that appear while the server runs."""
        while not stop.wait(rescan_seconds):
            if first.finished is None:
                continue
            try:
                library.scan(folder_id, stop=stop)
            except Exception as exc:  # a share that drops out must not end the updates
                sys.stderr.write(f"[audio2lrc] warning: could not update the song list: {exc}\n")

    def settings_now() -> Settings:
        return state["settings"]

    def options_for(w: WriteOptions) -> ProcessOptions:
        return ProcessOptions(
            settings=settings_now(),
            translate=bool(w.target_lang),
            target_lang=w.target_lang or None,
            romanize=w.romanize,
            word_timing=w.word_timing,
            output_format=w.format if (w.target_lang or w.romanize) else "lrc",
            keep=True,
        )

    def get_track(track_id: int) -> dict[str, Any]:
        track = library.track(track_id)
        if not track:
            raise HTTPException(404, "no such song")
        return track

    def current_track(track_id: int) -> dict[str, Any]:
        """The song as it is on disk now: the watcher or its owner may have added lyrics."""
        track = library.refresh_track(track_id)
        if not track:
            raise HTTPException(404, "no such song")
        return track

    def check_writable(track: dict[str, Any], w: WriteOptions) -> None:
        if track.get("lyrics_owner") == "user" and not w.overwrite:
            raise HTTPException(409, "this song has a lyrics file audio2lrc did not write; "
                                     "allow overwriting to replace it")

    def after_write(track_id: int, audio: str, result) -> dict[str, Any]:
        if not result.ok:
            raise HTTPException(422, (result.error or "could not write lyrics").splitlines()[0])
        remove_stale_own_files(audio, result.out_path)
        return library.refresh_track(track_id) or {}

    # -- basics ----------------------------------------------------------------

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        return {"ok": True, "version": __version__, "managed": bool(music_dir)}

    @app.get("/api/update")
    def update() -> dict[str, Any]:
        return {"version": updates.newer_version() if settings_now().check_updates else None}

    @app.get("/api/settings")
    def get_settings() -> dict[str, Any]:
        not_managed()  # they include API keys
        return settings_now().model_dump()

    @app.put("/api/settings")
    def put_settings(body: dict[str, Any]) -> dict[str, Any]:
        not_managed()
        merged = {**settings_now().model_dump(), **body}
        try:
            new = Settings(**merged)
        except ValidationError as exc:
            raise HTTPException(422, "; ".join(
                f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors())) from None
        try:
            save_config(new, config_path)
        except (OSError, SettingsError) as exc:
            raise HTTPException(500, f"could not save settings: {exc}") from None
        state["settings"] = new
        return new.model_dump()

    @app.get("/api/providers")
    def providers() -> list[dict[str, Any]]:
        registry = build_providers()
        return [{"key": k, "name": registry[k].name, "max_sync": max_sync(registry[k])}
                for k in DEFAULT_ORDER]

    # -- folders and scanning --------------------------------------------------

    def start_scan(folder_id: int | None) -> Job:
        def work(job: Job) -> None:
            def progress(p) -> None:
                job.total, job.done, job.ok = p.total, p.done, p.changed
                job.current = p.current
            unreachable = []
            for folder in library.folders():
                if not folder["url"] or folder_id not in (None, folder["id"]) \
                        or os.path.isdir(folder["path"]):
                    continue
                job.current = folder["url"]
                try:
                    # shortcut: assumes the system reconnects at the same path; if it
                    # doesn't, the folder must be added again.
                    if network.connect(folder["url"], job.cancel) != folder["path"]:
                        unreachable.append(f"{folder['url']} moved; remove it and add it again")
                except ValueError as exc:
                    unreachable.append(str(exc))
            result = library.scan(folder_id, progress, job.cancel)
            job.total, job.done, job.ok = result.total, result.done, result.changed
            job.note(f"scanned {result.total} songs, {result.changed} new or changed, "
                     f"{result.removed} removed")
            if unreachable and not job.cancel.is_set():
                raise ConnectionError("; ".join(unreachable))
        return jobs.submit("scan", work)

    @app.get("/api/folders")
    def folders() -> list[dict[str, Any]]:
        return library.folders()

    @app.post("/api/folders")
    def add_folder(body: FolderIn) -> dict[str, Any]:
        not_managed()
        try:
            url = network.parse_address(body.path)
            folder = library.add_folder(network.connect(url) if url else body.path, url)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
        job = start_scan(folder["id"])
        return {**folder, "job": job.to_dict()}

    @app.get("/api/folders/{folder_id}/subfolders")
    def subfolders(folder_id: int) -> list[dict[str, Any]]:
        return library.subfolders(folder_id)

    @app.delete("/api/folders/{folder_id}")
    def remove_folder(folder_id: int) -> dict[str, bool]:
        not_managed()
        if not library.remove_folder(folder_id):
            raise HTTPException(404, "no such folder")
        return {"ok": True}

    @app.post("/api/scan")
    def scan(body: ScanIn) -> dict[str, Any]:
        return start_scan(body.folder_id).to_dict()

    @app.get("/api/jobs")
    def list_jobs() -> list[dict[str, Any]]:
        return [j.to_dict() for j in jobs.list()]

    @app.get("/api/jobs/{job_id}")
    def get_job(job_id: int) -> dict[str, Any]:
        job = jobs.get(job_id)
        if not job:
            raise HTTPException(404, "no such job")
        return job.to_dict()

    @app.post("/api/jobs/{job_id}/cancel")
    def cancel_job(job_id: int) -> dict[str, bool]:
        return {"ok": jobs.cancel(job_id)}

    # -- songs -----------------------------------------------------------------

    @app.get("/api/tracks")
    def tracks(status: str | None = None, q: str | None = None, folder_id: int | None = None,
               subfolder: str | None = None, lyrics: str | None = None, sort: str = "artist",
               offset: int = 0, limit: int = 200) -> dict[str, Any]:
        if status and status not in STATUSES:
            raise HTTPException(422, f"status must be one of {', '.join(STATUSES)}")
        if lyrics and lyrics not in LYRICS:
            raise HTTPException(422, f"lyrics must be one of {', '.join(LYRICS)}")
        if sort not in SORTS:
            raise HTTPException(422, f"sort must be one of {', '.join(SORTS)}")
        try:
            items, total = library.tracks(status=status, query=q, folder_id=folder_id,
                                          subfolder=subfolder, lyrics=lyrics, sort=sort, offset=offset, limit=limit)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
        return {"items": items, "total": total, "counts": library.counts()}

    @app.get("/api/tracks/{track_id}")
    def track_detail(track_id: int) -> dict[str, Any]:
        track = get_track(track_id)
        lines: list[dict[str, Any]] = []
        if track["lyrics_file"]:
            try:
                lines = [_line(l) for l in read_lyrics_file(track["lyrics_file"], layers=True)]
            except OSError:
                lines = []
        return {**track, "lines": lines}

    @app.post("/api/tracks/{track_id}/lookup")
    def lookup(track_id: int) -> dict[str, Any]:
        track = get_track(track_id)
        result = lookup_file(track["path"], ProcessOptions(settings=settings_now()))
        if result.resolved is None:
            with lookups_lock:
                state["lookups"].pop(track_id, None)
            return {"alternatives": [], "error": result.error}
        best = result.resolved
        choices = [best] + [
            ResolvedLyrics(source=a.source, lines=a.lines, unsynced=a.unsynced,
                           confidence=a.confidence, matched=a.matched, attribution=a.attribution)
            for a in best.alternatives
        ]
        with lookups_lock:
            state["lookups"][track_id] = (result.meta, choices)
        return {
            "alternatives": [
                {"index": i, "source": c.source, "sync": c.sync, "confidence": c.confidence,
                 "matched": c.matched, "attribution": c.attribution,
                 "lines": [_line(l) for l in c.lines]}
                for i, c in enumerate(choices)
            ],
            "error": None,
        }

    @app.post("/api/tracks/{track_id}/apply")
    def apply(track_id: int, body: ApplyIn) -> dict[str, Any]:
        with lookups_lock:
            found = state["lookups"].get(track_id)
        if not found or body.index >= len(found[1]):
            raise HTTPException(409, "look the song up first")
        meta, choices = found
        chosen = replace(choices[body.index], alternatives=[])
        with song_lock(get_track(track_id)["path"]):
            track = current_track(track_id)
            check_writable(track, body.options)
            result = write_lyrics(track["path"], meta, chosen, options_for(body.options))
            return after_write(track_id, track["path"], result)

    @app.post("/api/tracks/{track_id}/manual")
    def manual(track_id: int, body: ManualIn) -> dict[str, Any]:
        track = get_track(track_id)
        check_writable(track, body.options)
        text = body.text.strip()
        if text.startswith("<"):
            try:
                lines, _ = parse_ttml(text)
            except TTMLError as exc:
                raise HTTPException(422, str(exc)) from None
            synced = True
        else:
            lines = parse_lrc(text)
            synced = looks_synced(text)
        if not lines:
            raise HTTPException(422, "no lyrics in the text")
        meta = TrackMetadata(title=track["title"], artist=track["artist"], album=track["album"],
                             duration=track["duration"])
        resolved = ResolvedLyrics(source="manual", lines=lines, unsynced=not synced)
        with song_lock(track["path"]):
            check_writable(current_track(track_id), body.options)
            result = write_lyrics(track["path"], meta, resolved, options_for(body.options))
            return after_write(track_id, track["path"], result)

    @app.post("/api/batch")
    def batch(body: BatchIn) -> dict[str, Any]:
        if body.ids is not None:
            ids = body.ids
        else:
            if body.status and body.status not in STATUSES:
                raise HTTPException(422, f"status must be one of {', '.join(STATUSES)}")
            try:
                ids = library.ids(status=body.status, folder_id=body.folder_id, subfolder=body.subfolder)
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from None
        options = replace(options_for(body.options), provider="auto")  # ask every source

        def work(job: Job) -> None:
            job.total = len(ids)
            for track_id in ids:
                if job.cancel.is_set():
                    return
                track = library.track(track_id)
                job.done += 1
                if not track:
                    continue
                job.current = track["path"]
                with song_lock(track["path"]):
                    # Lyrics may have appeared since the last scan or while the job waited.
                    track = library.refresh_track(track_id)
                    if not track or (body.ids is None and body.status and track["status"] != body.status):
                        continue
                    if track.get("lyrics_owner") == "user" and not body.options.overwrite:
                        job.skipped += 1
                        continue
                    result = process_file(track["path"], options)
                    if result.ok:
                        job.ok += 1
                        remove_stale_own_files(track["path"], result.out_path)
                    else:
                        job.failed += 1
                        job.note((result.error or "failed").splitlines()[0])
                    library.refresh_track(track_id)

        return jobs.submit("batch", work).to_dict()

    # -- the web UI ------------------------------------------------------------

    index_path = os.path.join(static_dir, "index.html") if static_dir else None

    @app.get("/", response_class=HTMLResponse)
    def index() -> Response:
        if not index_path or not os.path.exists(index_path):
            return HTMLResponse("<!doctype html><p>audio2lrc is running. The web UI is not "
                                "built: run <code>pnpm build</code> in <code>web/</code>.</p>")
        with open(index_path, encoding="utf-8") as fh:
            html = fh.read()
        meta = f'<meta name="audio2lrc-token" content="{token}">'
        return HTMLResponse(html.replace("<head>", f"<head>{meta}", 1),
                            headers={"Cache-Control": "no-store"})

    @app.get("/favicon.svg", include_in_schema=False)
    def favicon() -> Response:
        path = os.path.join(static_dir, "favicon.svg") if static_dir else None
        if not path or not os.path.exists(path):
            raise HTTPException(404)
        with open(path, "rb") as fh:
            return Response(fh.read(), media_type="image/svg+xml")

    if static_dir and os.path.isdir(os.path.join(static_dir, "assets")):
        app.mount("/assets", StaticFiles(directory=os.path.join(static_dir, "assets")), name="assets")

    return app
