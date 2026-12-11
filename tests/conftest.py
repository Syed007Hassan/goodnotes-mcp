"""A minimal fake Goodnotes library on disk, so tests never touch a real one.

Only the tables and columns gnmcp reads are created; their names and types
match Goodnotes 6's own schema.
"""
from __future__ import annotations

import ctypes.util
import shutil
import sqlite3
import time
import uuid
from pathlib import Path

import pytest

PROJECTION = """
CREATE TABLE documents (id TEXT PRIMARY KEY, name TEXT NOT NULL, updated_at DOUBLE NOT NULL,
    deleted BOOLEAN DEFAULT 0, document_type INTEGER DEFAULT 0);
CREATE TABLE pages (id TEXT PRIMARY KEY, document_id TEXT NOT NULL, template_id TEXT,
    position TEXT NOT NULL, updated_at DOUBLE NOT NULL, deleted BOOLEAN DEFAULT 0,
    notes_updated_at DOUBLE);
CREATE TABLE attachments (id TEXT PRIMARY KEY, path TEXT NOT NULL, document_id TEXT);
CREATE TABLE templates (id TEXT PRIMARY KEY, document_id TEXT NOT NULL, attachment_id TEXT,
    page_number INTEGER, size_width DOUBLE, size_height DOUBLE, template_library_document_id TEXT);
"""
FTS = """
CREATE TABLE annotation_text_content (text_id INTEGER PRIMARY KEY, page_id TEXT, text TEXT,
    engine_type TEXT NOT NULL DEFAULT 'myscript', priority TEXT NOT NULL DEFAULT 'primary');
CREATE TABLE textbox_text_content (text_id INTEGER PRIMARY KEY, page_id TEXT, text TEXT);
"""
KINDS = {"notebook": 0, "whiteboard": 4}

requires_resvg = pytest.mark.skipif(
    shutil.which("resvg") is None and not Path("/opt/homebrew/bin/resvg").exists(),
    reason="resvg is not installed")
requires_pango = pytest.mark.skipif(
    ctypes.util.find_library("pango-1.0") is None
    and not any(Path(d, "libpango-1.0.dylib").exists() for d in ("/opt/homebrew/lib", "/usr/local/lib")),
    reason="Pango is not installed")


def _uuid() -> str:
    return str(uuid.uuid4()).upper()


class FakeLibrary:
    def __init__(self, root: Path):
        self.root = root
        db = root / "Databases"
        (db / "notes_main.db").mkdir(parents=True)
        (db / "notes_main.db" / "CURRENT").write_text("MANIFEST-000001\n")
        (root / "Attachments").mkdir()
        self.projection = db / "projection.sqlite"
        self.fts = db / "fts.sqlite"
        self._exec(self.projection, PROJECTION)
        self._exec(self.fts, FTS)

    @staticmethod
    def _exec(path: Path, sql: str, params: tuple = ()) -> None:
        with sqlite3.connect(path) as conn:
            if params:
                conn.execute(sql, params)
            else:
                conn.executescript(sql)

    def add_document(self, name: str, kind: str = "whiteboard", pages: int = 1,
                     updated_at: float | None = None) -> tuple[str, list[str]]:
        doc_id = _uuid()
        ms = (time.time() * 1000) if updated_at is None else updated_at
        self._exec(self.projection, "INSERT INTO documents (id, name, updated_at, document_type) "
                   "VALUES (?, ?, ?, ?)", (doc_id, name, ms, KINDS[kind]))
        page_ids = []
        for n in range(pages):
            pid = _uuid()
            self._exec(self.projection, "INSERT INTO pages (id, document_id, position, updated_at, "
                       "notes_updated_at) VALUES (?, ?, ?, ?, ?)", (pid, doc_id, f"{n:04d}", ms, ms))
            page_ids.append(pid)
        return doc_id, page_ids

    def add_page(self, document_id: str) -> str:
        pid = _uuid()
        self._exec(self.projection, "INSERT INTO pages (id, document_id, position, updated_at, "
                   "notes_updated_at) VALUES (?, ?, 'zzzz', 1, 1)", (pid, document_id))
        return pid

    def add_handwriting(self, page_id: str, raw: str) -> None:
        self._exec(self.fts, "INSERT INTO annotation_text_content (page_id, text) VALUES (?, ?)",
                   (page_id, raw))

    def add_textbox(self, page_id: str, text: str) -> None:
        self._exec(self.fts, "INSERT INTO textbox_text_content (page_id, text) VALUES (?, ?)",
                   (page_id, text))

    def add_attachment(self, attachment_id: str, data: bytes | None = None) -> Path:
        """Register an attachment. Goodnotes stores the file under a different name than its id."""
        file_name = _uuid()
        self._exec(self.projection, "INSERT INTO attachments (id, path) VALUES (?, ?)",
                   (attachment_id, file_name))
        path = self.root / "Attachments" / file_name
        if data is not None:
            path.write_bytes(data)
        return path

    def add_background(self, page_id: str, attachment_id: str, pdf_page: int = 1,
                       library_template: bool = False, size=(612.0, 792.0)) -> str:
        tid = _uuid()
        self._exec(self.projection, "INSERT INTO templates (id, document_id, attachment_id, page_number, "
                   "size_width, size_height, template_library_document_id) VALUES (?, '', ?, ?, ?, ?, ?)",
                   (tid, attachment_id, pdf_page, size[0], size[1],
                    "paper_standard" if library_template else None))
        self._exec(self.projection, "UPDATE pages SET template_id = ? WHERE id = ?", (tid, page_id))
        return tid

    def touch_page(self, page_id: str) -> None:
        """Simulate the user editing a page."""
        self._exec(self.projection, "UPDATE pages SET notes_updated_at = ? WHERE id = ?",
                   (time.time() * 1000 + 1, page_id))


@pytest.fixture
def fake_library(tmp_path, monkeypatch) -> FakeLibrary:
    lib = FakeLibrary(tmp_path / "Library")
    monkeypatch.setenv("GOODNOTES_LIBRARY", str(lib.root))
    monkeypatch.setenv("GNMCP_CACHE", str(tmp_path / "cache"))
    monkeypatch.setenv("GNMCP_STATE", str(tmp_path / "state"))
    return lib


def item_records(group: str, items: list[tuple[str, str, int, int]]) -> list[tuple[bytes, bytes]]:
    """Store records for items given as (item_id, state, sequence, payload field)."""
    from gnmcp._vendor.goodnotes.model import LEN, VARINT, Msg

    records = []
    for item_id, state, seq, field in items:
        meta = Msg([[1, LEN, item_id.encode()], [9, VARINT, seq]])
        payload = Msg([[field, LEN, Msg([[1, LEN, item_id.encode()]]).encode()]])
        prefix = f"{group}.{state}.{item_id}."
        records.append(((prefix + "descriptor").encode(), meta.encode()))
        records.append(((prefix + "item").encode(), payload.encode()))
    return records


def scan_text(records: list[tuple[bytes, bytes]]) -> str:
    """Render records the way `ldb --hex scan` prints them."""
    return "".join(f"0x{k.hex().upper()} ==> 0x{v.hex().upper()}\n" for k, v in records)


def make_pdf(pages: list[str], size: tuple[int, int] = (612, 792)) -> bytes:
    """A small valid PDF with one line of Helvetica text per page."""
    n = len(pages)
    objs = ["<< /Type /Catalog /Pages 2 0 R >>",
            "<< /Type /Pages /Kids [" + " ".join(f"{4 + 2 * i} 0 R" for i in range(n))
            + f"] /Count {n} >>",
            "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    for i, text in enumerate(pages):
        stream = f"BT /F1 24 Tf 72 {size[1] - 100} Td ({text}) Tj ET"
        objs.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {size[0]} {size[1]}] "
                    f"/Resources << /Font << /F1 3 0 R >> >> /Contents {5 + 2 * i} 0 R >>")
        objs.append(f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream")
    out, offsets = bytearray(b"%PDF-1.4\n"), []
    for num, body in enumerate(objs, 1):
        offsets.append(len(out))
        out += f"{num} 0 obj\n{body}\nendobj\n".encode()
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    out += "".join(f"{o:010d} 00000 n \n" for o in offsets).encode()
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return bytes(out)


def ink_records(page_id: str, typed: str = "Exact typed text") -> list[tuple[bytes, bytes]]:
    """Store records for a page holding a text box and a pen stroke under it."""
    from gnmcp._vendor.goodnotes import model as m

    doc = m.Document.new("fixture")
    items = [m.new_box(doc, (100, 100), (300, 80), text=m.rich_text(typed)),
             m.new_stroke(doc, [("M", (100, 200)), ("L", (400, 210))], thickness=3)]
    group = m.uuid_plus(page_id)
    records = []
    for it in items:
        prefix = f"{group}.normal.{it.id}."
        records.append(((prefix + "descriptor").encode(), it.meta.encode()))
        records.append(((prefix + "item").encode(), it.payload.encode()))
    return records

requires_mmdr = pytest.mark.skipif(
    shutil.which("mmdr") is None and not Path("/opt/homebrew/bin/mmdr").exists(),
    reason="mmdr is not installed")
