# LoomCode — Cross-Platform Network Source Code Editor

A self-hosted, TLS-encrypted web IDE built with **Python (FastAPI + Uvicorn)** and **Monaco Editor**, running on **Windows, Linux, and macOS**.

## Features

- **Cross-Platform**: Runs on Windows, Linux, and macOS inside a Python `.venv` with an Amber & Violet **tkinter** GUI launcher (`--ui`).
- **Multi-Project Switcher**: Approve multiple trusted folders (`-r` / `--root` or via the `tkinter` GUI) and switch projects from the top-bar dropdown.
- **Any Language + Markdown Viewer**: Offline-capable Monaco Editor with automatic language detection, Command Palette (`Ctrl+Shift+P`), Quick Open (`Ctrl+P`), and live sanitized `.md` preview (`Ctrl+Shift+V`).
- **Live Co-Editing & Conflict Guard**: Real-time buffer sync over `/ws/sync`, optimistic `mtime` conflict detection (`409 Conflict`), and side-by-side Diff view (`Alt+D`).
- **Git Source Control**: Sidebar Git panel with branch indicator, `M`/`U`/`A`/`D` badges, HEAD diffs, Stage, Unstage, Commit, Pull, and Push.
- **Drag-and-Drop & Zip Export**: Drag entire folders onto the Explorer to upload nested trees, right-click any folder to download as `.zip`, and run Search & Replace (`Ctrl+Shift+H`) with `.gitignore` filtering (supports text files up to `50 MB`).
- **Multi-Tab Web Terminal**: Interactive shell tabs (`xterm.js` + `pywinpty` on Windows, native `pty` on Linux/macOS).
- **Self-Signed TLS & Role-Based Auth**: Auto-generates X.509 certificates in `.certs/` for `HTTPS + WSS`, supports separate `--token` (admin) and `--readonly-token` (view/search/download only) passcodes, and optional JSONL audit logging (`--log`).

## Quick Start

### Windows (`start-loomcode.bat`)

Double-click `start-loomcode.bat` (creates `.venv`, installs `requirements.txt`, and opens the `tkinter` GUI launcher), or pass CLI arguments:

```bat
start-loomcode.bat --root "C:\Projects\api" --root "C:\Projects\web" --port 3000 --token "admin123" --readonly-token "view123" --log "logs\traffic.jsonl"
```

### Linux / macOS (`start-loomcode.sh`)

```bash
chmod +x start-loomcode.sh clean.sh build.sh
./start-loomcode.sh
```

Or pass CLI arguments directly:

```bash
./start-loomcode.sh --root /srv/projects/api --port 3000 --token "admin123"
```

### Direct Python CLI

```bash
python -m venv .venv
# Activate .venv, then:
pip install -r requirements.txt
python loomcode_cli.py --root /path/to/project --port 3000
```

### CLI Options

- `-r, --root <path>`: Trusted workspace directory to serve (repeatable for multiple projects; defaults to current directory)
- `-p, --port <number>`: Port to listen on (default: `3000`)
- `--host <addr>`: Bind address (default: `0.0.0.0` for network access)
- `-t, --token <secret>`: Admin passcode for full edit and terminal access
- `--readonly-token <secret>`: Optional read-only passcode (browse, search, view, and download only)
- `--log <path>`: Write JSONL network and file audit logs (e.g. `logs/traffic.jsonl`)
- `--session-ttl <seconds>`: Auth cookie lifetime in seconds (default: `86400`)
- `--cert <path>`: Custom TLS certificate PEM path (default: auto-generated self-signed in `.certs/`)
- `--key <path>`: Custom TLS private key PEM path (default: auto-generated self-signed in `.certs/`)
- `--no-terminal`: Disable the built-in web terminal
- `--ui`, `--gui`: Open the `tkinter` GUI launcher (also opens automatically when launched with no arguments on a desktop session)
- `-h, --help`: Show help

## Building Portable Distributions (`dist/`)

Run `build.bat` (Windows), `./build.sh` (Linux/macOS), or `python build_dist.py` to generate both portable `.zip` packages in `dist/`:

- `dist/loomcode-portable-source.zip` — Clean cross-platform source bundle (requires Python 3.11+ on target)
- `dist/loomcode-standalone-<os>-<arch>.zip` — Standalone PyInstaller executable bundle (no Python required on target)

## Keyboard Shortcuts

- `Ctrl+Shift+P`: Command Palette
- `Ctrl+P`: Quick Open file
- `Ctrl+S` / `Ctrl+Shift+S`: Save active file / Save all modified files
- `Ctrl+Shift+F` / `Ctrl+Shift+H`: Search / Search & Replace
- `Ctrl+Shift+V`: Toggle Markdown preview
- `Alt+D`: Toggle side-by-side Diff view
- `Ctrl+B`: Toggle Explorer sidebar
- ``Ctrl+` ``: Toggle multi-tab terminal
- `Alt+W`: Close active tab
- `Alt+←` / `Alt+→`: Previous / Next tab
- `Ctrl+,`: Open Editor Settings
- `Ctrl+K`: Show Keyboard Shortcuts modal

## Cleaning Temporary Files

- Windows: `clean.bat` (or `clean.bat --all` to also remove `.venv`)
- Linux / macOS: `./clean.sh` (or `./clean.sh --all`)

Removes `build/`, `.certs/`, `tmp/`, `__pycache__/`, `*.log`, and `*.tmp` while preserving `dist/`.

## Security & Marketing Site

- See [SECURITY.md](file:///f:/Code%20Editor/SECURITY.md) for the security architecture, threat model, and hardening recommendations.
- See [docs/index.html](file:///f:/Code%20Editor/docs/index.html) for the standalone marketing website.

## Running Tests

```bash
python -m unittest discover -s tests -v
```
