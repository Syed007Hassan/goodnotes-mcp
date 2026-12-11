from gnmcp import library
from gnmcp.transcripts import Transcript, TranscriptStore


def make(page_id="P1", version="1.0", markdown="# Caching\n\n- write-through"):
    return Transcript(document="System Design", page=1, page_id=page_id,
                      content_version=version, markdown=markdown, saved_at="2026-12-11T10:00:00")


def test_save_and_get_roundtrip(tmp_path):
    store = TranscriptStore(tmp_path)
    store.save(make())
    assert store.get("P1") == make()
    assert store.get("missing") is None


def test_transcript_marked_stale_when_page_changes(fake_library, tmp_path):
    _, (page,) = fake_library.add_document("System Design")
    store = TranscriptStore(tmp_path)
    assert store.status(page, "x") == "none"
    snap = library.snapshot()
    store.save(make(page_id=page, version=library.page_content_version(snap, page)))
    assert store.status(page, library.page_content_version(snap, page)) == "fresh"
    fake_library.touch_page(page)
    snap = library.snapshot(refresh=True)
    assert store.status(page, library.page_content_version(snap, page)) == "stale"


def test_markdown_with_front_matter_like_lines_survives(tmp_path):
    body = "---\ntitle: not metadata\n---\n\nText\n\n---\n"
    store = TranscriptStore(tmp_path)
    store.save(make(markdown=body))
    assert store.get("P1").markdown == body


def test_all_lists_saved_transcripts(tmp_path):
    store = TranscriptStore(tmp_path)
    store.save(make("A"))
    store.save(make("B"))
    assert sorted(t.page_id for t in store.all()) == ["A", "B"]
