"""Clean markdown transcripts of pages, written by Claude and cached locally.

Reading a page visually is slow, so the result is saved per page together
with the page's content version. When the page changes in Goodnotes the
transcript is reported as stale instead of being served as current.
"""
from __future__ import annotations

from dataclasses import dataclass, fields
from pathlib import Path
from typing import Literal

Status = Literal["none", "fresh", "stale"]


@dataclass(frozen=True)
class Transcript:
    document: str
    page: int
    page_id: str
    content_version: str
    markdown: str
    saved_at: str


_HEADER = [f.name for f in fields(Transcript) if f.name != "markdown"]


class TranscriptStore:
    def __init__(self, root: Path):
        self.dir = root / "transcripts"

    def _path(self, page_id: str) -> Path:
        return self.dir / f"{page_id}.md"

    def save(self, t: Transcript) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        header = "".join(f"{name}: {getattr(t, name)}\n" for name in _HEADER)
        tmp = self._path(t.page_id).with_suffix(".tmp")
        tmp.write_text(f"---\n{header}---\n{t.markdown}", encoding="utf-8")
        tmp.replace(self._path(t.page_id))

    def get(self, page_id: str) -> Transcript | None:
        path = self._path(page_id)
        return _parse(path.read_text(encoding="utf-8")) if path.exists() else None

    def status(self, page_id: str, current_version: str) -> Status:
        t = self.get(page_id)
        if t is None:
            return "none"
        return "fresh" if t.content_version == current_version else "stale"

    def all(self) -> list[Transcript]:
        if not self.dir.exists():
            return []
        return [_parse(p.read_text(encoding="utf-8")) for p in sorted(self.dir.glob("*.md"))]


def _parse(text: str) -> Transcript:
    # The header has a fixed number of lines, so a body containing "---" is safe.
    lines = text.split("\n", len(_HEADER) + 2)
    values = dict(line.split(": ", 1) for line in lines[1:len(_HEADER) + 1])
    return Transcript(**{**values, "page": int(values["page"])}, markdown=lines[-1])
