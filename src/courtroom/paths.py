"""Shared path normalization and governance-file classification helpers."""

from __future__ import annotations

import fnmatch
import re
from pathlib import Path

_LEADING_DOT_SLASH_RE = re.compile(r"^(?:\./)+")

GOVERNANCE_EXACT_PATHS: tuple[str, ...] = (
    "SKILL.md",
    "tracker.md",
    ".claude/settings.json",
    ".cursor/hooks.json",
)

GOVERNANCE_GLOBS: tuple[str, ...] = (
    ".courtroom_data/**",
    "plans/**",
    ".agents/**",
)


def normalize_rel_path(path: str | Path, repo_root: str | Path | None = None) -> str:
    """Normalize a file path to forward slashes and strip only leading './' prefixes.

    Preserves dotfiles such as '.gitignore', '.env', and '.github/workflows/ci.yml'.
    When ``repo_root`` is provided and ``path`` is absolute, attempts to relativize
    against ``repo_root``.
    """
    raw = str(path).strip()
    if not raw:
        return ""

    p = Path(raw)
    if repo_root is not None and p.is_absolute():
        root = Path(repo_root).resolve()
        try:
            raw = p.resolve().relative_to(root).as_posix()
        except ValueError:
            raw = p.as_posix()
    else:
        raw = raw.replace("\\", "/")

    raw = raw.replace("\\", "/")
    return _LEADING_DOT_SLASH_RE.sub("", raw)


def normalize_glob_pattern(pattern: str) -> str:
    """Normalize a glob pattern to forward slashes and strip leading './' prefixes."""
    raw = str(pattern).strip().replace("\\", "/")
    return _LEADING_DOT_SLASH_RE.sub("", raw)


def is_governance_file(rel_path: str | Path) -> bool:
    """Return True if ``rel_path`` is a harness governance artifact (never law/owner_decisions.md)."""
    norm = normalize_rel_path(rel_path)
    if not norm:
        return False
    if norm in GOVERNANCE_EXACT_PATHS:
        return True
    return any(fnmatch.fnmatch(norm, pat) for pat in GOVERNANCE_GLOBS)
