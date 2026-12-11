import struct

import pytest

from conftest import make_pdf
from gnmcp import library, pdfpage, reader, store


@pytest.fixture
def two_pages(tmp_path):
    path = tmp_path / "two.pdf"
    path.write_bytes(make_pdf(["First page", "Second page"]))
    return path


def png_size(data: bytes) -> tuple[int, int]:
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    return struct.unpack(">II", data[16:24])


def test_pdf_text_page_two(two_pages):
    assert pdfpage.text(two_pages, 2).strip() == "Second page"


def test_render_png_width(two_pages):
    w, h = png_size(pdfpage.render_png(two_pages, 1, width_px=306))
    assert (w, h) == (306, 396)


def test_page_out_of_range(two_pages):
    with pytest.raises(pdfpage.PdfPageError):
        pdfpage.text(two_pages, 3)


def test_layout_of_pdf_only_page_is_whole_page(fake_library, monkeypatch):
    _, (page,) = fake_library.add_document("Handout", kind="notebook")
    fake_library.add_attachment("PDF-1", make_pdf(["Intro", "Consistent hashing"]))
    fake_library.add_background(page, "PDF-1", pdf_page=2, size=(612.0, 792.0))
    monkeypatch.setattr(store, "scan_group", lambda snap, group: [])
    pl = reader.page_layout(library.snapshot(), library.PageRef(page, "doc", 1))
    assert [r.bbox for r in pl.regions] == [(0.0, 0.0, 612.0, 792.0)]
    assert pl.pdf_text.strip() == "Consistent hashing"
    assert pl.region_kinds(pl.regions[0]) == {"pdf_page": 1}


def test_unavailable_pdf_reported(fake_library, monkeypatch):
    _, (page,) = fake_library.add_document("Handout", kind="notebook")
    fake_library.add_attachment("NOT-DOWNLOADED")
    fake_library.add_background(page, "NOT-DOWNLOADED", pdf_page=1)
    monkeypatch.setattr(store, "scan_group", lambda snap, group: [])
    pl = reader.page_layout(library.snapshot(), library.PageRef(page, "doc", 1))
    assert pl.background.available is False
    assert pl.regions == [] and pl.pdf_text == ""


def test_page_count(two_pages):
    assert pdfpage.page_count(two_pages) == 2
