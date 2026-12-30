import hmac
import hashlib
import secrets
from fastapi import HTTPException, Request, WebSocket

COOKIE_NAME = "loomcode_token"


def timing_safe_equal(a: str, b: str) -> bool:
    if not isinstance(a, str) or not isinstance(b, str):
        return False
    return hmac.compare_digest(a.encode("utf-8"), b.encode("utf-8"))


class AuthManager:
    """Manages admin vs read-only passcodes and signed session cookies."""

    def __init__(
        self,
        admin_token: str = "",
        readonly_token: str = "",
        session_ttl: int = 86400,
    ):
        self.admin_token = admin_token
        self.readonly_token = readonly_token
        self.session_ttl = max(60, int(session_ttl))
        self._hmac_key = secrets.token_bytes(32)

    @property
    def auth_required(self) -> bool:
        return bool(self.admin_token or self.readonly_token)

    def sign_role(self, role: str) -> str:
        sig = hmac.new(self._hmac_key, role.encode("utf-8"), hashlib.sha256).hexdigest()
        return f"{role}.{sig}"

    def verify_cookie(self, cookie_val: str) -> str | None:
        if "." not in cookie_val:
            return None
        role, sig = cookie_val.split(".", 1)
        if role not in ("admin", "readonly"):
            return None
        expected = hmac.new(self._hmac_key, role.encode("utf-8"), hashlib.sha256).hexdigest()
        if hmac.compare_digest(sig, expected):
            return role
        return None

    def resolve_token_role(self, raw_token: str) -> str | None:
        if self.admin_token and timing_safe_equal(raw_token, self.admin_token):
            return "admin"
        if self.readonly_token and timing_safe_equal(raw_token, self.readonly_token):
            return "readonly"
        return None

    def get_role(self, headers, cookies, query_params) -> str | None:
        if not self.auth_required:
            return "admin"

        auth_header = headers.get("authorization", "")
        if auth_header.startswith("Bearer "):
            return self.resolve_token_role(auth_header[7:].strip())

        x_token = headers.get("x-auth-token")
        if x_token:
            return self.resolve_token_role(x_token.strip())

        q_token = query_params.get("token")
        if q_token:
            return self.resolve_token_role(q_token)

        cookie_val = cookies.get(COOKIE_NAME)
        if cookie_val:
            return self.verify_cookie(cookie_val) or self.resolve_token_role(cookie_val)

        return None

    def require_http(self, request: Request, write: bool = False) -> str:
        role = self.get_role(request.headers, request.cookies, request.query_params)
        if role is None:
            raise HTTPException(status_code=401, detail="Authentication required")
        if write and role != "admin":
            raise HTTPException(status_code=403, detail="Read-only access: write operations disabled")
        return role

    def get_ws_role(self, websocket: WebSocket) -> str | None:
        return self.get_role(websocket.headers, websocket.cookies, websocket.query_params)
