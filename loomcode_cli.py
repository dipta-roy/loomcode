#!/usr/bin/env python3
import argparse
import os
from pathlib import Path
import sys
import uvicorn

from loomcode.gui import prompt_server_config_gui
from loomcode.server import create_app
from loomcode.tls import ensure_tls_credentials, get_all_ipv4_addresses


def get_lan_addresses() -> list[str]:
    return [ip for ip in get_all_ipv4_addresses() if not ip.startswith("127.")]


def parse_args(argv: list[str]):
    parser = argparse.ArgumentParser(
        prog="loomcode",
        description="LoomCode - Cross-Platform Network Source Code Editor",
    )
    parser.add_argument(
        "positional_root",
        nargs="?",
        default=None,
        help="Workspace directory to serve (optional)",
    )
    parser.add_argument(
        "-r", "--root",
        action="append",
        dest="roots",
        default=None,
        help="Trusted workspace directory to serve (repeatable for multiple projects)",
    )
    parser.add_argument(
        "-p", "--port",
        type=int,
        default=int(os.environ.get("PORT", "3000")),
        help="Port to listen on (default: 3000)",
    )
    parser.add_argument(
        "--host",
        default=os.environ.get("HOST", "0.0.0.0"),
        help="Bind address (default: 0.0.0.0)",
    )
    parser.add_argument(
        "-t", "--token",
        default=os.environ.get("CODE_EDITOR_TOKEN", ""),
        help="Admin access token/password for full edit & terminal access",
    )
    parser.add_argument(
        "--readonly-token",
        default=os.environ.get("CODE_EDITOR_READONLY_TOKEN", ""),
        help="Optional read-only token (browse, search, view, download only)",
    )
    parser.add_argument(
        "--log",
        default=os.environ.get("CODE_EDITOR_LOG", ""),
        help="Path to JSONL audit log file (e.g. logs/traffic.jsonl)",
    )
    parser.add_argument(
        "--session-ttl",
        type=int,
        default=int(os.environ.get("CODE_EDITOR_SESSION_TTL", "86400")),
        help="Auth cookie lifetime in seconds (default: 86400)",
    )
    parser.add_argument(
        "--cert",
        default=os.environ.get("CODE_EDITOR_CERT", ""),
        help="Custom TLS certificate PEM path (default: auto self-signed)",
    )
    parser.add_argument(
        "--key",
        default=os.environ.get("CODE_EDITOR_KEY", ""),
        help="Custom TLS private key PEM path (default: auto self-signed)",
    )
    parser.add_argument(
        "--no-terminal",
        action="store_true",
        help="Disable the built-in web terminal",
    )
    parser.add_argument(
        "--ui", "--gui",
        action="store_true",
        dest="ui",
        help="Open tkinter GUI launcher",
    )
    return parser.parse_args(argv)


def _has_display() -> bool:
    if sys.platform == "win32" or sys.platform == "darwin":
        return True
    return bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))


def main():
    raw_argv = sys.argv[1:]
    args = parse_args(raw_argv)

    env_root = os.environ.get("CODE_EDITOR_ROOT", "")
    if args.roots:
        root_dirs = args.roots
    elif args.positional_root:
        root_dirs = [args.positional_root]
    elif env_root:
        root_dirs = [p for p in env_root.split(os.pathsep) if p]
    else:
        root_dirs = [os.getcwd()]

    port = args.port
    token = args.token
    readonly_token = args.readonly_token
    enable_terminal = not args.no_terminal
    log_file = args.log

    should_show_gui = args.ui or (
        len(raw_argv) == 0
        and not env_root
        and _has_display()
    )

    if should_show_gui:
        try:
            picked = prompt_server_config_gui(default_root=root_dirs[0], default_port=port)
        except Exception as exc:
            print(f"GUI launcher unavailable ({exc}); falling back to CLI defaults.")
        else:
            if picked is None:
                sys.exit(0)
            root_dirs = picked["roots"]
            port = picked["port"]
            token = picked["token"]
            readonly_token = picked["readonly_token"]
            enable_terminal = picked["enable_terminal"]
            log_file = picked["log_file"]

    resolved_roots = [Path(r).resolve() for r in root_dirs]
    cert_path, key_path, generated = ensure_tls_credentials(
        cert_path=args.cert or None,
        key_path=args.key or None,
    )

    app = create_app(
        root_dir=resolved_roots,
        token=token,
        readonly_token=readonly_token,
        enable_terminal=enable_terminal,
        log_file=log_file or None,
        session_ttl=args.session_ttl,
    )

    auth_summary = "Open on LAN (no token set)"
    if token and readonly_token:
        auth_summary = "Admin + Read-Only tokens required"
    elif token:
        auth_summary = "Admin token required"
    elif readonly_token:
        auth_summary = "Read-Only token configured"

    print("\nLoomCode Server is running (Python / TLS enabled)!")
    for idx, r in enumerate(resolved_roots, start=1):
        print(f"  Workspace {idx}: {r}")
    print(f"  TLS Cert   : {cert_path}{' (generated self-signed)' if generated else ''}")
    print(f"  Auth       : {auth_summary}")
    print(f"  Terminal   : {'Enabled' if enable_terminal else 'Disabled'}")
    if log_file:
        print(f"  Audit Log  : {Path(log_file).resolve()}")
    print("\nAccess URLs:")
    print(f"  Local      : https://localhost:{port}")
    if args.host == "0.0.0.0":
        for ip in get_lan_addresses():
            print(f"  Network    : https://{ip}:{port}")
    else:
        print(f"  Bound      : https://{args.host}:{port}")
    print("\nPress Ctrl+C to stop.\n")

    try:
        uvicorn.run(
            app,
            host=args.host,
            port=port,
            ssl_certfile=str(cert_path),
            ssl_keyfile=str(key_path),
            timeout_graceful_shutdown=1,
            log_level="warning",
        )
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
