import struct

import pytest
from mcp import Client

from conftest import ink_records, requires_resvg
from gnmcp import library, server, store
from gnmcp.publish import goodnotes_import
from gnmcp.publish.goodnotes_import import ImportResult

pytestmark = pytest.mark.anyio

TOOLS = {"list_documents", "page_overview", "read_region", "search_notes", "get_transcript",
         "save_transcript", "list_published", "get_published", "publish_notebook",
         "preview_notebook"}


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def board(fake_library, monkeypatch):
    doc_id, (page,) = fake_library.add_document("System Design")
    monkeypatch.setattr(store, "scan_group", lambda snap, group: ink_records(page))
    return doc_id, page


async def call(name, **args):
    async with Client(server.build_server()) as client:
        return await client.call_tool(name, args)


def text_of(result):
    return "\n".join(c.text for c in result.content if c.type == "text")


def png_size(result):
    (img,) = [c for c in result.content if c.type == "image"]
    import base64
    data = base64.b64decode(img.data)
    assert img.mime_type == "image/png" and data[:8] == b"\x89PNG\r\n\x1a\n"
    return struct.unpack(">II", data[16:24])


async def test_tool_list():
    async with Client(server.build_server()) as client:
        assert {t.name for t in (await client.list_tools()).tools} == TOOLS
        assert [p.name for p in (await client.list_prompts()).prompts] == ["improve_notes"]


async def test_list_documents_markdown(board):
    out = text_of(await call("list_documents"))
    assert "| System Design | whiteboard | 1 |" in out


@requires_resvg
async def test_page_overview_returns_png_within_limit(board):
    result = await call("page_overview", document="system design")
    assert not result.is_error
    assert max(png_size(result)) <= 1568
    assert "| 1 |" in text_of(result) and "Exact typed text" in text_of(result)


@requires_resvg
async def test_read_region_includes_typed_text(board):
    result = await call("read_region", document="System Design", page=1, region=1)
    assert "Exact typed text" in text_of(result)
    assert max(png_size(result)) <= 1568


async def test_read_region_out_of_range_is_tool_error(board):
    result = await call("read_region", document="System Design", page=1, region=9)
    assert result.is_error and "regions 1..1" in text_of(result)


async def test_page_out_of_range_is_tool_error(board):
    result = await call("page_overview", document="System Design", page=4)
    assert result.is_error and "1 page" in text_of(result)


async def test_save_then_get_transcript(board):
    await call("save_transcript", document="System Design", page=1, markdown="## Caching\nLRU")
    out = text_of(await call("get_transcript", document="System Design", page=1))
    assert "## Caching\nLRU" in out and "changed" not in out


async def test_get_transcript_flags_stale(board, fake_library):
    _, page = board
    await call("save_transcript", document="System Design", page=1, markdown="old")
    fake_library.touch_page(page)
    library.snapshot(refresh=True)
    assert "changed" in text_of(await call("get_transcript", document="System Design", page=1))


async def test_search_notes(board, fake_library):
    _, page = board
    fake_library.add_handwriting(page, "consistent✢ ✢hashing")
    out = text_of(await call("search_notes", query="hashing"))
    assert "System Design" in out and "handwriting" in out


@pytest.fixture
def no_goodnotes(monkeypatch, tmp_path):
    imported = []

    def fake_import(pdf_path, name, timeout_s=45.0):
        imported.append((pdf_path, name))
        return ImportResult(True, "NEW-DOC", None)

    monkeypatch.setattr(goodnotes_import, "import_pdf", fake_import)
    monkeypatch.setattr("gnmcp.publish.pdf.markdown_to_pdf", lambda md, title: b"%PDF-fake")
    return imported


async def test_publish_notebook_records_sources(board, no_goodnotes):
    doc_id, page = board
    out = text_of(await call("publish_notebook", title="System Design Notes",
                             markdown="# System Design Notes", sources=["system design"]))
    assert "version 1" in out and no_goodnotes[0][1].startswith("System Design Notes — ")
    from gnmcp.publish.history import History
    (src,) = History(library.state_dir()).latest("System Design Notes").sources
    assert (src.document_id, src.page_id) == (doc_id, page)


async def test_get_published_lists_changed_sources(board, fake_library, no_goodnotes):
    _, page = board
    await call("publish_notebook", title="SD", markdown="# SD v1", sources=["System Design"])
    assert "No source pages changed" in text_of(await call("get_published", title="sd"))
    fake_library.touch_page(page)
    library.snapshot(refresh=True)
    out = text_of(await call("get_published", title="SD"))
    assert "# SD v1" in out and "System Design page 1" in out


async def test_publish_reports_outbox_when_import_unconfirmed(board, monkeypatch, tmp_path):
    monkeypatch.setattr("gnmcp.publish.pdf.markdown_to_pdf", lambda md, title: b"%PDF-fake")
    monkeypatch.setattr(goodnotes_import, "import_pdf",
                        lambda p, n, timeout_s=45.0: ImportResult(False, None, tmp_path / "x.pdf"))
    out = text_of(await call("publish_notebook", title="SD", markdown="# SD"))
    assert str(tmp_path / "x.pdf") in out


async def test_tools_report_missing_full_disk_access(fake_library, monkeypatch):
    def denied(_):
        raise PermissionError(1, "Operation not permitted")
    monkeypatch.setattr(library.os, "listdir", denied)
    result = await call("list_documents")
    assert result.is_error and "Full Disk Access" in text_of(result)


async def test_list_documents_shows_ids(board):
    doc_id, _ = board
    assert doc_id in text_of(await call("list_documents"))


async def test_new_source_page_is_reported(board, fake_library, no_goodnotes):
    doc_id, _ = board
    await call("publish_notebook", title="SD", markdown="# SD", sources=["System Design"])
    fake_library.add_page(doc_id)
    library.snapshot(refresh=True)
    assert "System Design page 2 (new)" in text_of(await call("get_published", title="SD"))


async def test_edit_after_reading_is_not_hidden_by_save(board, fake_library):
    _, page = board
    async with Client(server.build_server()) as client:
        await client.call_tool("page_overview", {"document": "System Design"})
        fake_library.touch_page(page)
        library.snapshot(refresh=True)
        saved = await client.call_tool("save_transcript",
                                       {"document": "System Design", "page": 1, "markdown": "x"})
        assert "changed since" in text_of(saved)
        got = await client.call_tool("get_transcript", {"document": "System Design", "page": 1})
        assert "changed" in text_of(got)


async def test_publish_uses_transcript_version_for_sources(board, fake_library, no_goodnotes):
    _, page = board
    await call("save_transcript", document="System Design", page=1, markdown="x")
    fake_library.touch_page(page)
    library.snapshot(refresh=True)
    await call("publish_notebook", title="SD", markdown="# SD", sources=["System Design"])
    assert "System Design page 1" in text_of(await call("get_published", title="SD"))


async def test_preview_notebook_returns_page_images(monkeypatch):
    from conftest import make_pdf
    pages = make_pdf(["One", "Two", "Three"])
    monkeypatch.setattr("gnmcp.publish.pdf.markdown_to_pdf", lambda md, title: pages)
    result = await call("preview_notebook", title="T", markdown="# T", pages=[1, 3])
    images = [c for c in result.content if c.type == "image"]
    assert len(images) == 2 and "3 page" in text_of(result)


async def test_publish_guidance_asks_for_visuals():
    async with Client(server.build_server()) as client:
        tool = next(t for t in (await client.list_tools()).tools if t.name == "publish_notebook")
        prompt = await client.get_prompt("improve_notes", {"document": "X"})
    assert "mermaid" in tool.description and "sayit" in tool.description
    assert "diagram" in prompt.messages[0].content.text
