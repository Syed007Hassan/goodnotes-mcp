from datetime import datetime

from gnmcp import library
from gnmcp.publish import goodnotes_import as gi

WHEN = datetime(2026, 12, 11, 9, 5)


def test_import_name_is_sanitised():
    assert gi.notebook_name("Caching / CDNs: notes...", WHEN) == "Caching CDNs notes — 2026-12-11 09.05"


def test_import_name_falls_back_when_empty():
    assert gi.notebook_name("///", WHEN) == "Notes — 2026-12-11 09.05"


def _fake_goodnotes(monkeypatch, appears: bool):
    opened = []
    monkeypatch.setattr(gi, "_open_in_goodnotes", lambda path: opened.append(path) or True)
    monkeypatch.setattr(library, "snapshot", lambda refresh=False: None)
    before = [library.Document("OLD", "Old", "notebook", 1, 0.0)]
    after = before + [library.Document("NEW", "Caching — 2026-12-11 09.05", "notebook", 1, 1.0)]
    monkeypatch.setattr(library, "documents", lambda snap: after if appears and opened else before)
    monkeypatch.setattr(gi, "POLL_S", 0.01)
    return opened


def test_import_success_cleans_outbox(fake_library, tmp_path, monkeypatch):
    opened = _fake_goodnotes(monkeypatch, appears=True)
    pdf = tmp_path / "v1.pdf"
    pdf.write_bytes(b"%PDF")
    result = gi.import_pdf(pdf, "Caching — 2026-12-11 09.05", timeout_s=1)
    assert result.imported and result.document_id == "NEW" and result.outbox_path is None
    assert opened[0].name == "Caching — 2026-12-11 09.05.pdf"
    assert not opened[0].exists()


def test_import_reports_outbox_when_not_found(fake_library, tmp_path, monkeypatch):
    _fake_goodnotes(monkeypatch, appears=False)
    pdf = tmp_path / "v1.pdf"
    pdf.write_bytes(b"%PDF")
    result = gi.import_pdf(pdf, "Caching — 2026-12-11 09.05", timeout_s=0.1)
    assert not result.imported and result.document_id is None
    assert result.outbox_path.read_bytes() == b"%PDF"
    assert result.outbox_path.parent == library.state_dir() / "outbox"
