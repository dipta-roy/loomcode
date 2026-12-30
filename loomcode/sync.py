import asyncio
import json
from pathlib import Path
import time
from fastapi import WebSocket
from watchdog.events import FileSystemEventHandler
from watchdog.observers import Observer

from .path_security import IGNORED_DIRS, to_posix_relative


class _FsHandler(FileSystemEventHandler):
    def __init__(self, manager: "SyncManager"):
        self.manager = manager

    def on_any_event(self, event):
        if event.event_type not in ("created", "modified", "deleted", "moved"):
            return
        src = Path(event.src_path)
        if any(part in IGNORED_DIRS for part in src.parts):
            return

        if event.event_type == "moved":
            self.manager.schedule_fs_event("unlink", event.src_path, event.is_directory)
            self.manager.schedule_fs_event("add", event.dest_path, event.is_directory)
            return

        if event.event_type == "created":
            ev_name = "addDir" if event.is_directory else "add"
        elif event.event_type == "deleted":
            ev_name = "unlinkDir" if event.is_directory else "unlink"
        else:
            if event.is_directory:
                return
            ev_name = "change"

        self.manager.schedule_fs_event(ev_name, event.src_path, event.is_directory)


class SyncManager:
    def __init__(self, root_real_path: Path):
        self.root_real_path = root_real_path
        self.clients: set[WebSocket] = set()
        self.recent_writes: dict[str, tuple[str, float]] = {}
        self.loop: asyncio.AbstractEventLoop | None = None
        self.observer: Observer | None = None

    def start(self, loop: asyncio.AbstractEventLoop):
        self.loop = loop
        self.observer = Observer()
        self.observer.schedule(_FsHandler(self), str(self.root_real_path), recursive=True)
        self.observer.start()

    def stop(self):
        if self.observer:
            self.observer.stop()
            self.observer.join(timeout=0.5)
            self.observer = None

    async def shutdown(self):
        for ws in list(self.clients):
            try:
                await ws.close(code=1001)
            except Exception:
                pass
        self.clients.clear()
        self.stop()

    def _prune_recent_writes(self, now: float):
        expired = [k for k, (_cid, exp) in self.recent_writes.items() if now > exp]
        for k in expired:
            self.recent_writes.pop(k, None)

    def mark_self_write(self, posix_path: str, client_id: str | None):
        if not client_id:
            return
        now = time.time()
        self._prune_recent_writes(now)
        self.recent_writes[posix_path] = (client_id, now + 1.5)

    def _consume_source_client(self, posix_path: str) -> str | None:
        entry = self.recent_writes.pop(posix_path, None)
        if not entry:
            return None
        cid, expires_at = entry
        if time.time() > expires_at:
            return None
        return cid

    def schedule_fs_event(self, event_name: str, full_path: str, _is_dir: bool):
        if not self.loop or self.loop.is_closed():
            return
        try:
            rel = to_posix_relative(self.root_real_path, full_path)
        except ValueError:
            return
        if not rel:
            return
        source_cid = (
            self._consume_source_client(rel)
            if event_name in ("change", "add")
            else None
        )
        payload = {
            "type": "fs:change",
            "event": event_name,
            "path": rel,
            "sourceClientId": source_cid,
        }
        asyncio.run_coroutine_threadsafe(self.broadcast(payload), self.loop)

    async def broadcast(self, payload: dict, exclude: WebSocket | None = None):
        if not self.clients:
            return
        text = json.dumps(payload)
        dead: list[WebSocket] = []
        for ws in list(self.clients):
            if ws is exclude:
                continue
            try:
                await ws.send_text(text)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.clients.discard(ws)

    async def broadcast_presence(self):
        await self.broadcast({"type": "presence", "count": len(self.clients)})

    async def handle_ws(self, websocket: WebSocket, role: str = "admin"):
        await websocket.accept()
        self.clients.add(websocket)
        await self.broadcast_presence()
        try:
            while True:
                raw = await websocket.receive_text()
                if role != "admin":
                    continue
                try:
                    msg = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                # Relay live co-editing buffer updates to other connected clients
                if msg.get("type") == "doc:edit" and isinstance(msg.get("path"), str):
                    await self.broadcast(msg, exclude=websocket)
        except Exception:
            pass
        finally:
            self.clients.discard(websocket)
            await self.broadcast_presence()
