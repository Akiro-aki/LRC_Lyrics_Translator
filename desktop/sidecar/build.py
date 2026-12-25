"""Build the server sidecar binary that the Tauri app bundles.

Run from the repository root after `pnpm build` in web/:

    uv run --extra server --with pyinstaller python desktop/sidecar/build.py

It writes desktop/src-tauri/binaries/audio2lrc-server-<target triple>[.exe],
the name Tauri expects for an external binary, and THIRD-PARTY-LICENSES.txt
next to it.
"""

import json
import os
import shutil
import subprocess
import sys
import sysconfig
from importlib import metadata
from pathlib import Path

from packaging.requirements import Requirement

ROOT = Path(__file__).resolve().parents[2]
STATIC = ROOT / "src" / "audio2lrc" / "server" / "static" / "index.html"
OUT = ROOT / "desktop" / "src-tauri" / "binaries"
LICENSE_NAMES = ("LICENSE", "LICENCE", "COPYING", "COPYRIGHT", "NOTICE", "AUTHORS", "UNLICENSE")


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


def license_texts(folder: Path) -> list[str]:
    files = [f for f in [*folder.iterdir(), *folder.glob("LICENSES/*")]
             if f.is_file() and (f.name.upper().startswith(LICENSE_NAMES) or f.parent.name == "LICENSES")]
    return [f.read_text(encoding="utf-8", errors="replace") for f in sorted(files)]


def rust_licenses() -> dict[str, list[str]]:
    """License texts of the crates linked into the app on this system."""
    out = subprocess.run(
        ["cargo", "metadata", "--locked", "--format-version", "1", "--filter-platform", target_triple(),
         "--manifest-path", str(ROOT / "desktop" / "src-tauri" / "Cargo.toml")],
        stdout=subprocess.PIPE, encoding="utf-8", check=True).stdout
    data = json.loads(out)
    packages = {p["id"]: p for p in data["packages"]}
    nodes = {n["id"]: n for n in data["resolve"]["nodes"]}
    root = data["resolve"]["root"]
    seen, todo = {root}, [root]
    while todo:
        for dep in nodes[todo.pop()]["deps"]:
            linked = any(kind["kind"] is None for kind in dep["dep_kinds"])  # not build or dev
            if linked and dep["pkg"] not in seen:
                seen.add(dep["pkg"])
                todo.append(dep["pkg"])
    texts = {}
    for crate in (packages[i] for i in seen - {root}):
        found = license_texts(Path(crate["manifest_path"]).parent)
        if not found and crate["license"]:
            found = [f"This crate ships no license text. It states: {crate['license']}\n"
                     f"Authors: {', '.join(crate['authors']) or 'not given'}\n"
                     f"Source: https://crates.io/crates/{crate['name']}/{crate['version']}"]
        texts[f"{crate['name']} {crate['version']} (Rust)"] = found
    return texts


def third_party_licenses() -> str:
    found: dict[str, metadata.Distribution] = {}
    bundled_packages("audio2lrc", {"server"}, found)
    texts = {
        f"{name} {dist.version} (Python)": [
            Path(f.locate()).read_text(encoding="utf-8", errors="replace")
            for f in dist.files or [] if f.name.upper().startswith(LICENSE_NAMES)]
        for name, dist in found.items()}
    legal = ROOT / "licenses" / "SudachiDict-LEGAL.txt"  # missing from its PyPI package
    texts["UniDic, in sudachidict-small (Python)"] = [legal.read_text(encoding="utf-8")]
    python = [p for p in (Path(sysconfig.get_path("stdlib")), Path(sys.base_prefix))
              if (p / "LICENSE.txt").exists()]
    texts[f"Python {sys.version.split()[0]}"] = license_texts(python[0]) if python else []
    modules = ROOT / "web" / "node_modules"
    for package in [modules / "svelte", *(modules / "@fontsource-variable").iterdir()]:
        texts[f"{package.name} (web)"] = license_texts(package)
    texts.update(rust_licenses())
    missing = [name for name, found_texts in texts.items() if not found_texts]
    if missing:
        raise SystemExit(f"no license text found for: {', '.join(missing)}")

    # Many packages share the same text: print it once, under all their names.
    names: dict[str, list[str]] = {}
    for name in sorted(texts, key=str.lower):
        for text in texts[name]:
            names.setdefault("\n".join(line.rstrip() for line in text.strip().splitlines()), []).append(name)
    rule = "=" * 78
    return "\n\n".join(f"{rule}\n{chr(10).join(dict.fromkeys(used))}\n{rule}\n\n{text}"
                       for text, used in names.items()) + "\n"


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
        "--collect-data", "sudachipy",
        "--collect-data", "sudachidict_small",
        "--hidden-import", "sudachidict_small",  # loaded by name at run time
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
