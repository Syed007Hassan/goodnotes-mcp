"""The MCP server: tools for reading the library and publishing improved notes."""
from __future__ import annotations

import functools
import tempfile
import threading
import uuid
from collections import OrderedDict
from datetime import datetime
from pathlib import Path

from mcp.server.mcpserver import Image, MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from . import library, pdfpage, reader, render, store
from .publish import goodnotes_import, pdf
from .publish.history import History, Source
from .search import search
from .transcripts import Transcript, TranscriptStore

INSTRUCTIONS = """\
Reads the user's Goodnotes notebooks and whiteboards (read-only) and publishes
improved notes back as new notebooks. Originals are never modified.

Pages are mostly handwriting. To read a page: page_overview shows the page with
numbered regions; read_region returns one region at full resolution plus the
exact text of any typed text boxes. After reading a page, save a clean markdown
transcript with save_transcript so it isn't read again until it changes.

publish_notebook renders markdown to PDF and imports it into Goodnotes as a new
notebook. Use the same title to publish a new version of the same notes. Notes
are for revising and remembering, so make them visual: block diagrams, flows
and comparison cards rather than long paragraphs (see publish_notebook). Check
the result with preview_notebook before publishing."""

_ERRORS = (library.LibraryError, store.StoreError, render.RenderError, pdf.PdfError,
           pdfpage.PdfPageError, KeyError)
_TEXT_PREVIEW = 200
_PREVIEW_WIDTH_PX = 1100  # A4 at this width stays under the 1568 px long-edge limit

_PUBLISH_DOC = """Publish markdown as a new Goodnotes notebook (a PDF), keeping the original untouched.

`sources` names the documents the notes were made from, so later versions can
tell which pages changed. Publishing again with the same title records a new
version.
"""

VISUAL_GUIDE = """
Write notes that are easy to revise and remember: show structure as visuals,
keep prose short.

- Diagrams: a ```mermaid fence is drawn as a diagram. Prefer block diagrams
  (flowchart LR or TD with boxes and labelled arrows) for architectures,
  pipelines and how parts connect. Use sequenceDiagram for request flows,
  stateDiagram for lifecycles, mindmap for a topic overview, timeline for
  history. Keep each to about 12 boxes with short labels; split bigger ones.
  A left-to-right row fits about 5 boxes before the text gets small: for
  longer chains use flowchart TD or group steps with subgraph.
  Aim for at least one diagram per major section.
- Boxes: "::: name [title]" ... ":::" makes a styled box. Callouts: tip, note,
  warning, takeaway, and sayit (a short answer to say out loud in an interview).
  Markdown works inside.
- Side by side: wrap "::: card Title" blocks in ":::: cards" ... "::::" to
  compare options, or "::: column" blocks in ":::: columns". The outer fence
  needs one more colon than the inner ones.
- Tables for comparisons with several attributes; code fences for code.
"""
_PDF_TEXT_LIMIT = 8000


def _tool_errors(fn):
    """Report expected failures to Claude as a plain message."""
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except _ERRORS as e:
            raise ToolError(e.args[0] if isinstance(e, KeyError) and e.args else str(e)) from e
    return wrapper


def _when(ts: float) -> str:
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M")


def _cell(text: str) -> str:
    return " ".join(text.split()).replace("|", "\\|")


class _Session:
    """State shared by the tools of one server process."""

    def __init__(self):
        self._layouts: OrderedDict[tuple[str, str], reader.PageLayout] = OrderedDict()
        self._lock = threading.Lock()
        self._renders = Path(tempfile.mkdtemp(prefix="gnmcp-"))
        # Content version of each page when Claude last saw it, so a transcript
        # saved later is recorded against what was read, not what is there now.
        self.read_versions: dict[str, str] = {}

    @property
    def transcripts(self) -> TranscriptStore:
        return TranscriptStore(library.state_dir())

    @property
    def history(self) -> History:
        return History(library.state_dir())

    def page(self, snap: Path, document: str, page: int) -> tuple[library.Document, library.PageRef]:
        doc = library.find_document(snap, document)
        pages = library.pages(snap, doc.id)
        if not 1 <= page <= len(pages):
            raise library.LibraryError(f"{doc.name} has {len(pages)} page(s); asked for page {page}")
        return doc, pages[page - 1]

    def layout(self, snap: Path, page: library.PageRef) -> reader.PageLayout:
        """Layout of a page (cached per snapshot); also records the version being read."""
        self.read_versions[page.id] = library.page_content_version(snap, page.id)
        key = (page.id, str(snap))
        with self._lock:
            if key in self._layouts:
                self._layouts.move_to_end(key)
                return self._layouts[key]
        pl = reader.page_layout(snap, page)
        with self._lock:
            self._layouts[key] = pl
            while len(self._layouts) > 8:
                self._layouts.popitem(last=False)
        return pl

    def scratch_file(self, suffix: str) -> Path:
        return self._renders / f"{uuid.uuid4().hex}{suffix}"

    def png(self, render_fn, *args) -> Image:
        out = self.scratch_file(".png")
        try:
            return Image(data=render_fn(*args, out).read_bytes(), format="png")
        finally:
            out.unlink(missing_ok=True)


def _transcript_counts(session: _Session, snap: Path, doc: library.Document) -> str:
    counts = {"fresh": 0, "stale": 0}
    for page in library.pages(snap, doc.id):
        status = session.transcripts.status(page.id, library.page_content_version(snap, page.id))
        if status in counts:
            counts[status] += 1
    if not any(counts.values()):
        return "none"
    return f"{counts['fresh']} fresh" + (f", {counts['stale']} stale" if counts["stale"] else "")


def _changed_sources(snap: Path, sources: list[Source]) -> list[str]:
    """Source pages edited, added or removed since they were recorded."""
    live = {d.id for d in library.documents(snap)}
    by_doc: dict[str, list[Source]] = {}
    for src in sources:
        by_doc.setdefault(src.document_id, []).append(src)
    changed = []
    for doc_id, recorded in by_doc.items():
        name = recorded[0].document
        if doc_id not in live:
            changed.append(f"{name}: the document was deleted")
            continue
        pages = {p.id: p for p in library.pages(snap, doc_id)}
        for src in recorded:
            page = pages.get(src.page_id)
            if page is None:
                changed.append(f"{name}: a page was removed")
            elif library.page_content_version(snap, page.id) != src.content_version:
                changed.append(f"{name} page {page.index}")
        known = {src.page_id for src in recorded}
        changed += [f"{name} page {p.index} (new)" for p in pages.values() if p.id not in known]
    return changed


def build_server() -> MCPServer:
    mcp = MCPServer("gnmcp", instructions=INSTRUCTIONS)
    session = _Session()

    @mcp.tool()
    @_tool_errors
    def list_documents() -> str:
        """List the user's notebooks and whiteboards, newest first.

        Other tools take a name, part of one, or the id (needed when names repeat).
        """
        snap = library.snapshot()
        rows = ["| Name | Kind | Pages | Updated | Transcripts | Id |", "|---|---|---|---|---|---|"]
        for d in library.documents(snap):
            rows.append(f"| {_cell(d.name)} | {d.kind} | {d.page_count} | {_when(d.updated_at)} "
                        f"| {_transcript_counts(session, snap, d)} | {d.id} |")
        return "\n".join(rows)

    @mcp.tool()
    @_tool_errors
    def page_overview(document: str, page: int = 1) -> list[str | Image]:
        """Show a page with its regions outlined and numbered.

        Returns a table of regions (size, what they contain, typed text) and an
        overview image. Read regions at full resolution with read_region.
        `document` is a name, part of one, or an id; `page` starts at 1.
        """
        snap = library.snapshot()
        doc, ref = session.page(snap, document, page)
        pl = session.layout(snap, ref)
        status = session.transcripts.status(ref.id, library.page_content_version(snap, ref.id))
        lines = [f"# {doc.name}, page {page} of {doc.page_count} ({doc.kind})",
                 {"none": "No saved transcript.",
                  "fresh": "A transcript is saved and current (get_transcript).",
                  "stale": "A saved transcript exists but the page has changed since."}[status]]
        bg = pl.background
        if bg and bg.imported and not bg.available:
            lines.append("This page is on an imported PDF that isn't downloaded on this Mac yet; "
                         "open the notebook in Goodnotes once to download it.")
        if not pl.regions:
            lines.append("The page is empty.")
            return ["\n\n".join(lines)]
        lines.append(f"{len(pl.regions)} region(s), numbered in reading order:")
        table = ["| Region | Size (pt) | Contains | Typed text |", "|---|---|---|---|"]
        for r in pl.regions:
            kinds = ", ".join(f"{n} {k}" for k, n in sorted(pl.region_kinds(r).items()))
            typed = _cell(" / ".join(pl.region_text(r)))
            if len(typed) > _TEXT_PREVIEW:
                typed = typed[:_TEXT_PREVIEW] + "…"
            w, h = r.bbox[2] - r.bbox[0], r.bbox[3] - r.bbox[1]
            table.append(f"| {r.id} | {w:.0f} × {h:.0f} | {kinds} | {typed} |")
        lines.append("\n".join(table))
        if pl.pdf_text.strip():
            lines.append("Text of the PDF page:\n\n" + pl.pdf_text.strip()[:_PDF_TEXT_LIMIT])
        return ["\n\n".join(lines), session.png(reader.render_overview, pl)]

    @mcp.tool()
    @_tool_errors
    def read_region(document: str, page: int, region: int) -> list[str | Image]:
        """One region of a page at full resolution, with the exact text of its typed text boxes."""
        snap = library.snapshot()
        doc, ref = session.page(snap, document, page)
        pl = session.layout(snap, ref)
        r = pl.region(region)
        parts = [f"{doc.name}, page {page}, region {region} of {len(pl.regions)}."]
        typed = pl.region_text(r)
        if typed:
            parts.append("Typed text in this region (exact):\n\n" + "\n\n".join(typed))
        return ["\n\n".join(parts), session.png(reader.render_region, pl, r)]

    @mcp.tool()
    @_tool_errors
    def search_notes(query: str) -> str:
        """Find pages mentioning a phrase, in saved transcripts, typed text and handwriting.

        Handwriting matches use Goodnotes' own recognition and can miss words.
        """
        hits = search(library.snapshot(), session.transcripts, query)
        if not hits:
            return f"No matches for '{query}'."
        return "\n".join(f"- {h.document}, page {h.page} ({h.source}): {h.snippet}" for h in hits)

    @mcp.tool()
    @_tool_errors
    def get_transcript(document: str, page: int = 1) -> str:
        """The saved markdown transcript of a page, if there is one."""
        snap = library.snapshot()
        doc, ref = session.page(snap, document, page)
        t = session.transcripts.get(ref.id)
        if t is None:
            return (f"No transcript saved for {doc.name} page {page}. Read it with page_overview "
                    "and read_region, then save one with save_transcript.")
        if t.content_version != library.page_content_version(snap, ref.id):
            return (f"Note: the page has changed since this transcript was saved ({t.saved_at}). "
                    f"Re-read the changed parts and save it again.\n\n{t.markdown}")
        return t.markdown

    @mcp.tool()
    @_tool_errors
    def save_transcript(document: str, page: int, markdown: str) -> str:
        """Save a clean markdown transcript of a page you have read."""
        snap = library.snapshot()
        doc, ref = session.page(snap, document, page)
        current = library.page_content_version(snap, ref.id)
        read = session.read_versions.get(ref.id, current)
        session.transcripts.save(Transcript(
            document=doc.name, page=page, page_id=ref.id, content_version=read, markdown=markdown,
            saved_at=datetime.now().isoformat(timespec="seconds")))
        if read != current:
            return (f"Saved the transcript of {doc.name} page {page}, but the page changed since you "
                    "read it, so it is marked as out of date. Read it again to update it.")
        return f"Saved the transcript of {doc.name} page {page}."

    @mcp.tool()
    @_tool_errors
    def list_published() -> str:
        """Notebooks published with gnmcp and their latest version."""
        titles = session.history.titles()
        if not titles:
            return "Nothing has been published yet."
        rows = ["| Title | Latest version | Published | Goodnotes notebook |", "|---|---|---|---|"]
        for title, _ in titles:
            v = session.history.latest(title)
            rows.append(f"| {_cell(title)} | {v.number} | {v.created_at.replace('T', ' ')} "
                        f"| {_cell(v.goodnotes_name)} |")
        return "\n".join(rows)

    @mcp.tool()
    @_tool_errors
    def get_published(title: str, version: int | None = None) -> str:
        """The markdown of a published version (default: latest), and which source pages changed since."""
        v = session.history.get(title, version) if version else session.history.latest(title)
        if v is None:
            raise ToolError(f"Nothing has been published as '{title}'.")
        changed = _changed_sources(library.snapshot(), v.sources) if v.sources else []
        if not v.sources:
            note = "This version has no recorded source documents."
        elif changed:
            note = "Source pages changed since this version:\n" + "\n".join(f"- {c}" for c in changed)
        else:
            note = f"No source pages changed since version {v.number}."
        return f"{v.title}, version {v.number} ({v.created_at}).\n\n{note}\n\n---\n\n" + \
            v.markdown_path.read_text(encoding="utf-8")

    @mcp.tool()
    @_tool_errors
    def preview_notebook(title: str, markdown: str, pages: list[int] | None = None) -> list[str | Image]:
        """Render markdown exactly as publish_notebook would, without publishing.

        Returns the page count and images of the requested pages (default: the
        first 3, at most 4 per call). Use it to check diagrams and layout.
        """
        data = pdf.markdown_to_pdf(markdown, title)
        path = session.scratch_file(".pdf")
        path.write_bytes(data)
        try:
            count = pdfpage.page_count(path)
            wanted = [p for p in (pages or [1, 2, 3]) if 1 <= p <= count][:4]
            images = [Image(data=pdfpage.render_png(path, p, _PREVIEW_WIDTH_PX), format="png")
                      for p in wanted]
        finally:
            path.unlink(missing_ok=True)
        shown = ", ".join(map(str, wanted)) or "none"
        return [f"The notebook would have {count} page(s). Showing page(s) {shown}.", *images]

    @mcp.tool(description=_PUBLISH_DOC + VISUAL_GUIDE)
    @_tool_errors
    def publish_notebook(title: str, markdown: str, sources: list[str] | None = None) -> str:
        snap = library.snapshot()
        recorded: list[Source] = []
        for name in sources or []:
            doc = library.find_document(snap, name)
            for p in library.pages(snap, doc.id):
                # The version the notes were made from: the transcript's if there
                # is one, so edits made after it was read still count as changes.
                t = session.transcripts.get(p.id)
                version = t.content_version if t else session.read_versions.get(
                    p.id, library.page_content_version(snap, p.id))
                recorded.append(Source(doc.id, doc.name, p.id, version))
        data = pdf.markdown_to_pdf(markdown, title)
        name = goodnotes_import.notebook_name(title, datetime.now())
        v = session.history.add(title, markdown, data, recorded, name)
        result = goodnotes_import.import_pdf(v.pdf_path, name)
        if result.imported:
            return f"Published '{v.title}' version {v.number} as the Goodnotes notebook '{name}'."
        return (f"Saved '{v.title}' version {v.number} and asked Goodnotes to import it, but the "
                f"notebook hadn't appeared yet. If it doesn't show up, drag {result.outbox_path} "
                "into Goodnotes.")

    @mcp.prompt()
    def improve_notes(document: str) -> str:
        """Turn a notebook or whiteboard into clean, improved notes published as a new notebook."""
        return f"""Improve my notes in "{document}" and publish them as a new Goodnotes notebook.

1. Call list_published. If a version for these notes exists, call get_published:
   start from its markdown and only re-read the source pages it lists as changed.
2. Otherwise, for each page of "{document}": use get_transcript if it is current;
   if not, read the page with page_overview and read_region, then save_transcript.
3. Write improved notes in markdown: keep everything I wrote, fix errors, fill
   obvious gaps, and mark anything you added that wasn't in my notes. Make
   them visual, following the guide in publish_notebook's description: a
   block diagram for each architecture or pipeline, cards for comparisons,
   and a sayit box closing each section.
4. Check a few pages with preview_notebook, especially those with diagrams,
   and fix anything that looks wrong.
5. Show me a short summary of the changes and ask before publishing.
6. Publish with publish_notebook, passing sources=["{document}"]."""

    return mcp
