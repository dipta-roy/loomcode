import asyncio
import json
import os
from pathlib import Path
import subprocess
import sys
from fastapi import WebSocket


def _get_default_shell() -> list[str]:
    if sys.platform == "win32":
        comspec = os.environ.get("COMSPEC", "powershell.exe")
        if "powershell" in comspec.lower():
            return [comspec, "-NoLogo"]
        return [comspec]
    shell = os.environ.get("SHELL", "/bin/bash")
    return [shell]


async def handle_terminal_ws(websocket: WebSocket, root_real_path: Path):
    await websocket.accept()
    if sys.platform == "win32":
        await _handle_windows_pty(websocket, root_real_path)
    else:
        await _handle_posix_pty(websocket, root_real_path)


async def _handle_windows_pty(websocket: WebSocket, root_real_path: Path):
    try:
        from winpty import PtyProcess
    except ImportError as exc:
        await websocket.send_text(
            json.dumps({"type": "error", "message": f"pywinpty not installed: {exc}"})
        )
        await websocket.close()
        return

    cmd = _get_default_shell()
    env = dict(os.environ)
    env["TERM"] = "xterm-256color"

    try:
        proc = PtyProcess.spawn(cmd, cwd=str(root_real_path), env=env, dimensions=(24, 80))
    except Exception as exc:
        await websocket.send_text(
            json.dumps({"type": "error", "message": f"Failed to start shell: {exc}"})
        )
        await websocket.close()
        return

    stop_event = asyncio.Event()

    async def read_pty():
        loop = asyncio.get_running_loop()
        try:
            while not stop_event.is_set() and proc.isalive():
                data = await loop.run_in_executor(None, proc.read, 4096)
                if data:
                    await websocket.send_text(json.dumps({"type": "output", "data": data}))
                else:
                    await asyncio.sleep(0.02)
        except EOFError:
            pass
        except Exception:
            pass
        finally:
            if not stop_event.is_set():
                try:
                    await websocket.send_text(
                        json.dumps({"type": "exit", "exitCode": proc.exitstatus or 0})
                    )
                    await websocket.close()
                except Exception:
                    pass

    reader_task = asyncio.create_task(read_pty())
    try:
        while True:
            raw = await websocket.receive_text()
            try:
                msg = json.loads(raw)
            except json.JSONDecodeError:
                continue
            mtype = msg.get("type")
            if mtype == "input" and isinstance(msg.get("data"), str):
                proc.write(msg["data"])
            elif mtype == "resize":
                cols = msg.get("cols")
                rows = msg.get("rows")
                if isinstance(cols, int) and isinstance(rows, int) and cols > 0 and rows > 0:
                    try:
                        proc.setwinsize(min(rows, 200), min(cols, 500))
                    except Exception:
                        pass
    except Exception:
        pass
    finally:
        stop_event.set()
        reader_task.cancel()
        try:
            if proc.isalive():
                proc.terminate(force=True)
        except Exception:
            pass


async def _handle_posix_pty(websocket: WebSocket, root_real_path: Path):
    import fcntl
    import pty
    import struct
    import termios

    master_fd, slave_fd = pty.openpty()
    cmd = _get_default_shell()
    env = dict(os.environ)
    env["TERM"] = "xterm-256color"

    try:
        proc = subprocess.Popen(
            cmd,
            stdin=slave_fd,
            stdout=slave_fd,
            stderr=slave_fd,
            cwd=str(root_real_path),
            env=env,
            preexec_fn=os.setsid,
            close_fds=True,
        )
    except Exception as exc:
        os.close(master_fd)
        os.close(slave_fd)
        await websocket.send_text(
            json.dumps({"type": "error", "message": f"Failed to start shell: {exc}"})
        )
        await websocket.close()
        return

    os.close(slave_fd)
    loop = asyncio.get_running_loop()
    stop_event = asyncio.Event()

    def on_master_readable():
        try:
            data = os.read(master_fd, 4096)
            if not data:
                loop.remove_reader(master_fd)
                stop_event.set()
                return
            text = data.decode("utf-8", errors="replace")
            asyncio.create_task(
                websocket.send_text(json.dumps({"type": "output", "data": text}))
            )
        except OSError:
            loop.remove_reader(master_fd)
            stop_event.set()

    loop.add_reader(master_fd, on_master_readable)

    try:
        while not stop_event.is_set():
            raw = await websocket.receive_text()
            try:
                msg = json.loads(raw)
            except json.JSONDecodeError:
                continue
            mtype = msg.get("type")
            if mtype == "input" and isinstance(msg.get("data"), str):
                os.write(master_fd, msg["data"].encode("utf-8"))
            elif mtype == "resize":
                cols = msg.get("cols")
                rows = msg.get("rows")
                if isinstance(cols, int) and isinstance(rows, int) and cols > 0 and rows > 0:
                    winsize = struct.pack("HHHH", min(rows, 200), min(cols, 500), 0, 0)
                    fcntl.ioctl(master_fd, termios.TIOCSWINSZ, winsize)
    except Exception:
        pass
    finally:
        try:
            loop.remove_reader(master_fd)
        except Exception:
            pass
        try:
            os.close(master_fd)
        except Exception:
            pass
        try:
            if proc.poll() is None:
                proc.terminate()
        except Exception:
            pass
