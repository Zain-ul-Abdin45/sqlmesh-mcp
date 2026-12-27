from importlib.metadata import PackageNotFoundError, version

try:
    # Single source of truth is pyproject.toml; a hardcoded string here drifted before.
    __version__ = version("sqlmesh-mcp")
except PackageNotFoundError:  # running from a source tree without an install
    __version__ = "0.0.0+unknown"
