#!/usr/bin/env python3
"""Build both portable LoomCode distributions into dist/:
1. dist/loomcode-portable-source.zip (cross-platform source bundle)
2. dist/loomcode-standalone-<os>-<arch>.zip (PyInstaller standalone executable)
"""
import hashlib
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import zipfile

ROOT = Path(__file__).resolve().parent
DIST_DIR = ROOT / "dist"
BUILD_DIR = ROOT / "build"

SOURCE_FILES = [
    "loomcode_cli.py",
    "requirements.txt",
    "start-loomcode.bat",
    "start-loomcode.sh",
    "clean.bat",
    "clean.sh",
    "README.md",
    "SECURITY.md",
]
SOURCE_DIRS = ["loomcode", "public"]
SKIP_NAMES = {"__pycache__", ".DS_Store"}


def build_source_zip() -> Path:
    out_zip = DIST_DIR / "loomcode-portable-source.zip"
    print(f"1. Creating source bundle: {out_zip}")
    with zipfile.ZipFile(out_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for fname in SOURCE_FILES:
            fpath = ROOT / fname
            if fpath.is_file():
                zf.write(fpath, arcname=f"loomcode/{fname}")
        for dname in SOURCE_DIRS:
            dpath = ROOT / dname
            if not dpath.is_dir():
                continue
            for cur_root, dirs, files in os.walk(dpath):
                dirs[:] = [d for d in dirs if d not in SKIP_NAMES]
                for file in files:
                    if file in SKIP_NAMES or file.endswith(".pyc"):
                        continue
                    full = Path(cur_root) / file
                    rel = full.relative_to(ROOT).as_posix()
                    zf.write(full, arcname=f"loomcode/{rel}")
    return out_zip


def ensure_pyinstaller():
    try:
        import PyInstaller  # noqa: F401
    except ImportError:
        print("   Installing pyinstaller into active Python environment...")
        subprocess.check_call([sys.executable, "-m", "pip", "install", "pyinstaller"])


def build_standalone_zip() -> Path:
    ensure_pyinstaller()
    sep = ";" if sys.platform == "win32" else ":"
    system_name = "windows" if sys.platform == "win32" else ("macos" if sys.platform == "darwin" else "linux")
    arch = platform.machine().lower() or "x64"
    out_zip = DIST_DIR / f"loomcode-standalone-{system_name}-{arch}.zip"

    print(f"2. Building standalone binary with PyInstaller -> {out_zip}")
    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onedir",
        "--name",
        "loomcode",
        "--add-data",
        f"{ROOT / 'public'}{sep}public",
        "--hidden-import",
        "uvicorn.logging",
        "--hidden-import",
        "uvicorn.loops.auto",
        "--hidden-import",
        "uvicorn.protocols.http.auto",
        "--hidden-import",
        "uvicorn.protocols.websockets.auto",
        "--hidden-import",
        "uvicorn.lifespan.on",
        "--hidden-import",
        "watchdog.observers",
    ]
    if sys.platform == "win32":
        cmd.extend(["--hidden-import", "winpty"])
    cmd.append(str(ROOT / "loomcode_cli.py"))

    subprocess.check_call(cmd, cwd=str(ROOT))

    bundle_dir = DIST_DIR / "loomcode"
    with zipfile.ZipFile(out_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for cur_root, _dirs, files in os.walk(bundle_dir):
            for file in files:
                full = Path(cur_root) / file
                rel = full.relative_to(DIST_DIR).as_posix()
                zf.write(full, arcname=rel)

    # Clean temporary PyInstaller build artifacts
    shutil.rmtree(BUILD_DIR, ignore_errors=True)
    spec_file = ROOT / "loomcode.spec"
    if spec_file.exists():
        spec_file.unlink()

    return out_zip


def write_sha256(file_path: Path) -> tuple[Path, str]:
    h = hashlib.sha256()
    with open(file_path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    digest = h.hexdigest()
    checksum_path = file_path.with_suffix(file_path.suffix + ".sha256")
    checksum_path.write_text(f"{digest}  {file_path.name}\n", encoding="utf-8")
    return checksum_path, digest


def main():
    shutil.rmtree(DIST_DIR, ignore_errors=True)
    shutil.rmtree(BUILD_DIR, ignore_errors=True)
    DIST_DIR.mkdir(parents=True, exist_ok=True)

    src_zip = build_source_zip()
    bin_zip = build_standalone_zip()

    src_chk, src_hex = write_sha256(src_zip)
    bin_chk, bin_hex = write_sha256(bin_zip)

    sums_path = DIST_DIR / "SHA256SUMS.txt"
    sums_path.write_text(
        f"{src_hex}  {src_zip.name}\n{bin_hex}  {bin_zip.name}\n",
        encoding="utf-8",
    )

    print("\nBuild complete!")
    print(f"  Source Zip     : {src_zip} ({src_zip.stat().st_size / (1024 * 1024):.1f} MB)")
    print(f"  Source SHA256  : {src_chk} ({src_hex})")
    print(f"  Standalone Zip : {bin_zip} ({bin_zip.stat().st_size / (1024 * 1024):.1f} MB)")
    print(f"  Stand. SHA256  : {bin_chk} ({bin_hex})")
    print(f"  Combined Sums  : {sums_path}")


if __name__ == "__main__":
    main()
