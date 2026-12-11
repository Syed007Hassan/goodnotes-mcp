"""Version history of published notebooks.

Layout under the state directory:

    published/<slug>/index.json   title and one entry per version
    published/<slug>/<n>.md       the markdown of version n
    published/<slug>/<n>.pdf      the PDF that was imported into Goodnotes

Titles that differ only in case, spacing or trailing punctuation share one
history, so "System Design" and "system design." are the same notebook.
"""
from __future__ import annotations

import json
import re
import string
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path


@dataclass(frozen=True)
class Source:
    document_id: str
    document: str
    page_id: str
    content_version: str


@dataclass(frozen=True)
class Version:
    title: str
    number: int
    created_at: str
    markdown_path: Path
    pdf_path: Path
    sources: list[Source]
    goodnotes_name: str


class History:
    def __init__(self, root: Path):
        self.dir = root / "published"

    @staticmethod
    def key(title: str) -> str:
        return " ".join(title.split()).strip(string.punctuation + " ").casefold()

    def _folder(self, title: str) -> Path:
        slug = re.sub(r"[^0-9a-z]+", "-", self.key(title)).strip("-") or "untitled"
        return self.dir / slug

    def _index(self, folder: Path) -> dict:
        path = folder / "index.json"
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"versions": []}

    def _version(self, folder: Path, index: dict, entry: dict) -> Version:
        n = entry["number"]
        return Version(index["title"], n, entry["created_at"], folder / f"{n}.md", folder / f"{n}.pdf",
                       [Source(**s) for s in entry["sources"]], entry["goodnotes_name"])

    def add(self, title: str, markdown: str, pdf: bytes, sources: list[Source],
            goodnotes_name: str) -> Version:
        folder = self._folder(title)
        folder.mkdir(parents=True, exist_ok=True)
        index = self._index(folder)
        number = len(index["versions"]) + 1
        (folder / f"{number}.md").write_text(markdown, encoding="utf-8")
        (folder / f"{number}.pdf").write_bytes(pdf)
        entry = {"number": number, "created_at": datetime.now().isoformat(timespec="seconds"),
                 "sources": [asdict(s) for s in sources], "goodnotes_name": goodnotes_name}
        index = {"title": index.get("title", " ".join(title.split())),
                 "versions": [*index["versions"], entry]}
        tmp = folder / "index.json.tmp"
        tmp.write_text(json.dumps(index, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(folder / "index.json")
        return self._version(folder, index, entry)

    def latest(self, title: str) -> Version | None:
        folder = self._folder(title)
        index = self._index(folder)
        return self._version(folder, index, index["versions"][-1]) if index["versions"] else None

    def get(self, title: str, number: int) -> Version:
        folder = self._folder(title)
        index = self._index(folder)
        for entry in index["versions"]:
            if entry["number"] == number:
                return self._version(folder, index, entry)
        raise KeyError(f"'{title}' has no version {number}")

    def titles(self) -> list[tuple[str, int]]:
        if not self.dir.exists():
            return []
        out = []
        for path in sorted(self.dir.glob("*/index.json")):
            index = json.loads(path.read_text(encoding="utf-8"))
            if index["versions"]:
                out.append((index["title"], index["versions"][-1]["number"]))
        return out
