"""The Goodnotes (macOS) library: snapshotting its databases and listing documents.

Goodnotes 6 keeps its library inside its sandbox container:

  Databases/projection.sqlite  documents, pages, folders (normal SQLite)
  Databases/fts.sqlite         search index, incl. MyScript handwriting text
  Databases/notes_main.db      page contents (RocksDB, protobuf records)
  Attachments/                 images, imported PDFs and paper (file names
                               come from the `attachments` table)

The live databases are never opened. A snapshot copies them into a cache
directory first, so reading can't disturb the app or its iCloud sync.
"""
from __future__ import annotations

import os
import shutil
import sqlite3
import tempfile
import threading
import time
from dataclasses import dataclass
from pathlib import Path


def library_root() -> Path:
    return Path(os.environ.get(
        "GOODNOTES_LIBRARY", Path.home() / "Library/Containers/com.goodnotesapp.x/Data/Library"))


def cache_dir() -> Path:
    return Path(os.environ.get("GNMCP_CACHE", Path.home() / "Library/Caches/gnmcp"))


def state_dir() -> Path:
    """Where gnmcp keeps transcripts and published versions."""
    return Path(os.environ.get("GNMCP_STATE", Path.home() / "Library/Application Support/gnmcp"))


_SQLITE_FILES = ("projection.sqlite", "fts.sqlite")
_ROCKS_DIRS = ("notes_main.db",)

DOCUMENT_TYPES = {0: "notebook", 4: "whiteboard"}


class LibraryError(RuntimeError):
    pass


def attachments_dir() -> Path:
    return library_root() / "Attachments"


_FDA_MESSAGE = ("macOS is blocking access to the Goodnotes library. Grant Full Disk Access to the "
                "app running gnmcp (System Settings > Privacy & Security > Full Disk Access), "
                "then restart it.")
_KEEP_SNAPSHOTS = 3
_lock = threading.Lock()


def _source_mtime(db_dir: Path) -> float:
    paths = [db_dir / f for name in _SQLITE_FILES for f in (name, name + "-wal")]
    for d in _ROCKS_DIRS:
        paths += [db_dir / d / n for n in os.listdir(db_dir / d)]
    return max((p.stat().st_mtime for p in paths if p.exists()), default=0.0)


def _databases() -> Path:
    """The live Databases folder, after checking it can actually be read."""
    src = library_root() / "Databases"
    try:
        names = os.listdir(src)
    except PermissionError as e:
        raise LibraryError(_FDA_MESSAGE) from e
    except FileNotFoundError as e:
        raise LibraryError(f"No Goodnotes library found at {src}") from e
    if "projection.sqlite" not in names:
        raise LibraryError(f"No Goodnotes library found at {src}")
    return src


def _copy_sqlite(src: Path, dest: Path, names=_SQLITE_FILES) -> None:
    for name in names:
        # main file, WAL and shared memory must be copied together
        for suffix in ("", "-wal", "-shm"):
            if (src / (name + suffix)).exists():
                shutil.copy2(src / (name + suffix), dest / (name + suffix))


def snapshot(refresh: bool = False) -> Path:
    """Copy the databases into the cache and return that snapshot's directory.

    Reuses the latest snapshot unless Goodnotes has written since it was taken
    (or refresh=True). Each snapshot is a new directory that is never changed,
    so a reader holding an older one isn't disturbed; the oldest are removed.
    """
    src = _databases()
    root = cache_dir() / "snapshots"
    with _lock:
        try:
            src_mtime = _source_mtime(src)
            current = root / (root / "current").read_text() if (root / "current").exists() else None
            if (not refresh and current is not None and (current / ".taken_at").exists()
                    and float((current / ".taken_at").read_text()) >= src_mtime):
                return current

            root.mkdir(parents=True, exist_ok=True)
            tmp = Path(tempfile.mkdtemp(prefix="tmp-", dir=root))
            try:
                _copy_sqlite(src, tmp)
                for d in _ROCKS_DIRS:
                    shutil.copytree(src / d, tmp / d, ignore=shutil.ignore_patterns("LOCK", "LOG*"))
            except BaseException:
                shutil.rmtree(tmp, ignore_errors=True)
                raise
        except PermissionError as e:
            raise LibraryError(_FDA_MESSAGE) from e
        # Stamp with the source time read before copying, so a write made
        # during the copy makes this snapshot stale.
        (tmp / ".taken_at").write_text(repr(src_mtime))
        dest = root / f"{time.time_ns()}"
        tmp.rename(dest)
        (root / "current.tmp").write_text(dest.name)
        (root / "current.tmp").replace(root / "current")
        old = sorted((p for p in root.iterdir() if p.is_dir() and p.name.isdigit()),
                     key=lambda p: int(p.name))
        for stale in old[:-_KEEP_SNAPSHOTS]:
            shutil.rmtree(stale, ignore_errors=True)
        return dest


def peek_documents() -> list[Document]:
    """Documents read from a fresh copy of projection.sqlite alone (cheap, for polling)."""
    src = _databases()
    cache_dir().mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="peek-", dir=cache_dir()) as tmp:
        try:
            _copy_sqlite(src, Path(tmp), names=("projection.sqlite",))
        except PermissionError as e:
            raise LibraryError(_FDA_MESSAGE) from e
        return documents(Path(tmp))


@dataclass
class Document:
    id: str
    name: str
    kind: str          # notebook | whiteboard | type-<n>
    page_count: int
    updated_at: float  # unix seconds


@dataclass
class PageRef:
    id: str
    document_id: str
    index: int         # 1-based, in the document's page order


def _connect(snap: Path) -> sqlite3.Connection:
    db = sqlite3.connect(snap / "projection.sqlite")
    db.execute("ATTACH DATABASE ? AS fts", (str(snap / "fts.sqlite"),))
    return db


def documents(snap: Path) -> list[Document]:
    """The user's own documents, newest first.

    Built-in paper templates also live in `documents`; they're the rows
    that were never modified (updated_at = 0).
    """
    with _connect(snap) as db:
        rows = db.execute("""
            SELECT d.id, d.name, d.document_type, d.updated_at,
                   (SELECT count(*) FROM pages p WHERE p.document_id = d.id AND p.deleted = 0)
            FROM documents d
            WHERE d.deleted = 0 AND d.updated_at > 0
            ORDER BY d.updated_at DESC""").fetchall()
    return [Document(id=r[0], name=r[1], kind=DOCUMENT_TYPES.get(r[2], f"type-{r[2]}"),
                     page_count=r[4], updated_at=r[3] / 1000.0) for r in rows]


def find_document(snap: Path, query: str) -> Document:
    docs = documents(snap)
    q = query.strip(" .").casefold()
    for match in (lambda d: d.id.casefold() == q,
                  lambda d: d.name.strip(" .").casefold() == q,
                  lambda d: q in d.name.casefold()):
        hits = [d for d in docs if match(d)]
        if len(hits) == 1:
            return hits[0]
        if len(hits) > 1:
            raise LibraryError(f"'{query}' matches several documents: "
                               + ", ".join(f"{d.name} (id {d.id})" for d in hits)
                               + ". Use the id to pick one.")
    raise LibraryError(f"No document matches '{query}'. Have: " + ", ".join(d.name for d in docs))


def pages(snap: Path, document_id: str) -> list[PageRef]:
    with _connect(snap) as db:
        rows = db.execute("""SELECT id FROM pages WHERE document_id = ? AND deleted = 0
                             ORDER BY position""", (document_id,)).fetchall()
    return [PageRef(id=r[0], document_id=document_id, index=i + 1) for i, r in enumerate(rows)]


def attachment_files(snap: Path) -> dict[str, Path]:
    """Attachment id -> file. Goodnotes stores most attachments under another name."""
    with _connect(snap) as db:
        rows = db.execute("SELECT id, path FROM attachments").fetchall()
    root = attachments_dir()
    return {r[0]: root / r[1] for r in rows if r[1]}


def attachment_file(snap: Path, attachment_id: str) -> Path:
    with _connect(snap) as db:
        row = db.execute("SELECT path FROM attachments WHERE id = ?", (attachment_id,)).fetchone()
    return attachments_dir() / (row[0] if row and row[0] else attachment_id)


@dataclass
class Background:
    attachment_id: str
    pdf_page: int          # 1-based page within the attachment
    size: tuple[float, float] | None
    imported: bool         # True: a PDF the user imported (its content matters);
                           # False: a Goodnotes paper template (lines, grid, ...)
    path: Path

    @property
    def available(self) -> bool:
        """iCloud downloads imported PDFs lazily; False until opened in Goodnotes."""
        return self.path.is_file()


def page_background(snap: Path, page_id: str) -> Background | None:
    with _connect(snap) as db:
        row = db.execute("""
            SELECT t.attachment_id, t.page_number, t.size_width, t.size_height,
                   coalesce(t.template_library_document_id, '')
            FROM pages p JOIN templates t ON t.id = p.template_id
            WHERE p.id = ?""", (page_id,)).fetchone()
    if not row or not row[0]:
        return None
    size = (row[2], row[3]) if row[2] and row[3] else None
    return Background(row[0], row[1] or 1, size, imported=not row[4],
                      path=attachment_file(snap, row[0]))


def page_content_version(snap: Path, page_id: str) -> str:
    """Changes whenever the page's ink or items change; used to spot stale transcripts."""
    with _connect(snap) as db:
        row = db.execute("SELECT coalesce(notes_updated_at, updated_at) FROM pages WHERE id = ?",
                         (page_id,)).fetchone()
    if row is None:
        raise LibraryError(f"Unknown page {page_id}")
    return repr(row[0])


def handwriting_text(snap: Path, page_id: str) -> str:
    """Goodnotes' own (MyScript) handwriting recognition for a page.

    Stored as words separated by U+2722 with alternative readings separated
    by U+250B, best guess first. Returns the best guesses joined back up.
    Reading order is the recognizer's, so side-by-side columns can interleave.
    """
    with _connect(snap) as db:
        rows = db.execute("""SELECT text FROM fts.annotation_text_content
                             WHERE page_id = ? ORDER BY priority = 'primary' DESC""",
                          (page_id,)).fetchall()
    if not rows:
        return ""
    return "".join(tok.split("┋")[0] for tok in rows[0][0].split("✢"))


def typed_text(snap: Path, page_id: str) -> list[str]:
    """Text-box contents as indexed by Goodnotes' search (may lag behind edits)."""
    with _connect(snap) as db:
        rows = db.execute("SELECT text FROM fts.textbox_text_content WHERE page_id = ?",
                          (page_id,)).fetchall()
    return [r[0] for r in rows if r[0]]
