# Configuration

Translators, lyrics sources, keys and limits. These settings apply to the
command line, the Docker image and the desktop app, which has the common ones
on its Settings screen.

## Do I need an API?

| Scenario | Network? | API key? |
|---|---|---|
| File has embedded **synced** lyrics (SYLT / LRC text in tags) | No — fully offline | No |
| No usable embedded lyrics | Yes — lyrics sources (free, no key) | No |
| `--translate` | Yes — translation backend | Google: no key. LibreTranslate: only if the instance requires it. Gemini: yes. OpenAI: yes. |
| `--romanize` | No | No |

- Lyrics lookups are **cached on disk** (`~/.cache/audio2lrc/`), so re-running on
  the same file never hits the network again.
- Translation backends are chosen via env/config — no keys are bundled in the app.

## Settings

Copy `.env.example` to `.env` (auto-loaded from the working directory or your
home directory) or export the variables directly.

Settings can also live in a TOML config file, read from `$A2LRC_CONFIG` or
the per-user config directory (`~/.config/audio2lrc/config.toml` on Linux,
`~/Library/Application Support/audio2lrc/config.toml` on macOS,
`%LOCALAPPDATA%\audio2lrc\config.toml` on Windows). Keys are the lowercase
variable names (dashes or underscores both work):

```toml
lyrics_provider = "auto"
min_confidence = 0.7
translator_backend = "gemini"
gemini_api_key = "..."
```

Precedence, highest first: command-line flags, environment variables (and
`.env`), the config file, built-in defaults. An invalid value (for example
`LYRICS_MIN_CONFIDENCE=1.5`) stops the run with an error naming the variable.

### `TRANSLATOR_BACKEND` (default `google`)
- **`google`** — free endpoint, no key required. Default.
- **`libretranslate`** — self-hosted instance or libretranslate.com.
- **`openai`** — any OpenAI-compatible chat API (custom endpoints/LLMs).
- **`gemini`** — Google's Gemini API for text translation (default: `gemini-flash-lite-latest`).

You can also pick a backend per run with `--translator BACKEND` and pass its
key with `--api-key KEY` (overrides the env variables).

### LibreTranslate
```
TRANSLATOR_BACKEND=libretranslate
LIBRETRANSLATE_URL=https://libretranslate.com   # or your self-hosted instance
LIBRETRANSLATE_API_KEY=                         # only if the instance requires it
```

### OpenAI-compatible
```
TRANSLATOR_BACKEND=openai
OPENAI_API_KEY=sk-...                           # required
OPENAI_BASE_URL=https://api.openai.com/v1       # or any compatible endpoint
OPENAI_MODEL=gpt-4o-mini
```

### Gemini
```
TRANSLATOR_BACKEND=gemini
GEMINI_API_KEY=...                                        # required
GEMINI_MODEL=gemini-flash-lite-latest                             # default
GEMINI_TPM=20000                                          # tokens/minute budget
GEMINI_RPM=28                                            # requests/minute ceiling
```

The backend paces itself against both quota dimensions: lyric lines are split
into requests sized to fit the token budget, each request waits until the
trailing 60s window has room under the **tokens/minute** limit *and* the
**requests/minute** ceiling (actual `usageMetadata` token counts are recorded),
and 429 responses are retried with backoff honoring `Retry-After`. The 28 RPM
default is conservative for the flash-lite free tier (~15-30 RPM); raise
`GEMINI_TPM`/`GEMINI_RPM` if you have a paid tier with higher limits.

> **Note:** "Live Translate" models (`gemini-3.5-live-translate-*`) are
> speech-to-speech only — they accept audio via the Live API and cannot
> translate text, so requests to them over `generateContent` fail with 404.
> Stick to text models like `gemini-flash-lite-latest`.

### Misc
```
LRCLIB_URL=https://lrclib.net   # override the lyrics API base
NETEASE_URL=https://music.163.com  # override the NetEase API base
QQMUSIC_URL=https://c.y.qq.com  # override the QQ Music API base
CACHE_DIR=~/.cache/audio2lrc    # override the lyrics cache location
A2LRC_THEME=opencode          # TUI theme: opencode | system | one-dark | tokyonight | catppuccin | nord | gruvbox
```

### Lyrics source
```
LYRICS_PROVIDER=lrclib   # lrclib | betterlyrics | netease | qqmusic | kugou | auto
LYRICS_PROVIDERS=lrclib,betterlyrics,netease,qqmusic,kugou  # order (and set) for auto
LYRICS_PROVIDER_TIMEOUT=20      # seconds one provider may take in auto mode
LYRICS_PROVIDER_CONCURRENCY=3   # providers asked at the same time
LYRICS_MIN_CONFIDENCE=0.6  # reject external matches below this confidence
BETTERLYRICS_API_KEY=      # optional: look up songs Better Lyrics has not cached
LRC_WORD_TIMING=false      # write word-by-word timing as Enhanced LRC
```

## Rate limits

The app respects the rate limits of every external service it uses.  Lyrics
lookups are **cached on disk** so re-runs for the same track never hit the
network again.

| Service | Rate limit | API key? | Notes |
|---|---|---|---|
| **LRCLIB** | ~20 req/s (soft) | No | Returns `429` + `Retry-After` header when exceeded. |
| **NetEase Cloud Music** | ~1–2 req/s (undocumented) | No | Returns `429` when exceeded. May throttle non-Chinese IPs. |
| **QQ Music** | Undocumented | No | Unofficial endpoints; the desktop search API may refuse requests, in which case the legacy search is used. |
| **Google Translate** (free endpoint) | Undocumented; ~100 chars/s per IP | No | Unofficial endpoint, no SLA; switch backends if throttled. |
| **Gemini** | 15 RPM / 250K TPM / 1K RPD (free tier, `gemini-flash-lite-latest`) | Yes | App defaults to 28 RPM / 20K TPM via env vars. 429s retried with backoff. |
| **OpenAI-compatible** | Varies by model & tier (e.g. GPT-4o mini: 500 RPM / 200K TPM at Tier 1) | Yes | Limits are per-organization, not per-key. |
| **LibreTranslate** (managed) | 20 RPM sustained, 80 RPM burst (Pro tier) | Optional | Self-hosted: fully configurable by admin. |

- **LRCLIB** — the public instance (`lrclib.net`) enforces a generous soft
  limit.  When exceeded the server returns `429 Too Many Requests` with a
  `Retry-After` header.  The app caches responses on disk at
  `~/.cache/audio2lrc/` so the same song is only looked up once.

- **NetEase Cloud Music** — uses unofficial web API endpoints
  (`music.163.com/api/...`).  No official rate limit is published; community
  reports suggest ~1–2 requests/second before throttling.  High-volume
  scraping may result in IP bans.  The app caches responses on disk and only
  fetches lyrics for matched candidates (up to 5 per song).

- **QQ Music** — uses unofficial web endpoints (`u.y.qq.com` search,
  `c.y.qq.com` lyrics). No published limits; like NetEase, results are cached
  and only verified candidates (up to 5 per song) are fetched.

- **Google Translate** (free) — the unofficial `translate.googleapis.com`
  endpoint has no documented rate limit.  It is best-effort; if you hit `429`
  errors, wait a moment or switch to another translation backend.

- **Gemini** — the free tier allows 15 RPM / 250K TPM / 1,000 RPD for
  `gemini-flash-lite-latest`.  The app self-paces using configurable
  `GEMINI_TPM` (default 20,000) and `GEMINI_RPM` (default 28) env vars.
  429 responses are retried with exponential backoff honoring `Retry-After`.

- **OpenAI** — limits depend on your usage tier and model.  Check your
  current limits at <https://platform.openai.com/settings/limits>.

- **LibreTranslate** — the managed service at libretranslate.com enforces
  tier-based limits.  Self-hosted instances are fully configurable via
  `--req-limit`.
