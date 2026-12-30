import fnmatch
import os
from pathlib import Path


class PathSecurityError(Exception):
    """Raised when a requested path escapes the workspace root."""


IGNORED_DIRS = frozenset({
    ".git",
    "node_modules",
    ".next",
    ".nuxt",
    "dist",
    "build",
    "__pycache__",
    ".venv",
    "venv",
    "target",
})


def is_inside_root(root_real: Path, target: Path) -> bool:
    try:
        target.relative_to(root_real)
        return True
    except ValueError:
        return False


def is_safe_existing_path(root_real: Path, target: Path) -> bool:
    """Return True if an existing path resolves strictly inside root_real."""
    try:
        return is_inside_root(root_real, target.resolve())
    except OSError:
        return False


def resolve_safe_path(root_real_path: str | Path, user_path: str = "") -> Path:
    """Resolve a user-supplied relative path and ensure it stays strictly inside root_real_path."""
    if not isinstance(user_path, str):
        raise PathSecurityError("Invalid path parameter")
    if "\0" in user_path:
        raise PathSecurityError("Null byte in path")

    root_real = Path(root_real_path).resolve()
    cleaned = user_path.replace("\\", "/").lstrip("/")
    candidate = Path(os.path.normpath(root_real / cleaned))

    if not is_inside_root(root_real, candidate):
        raise PathSecurityError("Path escapes workspace root")

    if candidate.exists():
        real_target = candidate.resolve()
        if not is_inside_root(root_real, real_target):
            raise PathSecurityError("Symlink target escapes workspace root")
        return real_target

    # For non-existent targets (create/mkdir/rename), verify nearest existing ancestor
    ancestor = candidate.parent
    while not ancestor.exists():
        if ancestor == ancestor.parent:
            break
        ancestor = ancestor.parent

    if ancestor.exists():
        real_ancestor = ancestor.resolve()
        if not is_inside_root(root_real, real_ancestor):
            raise PathSecurityError("Parent path escapes workspace root")

    return candidate


def to_posix_relative(root_real_path: str | Path, full_path: str | Path) -> str:
    rel = Path(full_path).relative_to(Path(root_real_path))
    return rel.as_posix() if str(rel) != "." else ""


def load_gitignore_patterns(root_real: Path) -> list[str]:
    """Load simple non-negated patterns from root .gitignore."""
    gi = root_real / ".gitignore"
    if not gi.is_file():
        return []
    patterns: list[str] = []
    try:
        for raw in gi.read_text(encoding="utf-8", errors="replace").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or line.startswith("!"):
                continue
            patterns.append(line.rstrip("/"))
    except OSError:
        return []
    return patterns


def is_gitignored(rel_posix: str, name: str, patterns: list[str]) -> bool:
    if not patterns:
        return False
    for pat in patterns:
        clean = pat.lstrip("/")
        if "/" in clean:
            if fnmatch.fnmatch(rel_posix, clean) or rel_posix.startswith(clean + "/"):
                return True
        else:
            if fnmatch.fnmatch(name, clean):
                return True
    return False
