from gnmcp import library
from gnmcp.search import search
from gnmcp.transcripts import Transcript, TranscriptStore


def test_search_prefers_transcripts(fake_library, tmp_path):
    _, (page,) = fake_library.add_document("System Design")
    fake_library.add_handwriting(page, "consistent✢ ✢hashing")
    store = TranscriptStore(tmp_path)
    store.save(Transcript("System Design", 1, page, "v", "## Consistent hashing\nring of nodes", "t"))
    hits = search(library.snapshot(), store, "consistent hashing")
    assert [h.source for h in hits] == ["transcript", "handwriting"]
    assert hits[0].document == "System Design" and hits[0].page == 1


def test_search_finds_typed_text_case_insensitively(fake_library, tmp_path):
    _, (page,) = fake_library.add_document("Python.")
    fake_library.add_textbox(page, "def LRU_cache(): pass")
    hits = search(library.snapshot(), TranscriptStore(tmp_path), "lru_CACHE")
    assert [(h.document, h.source) for h in hits] == [("Python.", "typed")]


def test_search_snippet_around_match(fake_library, tmp_path):
    _, (page,) = fake_library.add_document("Notes")
    fake_library.add_textbox(page, "a" * 300 + " needle " + "b" * 300)
    (hit,) = search(library.snapshot(), TranscriptStore(tmp_path), "needle")
    assert "needle" in hit.snippet and len(hit.snippet) <= 2 * 80 + len("needle") + 2


def test_search_ignores_templates(fake_library, tmp_path):
    _, (page,) = fake_library.add_document("Lined Paper", updated_at=0)
    fake_library.add_textbox(page, "needle")
    assert search(library.snapshot(), TranscriptStore(tmp_path), "needle") == []


def test_search_respects_limit(fake_library, tmp_path):
    _, pages = fake_library.add_document("Notes", pages=5)
    for p in pages:
        fake_library.add_textbox(p, "needle")
    assert len(search(library.snapshot(), TranscriptStore(tmp_path), "needle", limit=3)) == 3
