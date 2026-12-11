"""Locating the command-line tools gnmcp runs (RocksDB's ldb, resvg).

Apps started from the Dock or Finder, like Claude Desktop, get a minimal PATH,
so Homebrew's folders are searched explicitly as well.
"""
from __future__ import annotations

import os
import shutil
from pathlib import Path

SEARCH_DIRS = ("/opt/homebrew/bin", "/usr/local/bin", "/opt/homebrew/opt/rocksdb/bin",
               "/usr/local/opt/rocksdb/bin")


def find(*names: str, env: str | None = None) -> str | None:
    """Path of the first of `names` found; an env variable, if given and set, wins."""
    if env and os.environ.get(env) and Path(os.environ[env]).exists():
        return os.environ[env]
    for name in names:
        if found := shutil.which(name):
            return found
    for d in SEARCH_DIRS:
        for name in names:
            if os.access(Path(d, name), os.X_OK):
                return str(Path(d, name))
    return None
