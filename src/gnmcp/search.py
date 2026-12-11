"""Plain-text search across transcripts, typed text and handwriting recognition."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from . import library
from .transcripts import TranscriptStore

SNIPPET_CONTEXT = 80


@dataclass(frozen=True)
class Hit:
    document: str
    page: int
    source: Literal["transcript", "typed", "handwriting"]
    snippet: str


def _snippet(text: str, at: int, length: int) -> str:
    start, end = max(0, at - SNIPPET_CONTEXT), at + length + SNIPPET_CONTEXT
    return " ".join(text[start:end].split())


def _match(text: str, query: str) -> int:
    return text.casefold().find(query)


def search(snap: Path, store: TranscriptStore, query: str, limit: int = 20) -> list[Hit]:
    """Case-insensitive substring search. Transcript hits come first."""
    q = " ".join(query.split()).casefold()
    if not q:
        return []
    hits: list[Hit] = []
    for t in store.all():
        flat = " ".join(t.markdown.split())
        if (at := _match(flat, q)) >= 0:
            hits.append(Hit(t.document, t.page, "transcript", _snippet(flat, at, len(q))))

    for doc in library.documents(snap):
        for page in library.pages(snap, doc.id):
            sources = [("typed", t) for t in library.typed_text(snap, page.id)]
            sources.append(("handwriting", library.handwriting_text(snap, page.id)))
            for source, text in sources:
                flat = " ".join(text.split())
                if (at := _match(flat, q)) >= 0:
                    hits.append(Hit(doc.name, page.index, source, _snippet(flat, at, len(q))))
        if len(hits) >= limit:
            break
    return hits[:limit]
