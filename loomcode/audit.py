from datetime import datetime, timezone
import json
from pathlib import Path
import threading


class AuditLogger:
    """Thread-safe JSONL audit logger for network and file operations."""

    def __init__(self, log_path: str | Path | None = None):
        self.log_path = Path(log_path).resolve() if log_path else None
        self._lock = threading.Lock()
        if self.log_path:
            self.log_path.parent.mkdir(parents=True, exist_ok=True)

    @property
    def enabled(self) -> bool:
        return self.log_path is not None

    def log(
        self,
        *,
        ip: str,
        action: str,
        status: int | str = 200,
        role: str | None = None,
        workspace: str | None = None,
        path: str | None = None,
        detail: str | None = None,
    ) -> None:
        if not self.log_path:
            return
        entry = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "ip": ip,
            "role": role or "anonymous",
            "action": action,
            "status": status,
        }
        if workspace:
            entry["workspace"] = workspace
        if path:
            entry["path"] = path
        if detail:
            entry["detail"] = detail

        line = json.dumps(entry, ensure_ascii=False) + "\n"
        with self._lock:
            with open(self.log_path, "a", encoding="utf-8") as f:
                f.write(line)
