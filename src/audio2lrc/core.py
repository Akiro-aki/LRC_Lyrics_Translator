"""Front-end independent processing API.

The CLI, the TUI and the server all go through these functions.  Nothing here
prints or reads argparse values: progress is reported through an ``on_event``
callback and the outcome is returned as a :class:`ProcessResult`.
"""

from __future__ import annotations

import os
import threading
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from typing import Callable, Iterable, Iterator, Literal

from mutagen import MutagenError

from audio2lrc.audio.tags import read_track
from audio2lrc.lrc.ttml import own_header, read_own_header, render_ttml
from audio2lrc.lrc.writer import render_lrc
from audio2lrc.models import (
    LyricLine,
    LyricsNotFoundError,
    ResolvedLyrics,
    TrackMetadata,
    TranslationError,
)
from audio2lrc.providers.registry import build_providers
from audio2lrc.resolve import resolve, resolve_from_url
from audio2lrc.settings import Settings
from audio2lrc.translate import (
    GeminiTranslator,
    GoogleTranslator,
    LibreTranslateTranslator,
    OpenAITranslator,
    Translator,
    translate_batched,
)
from audio2lrc.translate.romanize import romanize_lines

AUDIO_EXTENSIONS = frozenset({
    ".mp3", ".flac", ".m4a", ".mp4", ".ogg", ".oga", ".opus",
    ".wav", ".aiff", ".aif", ".aac", ".wv", ".ape", ".mpc", ".spx",
})

# Matches at or above the acceptance threshold but below this get a warning.
LOW_CONFIDENCE_WARNING = 0.75

EventLevel = Literal["info", "note", "warning", "error"]
OutputFormat = Literal["lrc", "ttml"]
FailureKind = Literal["read", "no-lyrics", "translation", "write"]


@dataclass(frozen=True)
class Event:
    level: EventLevel
    message: str
    path: str | None = None  # the audio file or link the event is about


EventHandler = Callable[[Event], None]


@dataclass
class ProcessOptions:
    """What to do with one track.  ``None`` fields fall back to ``settings``."""

    settings: Settings = field(default_factory=Settings)
    provider: str | None = None
    min_confidence: float | None = None
    prefer_embedded: bool = False
    prefer_external: bool = False
    translate: bool = False
    target_lang: str | None = None
    source_lang: str | None = None
    romanize: bool = False
    translator: str | None = None
    api_key: str | None = None
    out: str | None = None  # output path; default is next to the audio file
    write: bool = True  # False: build the .lrc text but do not write it
    word_timing: bool | None = None  # Enhanced LRC word tags; None: settings
    output_format: OutputFormat = "lrc"  # "ttml": layered translation/romanization
    keep: bool = False  # mark the file as chosen by a person: the watcher won't redo it

    def validate(self) -> None:
        if self.translate and not self.target_lang:
            raise ValueError("a target language is required when translating")

    @property
    def effective_provider(self) -> str:
        return (self.provider or self.settings.lyrics_provider).strip().lower()

    @property
    def effective_word_timing(self) -> bool:
        if self.word_timing is not None:
            return self.word_timing
        return self.settings.word_timing

    @property
    def effective_min_confidence(self) -> float | None:
        if self.min_confidence is not None:
            return self.min_confidence
        return self.settings.min_confidence


@dataclass
class ProcessResult:
    ok: bool
    input: str  # audio path or link
    meta: TrackMetadata | None = None
    resolved: ResolvedLyrics | None = None
    lines: list[LyricLine] = field(default_factory=list)  # output lines
    lrc: str | None = None  # rendered file text (.lrc, or .ttml when format is "ttml")
    out_path: str | None = None  # set once the file was written
    detected_lang: str | None = None
    error: str | None = None
    failure: FailureKind | None = None  # what went wrong, when not ok
    format: OutputFormat | None = None  # format of ``lrc`` (the rendered text)


@dataclass
class BatchResult:
    results: list[ProcessResult] = field(default_factory=list)

    @property
    def ok(self) -> int:
        return sum(1 for r in self.results if r.ok)

    @property
    def failed(self) -> int:
        return len(self.results) - self.ok


# -- helpers -----------------------------------------------------------------


def normalize_lang(lang: str | None) -> str | None:
    if not lang:
        return None
    return lang.strip().lower().split("-")[0].split("_")[0]


def build_translator(
    settings: Settings | None = None,
    backend: str | None = None,
    api_key: str | None = None,
) -> Translator:
    s = settings or Settings()
    backend = (backend or s.translator_backend).strip().lower()
    if backend == "libretranslate":
        return LibreTranslateTranslator(
            url=s.libretranslate_url, api_key=api_key or s.libretranslate_api_key
        )
    if backend == "openai":
        return OpenAITranslator(
            api_key=api_key or s.openai_api_key,
            base_url=s.openai_base_url,
            model=s.openai_model,
        )
    if backend == "gemini":
        return GeminiTranslator(
            api_key=api_key or s.gemini_api_key,
            model=s.gemini_model,
            tpm=s.gemini_tpm,
            rpm=s.gemini_rpm,
            base_url=s.gemini_base_url,
        )
    return GoogleTranslator()


def output_path(audio: str, out: str | None = None) -> str:
    if out:
        return out
    stem, _ = os.path.splitext(audio)
    return f"{stem}.lrc"


def link_output_path(meta: TrackMetadata, out: str | None = None) -> str:
    if out:
        return out
    title = (meta.title or "lyrics").strip().replace("/", "_")
    return f"{title}.lrc"


def is_audio_file(path: str) -> bool:
    return os.path.splitext(path)[1].lower() in AUDIO_EXTENSIONS


def iter_audio_files(root: str, recursive: bool = False) -> list[str]:
    files: list[str] = []
    if recursive:
        for dirpath, dirnames, names in os.walk(root):
            dirnames.sort()
            for name in sorted(names):
                if is_audio_file(name):
                    files.append(os.path.join(dirpath, name))
    else:
        for name in sorted(os.listdir(root)):
            full = os.path.join(root, name)
            if os.path.isfile(full) and is_audio_file(name):
                files.append(full)
    return files


_busy_songs: set[str] = set()
_song_free = threading.Condition()


@contextmanager
def song_lock(audio: str) -> Iterator[None]:
    """Hold one song, so the watcher and the web interface never write it at the same time."""
    with _song_free:
        _song_free.wait_for(lambda: audio not in _busy_songs)
        _busy_songs.add(audio)
    try:
        yield
    finally:
        with _song_free:
            _busy_songs.discard(audio)
            _song_free.notify_all()


def remove_stale_own_files(audio: str, keep: str | None) -> list[str]:
    """Delete audio2lrc's own .lrc/.ttml for a song, except ``keep``.

    After switching formats this makes sure a player never prefers an old
    file.  Files without audio2lrc's header are never removed.
    """
    removed: list[str] = []
    stem = os.path.splitext(audio)[0]
    for ext in (".lrc", ".ttml"):
        path = stem + ext
        if path == keep or not os.path.exists(path) or read_own_header(path) is None:
            continue
        try:
            os.remove(path)
            removed.append(path)
        except OSError:
            continue
    return removed


def _skip_indices(lines: list[LyricLine]) -> set[int]:
    skip: set[int] = set()
    for i, line in enumerate(lines):
        if not line.text.strip() or (line.time is None and line.text.startswith("[")):
            skip.add(i)
    return skip


@dataclass
class TextLayers:
    """Translation and romanization per lyric line, aligned with the lines.

    An entry is None where a line has no layer text: section markers and
    empty lines, or where the result equals the original.
    """

    translations: list[str | None] | None = None
    romanizations: list[str | None] | None = None
    detected_lang: str | None = None
    note: str | None = None  # e.g. why the translation was skipped


def build_layers(
    lines: list[LyricLine],
    *,
    translate: bool,
    romanize: bool,
    source_lang: str | None,
    target_lang: str | None,
    translator: Translator | None = None,
) -> TextLayers:
    """Translate and/or romanize every line.  Raises TranslationError."""
    layers = TextLayers()
    texts = [l.text for l in lines]
    if translate:
        skip = _skip_indices(lines)
        translated, detected = translate_batched(
            translator or build_translator(), texts, source_lang, target_lang
        )
        detected = normalize_lang(detected)
        layers.detected_lang = detected
        target = normalize_lang(target_lang)
        if detected and target and detected == target:
            layers.note = (
                f"source and target language are the same ({detected}); "
                "translation skipped, original lyrics kept"
            )
        else:
            layers.translations = [
                None if i in skip or t == texts[i] else t for i, t in enumerate(translated)
            ]
    if romanize:
        layers.romanizations = [
            None if r == texts[i] else r for i, r in enumerate(romanize_lines(texts))
        ]
    return layers


def stack_layers(lines: list[LyricLine], layers: TextLayers) -> list[LyricLine]:
    """One LRC line list: each original line, then its romanization and translation."""
    out: list[LyricLine] = []
    for i, line in enumerate(lines):
        out.append(line)
        for layer in (layers.romanizations, layers.translations):
            if layer is not None and layer[i] is not None:
                out.append(LyricLine(line.time, layer[i]))
    return out


def build_output_lines(
    lines: list[LyricLine],
    *,
    translate: bool,
    romanize: bool,
    source_lang: str | None,
    target_lang: str | None,
    translator: Translator | None = None,
) -> tuple[list[LyricLine], str | None, str | None, bool]:
    """Apply translation/romanization, returning (lines, detected, note, romanized).

    romanized is True when romanization was requested.
    """
    if not translate and not romanize:
        return lines, None, None, False
    layers = build_layers(lines, translate=translate, romanize=romanize,
                          source_lang=source_lang, target_lang=target_lang,
                          translator=translator)
    return stack_layers(lines, layers), layers.detected_lang, layers.note, romanize


# -- pipeline ----------------------------------------------------------------


class _Emitter:
    def __init__(self, handler: EventHandler | None, path: str):
        self.handler = handler
        self.path = path

    def __call__(self, level: EventLevel, message: str) -> None:
        if self.handler is not None:
            self.handler(Event(level, message, self.path))


def _resolve(
    meta: TrackMetadata,
    embedded,
    options: ProcessOptions,
    *,
    exhaustive: bool = False,
    provider: str | None = None,
) -> ResolvedLyrics:
    return resolve(
        meta,
        embedded,
        prefer_embedded=options.prefer_embedded,
        prefer_external=options.prefer_external,
        provider=provider or options.effective_provider,
        cache_dir=options.settings.cache_dir,
        min_confidence=options.effective_min_confidence,
        providers=build_providers(betterlyrics_api_key=options.settings.betterlyrics_api_key),
        order=options.settings.providers,
        timeout=options.settings.provider_timeout,
        concurrency=options.settings.provider_concurrency,
        exhaustive=exhaustive,
    )


@dataclass
class LookupResult:
    """Every verified lyrics result for one file, nothing written."""

    input: str
    meta: TrackMetadata | None = None
    resolved: ResolvedLyrics | None = None
    error: str | None = None


def lookup_file(audio: str, options: ProcessOptions | None = None) -> LookupResult:
    """Ask every enabled provider (no early stop) and return all alternatives.

    The embedded lyrics, if any, are included as an alternative.  Used by the
    desktop app's "choose another version" picker.
    """
    options = options or ProcessOptions()
    result = LookupResult(input=audio)
    try:
        meta, embedded = read_track(audio)
    except (OSError, ValueError, MutagenError) as exc:
        result.error = f"{audio}: {exc}"
        return result
    result.meta = meta
    lookup_options = replace(options, prefer_embedded=False, prefer_external=True)
    try:
        result.resolved = _resolve(meta, embedded, lookup_options, exhaustive=True, provider="auto")
    except LyricsNotFoundError as exc:
        result.error = str(exc)
    return result


def write_lyrics(
    audio: str,
    meta: TrackMetadata,
    resolved: ResolvedLyrics,
    options: ProcessOptions | None = None,
    on_event: EventHandler | None = None,
) -> ProcessResult:
    """Translate (if asked) and write already-chosen lyrics for an audio file."""
    options = options or ProcessOptions()
    try:
        options.validate()
    except ValueError as exc:
        return ProcessResult(ok=False, input=audio, error=str(exc), failure="read")
    emit = _Emitter(on_event, audio)
    result = ProcessResult(ok=False, input=audio, meta=meta)
    return _finish(result, resolved, meta, options, emit,
                   output_path(audio, options.out), error_prefix=f"{audio}: ")


def process_file(
    audio: str,
    options: ProcessOptions | None = None,
    on_event: EventHandler | None = None,
) -> ProcessResult:
    """Read an audio file's tags, find lyrics, translate, and write the .lrc."""
    options = options or ProcessOptions()
    emit = _Emitter(on_event, audio)
    result = ProcessResult(ok=False, input=audio)

    def fail(message: str, kind: FailureKind) -> ProcessResult:
        result.error = message
        result.failure = kind
        emit("error", message)
        return result

    try:
        options.validate()
        meta, embedded = read_track(audio)
    except (OSError, ValueError, MutagenError) as exc:
        return fail(f"{audio}: {exc}", "read")
    result.meta = meta

    if meta.filename_guess:
        emit("info", f"low confidence: guessed artist/title from filename "
                     f"({meta.artist} - {meta.title})")
    emit("info", f"metadata: {meta.artist or '?'} - {meta.title or '?'}"
                 + (f" ({meta.duration:.1f}s)" if meta.duration else ""))
    if embedded:
        kind = "synced" if embedded.synced else "unsynced"
        emit("info", f"embedded lyrics found ({kind}, from {embedded.note})")

    try:
        resolved = _resolve(meta, embedded, options)
    except LyricsNotFoundError as exc:
        return fail(f"{audio}: {exc}", "no-lyrics")

    return _finish(result, resolved, meta, options, emit,
                   output_path(audio, options.out), error_prefix=f"{audio}: ")


def process_link(
    url: str,
    options: ProcessOptions | None = None,
    on_event: EventHandler | None = None,
) -> ProcessResult:
    """Fetch lyrics from an LRCLIB song link, translate, and write the .lrc."""
    options = options or ProcessOptions()
    emit = _Emitter(on_event, url)
    result = ProcessResult(ok=False, input=url)
    try:
        options.validate()
        resolved, meta = resolve_from_url(url)
    except (LyricsNotFoundError, ValueError) as exc:
        result.error = str(exc)
        result.failure = "no-lyrics"
        emit("error", result.error)
        return result
    result.meta = meta
    return _finish(result, resolved, meta, options, emit,
                   link_output_path(meta, options.out), error_prefix="")


def _finish(
    result: ProcessResult,
    resolved: ResolvedLyrics,
    meta: TrackMetadata,
    options: ProcessOptions,
    emit: _Emitter,
    out_path: str,
    *,
    error_prefix: str,
) -> ProcessResult:
    result.resolved = resolved
    emit("info", f"source: {resolved.source} "
                 f"({'synced' if not resolved.unsynced else 'unsynced'}, "
                 f"{len(resolved.lines)} lines)")
    for note in resolved.notes:
        emit("note", note)
    if resolved.sync == "word":
        emit("info", "word-by-word timing available"
                     + ("" if options.effective_word_timing else
                        " (use --word-timing to write it as Enhanced LRC)"))
    if resolved.attribution:
        emit("info", f"credit: {resolved.attribution}")
    if resolved.alternatives:
        emit("info", "also found: " + ", ".join(
            f"{a.source} ({a.sync})" for a in resolved.alternatives))
    if resolved.matched:
        confidence = resolved.confidence or 0.0
        emit("info", f"matched: {resolved.matched}, confidence {confidence:.2f}")
        if confidence < LOW_CONFIDENCE_WARNING:
            emit("warning", "low-confidence match; check the lyrics, or raise "
                            "--min-confidence to reject matches like this")

    translated_from: str | None = None
    target_lang: str | None = None
    layers = TextLayers()

    if options.translate or options.romanize:
        translator = (
            build_translator(options.settings, options.translator, options.api_key)
            if options.translate else None
        )
        try:
            layers = build_layers(
                resolved.lines,
                translate=options.translate,
                romanize=options.romanize,
                source_lang=options.source_lang,
                target_lang=options.target_lang,
                translator=translator,
            )
        except TranslationError as exc:
            result.error = f"{error_prefix}{exc}"
            result.failure = "translation"
            emit("error", result.error)
            return result
        result.detected_lang = layers.detected_lang
        if options.translate:
            translated_from = layers.detected_lang or options.source_lang or "unknown"
            target_lang = normalize_lang(options.target_lang)
            if layers.note:
                emit("note", layers.note)

    fmt = options.output_format
    if fmt == "ttml" and resolved.unsynced:
        emit("note", "TTML needs synced lyrics; writing .lrc instead")
        fmt = "lrc"
    if fmt == "ttml":
        if not options.out:  # an explicit --out path is used as given
            out_path = os.path.splitext(out_path)[0] + ".ttml"
        result.lines = resolved.lines
        result.lrc = render_ttml(
            resolved.lines,
            translations=layers.translations,
            romanizations=layers.romanizations,
            source_lang=translated_from if translated_from != "unknown" else options.source_lang,
            target_lang=target_lang,
            header=own_header(source=resolved.source, target_lang=target_lang,
                              romanized=options.romanize, credit=resolved.attribution,
                              keep=options.keep),
        )
    else:
        result.lines = stack_layers(resolved.lines, layers)
        result.lrc = render_lrc(
            meta,
            result.lines,
            source=resolved.source,
            unsynced=resolved.unsynced,
            translated_from=translated_from,
            target_lang=target_lang,
            romanized=options.romanize,
            note=layers.note,
            attribution=resolved.attribution,
            word_timing=options.effective_word_timing,
            keep=options.keep,
        )
    result.format = fmt

    if options.write:
        try:
            with open(out_path, "w", encoding="utf-8") as fh:
                fh.write(result.lrc)
        except OSError as exc:
            result.error = f"cannot write {out_path}: {exc}"
            result.failure = "write"
            emit("error", result.error)
            return result
        result.out_path = out_path
        emit("info", f"wrote {out_path}")

    result.ok = True
    return result


def process_batch(
    files: Iterable[str],
    options: ProcessOptions | None = None,
    on_event: EventHandler | None = None,
) -> BatchResult:
    """Process several audio files; ``options.out`` is ignored."""
    options = options or ProcessOptions()
    if options.out:
        options = replace(options, out=None)
    batch = BatchResult()
    for path in files:
        if on_event is not None:
            on_event(Event("info", f"--- {path}", path))
        batch.results.append(process_file(path, options, on_event))
    if on_event is not None:
        on_event(Event("info", f"batch done: {batch.ok} ok, {batch.failed} failed"))
    return batch
