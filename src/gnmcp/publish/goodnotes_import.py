"""Hand a PDF to Goodnotes and wait for it to show up in the library.

`open -a Goodnotes file.pdf` imports the PDF as a new notebook named after
the file. This is the only way gnmcp changes the library, and it goes
through Goodnotes itself.
"""
from __future__ import annotations

import re
import shutil
import subprocess
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from .. import library

POLL_S = 3.0


@dataclass(frozen=True)
class ImportResult:
    imported: bool
    document_id: str | None
    outbox_path: Path | None


def notebook_name(title: str, when: datetime) -> str:
    """File name (and so Goodnotes notebook name) for a published version."""
    clean = " ".join(re.sub(r"[/\\:]", " ", title).split()).rstrip(". ") or "Notes"
    return f"{clean} — {when:%Y-%m-%d %H.%M}"


def _open_in_goodnotes(path: Path) -> bool:
    res = subprocess.run(["open", "-a", "Goodnotes", str(path)], capture_output=True)
    return res.returncode == 0


def _find(name: str, known: set[str]) -> str | None:
    for doc in library.documents(library.snapshot(refresh=True)):
        if doc.id not in known and doc.name == name:
            return doc.id
    return None


def import_pdf(pdf_path: Path, name: str, timeout_s: float = 45.0) -> ImportResult:
    """Import into Goodnotes; on timeout the PDF is left in the outbox to drag in by hand."""
    outbox = library.state_dir() / "outbox"
    outbox.mkdir(parents=True, exist_ok=True)
    staged = outbox / f"{name}.pdf"
    shutil.copyfile(pdf_path, staged)

    known = {d.id for d in library.documents(library.snapshot(refresh=True))}
    if not _open_in_goodnotes(staged):
        return ImportResult(False, None, staged)

    deadline = time.monotonic() + timeout_s
    while True:
        time.sleep(min(POLL_S, max(0.0, deadline - time.monotonic())))
        if doc_id := _find(name, known):
            staged.unlink(missing_ok=True)
            return ImportResult(True, doc_id, None)
        if time.monotonic() >= deadline:
            return ImportResult(False, None, staged)
