import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
import sys
from fastapi import FastAPI, HTTPException, Request, WebSocket
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .audit import AuditLogger
from .auth import COOKIE_NAME, AuthManager
from .routes_files import create_file_router
from .sync import SyncManager
from .terminal import handle_terminal_ws


class _CachedVendorStaticFiles(StaticFiles):
    async def get_response(self, path: str, scope):
        response = await super().get_response(path, scope)
        if response.status_code == 200:
            response.headers["Cache-Control"] = "public, max-age=86400"
        return response


class LoginBody(BaseModel):
    token: str = ""


def _build_workspace_registry(root_dirs: list[str | Path]) -> tuple[dict[str, dict], str]:
    workspaces: dict[str, dict] = {}
    used_ids: set[str] = set()
    first_id = ""

    for raw in root_dirs:
        p = Path(raw)
        if not p.exists():
            raise ValueError(f"Root path does not exist: {p}")
        resolved = p.resolve()
        if not resolved.is_dir():
            raise ValueError(f"Root path is not a directory: {resolved}")

        base_id = (resolved.name or "root").lower().replace(" ", "-")
        ws_id = base_id
        suffix = 2
        while ws_id in used_ids:
            ws_id = f"{base_id}-{suffix}"
            suffix += 1
        used_ids.add(ws_id)
        if not first_id:
            first_id = ws_id

        workspaces[ws_id] = {
            "id": ws_id,
            "name": resolved.name or str(resolved),
            "root": resolved,
            "sync": SyncManager(resolved),
        }

    return workspaces, first_id


def create_app(
    root_dir: str | Path | list[str | Path],
    token: str = "",
    readonly_token: str = "",
    enable_terminal: bool = True,
    log_file: str | Path | None = None,
    session_ttl: int = 86400,
) -> FastAPI:
    root_list = root_dir if isinstance(root_dir, list) else [root_dir]
    if not root_list:
        raise ValueError("At least one root directory is required")

    workspaces, default_ws_id = _build_workspace_registry(root_list)
    auth = AuthManager(admin_token=token, readonly_token=readonly_token, session_ttl=session_ttl)
    audit = AuditLogger(log_file)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        loop = asyncio.get_running_loop()
        prev_handler = loop.get_exception_handler()

        def _ignore_win_reset(ev_loop, context):
            exc = context.get("exception")
            if isinstance(exc, ConnectionResetError) and getattr(exc, "winerror", None) == 10054:
                return
            if prev_handler is not None:
                prev_handler(ev_loop, context)
            else:
                ev_loop.default_exception_handler(context)

        loop.set_exception_handler(_ignore_win_reset)
        for ws in workspaces.values():
            ws["sync"].start(loop)
        try:
            yield
        except asyncio.CancelledError:
            pass
        finally:
            for ws in workspaces.values():
                await ws["sync"].shutdown()

    app = FastAPI(title="LoomCode", lifespan=lifespan)

    @app.exception_handler(HTTPException)
    async def http_exception_handler(_request: Request, exc: HTTPException):
        return JSONResponse(status_code=exc.status_code, content={"error": exc.detail})

    # Auth endpoints (public)
    @app.get("/api/auth/status")
    def auth_status(request: Request):
        role = auth.get_role(request.headers, request.cookies, request.query_params)
        return {
            "authRequired": auth.auth_required,
            "authenticated": role is not None,
            "role": role,
        }

    @app.post("/api/auth/login")
    def auth_login(request: Request, body: LoginBody):
        ip = request.client.host if request.client else "unknown"
        if not auth.auth_required:
            return {"authenticated": True, "role": "admin"}
        role = auth.resolve_token_role(body.token)
        if not role:
            audit.log(ip=ip, action="auth:login_failed", status=401)
            raise HTTPException(status_code=401, detail="Invalid access token")

        audit.log(ip=ip, role=role, action="auth:login", status=200)
        resp = JSONResponse(content={"authenticated": True, "role": role})
        resp.set_cookie(
            key=COOKIE_NAME,
            value=auth.sign_role(role),
            httponly=True,
            samesite="lax",
            secure=True,
            max_age=auth.session_ttl,
            path="/",
        )
        return resp

    @app.post("/api/auth/logout")
    def auth_logout():
        resp = JSONResponse(content={"authenticated": not auth.auth_required, "role": None})
        resp.delete_cookie(key=COOKIE_NAME, path="/")
        return resp

    @app.get("/api/info")
    def get_info(request: Request):
        role = auth.require_http(request, write=False)
        ws_id = request.query_params.get("ws") or request.headers.get("x-workspace-id") or default_ws_id
        ws = workspaces.get(ws_id) or workspaces[default_ws_id]
        return {
            "workspaceId": ws["id"],
            "workspaceName": ws["name"],
            "workspaces": [{"id": w["id"], "name": w["name"]} for w in workspaces.values()],
            "terminalEnabled": enable_terminal and role == "admin",
            "authEnabled": auth.auth_required,
            "role": role,
        }

    # File & Git API router
    app.include_router(create_file_router(workspaces, default_ws_id, auth, audit))

    # WebSockets
    @app.websocket("/ws/sync")
    async def ws_sync(websocket: WebSocket):
        role = auth.get_ws_role(websocket)
        if role is None:
            await websocket.close(code=1008)
            return
        ws_id = websocket.query_params.get("ws") or default_ws_id
        ws = workspaces.get(ws_id)
        if not ws:
            await websocket.close(code=1008)
            return
        await ws["sync"].handle_ws(websocket, role=role)

    @app.websocket("/ws/terminal")
    async def ws_terminal(websocket: WebSocket):
        role = auth.get_ws_role(websocket)
        if not enable_terminal or role != "admin":
            await websocket.close(code=1008)
            return
        ws_id = websocket.query_params.get("ws") or default_ws_id
        ws = workspaces.get(ws_id)
        if not ws:
            await websocket.close(code=1008)
            return
        ip = websocket.client.host if websocket.client else "unknown"
        audit.log(ip=ip, role=role, workspace=ws["id"], action="terminal:connect")
        await handle_terminal_ws(websocket, ws["root"])

    # Serve cached offline vendor assets and static UI
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        public_dir = Path(sys._MEIPASS) / "public"
    else:
        public_dir = Path(__file__).resolve().parent.parent / "public"
    vendor_dir = public_dir / "vendor"
    if vendor_dir.is_dir():
        app.mount("/vendor", _CachedVendorStaticFiles(directory=str(vendor_dir)), name="vendor")
    app.mount("/", StaticFiles(directory=str(public_dir), html=True), name="static")

    return app
