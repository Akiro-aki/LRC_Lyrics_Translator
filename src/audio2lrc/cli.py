"""CLI entry point: argument parsing + orchestration."""

from __future__ import annotations

import argparse
import os
import sys

from audio2lrc import __version__
from audio2lrc.core import (
    LOW_CONFIDENCE_WARNING,
    Event,
    ProcessOptions,
    iter_audio_files,
    process_batch,
    process_file,
    process_link,
)
from audio2lrc.resolve import PROVIDER_CHOICES
from audio2lrc.settings import Settings, SettingsError, load_dotenv


_load_dotenv = load_dotenv  # backward-compatible name


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="audio2lrc",
        description="Extract/fetch synced lyrics for an audio file (or every audio "
        "file in a directory) and optionally translate them into .lrc files.",
    )
    p.add_argument("audio", nargs="?", help="path to an audio file (mp3, flac, m4a, ogg, ...) or a directory")
    p.add_argument("--lrclib-link", metavar="URL",
                   help="fetch lyrics directly from an LRCLIB song link "
                        "(e.g. https://lrclib.net/song/<id>) instead of from an audio file")
    p.add_argument("--translate", action="store_true", help="translate the lyrics")
    p.add_argument("--target-lang", metavar="LANG", help="target language code (required with --translate)")
    p.add_argument("--source-lang", metavar="LANG", help="source language code (auto-detected if omitted)")
    p.add_argument("--romanize", action="store_true", help="add a romanized line for non-Latin scripts")
    p.add_argument("--translator", choices=["google", "libretranslate", "openai", "gemini"],
                   help="translation backend (default: TRANSLATOR_BACKEND env or google)")
    p.add_argument("--api-key", metavar="KEY",
                   help="API key for the chosen backend (overrides the env variable)")
    p.add_argument("--out", metavar="PATH", help="output .lrc path (default: next to the audio file)")
    p.add_argument("--recursive", "-r", action="store_true",
                   help="scan subdirectories when the positional arg is a directory")
    p.add_argument("--provider", choices=list(PROVIDER_CHOICES),
                   help="lyrics source (default: LYRICS_PROVIDER env or lrclib); "
                        "auto asks every provider (order: LYRICS_PROVIDERS) and keeps "
                        "the best verified match, preferring word-by-word timing")
    p.add_argument("--min-confidence", type=_confidence, metavar="0-1",
                   help="reject external matches below this confidence "
                        "(default: LYRICS_MIN_CONFIDENCE env or 0.6)")
    p.add_argument("--format", choices=["lrc", "ttml"], default="lrc",
                   help="output format: lrc (default; translations stacked under each line) "
                        "or ttml (translation/romanization as separate layers, read by "
                        "Navidrome 0.63+); ttml needs synced lyrics")
    p.add_argument("--word-timing", action="store_true", default=None,
                   help="write word-by-word timing as Enhanced LRC (<mm:ss.xx> tags) when "
                        "the source has it (default: LRC_WORD_TIMING env or off; players "
                        "without Enhanced LRC support show the tags as text)")
    group = p.add_mutually_exclusive_group()
    group.add_argument("--prefer-embedded", action="store_true", help="prefer the file's embedded lyrics")
    group.add_argument("--prefer-external", action="store_true",
                       help="prefer external lyrics over embedded")
    group.add_argument("--prefer-lrclib", action="store_true",
                       help="alias for --prefer-external (backward compat)")
    p.add_argument("--version", action="version", version=f"audio2lrc {__version__}")
    return p



def _confidence(value: str) -> float:
    try:
        f = float(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a number: {value!r}") from None
    if not 0.0 <= f <= 1.0:
        raise argparse.ArgumentTypeError("must be between 0 and 1")
    return f


def _log(message: str) -> None:
    sys.stderr.write(f"[audio2lrc] {message}\n")


def _print_event(event: Event) -> None:
    if event.level == "error":
        sys.stderr.write(f"error: {event.message}\n")
    elif event.level in ("note", "warning"):
        _log(f"{event.level}: {event.message}")
    else:
        _log(event.message)


def _options_from_args(args: argparse.Namespace, settings: Settings) -> ProcessOptions:
    return ProcessOptions(
        settings=settings,
        provider=args.provider,
        min_confidence=getattr(args, "min_confidence", None),
        prefer_embedded=args.prefer_embedded,
        prefer_external=args.prefer_external or getattr(args, "prefer_lrclib", False),
        translate=args.translate,
        target_lang=args.target_lang,
        source_lang=args.source_lang,
        romanize=args.romanize,
        translator=args.translator,
        api_key=args.api_key,
        out=args.out,
        word_timing=getattr(args, "word_timing", None),
        output_format=getattr(args, "format", "lrc") or "lrc",
    )


def main(argv: list[str] | None = None) -> int:
    load_dotenv()
    args = _build_parser().parse_args(argv)

    if args.translate and not args.target_lang:
        sys.stderr.write("error: --target-lang is required when --translate is set\n")
        return 2

    try:
        settings = Settings.load()
    except SettingsError as exc:
        sys.stderr.write(f"error: {exc}\n")
        return 2
    options = _options_from_args(args, settings)

    if args.lrclib_link and args.audio:
        sys.stderr.write("error: provide either an audio path or --lrclib-link, not both\n")
        return 2

    if args.lrclib_link:
        return 0 if process_link(args.lrclib_link, options, _print_event).ok else 1

    if not args.audio:
        sys.stderr.write("error: an audio path or --lrclib-link is required\n")
        return 2

    if os.path.isdir(args.audio):
        if args.out:
            sys.stderr.write("error: --out cannot be used when scanning a directory\n")
            return 2
        files = iter_audio_files(args.audio, args.recursive)
        if not files:
            sys.stderr.write(
                f"error: no audio files found in {args.audio}"
                + (" (recursively)" if args.recursive else "")
                + "\n"
            )
            return 1
        _log(f"batch: {len(files)} audio file(s) in {args.audio}")
        batch = process_batch(files, options, _print_event)
        return 0 if batch.failed == 0 else 1

    return 0 if process_file(args.audio, options, _print_event).ok else 1


if __name__ == "__main__":
    sys.exit(main())
