"""Imported PDF pages: rasterize for display under the ink, and extract text."""
from __future__ import annotations

import struct
import zlib
from pathlib import Path

import pypdfium2 as pdfium


class PdfPageError(RuntimeError):
    pass


def _page(doc: pdfium.PdfDocument, page: int) -> pdfium.PdfPage:
    if not 1 <= page <= len(doc):
        raise PdfPageError(f"PDF has {len(doc)} page(s), asked for page {page}")
    return doc[page - 1]


def page_count(path: Path) -> int:
    doc = pdfium.PdfDocument(path)
    try:
        return len(doc)
    finally:
        doc.close()


def text(path: Path, page: int) -> str:
    doc = pdfium.PdfDocument(path)
    try:
        return _page(doc, page).get_textpage().get_text_range()
    finally:
        doc.close()


def render_png(path: Path, page: int, width_px: int) -> bytes:
    doc = pdfium.PdfDocument(path)
    try:
        p = _page(doc, page)
        bitmap = p.render(scale=width_px / p.get_width(), rev_byteorder=True)
        return _png(bytes(bitmap.buffer), bitmap.width, bitmap.height, bitmap.stride, bitmap.n_channels)
    finally:
        doc.close()


def _png(buf: bytes, width: int, height: int, stride: int, channels: int) -> bytes:
    """Encode 8-bit RGB/RGBA rows as PNG (no Pillow needed)."""
    color_type = {3: 2, 4: 6}[channels]
    row = width * channels
    raw = b"".join(b"\x00" + buf[y * stride:y * stride + row] for y in range(height))

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))

    header = struct.pack(">IIBBBBB", width, height, 8, color_type, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header)
            + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b""))
