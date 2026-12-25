# Code signing policy

The installers are **not signed yet**. We are applying to
[SignPath Foundation](https://signpath.org), which signs open source software
for free, to sign the Windows installers. This page is the policy that will
apply; it will name SignPath as the signer once the application is accepted.

- Only files built by GitHub Actions from this repository will be signed.
- Every release will be approved by hand before it is signed.

| Role | Who |
| --- | --- |
| Committers and reviewers | [Akiro-aki](https://github.com/Akiro-aki) |
| Approvers | [Akiro-aki](https://github.com/Akiro-aki) |

## Privacy policy

audio2lrc has no account, no tracking and no server of its own. It contacts
other systems only for these things:

| When | What is sent | To |
| --- | --- | --- |
| You look for lyrics | title, artist, album and length of the song | the [lyrics sources](command-line.md) you use: LRCLIB, Better Lyrics, NetEase, QQ Music, KuGou |
| You turn on translation | the lyrics | the translator you chose |
| The desktop app starts | a request for the latest version, with nothing about you or your music | GitHub |

Each of them also sees your IP address, as with any web request, and handles it
under its own privacy policy. You can turn the version check off in Settings.
In Docker, songs are looked up automatically, because that is its purpose.

## Uninstall

- **Windows:** Settings > Apps > Installed apps > audio2lrc > Uninstall.
- **macOS:** move audio2lrc from Applications to the Trash.
- **Linux:** remove the `audio2lrc` package with your package manager, or
  delete the AppImage.

Lyrics files saved next to your songs are kept.
