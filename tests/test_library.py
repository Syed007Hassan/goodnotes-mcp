import os
import time

import pytest

from gnmcp import library


def test_documents_excludes_templates(fake_library):
    fake_library.add_document("Dotted Paper", kind="notebook", updated_at=0)
    fake_library.add_document("System Design")
    docs = library.documents(library.snapshot())
    assert [(d.name, d.kind) for d in docs] == [("System Design", "whiteboard")]


def test_find_document_tolerates_case_and_trailing_dot(fake_library):
    doc_id, _ = fake_library.add_document("Python.")
    assert library.find_document(library.snapshot(), "python").id == doc_id


def test_find_document_ambiguous_lists_candidates(fake_library):
    fake_library.add_document("System Design")
    fake_library.add_document("API Design")
    with pytest.raises(library.LibraryError) as err:
        library.find_document(library.snapshot(), "design")
    assert "System Design" in str(err.value) and "API Design" in str(err.value)


def test_handwriting_text_takes_best_candidates(fake_library):
    _, (page,) = fake_library.add_document("Notes")
    fake_library.add_handwriting(page, "API┋APl✢ ┋ ✢design┋desgin")
    assert library.handwriting_text(library.snapshot(), page) == "API design"


def test_background_imported_vs_template(fake_library):
    _, (imported, paper) = fake_library.add_document("Book", kind="notebook", pages=2)
    fake_library.add_background(imported, "PDF-1", pdf_page=3)
    fake_library.add_background(paper, "PAPER-1", library_template=True)
    snap = library.snapshot()
    bg = library.page_background(snap, imported)
    assert (bg.attachment_id, bg.pdf_page, bg.imported, bg.available) == ("PDF-1", 3, True, False)
    assert library.page_background(snap, paper).imported is False


def test_snapshot_reused_until_source_changes(fake_library):
    first = (library.snapshot() / ".taken_at").read_text()
    assert (library.snapshot() / ".taken_at").read_text() == first
    time.sleep(0.01)
    later = time.time() + 5
    os.utime(fake_library.projection, (later, later))
    assert (library.snapshot() / ".taken_at").read_text() != first


def test_page_content_version_changes_with_notes_updated_at(fake_library):
    _, (page,) = fake_library.add_document("Notes")
    before = library.page_content_version(library.snapshot(), page)
    fake_library.touch_page(page)
    later = time.time() + 5
    os.utime(fake_library.projection, (later, later))
    assert library.page_content_version(library.snapshot(), page) != before


def test_state_dir_follows_env(fake_library, tmp_path):
    assert library.state_dir() == tmp_path / "state"


def test_attachment_file_resolves_stored_name(fake_library):
    stored = fake_library.add_attachment("A-ID", b"%PDF")
    snap = library.snapshot()
    assert library.attachment_file(snap, "A-ID") == stored
    assert library.attachment_file(snap, "UNKNOWN") == fake_library.root / "Attachments" / "UNKNOWN"


def test_background_path_uses_stored_name(fake_library):
    _, (page,) = fake_library.add_document("Book", kind="notebook")
    stored = fake_library.add_attachment("PDF-1", b"%PDF")
    fake_library.add_background(page, "PDF-1")
    bg = library.page_background(library.snapshot(), page)
    assert bg.path == stored and bg.available


def test_concurrent_refreshes_all_succeed(fake_library):
    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(6) as pool:
        list(pool.map(lambda _: library.snapshot(refresh=True), range(12)))
    kept = [p for p in (library.cache_dir() / "snapshots").iterdir() if p.is_dir()]
    assert len(kept) <= 3 and all((p / "projection.sqlite").exists() for p in kept)
    # The pointer must name a snapshot that still exists, or later reads fail.
    assert (library.snapshot() / "projection.sqlite").exists()


def test_write_during_copy_is_not_missed(fake_library, monkeypatch):
    real_copytree = library.shutil.copytree

    def copy_while_goodnotes_writes(src, dst, **kw):
        result = real_copytree(src, dst, **kw)
        later = time.time() + 5
        os.utime(fake_library.projection, (later, later))
        return result

    monkeypatch.setattr(library.shutil, "copytree", copy_while_goodnotes_writes)
    first = library.snapshot()
    monkeypatch.setattr(library.shutil, "copytree", real_copytree)
    assert library.snapshot() != first


def test_permission_error_while_copying_names_full_disk_access(fake_library, monkeypatch):
    def denied(*a, **kw):
        raise PermissionError(1, "Operation not permitted")
    monkeypatch.setattr(library.shutil, "copy2", denied)
    with pytest.raises(library.LibraryError, match="Full Disk Access"):
        library.snapshot()


def test_permission_error_listing_names_full_disk_access(fake_library, monkeypatch):
    def denied(path):
        raise PermissionError(1, "Operation not permitted")
    monkeypatch.setattr(library.os, "listdir", denied)
    with pytest.raises(library.LibraryError, match="Full Disk Access"):
        library.snapshot()


def test_peek_documents_copies_only_projection(fake_library):
    fake_library.add_document("Fresh")
    assert [d.name for d in library.peek_documents()] == ["Fresh"]
    assert not (library.cache_dir() / "snapshots").exists()


def test_ambiguous_identical_names_list_ids(fake_library):
    a, _ = fake_library.add_document("Untitled")
    b, _ = fake_library.add_document("Untitled")
    with pytest.raises(library.LibraryError) as err:
        library.find_document(library.snapshot(), "Untitled")
    assert a in str(err.value) and b in str(err.value)
    assert library.find_document(library.snapshot(), a).id == a
