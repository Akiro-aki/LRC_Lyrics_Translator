"""Build the server sidecar binary that the Tauri app bundles.

Run from the repository root after `pnpm build` in web/:

    uv run --extra server --with pyinstaller python desktop/sidecar/build.py

It writes desktop/src-tauri/binaries/audio2lrc-server-<target triple>[.exe],
the name Tauri expects for an external binary, and THIRD-PARTY-LICENSES.txt
next to it.
"""

import os
import shutil
import subprocess
import sys
from importlib import metadata
from pathlib import Path

from packaging.requirements import Requirement

ROOT = Path(__file__).resolve().parents[2]
STATIC = ROOT / "src" / "audio2lrc" / "server" / "static" / "index.html"
OUT = ROOT / "desktop" / "src-tauri" / "binaries"


def target_triple() -> str:
    triple = os.environ.get("TAURI_TARGET_TRIPLE")
    if triple:
        return triple
    out = subprocess.run(["rustc", "-vV"], capture_output=True, text=True, check=True).stdout
    for line in out.splitlines():
        if line.startswith("host:"):
            return line.split(":", 1)[1].strip()
    raise SystemExit("could not read the target triple from rustc -vV")


def bundled_packages(name: str, extras: set[str], found: dict[str, metadata.Distribution]) -> None:
    """Collect a package's installed dependencies, and theirs."""
    for text in metadata.requires(name) or []:
        req = Requirement(text)
        if req.marker and not any(req.marker.evaluate({"extra": e}) for e in extras | {""}):
            continue
        dist = metadata.distribution(req.name)
        key = dist.metadata["Name"].lower()
        if key not in found:
            found[key] = dist
            bundled_packages(req.name, set(req.extras), found)


def third_party_licenses() -> str:
    found: dict[str, metadata.Distribution] = {}
    bundled_packages("audio2lrc", {"server"}, found)
    texts = {}
    for name, dist in sorted(found.items()):
        files = [f for f in dist.files or []
                 if f.name.upper().startswith(("LICENSE", "LICENCE", "COPYING", "NOTICE", "AUTHORS"))]
        texts[f"{name} {dist.version}"] = [Path(f.locate()) for f in files]
    modules = ROOT / "web" / "node_modules"
    for package in [modules / "svelte", *sorted((modules / "@fontsource-variable").iterdir())]:
        texts[package.name] = sorted(package.glob("LICENSE*"))
    missing = [name for name, files in texts.items() if not files]
    if missing:
        raise SystemExit(f"no license text found for: {', '.join(missing)}")
    return "\n\n".join(
        f"{'=' * 78}\n{name}\n{'=' * 78}\n\n" + "\n\n".join(
            f.read_text(encoding="utf-8", errors="replace").strip() for f in files)
        for name, files in texts.items()) + "\n"


def main() -> int:
    if not STATIC.exists():
        raise SystemExit("the web UI is not built: run `pnpm install && pnpm build` in web/ first")
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "THIRD-PARTY-LICENSES.txt").write_text(third_party_licenses(), encoding="utf-8")
    work = ROOT / "build" / "sidecar"
    args = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm", "--clean", "--onefile",
        "--name", "audio2lrc-server",
        "--distpath", str(work / "dist"),
        "--workpath", str(work / "build"),
        "--specpath", str(work),
        "--collect-data", "audio2lrc",
        "--collect-data", "pykakasi",
        "--collect-data", "pypinyin",
        "--collect-data", "langdetect",
        "--collect-submodules", "uvicorn",
        "--exclude-module", "tkinter",
        "--exclude-module", "prompt_toolkit",
        str(Path(__file__).with_name("audio2lrc_server.py")),
    ]
    # Stays a console program: Tauri's shell plugin starts it without a
    # window, and a windowed (--noconsole) build may have no stdout for the
    # ready line.
    subprocess.run(args, check=True, cwd=ROOT)
    exe = ".exe" if sys.platform == "win32" else ""
    dest = OUT / f"audio2lrc-server-{target_triple()}{exe}"
    shutil.copy2(work / "dist" / f"audio2lrc-server{exe}", dest)
    print(f"wrote {dest}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
