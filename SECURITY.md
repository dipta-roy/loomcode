# Security Policy & Architecture — LoomCode

LoomCode is designed to expose **only explicitly chosen trusted project folders** over a local network while encrypting traffic in transit.

## Implemented Security Controls

### 1. Path & Symlink Containment (`loomcode/path_security.py`, `loomcode/routes_files.py`)
- **Root Lock**: Every file, directory, search, upload, download, and Git operation resolves paths via `resolve_safe_path(root_real_path, user_path)`.
- **Traversal & Null-Byte Rejection**: Null bytes (`\0`) and `..` escapes outside the trusted root raise `PathSecurityError` (`403 Forbidden`).
- **Symlink Protection**: Existing targets and nearest ancestors for new paths are resolved with `Path.resolve()` and verified to remain inside `root_real_path`. Directory listings (`/api/tree`), Quick Open (`/api/files/list`), Search (`/api/search`), Replace (`/api/search/replace`), and Zip export (`/api/dir/download`) also filter out symlinks pointing outside the trusted root.
- **Upload Sanitization**: Filenames containing `..` segments are flattened to their basename so uploads cannot escape the target directory.
- **Root Protection**: Renaming or deleting the workspace root itself is blocked (`403 Forbidden`).

### 2. Authentication & Role-Based Access (`loomcode/auth.py`, `loomcode/server.py`)
- **Constant-Time Verification**: Passcodes (`--token` for admin, `--readonly-token` for view-only) are compared using `hmac.compare_digest`.
- **Signed Session Cookies**: Login issues an HMAC-SHA256 signed cookie (`loomcode_token`) using a per-server 32-byte random key (`secrets.token_bytes(32)`), configured with `HttpOnly`, `SameSite=Lax`, `Secure=True`, and configurable `max_age` (`--session-ttl`, default `86400s`).
- **Role Enforcement**:
  - `readonly` users can browse, search, view `.md`/code, and download files/folders, but receive `403` on all write/Git-mutation endpoints and `1008` on `/ws/terminal`.
  - `admin` users have full edit and terminal access.

### 3. Transport Encryption (`loomcode/tls.py`)
- **HTTPS + WSS by Default**: Automatically generates and caches a 2048-bit RSA self-signed X.509 certificate (`.certs/cert.pem` and `.certs/key.pem`) with Subject Alternative Names for `localhost`, the host's name, `127.0.0.1`, and local IPv4 addresses.
- **Custom Certificates**: Supports CA-signed or internal PKI certificates via `--cert` and `--key`.

### 4. XSS & Client-Side Safety (`public/app.js`)
- **DOM Escaping**: File names, paths, search results, and UI labels are inserted via `textContent` rather than `innerHTML`.
- **Sanitized Markdown Preview**: `.md` rendering uses `marked` followed by `DOMPurify.sanitize(..., { USE_PROFILES: { html: true } })`, and links are forced to `target="_blank" rel="noopener noreferrer"`.

### 5. Audit Logging (`loomcode/audit.py`)
- Optional `--log <path>` records structured JSONL events (`ts`, `ip`, `role`, `workspace`, `action`, `path`, `status`) without logging passcodes or session cookies.

---

## Known Limitations & Operational Recommendations

1. **Always Set a Passcode on Shared Networks**:
   - Without `--token` or `--readonly-token`, LoomCode runs in open LAN mode (`admin` access for anyone who can reach the port). Use a strong random `--token` on any shared network.
2. **Web Terminal Is Not an OS Sandbox**:
   - When enabled, `/ws/terminal` runs a shell (`powershell.exe` on Windows, `$SHELL` on Linux/macOS) as the OS user running LoomCode. Its initial `cwd` is the trusted folder, but shell commands are not sandboxed to that folder. Pass `--no-terminal` if shell access is not required.
3. **No Built-In Login Rate Limiting**:
   - `/api/auth/login` does not currently throttle repeated failed attempts per IP; use high-entropy passcodes (e.g., 16+ random characters).
4. **Zip Export Resource Usage**:
   - `/api/dir/download` compresses the target subfolder into a temporary `.zip` (deleted after response) without a total-byte cap; avoid exporting multi-gigabyte directories on low-disk hosts.
5. **Self-Signed Certificate Trust & Endpoint Agents**:
   - Self-signed TLS encrypts traffic against passive LAN sniffing, but browsers will prompt once to trust the certificate unless you supply a trusted cert via `--cert`/`--key`.
   - TLS does not hide connection metadata (IP/port/volume) or protect against privileged endpoint monitoring (EDR/DLP) installed on managed devices.

## Reporting a Vulnerability

If you discover a security issue in LoomCode, please avoid posting exploit details publicly until a fix is available. Document the reproduction steps, affected endpoint/file, and impact, and restrict network exposure (`--host 127.0.0.1` or `--no-terminal`) until patched.
