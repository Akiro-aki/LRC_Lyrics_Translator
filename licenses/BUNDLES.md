# License of the installers and the Docker image

audio2lrc's own source code is under the [MIT license](../LICENSE).

The desktop installers and the Docker image also contain libraries that are
under the GNU General Public License:

| Library | Used for | License |
| --- | --- | --- |
| [pykakasi](https://pypi.org/project/pykakasi/) | Japanese romanization | GPL-3.0-or-later |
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

The other Python packages, the fonts and the interface library are under
permissive licenses. The installers carry their license texts in
`THIRD-PARTY-LICENSES.txt`. In the Docker image, each package's license is in
its folder under `/usr/local/lib/python3.12/site-packages`.
