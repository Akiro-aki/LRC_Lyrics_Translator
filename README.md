# audio2lrc

**Read along with songs in languages you can't read.**

audio2lrc finds synced lyrics for the music files you already have, then adds
a translation and a romanized line you can sing from. It saves them as
`.lrc` files next to your songs, where your music player or server picks them
up.

![The audio2lrc library, showing a Korean song with romanization and an English translation under each line](docs/images/library-korean.png)

[![CI](https://github.com/Akiro-aki/audio2lrc/actions/workflows/ci.yml/badge.svg)](https://github.com/Akiro-aki/audio2lrc/actions/workflows/ci.yml)
[![Latest release](https://img.shields.io/github/v/release/Akiro-aki/audio2lrc)](https://github.com/Akiro-aki/audio2lrc/releases/latest)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)

## What you get

```text
[00:12.40]막차를 기다리는 밤
[00:12.40]makchareul gidarineun bam
[00:12.40]A night waiting for the last train
```

- **Translation** into the language you choose. Google Translate works without
  a key. For lyrics that read better, [add a Gemini key](docs/configuration.md#gemini);
  LibreTranslate and OpenAI-compatible APIs work too.
- **Romanization** for Korean, Chinese (pinyin, without tone marks) and
  Japanese (romaji). Romaji can still pick the wrong reading for a word that has
  several.
- **Synced lyrics** from LRCLIB, Better Lyrics, NetEase, QQ Music and KuGou, or
  from the file's own tags. Some have word-by-word timing. No key is needed.
- **The right song.** Each result is checked against your file's title, artist
  and length, so live versions, remixes and covers don't slip in.
- **Your files stay yours.** Lyrics files that audio2lrc didn't write are never
  replaced unless you ask. The audio files are never changed.

## Choose how to run it

| You want | Use |
| --- | --- |
| To browse your music and pick lyrics in a window | [Desktop app](#desktop-app) |
| Lyrics to appear by themselves on Navidrome or another music server | [Docker](#docker-for-navidrome-and-other-music-servers) |
| To script it, or stay in the terminal | [Command line](#command-line) |

## Desktop app

Download it from the
[latest release](https://github.com/Akiro-aki/audio2lrc/releases/latest).
Nothing else needs installing.

| System | File |
| --- | --- |
| Windows | `-setup.exe` or `.msi` |
| Linux | `.deb`, `.rpm` or `.AppImage` |

The installers aren't code-signed yet, so Windows warns you the first time:
choose "More info", then "Run anyway".

There is no desktop app for macOS. On a Mac, use [Docker](#docker-for-navidrome-and-other-music-servers)
or the [command line](#command-line).

Then add your music folder:

1. The list shows which songs have lyrics, which have them only inside the
   audio file, and which have none.
2. **Find lyrics** asks every source and shows the versions it found, so you
   can compare them before saving one. You can also paste lyrics you have.
3. Tick **Translate to** and **Add romanization** before you save.
4. **Find lyrics for N songs** does the rest of your library in the background.

**Browse by folder:** click the arrow next to a music folder to see the folders
inside it. Choosing one limits the list, the search and **Find lyrics** to it.

**Select several songs:** tick them, or use Ctrl+click and Shift+click (Cmd+click
on a Mac). **Find lyrics** then handles only the selected songs, including ones
that already have lyrics. Your own lyrics files are kept unless you choose to
replace them.

**Show** lists only songs whose lyrics are word by word, line by line or plain text,
or only those translated or not translated yet. **Sort by** lists songs by artist, by their lyrics (none, plain text, synced), or
by whether audio2lrc has translated them. The arrows next to it reverse the order.

**Music on a NAS or another computer:** click **Add network folder** and type
its address, such as `smb://nas/music`. Your system connects and asks for the
password; audio2lrc never sees it. After a restart, **Rescan** reconnects the
folder. On Linux this needs GVfs, which GNOME, Cinnamon and Xfce normally
include.

The app shows lyrics; it does not play music.

![The same library in dark mode, showing a Chinese song with pinyin and an English translation](docs/images/library-chinese-dark.png)

When a new version is out, "Update available" appears above Settings, with a
link to the download page. To find out, the app asks GitHub once each time it
starts. You can turn this off in Settings.

## Docker, for Navidrome and other music servers

The image watches your music folder and writes lyrics next to every song that
has none. This also translates them into English and adds romanization:

```bash
docker run -d --name audio2lrc --restart unless-stopped \
  --user "$(id -u):$(id -g)" \
  -v /path/to/music:/music \
  -v ./audio2lrc-config:/config \
  -e TARGET_LANG=en -e ROMANIZE=true \
  ghcr.io/akiro-aki/audio2lrc:latest
```

[Navidrome](https://www.navidrome.org) 0.63 or newer shows the lyrics after its
next scan. Jellyfin and other players that read `.lrc` files work the same way.
With `TRANSLATION_FORMAT=ttml`, Navidrome gets the translation and romanization
as separate layers instead of extra lines.

To browse your songs and pick lyrics in a browser, add
`-p 8765:8765 -e WEB_PASSWORD='choose a long password'` and open port 8765. Keep
it on your home network: see [Web interface](docs/docker.md#web-interface).

[`docker-compose.yml`](docker-compose.yml) runs it next to Navidrome.
[docs/docker.md](docs/docker.md) has all the settings and explains when songs
are retried or redone.

## Command line

Needs Python 3.10 or newer and [uv](https://docs.astral.sh/uv/):

```bash
uv tool install git+https://github.com/Akiro-aki/audio2lrc
audio2lrc song.flac --provider auto --translate --target-lang en --romanize
audio2lrc ~/Music --recursive --provider auto --romanize
```

`--provider auto` asks every lyrics source; without it, only LRCLIB is asked.
`audio2lrc-tui` asks the same questions as a menu.
[docs/command-line.md](docs/command-line.md) covers every option, how matches
are checked, and troubleshooting.

To use the desktop interface in your browser instead of installing the app,
download the `.whl` file from the
[latest release](https://github.com/Akiro-aki/audio2lrc/releases/latest) and
install it with its server extra (put in the version you downloaded):

```bash
uv tool install "./audio2lrc-VERSION-py3-none-any.whl[server]"
audio2lrc-server --open
```

## What leaves your computer

- To find lyrics: the song's title, artist, album and length go to the lyrics
  sources.
- To translate: the lyrics go to the translator you chose.
- To check for updates: the desktop app asks GitHub for the latest version.

There is no account and no tracking ([privacy policy](docs/code-signing.md#privacy-policy)). The desktop app's local server answers
only your own computer.

## Help and feedback

[Open an issue](https://github.com/Akiro-aki/audio2lrc/issues) for wrong lyrics,
bad romanization or anything else. Include the version, whether you use Docker
or the desktop app, and the song's title and artist.

## Contributing

```bash
git clone https://github.com/Akiro-aki/audio2lrc.git
cd audio2lrc
uv sync --extra dev
uv run pytest           # full test suite
```

Desktop app (needs Node.js with pnpm, Rust, and on Linux the
[Tauri system packages](https://v2.tauri.app/start/prerequisites/)):

```bash
cd web && pnpm install && pnpm build && cd ..     # web UI, into the Python package
uv run --extra server audio2lrc-server --open     # try it in a browser
pnpm --dir desktop install
pnpm --dir desktop sidecar                        # bundle the server (PyInstaller)
pnpm --dir desktop tauri build                    # the app and its installers
```

For UI work, run the server with `A2LRC_TOKEN=dev audio2lrc-server --port 8765`
and `VITE_A2LRC_TOKEN=dev pnpm dev` in `web/` for live reload.

- Tests live in `tests/` and cover tag extraction (mp3/flac/m4a), LRC
  parsing/writing, resolution priority rules, LRCLIB caching, LRCLIB-link
  parsing/fetching, theme palettes, batch-translation fallback and the CLI.
- The detailed design notes are in [audio2lrc-spec.md](audio2lrc-spec.md).

## Code signing policy

The installers are not signed yet. The [code signing policy](docs/code-signing.md)
says how signing will work and who approves it, and how to uninstall the app.

## License

audio2lrc's source code is under the [MIT license](LICENSE). The desktop
installers and the Docker image contain GPL libraries, so they are distributed
under the [GPL, version 3 or later](licenses/BUNDLES.md).
