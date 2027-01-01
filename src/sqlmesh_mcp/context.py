"""The SQLMesh Context for the configured project, rebuilt when its files change."""

from __future__ import annotations

import hashlib
import os
import threading
from pathlib import Path

from sqlmesh.core.context import Context

_PROJECT_SUFFIXES = (".sql", ".py", ".yaml", ".yml", ".csv")
_SKIPPED_DIRECTORIES = {"__pycache__", "node_modules", "venv"}

_LOCK = threading.Lock()
# (resolved project path, project version, context)
_loaded: tuple[str, str, Context] | None = None


class ProjectNotConfiguredError(RuntimeError):
    pass


def _project_version(path: str) -> str:
    """Fingerprint the name, size, and modification time of every project file.

    SQLMesh's own Context.refresh() only watches files it has already loaded, so
    it misses newly added models.
    """
    digest = hashlib.sha256()
    for directory, subdirectories, files in os.walk(path):
        subdirectories[:] = sorted(
            name
            for name in subdirectories
            if not name.startswith(".") and name not in _SKIPPED_DIRECTORIES
        )
        for name in sorted(files):
            if not name.endswith(_PROJECT_SUFFIXES):
                continue
            file = os.path.join(directory, name)
            try:
                stat = os.stat(file)
            except FileNotFoundError:
                continue  # Deleted mid-walk, or a dangling symlink.
            digest.update(f"{file}\0{stat.st_size}\0{stat.st_mtime_ns}\n".encode())
    return digest.hexdigest()[:16]


def load_project() -> tuple[Context, str]:
    """Return the current Context and the version of the files it was built from.

    A change builds a new Context instead of reloading the old one in place,
    because other threads may be partway through a call that is using it.
    """
    global _loaded
    configured = os.environ.get("SQLMESH_PROJECT_PATH")
    if not configured:
        raise ProjectNotConfiguredError(
            "SQLMESH_PROJECT_PATH is not set. Point it at a directory containing "
            "a SQLMesh config.py/config.yaml."
        )
    path = str(Path(configured).resolve())
    with _LOCK:
        # Taken before loading: an edit made during the load triggers another one.
        version = _project_version(path)
        if _loaded is None or _loaded[:2] != (path, version):
            _loaded = (path, version, Context(paths=configured))
        return _loaded[2], version


def get_context() -> Context:
    return load_project()[0]


def clear_context() -> None:
    """Forget the loaded project, so the next call builds a fresh Context."""
    global _loaded
    with _LOCK:
        _loaded = None
