# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

The desktop app is this web UI in a Tauri window, for Windows and Linux.

## Users

People who listen to music in languages they can't read (Korean, Japanese,
Chinese) and keep their own music files.

The desktop app assumes a **technical** user: someone comfortable with file
formats, API keys and settings, who may run Navidrome or another music server.
Options such as `.lrc` or `.ttml` don't need hiding or over-explaining.

They open it for two jobs of **equal** weight:

- **The whole library:** see what is missing and fix many songs at once.
- **One song:** compare versions, then translate and romanize it well.

## Product Purpose

audio2lrc finds synced lyrics for music files people already have, adds a
translation and a romanized line they can sing from, and saves the result next
to each song, where their player or server picks it up.

Success after launch: at least 3 strangers give feedback or open issues within
60 days.

## Positioning

"Read along with songs in languages you can't read." Translation plus
romanization is the point; finding lyrics supports it. Tools such as LRCGET
already cover plain lyric finding.

## Operating Context

- Three ways to run it: desktop app, Docker container that watches a music
  folder, and command line. Docker and desktop lead equally; the command line
  and terminal UI get bug fixes only.
- Music can be on the same computer or on a network share.
- The lyrics are read elsewhere: in Navidrome, Jellyfin or a music player.
- Lookups and translations need the internet and take time. Bulk work runs in
  the background.

## Capabilities and Constraints

- Lyrics from LRCLIB, Better Lyrics, NetEase, QQ Music, KuGou, or the file's own
  tags; plain, line by line or word by word.
- Translation through Google (default, no key), Gemini, LibreTranslate or
  OpenAI-compatible APIs.
- Romanization runs offline for Korean, Chinese (no tone marks) and Japanese.
  Some words are still wrong.
- Audio files are never changed. Lyrics files audio2lrc didn't write are never
  replaced unless the user asks.
- No account, no tracking, no running costs.
- Libraries can hold many thousands of songs.
- Not planned for now: music playback, Android, a macOS desktop app, automatic
  installation of updates.

Terms used in the app: "Missing", "Has lyrics", "Lyrics in file", "Unreadable",
"Word by word", "Line by line", "Plain text", "Music folders".

## Brand Commitments

- Name: audio2lrc, in lower case.
- Voice: plain and direct. It says what isn't good yet instead of hiding it.

## Evidence on Hand

- Screenshots with invented demo songs: `docs/images/library-korean.png`,
  `docs/images/library-chinese-dark.png`.
- There are no testimonials, user numbers or press. Do not invent any.
- No Korean, Japanese or Chinese speaker has reviewed the romanization yet.

## Product Principles

1. Whole library and single song matter equally; neither view may bury the other.
2. Translation and romanization come first; everything else supports them.
3. Never lose or overwrite the user's own work without asking.
4. Show the state and source of a song's lyrics plainly, including failures.
5. Respect technical users: show real options, formats and paths.

## Accessibility & Inclusion

WCAG 2.2 AA. Not audited yet. Lyrics mix scripts, so Korean, Japanese, Chinese
and Latin text must all stay readable.
