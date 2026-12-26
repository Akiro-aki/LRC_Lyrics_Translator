# License of the installers and the Docker image

audio2lrc's own source code is under the [MIT license](../LICENSE).

The desktop installers and the Docker image also contain a library that is
under the GNU General Public License:

| Library | Used for | License |
| --- | --- | --- |
| [mutagen](https://pypi.org/project/mutagen/) | reading song tags | GPL-2.0-or-later |

For that reason, the installers and the Docker image as a whole are distributed
under the **GNU General Public License, version 3 or later**. The full text is
in [GPL-3.0.txt](GPL-3.0.txt). They come without any warranty.

## Source code

- audio2lrc: <https://github.com/Akiro-aki/audio2lrc>, at the tag of your
  version (for example `v0.6.0`). It includes the build scripts.
- The libraries: the "Download files" page of each project on
  [PyPI](https://pypi.org) has the source. For the installers, `uv.lock` at
  that tag lists the exact versions. For the Docker image, this command does:

  ```bash
  docker run --rm --entrypoint pip ghcr.io/akiro-aki/audio2lrc:latest list
  ```

## Other libraries

The Japanese dictionary (SudachiDict) is under Apache-2.0 and contains a part of
UniDic; its notices are in [SudachiDict-LEGAL.txt](SudachiDict-LEGAL.txt).

Everything else is under licenses that allow this, mostly MIT, Apache-2.0 and
BSD. A few parts are under the Mozilla Public License 2.0, whose source is on
[PyPI](https://pypi.org/project/certifi/) and [crates.io](https://crates.io);
`desktop/src-tauri/Cargo.lock` lists the exact versions of the Rust crates.

The installers carry the license texts of the Python packages, Python itself,
the Rust crates, the fonts and Svelte in `THIRD-PARTY-LICENSES.txt`. In the Docker image, each package's license is in
its folder under `/usr/local/lib/python3.12/site-packages`, and those of the web
interface are in `/usr/share/licenses/audio2lrc/web`.
