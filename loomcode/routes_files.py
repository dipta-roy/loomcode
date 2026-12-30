import base64
import binascii
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import zipfile
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel
from starlette.background import BackgroundTask

from .audit import AuditLogger
from .auth import AuthManager
from .path_security import (
    IGNORED_DIRS,
    PathSecurityError,
    is_gitignored,
    is_safe_existing_path,
    load_gitignore_patterns,
    resolve_safe_path,
    to_posix_relative,
)

MAX_SEARCH_FILE_BYTES = 1024 * 1024  # 1 MB
MAX_OPEN_FILE_BYTES = 50 * 1024 * 1024  # 50 MB
MAX_SEARCH_RESULTS = 200
MAX_QUICK_OPEN_FILES = 5000


def is_bytes_binary(buf: bytes) -> bool:
    return b"\x00" in buf[:8192]


def _raise_fs_error(exc: Exception):
    if isinstance(exc, PathSecurityError):
        raise HTTPException(status_code=403, detail=str(exc))
    if isinstance(exc, FileNotFoundError):
        raise HTTPException(status_code=404, detail="File or directory not found")
    if isinstance(exc, FileExistsError):
        raise HTTPException(status_code=409, detail="Target already exists")
    if isinstance(exc, PermissionError):
        raise HTTPException(status_code=403, detail="Permission denied")
    raise HTTPException(status_code=500, detail="Internal server error")


class SaveFileBody(BaseModel):
    path: str
    content: str
    expectedMtimeMs: float | None = None
    force: bool = False
    clientId: str | None = None


class CreateBody(BaseModel):
    path: str
    type: str = "file"


class RenameBody(BaseModel):
    oldPath: str
    newPath: str


class UploadBody(BaseModel):
    dir: str = ""
    name: str
    contentBase64: str


class ReplaceBody(BaseModel):
    q: str
    replace: str = ""
    caseSensitive: bool = False
    regex: bool = False
    respectGitignore: bool = True


class GitPathBody(BaseModel):
    path: str = ""
    all: bool = False


class GitCommitBody(BaseModel):
    message: str


def _iter_safe_files(root_real_path: Path, respect_gitignore: bool = True):
    """Yield (full_path, posix_rel, stat_result) within root_real_path."""
    patterns = load_gitignore_patterns(root_real_path) if respect_gitignore else []
    stack = [root_real_path]
    while stack:
        current = stack.pop()
        try:
            with os.scandir(current) as it:
                for entry in it:
                    try:
                        full = Path(entry.path)
                        rel = to_posix_relative(root_real_path, full)
                        if entry.is_dir(follow_symlinks=False):
                            if entry.name in IGNORED_DIRS:
                                continue
                            if patterns and is_gitignored(rel, entry.name, patterns):
                                continue
                            stack.append(full)
                        elif entry.is_file(follow_symlinks=True):
                            if entry.is_symlink() and not is_safe_existing_path(root_real_path, full):
                                continue
                            if patterns and is_gitignored(rel, entry.name, patterns):
                                continue
                            st = entry.stat(follow_symlinks=True)
                            yield full, rel, st
                    except OSError:
                        continue
        except OSError:
            continue


def create_file_router(
    workspaces: dict[str, dict],
    default_ws_id: str,
    auth: AuthManager,
    audit: AuditLogger,
) -> APIRouter:
    def _get_ws(request: Request) -> dict:
        ws_id = request.query_params.get("ws") or request.headers.get("x-workspace-id") or default_ws_id
        ws = workspaces.get(ws_id)
        if not ws:
            raise HTTPException(status_code=404, detail="Workspace not found")
        return ws

    def _read_auth(request: Request) -> str:
        return auth.require_http(request, write=False)

    def _write_auth(request: Request) -> str:
        return auth.require_http(request, write=True)

    def _audit(request: Request, role: str, ws: dict, action: str, path: str = "", status: int = 200):
        ip = request.client.host if request.client else "unknown"
        audit.log(ip=ip, role=role, workspace=ws["id"], action=action, path=path, status=status)

    router = APIRouter(prefix="/api")

    @router.get("/tree")
    def get_tree(
        request: Request,
        path: str = Query(default=""),
        role: str = Depends(_read_auth),
    ):
        ws = _get_ws(request)
        root_real_path: Path = ws["root"]
        try:
            target_dir = resolve_safe_path(root_real_path, path)
            if not target_dir.is_dir():
                raise HTTPException(status_code=400, detail="Path is not a directory")

            entries = []
            with os.scandir(target_dir) as it:
                for entry in it:
                    try:
                        item_path = Path(entry.path)
                        if entry.is_symlink() and not is_safe_existing_path(root_real_path, item_path):
                            continue
                        is_dir = entry.is_dir(follow_symlinks=True)
                        st = entry.stat(follow_symlinks=True)
                    except OSError:
                        continue
                    entries.append({
                        "name": entry.name,
                        "path": to_posix_relative(root_real_path, item_path),
                        "type": "dir" if is_dir else "file",
                        "size": st.st_size,
                        "mtimeMs": st.st_mtime * 1000.0,
                    })

            entries.sort(key=lambda e: (0 if e["type"] == "dir" else 1, e["name"].lower()))
            return {
                "path": to_posix_relative(root_real_path, target_dir),
                "entries": entries,
            }
        except HTTPException:
            raise
        except Exception as exc:
            _raise_fs_error(exc)

    @router.get("/files/list")
    def get_files_list(
        request: Request,
        respectGitignore: bool = Query(default=True),
        role: str = Depends(_read_auth),
    ):
        ws = _get_ws(request)
        files: list[str] = []
        for _full, rel, _st in _iter_safe_files(ws["root"], respect_gitignore=respectGitignore):
            files.append(rel)
            if len(files) >= MAX_QUICK_OPEN_FILES:
                break
        return {"files": files, "truncated": len(files) >= MAX_QUICK_OPEN_FILES}

    @router.get("/file")
    def read_file(
        request: Request,
        path: str = Query(default=""),
        role: str = Depends(_read_auth),
    ):
        if not path:
            raise HTTPException(status_code=400, detail="Missing path parameter")
        ws = _get_ws(request)
        root_real_path: Path = ws["root"]
        try:
            target_file = resolve_safe_path(root_real_path, path)
            if not target_file.exists():
                raise FileNotFoundError()
            if not target_file.is_file():
                raise HTTPException(status_code=400, detail="Path is not a file")

            st = target_file.stat()
            mtime_ms = st.st_mtime * 1000.0
            rel = to_posix_relative(root_real_path, target_file)

            if st.st_size > MAX_OPEN_FILE_BYTES:
                return {"path": rel, "tooLarge": True, "size": st.st_size, "mtimeMs": mtime_ms}

            with open(target_file, "rb") as f:
                head = f.read(8192)
            if is_bytes_binary(head):
                return {"path": rel, "isBinary": True, "size": st.st_size, "mtimeMs": mtime_ms}

            content = target_file.read_text(encoding="utf-8", errors="replace")
            _audit(request, role, ws, "file:read", rel)
            return {"path": rel, "content": content, "size": st.st_size, "mtimeMs": mtime_ms}
        except HTTPException:
            raise
        except Exception as exc:
            _raise_fs_error(exc)

    @router.put("/file")
    def save_file(
        request: Request,
        body: SaveFileBody,
        role: str = Depends(_write_auth),
    ):
        if not body.path:
            raise HTTPException(status_code=400, detail="Missing path")
        ws = _get_ws(request)
        root_real_path: Path = ws["root"]
        try:
            target_file = resolve_safe_path(root_real_path, body.path)
            if target_file.exists():
                if not target_file.is_file():
                    raise HTTPException(status_code=400, detail="Target is not a file")
                st = target_file.stat()
                current_mtime_ms = st.st_mtime * 1000.0
                if (
                    not body.force
                    and body.expectedMtimeMs is not None
                    and abs(current_mtime_ms - body.expectedMtimeMs) > 1.0
                ):
                    return JSONResponse(
                        status_code=409,
                        content={
                            "error": "File was modified on disk since it was opened",
                            "currentMtimeMs": current_mtime_ms,
                        },
                    )
            else:
                target_file.parent.mkdir(parents=True, exist_ok=True)

            target_file.write_text(body.content, encoding="utf-8")
            new_st = target_file.stat()
            posix_path = to_posix_relative(root_real_path, target_file)
            ws["sync"].mark_self_write(posix_path, body.clientId)
            _audit(request, role, ws, "file:save", posix_path)

            return {
                "path": posix_path,
                "size": new_st.st_size,
                "mtimeMs": new_st.st_mtime * 1000.0,
            }
        except HTTPException:
            raise
        except Exception as exc:
            _raise_fs_error(exc)

    @router.post("/create", status_code=201)
    def create_entry(
        request: Request,
        body: CreateBody,
        role: str = Depends(_write_auth),
    ):
        cleaned = body.path.strip()
        if not cleaned:
            raise HTTPException(status_code=400, detail="Missing path")
        ws = _get_ws(request)
        root_real_path: Path = ws["root"]
        try:
            target = resolve_safe_path(root_real_path, cleaned)
            if target.exists():
                raise HTTPException(status_code=409, detail="Already exists")
            if body.type == "dir":
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text("", encoding="utf-8")
            rel = to_posix_relative(root_real_path, target)
            _audit(request, role, ws, f"create:{body.type}", rel, 201)
            return {
                "path": rel,
                "type": "dir" if body.type == "dir" else "file",
            }
        except HTTPException:
            raise
        except Exception as exc:
            _raise_fs_error(exc)

    @router.post("/rename")
    def rename_entry(
        request: Request,
        body: RenameBody,
        role: str = Depends(_write_auth),
    ):
        if not body.oldPath or not body.newPath:
            raise HTTPException(status_code=400, detail="Missing oldPath or newPath")
        ws = _get_ws(request)
        root_real_path: Path = ws["root"]
        try:
            src = resolve_safe_path(root_real_path, body.oldPath)
            dest = resolve_safe_path(root_real_path, body.newPath)
            if src == root_real_path:
                raise HTTPException(status_code=403, detail="Cannot rename workspace root")
            if not src.exists():
                raise FileNotFoundError()
            if dest.exists():
                raise HTTPException(status_code=409, detail="Destination already exists")
            dest.parent.mkdir(parents=True, exist_ok=True)
            src.rename(dest)
            old_rel = to_posix_relative(root_real_path, src)
            new_rel = to_posix_relative(root_real_path, dest)
            _audit(request, role, ws, "rename", f"{old_rel} -> {new_rel}")
            return {"oldPath": old_rel, "newPath": new_rel}
        except HTTPException:
            raise
        except Exception as exc:
            _raise_fs_error(exc)

    @router.delete("/file")
    def delete_entry(
        request: Request,
        path: str = Query(default=""),
        role: str = Depends(_write_auth),
    ):
        if not path:
            raise HTTPException(status_code=400, detail="Missing path")
        ws = _get_ws(request)
        root_real_path: Path = ws["root"]
        try:
            target = resolve_safe_path(root_real_path, path)
            if target == root_real_path:
                raise HTTPException(status_code=403, detail="Cannot delete workspace root")
            if not target.exists():
                raise FileNotFoundError()
            rel = to_posix_relative(root_real_path, target)
            if target.is_dir():
                shutil.rmtree(target)
            else:
                target.unlink()
            _audit(request, role, ws, "delete", rel)
            return {"deleted": rel}
        except HTTPException:
            raise
        except Exception as exc:
            _raise_fs_error(exc)

    @router.get("/search")
    def search_files(
        request: Request,
        q: str = Query(default=""),
        caseSensitive: bool = Query(default=False),
        regex: bool = Query(default=False),
        respectGitignore: bool = Query(default=True),
        role: str = Depends(_read_auth),
    ):
        if not q:
            return {"matches": [], "truncated": False}
        ws = _get_ws(request)

        matcher = None
        if regex:
            try:
                flags = 0 if caseSensitive else re.IGNORECASE
                matcher = re.compile(q, flags)
            except re.error:
                raise HTTPException(status_code=400, detail="Invalid regular expression")

        needle = q if caseSensitive else q.lower()
        matches = []
        truncated = False

        for full, rel, st in _iter_safe_files(ws["root"], respect_gitignore=respectGitignore):
            if truncated:
                break
            if st.st_size > MAX_SEARCH_FILE_BYTES:
                continue
            try:
                with open(full, "rb") as f:
                    head = f.read(8192)
                    if is_bytes_binary(head):
                        continue
                    rest = f.read(MAX_SEARCH_FILE_BYTES - len(head))
                raw = head + rest
            except OSError:
                continue

            text = raw.decode("utf-8", errors="replace")
            for idx, line_text in enumerate(text.splitlines(), start=1):
                col = -1
                if matcher is not None:
                    m = matcher.search(line_text)
                    if m:
                        col = m.start() + 1
                else:
                    hay = line_text if caseSensitive else line_text.lower()
                    pos = hay.find(needle)
                    if pos != -1:
                        col = pos + 1
                if col != -1:
                    matches.append({
                        "path": rel,
                        "line": idx,
                        "column": col,
                        "text": line_text[:240],
                    })
                    if len(matches) >= MAX_SEARCH_RESULTS:
                        truncated = True
                        break

        return {"matches": matches, "truncated": truncated}

    @router.post("/search/replace")
    def replace_in_files(
        request: Request,
        body: ReplaceBody,
        role: str = Depends(_write_auth),
    ):
        if not body.q:
            raise HTTPException(status_code=400, detail="Missing search query")
        ws = _get_ws(request)

        flags = 0 if body.caseSensitive else re.IGNORECASE
        if body.regex:
            try:
                matcher = re.compile(body.q, flags)
            except re.error:
                raise HTTPException(status_code=400, detail="Invalid regular expression")
        else:
            matcher = re.compile(re.escape(body.q), flags)

        files_modified = 0
        total_replacements = 0

        for full, _rel, st in _iter_safe_files(ws["root"], respect_gitignore=body.respectGitignore):
            if st.st_size > MAX_SEARCH_FILE_BYTES:
                continue
            try:
                with open(full, "rb") as f:
                    head = f.read(8192)
                    if is_bytes_binary(head):
                        continue
                    rest = f.read(MAX_SEARCH_FILE_BYTES - len(head))
                raw = head + rest
                text = raw.decode("utf-8")
            except (OSError, UnicodeDecodeError):
                continue

            new_text, count = matcher.subn(body.replace, text)
            if count > 0:
                full.write_bytes(new_text.encode("utf-8"))
                files_modified += 1
                total_replacements += count

        _audit(request, role, ws, "search:replace", f"{files_modified} files, {total_replacements} hits")
        return {"filesModified": files_modified, "replacements": total_replacements}

    @router.get("/file/download")
    def download_file(
        request: Request,
        path: str = Query(default=""),
        role: str = Depends(_read_auth),
    ):
        if not path:
            raise HTTPException(status_code=400, detail="Missing path parameter")
        ws = _get_ws(request)
        try:
            target = resolve_safe_path(ws["root"], path)
            if not target.exists():
                raise FileNotFoundError()
            if not target.is_file():
                raise HTTPException(status_code=400, detail="Path is not a file")
            _audit(request, role, ws, "file:download", to_posix_relative(ws["root"], target))
            return FileResponse(path=str(target), filename=target.name)
        except HTTPException:
            raise
        except Exception as exc:
            _raise_fs_error(exc)

    @router.get("/dir/download")
    def download_dir_zip(
        request: Request,
        path: str = Query(default=""),
        role: str = Depends(_read_auth),
    ):
        ws = _get_ws(request)
        root_real_path: Path = ws["root"]
        try:
            target = resolve_safe_path(root_real_path, path)
            if not target.exists():
                raise FileNotFoundError()
            if not target.is_dir():
                raise HTTPException(status_code=400, detail="Path is not a directory")

            tmp_fd, tmp_zip_path = tempfile.mkstemp(suffix=".zip", prefix="loomcode-zip-")
            os.close(tmp_fd)

            with zipfile.ZipFile(tmp_zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                for full, rel, _st in _iter_safe_files(target, respect_gitignore=False):
                    zf.write(full, arcname=rel)

            zip_name = f"{target.name or ws['name']}.zip"
            _audit(request, role, ws, "dir:download", to_posix_relative(root_real_path, target) or ".")
            return FileResponse(
                path=tmp_zip_path,
                filename=zip_name,
                media_type="application/zip",
                background=BackgroundTask(lambda p=tmp_zip_path: os.unlink(p) if os.path.exists(p) else None),
            )
        except HTTPException:
            raise
        except Exception as exc:
            _raise_fs_error(exc)

    @router.post("/upload", status_code=201)
    def upload_file(
        request: Request,
        body: UploadBody,
        role: str = Depends(_write_auth),
    ):
        cleaned_name = body.name.replace("\\", "/").strip("/")
        if not cleaned_name:
            raise HTTPException(status_code=400, detail="Missing file name")
        if ".." in cleaned_name.split("/"):
            cleaned_name = Path(cleaned_name).name
        try:
            data = base64.b64decode(body.contentBase64, validate=True)
        except (binascii.Error, ValueError):
            raise HTTPException(status_code=400, detail="Invalid base64 payload")
        if len(data) > MAX_OPEN_FILE_BYTES:
            raise HTTPException(status_code=413, detail="Uploaded file exceeds 50 MB limit")

        ws = _get_ws(request)
        root_real_path: Path = ws["root"]
        try:
            # Allow relative subfolder paths (for folder DnD) while resolve_safe_path blocks any '..' escape
            rel_dir = body.dir.replace("\\", "/").strip("/")
            rel_target = f"{rel_dir}/{cleaned_name}" if rel_dir else cleaned_name
            target = resolve_safe_path(root_real_path, rel_target)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
            rel = to_posix_relative(root_real_path, target)
            _audit(request, role, ws, "file:upload", rel, 201)
            return {"path": rel, "size": len(data)}
        except HTTPException:
            raise
        except Exception as exc:
            _raise_fs_error(exc)

    def _run_git(root_real_path: Path, args: list[str], timeout: int = 8) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["git", *args],
            cwd=str(root_real_path),
            capture_output=True,
            text=True,
            timeout=timeout,
            check=True,
        )

    @router.get("/git/status")
    def git_status(request: Request, role: str = Depends(_read_auth)):
        ws = _get_ws(request)
        root_real_path: Path = ws["root"]
        try:
            branch_res = _run_git(root_real_path, ["rev-parse", "--abbrev-ref", "HEAD"], timeout=3)
            status_res = _run_git(root_real_path, ["status", "--porcelain"], timeout=3)
            files: dict[str, str] = {}
            staged: list[dict] = []
            unstaged: list[dict] = []
            for line in status_res.stdout.splitlines():
                if not line or len(line) < 4:
                    continue
                x, y = line[0], line[1]
                file_path = line[3:].strip()
                if " -> " in file_path:
                    file_path = file_path.split(" -> ")[-1].strip()
                file_path = file_path.strip('"').replace("\\", "/")
                if x == "?" and y == "?":
                    files[file_path] = "U"
                    unstaged.append({"path": file_path, "status": "U"})
                else:
                    if x != " ":
                        staged.append({"path": file_path, "status": x})
                    if y != " ":
                        unstaged.append({"path": file_path, "status": y})
                    files[file_path] = y if y != " " else x
            return {
                "isGitRepo": True,
                "branch": branch_res.stdout.strip(),
                "files": files,
                "staged": staged,
                "unstaged": unstaged,
            }
        except Exception:
            return {"isGitRepo": False, "branch": None, "files": {}, "staged": [], "unstaged": []}

    @router.get("/git/diff")
    def git_diff(
        request: Request,
        path: str = Query(default=""),
        role: str = Depends(_read_auth),
    ):
        if not path:
            raise HTTPException(status_code=400, detail="Missing path")
        ws = _get_ws(request)
        root_real_path: Path = ws["root"]
        try:
            target = resolve_safe_path(root_real_path, path)
            rel = to_posix_relative(root_real_path, target)
            head_content = ""
            try:
                head_res = _run_git(root_real_path, ["show", f"HEAD:{rel}"], timeout=4)
                head_content = head_res.stdout
            except subprocess.CalledProcessError:
                head_content = ""
            current_content = target.read_text(encoding="utf-8", errors="replace") if target.is_file() else ""
            return {"path": rel, "original": head_content, "modified": current_content}
        except HTTPException:
            raise
        except Exception as exc:
            _raise_fs_error(exc)

    @router.post("/git/stage")
    def git_stage(request: Request, body: GitPathBody, role: str = Depends(_write_auth)):
        ws = _get_ws(request)
        try:
            if body.all:
                _run_git(ws["root"], ["add", "-A"])
            else:
                target = resolve_safe_path(ws["root"], body.path)
                rel = to_posix_relative(ws["root"], target)
                _run_git(ws["root"], ["add", "--", rel])
            _audit(request, role, ws, "git:stage", body.path or "ALL")
            return {"ok": True}
        except subprocess.CalledProcessError as exc:
            raise HTTPException(status_code=400, detail=exc.stderr.strip() or "git add failed")
        except Exception as exc:
            _raise_fs_error(exc)

    @router.post("/git/unstage")
    def git_unstage(request: Request, body: GitPathBody, role: str = Depends(_write_auth)):
        ws = _get_ws(request)
        try:
            target = resolve_safe_path(ws["root"], body.path)
            rel = to_posix_relative(ws["root"], target)
            _run_git(ws["root"], ["reset", "HEAD", "--", rel])
            _audit(request, role, ws, "git:unstage", rel)
            return {"ok": True}
        except subprocess.CalledProcessError as exc:
            raise HTTPException(status_code=400, detail=exc.stderr.strip() or "git reset failed")
        except Exception as exc:
            _raise_fs_error(exc)

    @router.post("/git/commit")
    def git_commit(request: Request, body: GitCommitBody, role: str = Depends(_write_auth)):
        msg = body.message.strip()
        if not msg:
            raise HTTPException(status_code=400, detail="Commit message cannot be empty")
        ws = _get_ws(request)
        try:
            res = _run_git(ws["root"], ["commit", "-m", msg])
            _audit(request, role, ws, "git:commit", msg[:80])
            return {"ok": True, "output": res.stdout.strip()}
        except subprocess.CalledProcessError as exc:
            raise HTTPException(status_code=400, detail=exc.stderr.strip() or exc.stdout.strip() or "git commit failed")

    @router.post("/git/pull")
    def git_pull(request: Request, role: str = Depends(_write_auth)):
        ws = _get_ws(request)
        try:
            res = _run_git(ws["root"], ["pull"], timeout=20)
            _audit(request, role, ws, "git:pull")
            return {"ok": True, "output": res.stdout.strip()}
        except subprocess.CalledProcessError as exc:
            raise HTTPException(status_code=400, detail=exc.stderr.strip() or "git pull failed")

    @router.post("/git/push")
    def git_push(request: Request, role: str = Depends(_write_auth)):
        ws = _get_ws(request)
        try:
            res = _run_git(ws["root"], ["push"], timeout=20)
            _audit(request, role, ws, "git:push")
            return {"ok": True, "output": res.stdout.strip() or "Pushed"}
        except subprocess.CalledProcessError as exc:
            raise HTTPException(status_code=400, detail=exc.stderr.strip() or "git push failed")

    return router
