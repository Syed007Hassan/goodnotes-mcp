"""`gnmcp doctor`: check that everything gnmcp needs is in place."""
from __future__ import annotations

import os
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from . import library, store, tools
from .publish import pdf

MIN_ROCKSDB = 11


@dataclass(frozen=True)
class Check:
    name: str
    ok: bool
    detail: str


def _version_line(cmd: list[str]) -> str:
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
    return (res.stdout or res.stderr).strip().splitlines()[0] if (res.stdout or res.stderr) else ""


def _goodnotes_app() -> str | None:
    for path in (Path("/Applications/Goodnotes.app"), Path.home() / "Applications/Goodnotes.app"):
        if path.exists():
            return str(path)
    return None


def _platform() -> Check:
    ok = sys.platform == "darwin"
    return Check("macOS", ok, "ok" if ok else "gnmcp reads the Goodnotes for Mac library; run it on macOS")


def _app() -> Check:
    app = _goodnotes_app()
    return Check("Goodnotes app", app is not None,
                 app or "Goodnotes for Mac not found in /Applications (needed to import published notes)")


def _library() -> Check:
    db = library.library_root() / "Databases"
    try:
        names = os.listdir(db)
    except PermissionError:
        return Check("Goodnotes library", False,
                     "macOS is blocking access. Grant Full Disk Access to the app that runs gnmcp "
                     "(Claude, or your terminal) in System Settings > Privacy & Security.")
    except FileNotFoundError:
        return Check("Goodnotes library", False, f"No Goodnotes library at {db}")
    ok = "projection.sqlite" in names and "notes_main.db" in names
    return Check("Goodnotes library", ok, str(db) if ok else f"{db} is missing Goodnotes' databases")


def _ldb() -> Check:
    try:
        exe = store._ldb()
    except store.StoreError as e:
        return Check("RocksDB ldb", False, str(e))
    line = _version_line([exe, "--version"])
    match = re.search(r"RocksDB (\d+)\.", line)
    if not match or int(match[1]) < MIN_ROCKSDB:
        return Check("RocksDB ldb", False,
                     f"found '{line or exe}'; RocksDB {MIN_ROCKSDB} or newer is needed: brew upgrade rocksdb")
    return Check("RocksDB ldb", True, line)


def _resvg() -> Check:
    exe = tools.find("resvg")
    if exe is None:
        return Check("resvg", False, "not found. Install it with: brew install resvg")
    return Check("resvg", True, f"{exe} {_version_line([exe, '--version'])}")


def _mmdr() -> Check:
    exe = tools.find("mmdr")
    if exe is None:
        return Check("Mermaid diagrams", False,
                     "mmdr not found. Install it with: brew install 1jehuang/mmdr/mmdr")
    return Check("Mermaid diagrams", True, f"{exe} {_version_line([exe, '--version'])}")


def _pdf() -> Check:
    try:
        pdf.markdown_to_pdf("gnmcp doctor", "gnmcp doctor")
    except (pdf.PdfError, OSError, subprocess.TimeoutExpired) as e:
        return Check("PDF rendering", False, str(e))
    return Check("PDF rendering", True, "WeasyPrint and Pango work")


def _state() -> Check:
    state = library.state_dir()
    try:
        state.mkdir(parents=True, exist_ok=True)
        probe = state / ".write-test"
        probe.write_text("ok")
        probe.unlink()
    except OSError as e:
        return Check("State folder", False, f"{state}: {e}")
    return Check("State folder", True, str(state))


def checks() -> list[Check]:
    return [_platform(), _app(), _library(), _ldb(), _resvg(), _mmdr(), _pdf(), _state()]


def format_checks(results: list[Check]) -> str:
    return "\n".join(f"{'ok  ' if c.ok else 'FAIL'}  {c.name}: {c.detail}" for c in results)
