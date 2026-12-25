# Command line

Everything the desktop app and the Docker image do is also available as
commands: `audio2lrc` for a song or a folder, and `audio2lrc-tui` for a
menu in the terminal. Translators, keys and rate limits are in
[configuration.md](configuration.md).

## Installation

### Requirements

- **Python 3.10+** (3.11/3.12/3.13 also supported).
- The following dependencies are installed automatically with the package:
  `mutagen` (tag/metadata reading), `requests` (HTTP), `langdetect` (language
  detection), `sudachipy` / `pypinyin` (Japanese/Chinese romanization),
  `prompt_toolkit` (the `audio2lrc-tui` interface).

No Nerd Font or external toolkit is required — the app and its TUI use plain
ASCII throughout.

### 0. Install Python (once, per platform)

- **Linux (Debian/Ubuntu)**
  ```bash
  sudo apt update && sudo apt install -y python3 python3-venv python3-pip
  ```
  **Fedora/RHEL:** `sudo dnf install -y python3 python3-pip`

- **macOS (Homebrew)**
  ```bash
  brew install python
  ```
  If you rely on the system interpreter, use `python3` (not `python`).

- **Windows**
  - Install from <https://www.python.org/downloads/> and tick **"Add Python to
    PATH"**, or
  - `winget install -e --id Python.Python.3.12`

### 1. Install uv (optional, recommended)

`uv` is a fast, cross-platform package manager. It manages Python versions and
virtualenvs for you. Get it with:

- **Unix (Linux / macOS):**
  ```bash
  curl -LsSf https://astral.sh/uv/install.sh | sh
  ```
- **Windows (PowerShell):**
  ```powershell
  powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
  ```

### 2. Choose a method

#### Method A — uv (recommended)

```bash
uv sync                      # creates .venv and installs deps
uv run audio2lrc --version   # verify the CLI
uv run audio2lrc-tui         # the interactive TUI
```

#### Method B — pip into a virtualenv (no uv)

```bash
python -m venv .venv
# Unix (Linux / macOS):
source .venv/bin/activate
# Windows (cmd or PowerShell):
#   .venv\Scripts\activate
pip install -e .
audio2lrc --version
audio2lrc-tui
```

> On Windows, use `py -m venv .venv` if the `python` command isn't on your PATH.

#### Method C — standalone wrapper script (`./run.sh`)

`run.sh` is a small **bash** wrapper that creates `.venv` and installs
dependencies on first use — no manual steps:

```bash
./run.sh --version
./run.sh song.mp3 --translate --target-lang en
```

**Windows note:** `run.sh` needs a bash shell. Windows users should use
**PowerShell** / **Git Bash** / **WSL** with `run.sh`, or install with **pip /
uv** (Methods A/B) so the `audio2lrc` command works natively in cmd/PowerShell.

### Platform notes

| Platform | Recommended approach | Notes |
|---|---|---|
| **Linux** | `uv` or `./run.sh` | Everything works; cache stored in `~/.cache/audio2lrc` by default. |
| **macOS** | `uv` or `./run.sh` | Everything works; same cache path as Linux. |
| **Windows** | `uv` or `pip` (Methods A/B) | `audio2lrc` / `audio2lrc-tui` run in cmd or PowerShell once installed. Avoid `./run.sh` unless you're in Git Bash / WSL. Set `CACHE_DIR` to a Windows path if the default cache location is undesired. |

### Verify the install

```bash
audio2lrc --version      # CLI
audio2lrc-tui --version  # interactive TUI
```

Installing the package provides **two** console commands: `audio2lrc` (CLI) and
`audio2lrc-tui` (interactive).

### Uninstall

```bash
pip uninstall audio2lrc
```

## How to use the app

### Quick start

```bash
# With the installed package (audio2lrc), or using ./run.sh:
./run.sh song.mp3                          # extract/fetch synced lyrics only
./run.sh song.flac --translate --target-lang en
./run.sh song.mp3 --translate --target-lang ja --romanize
./run.sh song.mp3 --out ./lyrics/song.lrc  # custom output path
```

If you installed the package, replace `./run.sh` with `audio2lrc`.

### Batch mode (directory scanning)

Pass a directory instead of a file to process every audio file in it. Each
`.lrc` is written **next to its song** (`{song-name}.lrc`), so files stay in
their original folders.

```bash
./run.sh ~/Music/Album                  # one .lrc per track, next to each song
./run.sh ~/Music/Album --recursive      # include subdirectories
./run.sh ~/Music/Album --translate --target-lang en
```

Behavior:
- Supported extensions: mp3, flac, m4a/mp4, ogg/oga/opus, wav, aiff/aif, aac,
  wv, ape, mpc, spx. Other files are skipped.
- Files are processed in sorted order, one at a time.
- A failing file (no lyrics found, unreadable, ...) is reported but **does not
  stop the run** — remaining files are still processed. The exit code is `1`
  if any file failed, `0` if all succeeded.
- `--out` is not allowed in batch mode.
- Lyrics cache is shared across the batch, so duplicate lookups never repeat
  network calls.

### Interactive TUI (`audio2lrc-tui`)

A menu-driven terminal interface (built on `prompt_toolkit`) that asks the same
questions as the CLI flags, without typing flags by hand.

```bash
audio2lrc-tui            # if you installed the package
uv run audio2lrc-tui     # when using uv (or: .venv/bin/audio2lrc-tui)
```

How to use it, step by step:

1. **Choose a source type** — a single audio file, a directory (batch), or an
   LRCLIB link.
2. **Enter the path** — start typing and press **Tab** to autocomplete it
   (audio files only for file mode; directories for batch mode). Use **↑/↓**
   to pick from the dropdown and **Enter** to accept.
3. **Pick a lyrics provider** — auto, or one of the sources.
4. **Set options** — translation (target/source language, backend, optional
   API key), romanization, embedded-vs-external preference, and the output
   `.lrc` path.
5. **Run** — confirm your choices and the pipeline processes the selection.

The link box validates the LRCLIB URL instead of offering autocomplete.

**Theme:** set a default via `A2LRC_THEME`: `opencode` (default), `system`
(adapts to terminal), `one-dark`, `tokyonight`, `catppuccin`, `nord`, `gruvbox`
(also changeable mid-run from the theme picker).

## Usage in detail

```
audio2lrc AUDIO [--translate] [--target-lang LANG] [--source-lang LANG]
           [--romanize] [--out PATH] [--prefer-embedded | --prefer-external]
           [--provider lrclib | betterlyrics | netease | qqmusic | kugou | auto]
           [--min-confidence 0-1] [--format lrc | ttml] [--word-timing] [--recursive]
           [--lrclib-link URL]
           [--translator BACKEND] [--api-key KEY]
```

> You must provide either `AUDIO` or `--lrclib-link` (not both). `AUDIO` is
> optional on the command line only so the two modes coexist.

### Positional: `AUDIO`
Path to an audio file (mp3, flac, m4a/mp4, ogg/opus, wav, ...) **or a
directory**. When it's a directory, every audio file in it is processed in
batch mode (see below).

### `--lrclib-link URL`
Fetch lyrics directly from an LRCLIB song link instead of from an audio file.
The numeric track ID is read from the URL (e.g. `https://lrclib.net/song/12345`,
`/tracks/10194812`, `/lyrics/12345`, or `/api/get/12345`) and fetched via
LRCLIB's `GET /api/get/{id}` endpoint. No audio file or metadata is needed —
the track/artist/album come from the fetched record. The output `.lrc` is named
after the track title (override with `--out`). Translation and romanization
options work as usual.

```bash
./run.sh --lrclib-link https://lrclib.net/song/12345
./run.sh --lrclib-link "https://lrclib.net/song/12345" --translate --target-lang en
```

### `--translate`
Enables translation. Without it, the app only extracts/fetches the original
lyrics and writes a plain `.lrc`.

### `--target-lang`
Required if `--translate` is set. ISO-639 language code of the desired output,
e.g. `en`, `ja`, `zh`, `fr`, `es`, `ko`.

### `--source-lang`
Optional; auto-detected when omitted (the backend reports the detected
language, which is written into the output comments). If the detected source
equals the target, translation is skipped and a note is written to the output
instead of silently no-op'ing.

### `--romanize`
Adds a transliteration line (romaji for Japanese, pinyin for Chinese, Revised Romanization for Korean)
between the original and the translation:

```
[00:12.40]막차를 기다리는 밤
[00:12.40]makchareul gidarineun bam
[00:12.40]A night waiting for the last train
```

Uses `sudachipy` (Japanese) and `pypinyin` (Chinese), which are installed with
the app and work offline. Korean needs no extra package. It follows the
pronunciation, so `입니다` becomes `imnida`. Japanese is
mostly right, but words with several readings can be wrong, and special
readings chosen by the singer (`運命` sung as `sadame`) are not known.

### `--out PATH`
Custom output path. Default: `{audio-filename}.lrc` next to the source.
Cannot be used in batch mode.

### `--prefer-embedded` / `--prefer-external`
Controls which source wins when both embedded lyrics and an external match
exist. Mutually exclusive.

Default priority:
1. embedded lyrics, if synced
2. provider synced lyrics
3. provider plain-text match
4. embedded plain-text lyrics (marked unsynced)
5. error — no lyrics available

`--prefer-embedded` moves embedded lyrics ahead of any external result;
`--prefer-external` does the reverse.

### `--provider lrclib | betterlyrics | netease | qqmusic | kugou | auto`
Select the lyrics source. Default: `lrclib` (or the `LYRICS_PROVIDER` env var).

- **`lrclib`**: [LRCLIB](https://lrclib.net). Free, best coverage for Western music.
- **`betterlyrics`**: the [Better Lyrics](https://docs.betterlyrics.org) API.
  Apple-style TTML with **word-by-word timing**. Without an API key it only
  answers for songs already in its cache (popular songs) and allows about 15
  requests per window. Set `BETTERLYRICS_API_KEY` to look up any song. A cache
  miss without a key is re-checked after a week.
- **`netease`**: [NetEase Cloud Music](https://music.163.com). Free, strong coverage for CJK music (Chinese, Japanese, Korean).
- **`qqmusic`**: [QQ Music](https://y.qq.com). Free, the widest Chinese catalogue (e.g. Jay Chou is QQ-only) and good K-pop/J-pop coverage.
- **`kugou`**: [KuGou Music](https://www.kugou.com). Free, line-synced, strong for CJK music.
- **`auto`**: asks the providers in `LYRICS_PROVIDERS` order (default
  `lrclib,betterlyrics,netease,qqmusic,kugou`), a few at a time, and keeps the
  best verified match:
  1. word-synced beats line-synced, which beats plain text;
  2. then the higher match confidence, up to 0.9 ("strong");
  3. then the earlier provider in the list.

  A strong match ends the search as soon as nothing still pending could beat
  it. A strong line-synced LRCLIB hit still waits for Better Lyrics (which may
  have word timing) but never queries NetEase, QQ Music or KuGou. The other
  verified matches are listed as `also found:` alternatives.

### `--format lrc | ttml`
`lrc` (default) writes the translation and romanization as extra lines under
each original line. `ttml` writes a `.ttml` file instead, with the
translation and romanization as separate layers that
[Navidrome](https://www.navidrome.org) 0.63+ serves as "translation" and
"pronunciation" lyrics, plus word timing when available. TTML needs synced
lyrics; for plain lyrics a `.lrc` is written instead.

### `--word-timing`
When the lyrics have word-by-word timing (Better Lyrics, or embedded Enhanced
LRC), write it as Enhanced LRC: `[00:12.34]<00:12.34>word <00:12.80>word`.
Off by default (or set `LRC_WORD_TIMING=true`), because players without
Enhanced LRC support show the `<...>` tags as text. Without it the same lyrics
are written as normal line-synced LRC.

Sources that ask for credit get a `#X-CREDIT:` line in the `.lrc`.

### `--min-confidence 0-1`
Reject external matches below this confidence. Default `0.6` (or the
`LYRICS_MIN_CONFIDENCE` env var). Raise it to be stricter, lower it if a
correct song keeps being rejected.

### How matches are verified

Search results are never trusted blindly. Every candidate from every provider
goes through the same checks before its lyrics are used:

- **Title** — compared after normalisation (case, full-width characters,
  `feat.` clauses, and neutral qualifiers such as `(Remastered 2011)`,
  `- Single` or a bracketed translation are ignored). Similarity must be ≥ 0.75.
- **Version** — a candidate marked *Live*, *Remix*, *Acoustic*,
  *Instrumental*, *Karaoke*, *Cover*, *Sped Up*, *Nightcore*, `伴奏`, `翻唱`,
  `女声版`, … is rejected unless the file's own title has the same marker. A
  language version (`English ver.`) must match too.
- **Duration** — more than 10 s off from the file means a different cut and is
  rejected; within 2 s scores full marks.
- **Artist** — must match (collaborations and bracketed aliases such as
  `周杰伦 (Jay Chou)` count). Names in different scripts are compared through
  romanisation (`Kenshi Yonezu` ≈ `よねづ けんし`). If that still fails, the
  match is only accepted when title *and* duration match tightly, and it is
  capped at confidence 0.85. Skipped when the artist was guessed from the
  filename.
- **Lyrics** — credit lines (`作词 :`, `Lyrics by:`, NetEase JSON credits),
  copyright notices and a leading `Title - Artist` line are stripped. Lyrics
  whose timestamps run past the end of the track are rejected, and "pure
  music" placeholders are reported as instrumental. Translated or romanised
  lyric tracks are never used in place of the original.

Confidence is a weighted score of title, artist, duration and album
agreement. The log shows the chosen record:

```
[audio2lrc] source: y.qq.com (synced, 40 lines)
[audio2lrc] matched: "晴天" by 周杰伦 (4:29), confidence 1.00
```

When nothing passes, the error lists the closest candidate from each
provider and why it was rejected (for example
`music.163.com: closest result "Song (Live)" by Artist (5:29): version mismatch (live)`).

## How it works

The CLI, the TUI and the desktop app's server are thin front-ends over one API in
`audio2lrc.core` (`process_file`, `process_link`, `process_batch`). It never
prints: it reports progress through an event callback and returns a
`ProcessResult` with the metadata, chosen lyrics, rendered `.lrc` text and any
error.

1. **Reads tags** — title, artist, album, duration; embedded lyrics:
   - **ID3 (mp3):** `SYLT` (synced) preferred over `USLT` (plain)
   - **Vorbis (flac/ogg/opus):** `LYRICS` / `UNSYNCEDLYRICS` — treated as
     unsynced unless they contain LRC timestamps
   - **MP4/M4A:** `©lyr` atom — same rule (some taggers embed full `.lrc`
     text there, which is detected and used as synced)
   - If title/artist tags are missing, falls back to parsing the filename
     (`Artist - Title.mp3`) and logs that it's a low-confidence guess.
2. **Resolves lyrics** using the priority above. With `--lrclib-link` (or the
   TUI link mode) it skips the file entirely and fetches the record by its
   LRCLIB track ID.
3. **Translates** (only with `--translate`): batches all lines in one call;
   if the response line count mismatches, retries per-line. Section markers
   (`[Chorus]`, `[Instrumental]`, ...) and empty lines pass through unchanged.
   Lines the backend leaves identical are not duplicated in the output. If no
   line can be translated at all, the run fails with an error and nothing is
   written. Timestamps are never shifted.
4. **Writes the `.lrc`:**

   Without translation:
   ```
   [ti:Song Title]
   [ar:Artist Name]
   [al:Album]
   #X-SOURCE: embedded | lrclib.net
   [00:12.34]Lyric line
   ```

   Unsynced lyrics are still written as a valid `.lrc`: every line gets a
   `[00:00.00]` timestamp and the file gets `#X-UNSYNCED: true`.

## Troubleshooting

| Problem | Fix |
|---|---|
| `error: no lyrics found` | The file is untagged or has no embedded lyrics and the lyrics source has no match. `--prefer-embedded` can help for files with embedded lyrics. Try `--provider auto` to search every source. The error lists why each provider's closest result was rejected. |
| A correct song is rejected | Check the reason in the error. Fix the file's tags (title/artist), or lower `--min-confidence`. Tags in a different script from the provider (romaji vs kanji) only match when title and duration agree closely. |
| Wrong lyrics were written | Run with a higher `--min-confidence` (e.g. `0.8`); the log's `matched:` line shows which record was used. Delete the matching file in `~/.cache/audio2lrc/` to force a fresh lookup. |
| `low confidence: guessed artist/title from filename` | File has no ID3/Vorbis tags; rename it `Artist - Title.ext` for the best guess. |
| Translation fails / no output | Check the backend config in `.env` (see [configuration.md](configuration.md)). `TRANSLATOR_BACKEND=google` works without any key. If you get `429 Too Many Requests`, the translation backend is rate-limiting you — wait a while or switch backends. When nothing can be translated, the app reports an error and writes **no** `.lrc` (it never writes duplicate lines). |
| NetEase returns no lyrics | NetEase may throttle or block non-Chinese IPs. Try `--provider lrclib` or `--provider auto`. You can also set `NETEASE_URL` to a proxy. |
| `gemini ... 404 Not Found` | The configured `GEMINI_MODEL` doesn't support text `generateContent` (e.g. Live Translate models are audio-only). Set `GEMINI_MODEL=gemini-flash-lite-latest`. |
| `--target-lang` errors | `--translate` requires `--target-lang`, e.g. `--target-lang en`. |
| `--out` rejected | `--out` only works for single files, not in batch (directory) mode. |
| `not a valid LRCLIB link` | The `--lrclib-link` (or TUI link mode) couldn't find a numeric track ID. Use a `https://lrclib.net/song/<id>` or `https://lrclib.net/tracks/<id>` style URL; see [Usage in detail](#usage-in-detail). |
| Works on files, not on my NAS/SMB share | Mount the share first (e.g. `sudo mount -t cifs //server/share /mnt/music -o username=USER,uid=$(id -u),gid=$(id -g)`) and point audio2lrc at the mount path. The app needs write access to write `.lrc` files next to the audio. The desktop app can connect by itself: **Add network folder**. |

## Exit codes

- `0` — success
- `1` — any error (unsupported file, no lyrics found anywhere, translation
  backend misconfigured, network failure, ...) — with a clear message on stderr
