"""Build the server sidecar binary that the Tauri app bundles.

Run from the repository root after `pnpm build` in web/:

    uv run --extra server --with pyinstaller python desktop/sidecar/build.py

It writes desktop/src-tauri/binaries/audio2lrc-server-<target triple>[.exe],
the name Tauri expects for an external binary.
"""

import os
import shutil
import subprocess
import sys
from pathlib import Path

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


def main() -> int:
    if not STATIC.exists():
        raise SystemExit("the web UI is not built: run `pnpm install && pnpm build` in web/ first")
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
    OUT.mkdir(parents=True, exist_ok=True)
    dest = OUT / f"audio2lrc-server-{target_triple()}{exe}"
    shutil.copy2(work / "dist" / f"audio2lrc-server{exe}", dest)
    print(f"wrote {dest}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
