# gnmcp MCP Server Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Turn the existing read prototype into an installable, open-source MCP server that lets Claude read a Goodnotes library and publish improved notes as new PDF notebooks.

**Architecture:** The read pipeline (`library` → `store` → `regions` → `render`, glued by `reader`) stays and gains testable seams. New units: transcript cache, search, PDF-page support, a `publish` package (markdown→PDF, version history, import), and an `MCPServer` that wraps them. Nothing ever writes inside the Goodnotes container.

**Tech Stack:** Python ≥ 3.11, `mcp` 2.x (`MCPServer`), `markdown-it-py`, `weasyprint`, `pypdfium2`, pytest; Homebrew `rocksdb`, `resvg`, `pango`.

**Spec:** `docs/superpowers/specs/2026-12-11-gnmcp-mcp-server-design.md`

## Global Constraints

- Never write to `~/Library/Containers/com.goodnotesapp.x/`; only read, and only via the snapshot copy (`library.snapshot`). The sole write path into Goodnotes is `open -a Goodnotes <pdf>`.
- No network calls at runtime. No telemetry.
- Name `gnmcp` everywhere (package, CLI, env prefix `GNMCP_`, state dir). License MIT.
- State dir: `~/Library/Application Support/gnmcp/` (env `GNMCP_STATE`); cache: `~/Library/Caches/gnmcp/` (env `GNMCP_CACHE`); library root env `GOODNOTES_LIBRARY` (existing).
- Tests never touch a real Goodnotes library; they build fixtures in `tmp_path`.
- Images returned to Claude: long edge ≤ 1568 px (`render.MAX_EDGE_PX`).
- Code/doc style: plain language, comments only where the why isn't obvious, no emoji, no marketing tone, no personal data or absolute user paths in the repo.
- Vendored codec stays unmodified under `src/gnmcp/_vendor/goodnotes`.

## Review Focus

1. Claude Desktop lacks Full Disk Access → every tool returns one clear sentence telling the user to grant it (Task 6 test `test_tools_report_missing_full_disk_access`).
2. Goodnotes writes while a snapshot is copied → a failed `ldb` scan retakes the snapshot once before failing (Task 2 test `test_page_items_retries_with_fresh_snapshot`).
3. Titles with `/`, `:` or trailing dots → PDF filename is sanitised and the import poll looks for the sanitised name (Task 5 test `test_import_name_is_sanitised`).
4. A page edited after it was transcribed → `get_transcript`/`page_overview` mark it stale rather than serving it as current (Task 3 test `test_transcript_marked_stale_when_page_changes`).
5. Document names that differ only by punctuation/case (`Python.` vs `python`) or match several documents → resolved or rejected with the candidate list (Task 1 test `test_find_document_ambiguous_lists_candidates`).

---

### Task 1: Baseline, project metadata, test fixtures

Commit the prototype as the starting point and make the library layer testable without a real library.

**Files:**
- Create: `LICENSE` (MIT, "Copyright (c) 2026 gnmcp contributors"), `tests/conftest.py`, `tests/test_library.py`
- Modify: `pyproject.toml` (deps `mcp>=2.3,<3`, `markdown-it-py>=4`, `weasyprint>=66`, `pypdfium2>=4`; `license = "MIT"`; classifiers; `[project.urls]` left as placeholders), `src/gnmcp/library.py`

**Interfaces:**
- Produces: `library.state_dir() -> Path`; `library.page_content_version(snap: Path, page_id: str) -> str` (string of `coalesce(notes_updated_at, updated_at)` for the page); fixture `tests/conftest.py::fake_library(tmp_path) -> FakeLibrary` with `.add_document(name, kind="whiteboard", pages=1, updated_at=...) -> (doc_id, [page_ids])`, `.add_handwriting(page_id, raw)`, `.add_textbox(page_id, text)`, `.add_background(page_id, attachment_id, pdf_page, library_template: bool)`, `.root` (a Library dir with `Databases/projection.sqlite`, `fts.sqlite`, empty `notes_main.db/`, `Attachments/`). Schemas: only the columns `library.py` queries, copied from the real tables.

- [ ] **Step 1:** `git init` already done; create branch `feat/mcp-server` after committing the current tree on `main` as "Read prototype: snapshot, decode, regions, render".
- [ ] **Step 2: Write failing tests** in `tests/test_library.py`, using `monkeypatch.setenv("GOODNOTES_LIBRARY", lib.root)` and `GNMCP_CACHE`:
  - `test_documents_excludes_templates` (a row with `updated_at=0` is not listed; user doc is, with kind `whiteboard`)
  - `test_find_document_tolerates_case_and_trailing_dot` (`find_document(snap, "python")` finds `Python.`)
  - `test_find_document_ambiguous_lists_candidates` (two docs containing "design" → `LibraryError` whose message contains both names)
  - `test_handwriting_text_takes_best_candidates` (raw `"API┋APl✢ ┋ ✢design┋desgin"` → `"API design"`)
  - `test_background_imported_vs_template`
  - `test_snapshot_reused_until_source_changes` (second call returns without copying: touch nothing → same `.taken_at`; touch `projection.sqlite` → new)
  - `test_page_content_version_changes_with_notes_updated_at`
- [ ] **Step 3:** Run `uv run pytest tests/test_library.py -v` → failures for missing `page_content_version`/`state_dir` and fixture-driven ones.
- [ ] **Step 4:** Add `state_dir()` and `page_content_version()`; make `find_document` match names with `strip(" .").casefold()`; `GOODNOTES_LIBRARY`/`CACHE_DIR` read at call time (functions, not module constants) so tests can override them.
- [ ] **Step 5:** `uv run pytest -q` → all pass (incl. existing `test_regions.py`).
- [ ] **Step 6:** Commit "Add library tests, fixtures, MIT license, runtime deps".

### Task 2: Testable store and snapshot retry

**Files:**
- Modify: `src/gnmcp/store.py`, `src/gnmcp/reader.py`
- Create: `tests/test_store.py`, `tests/data/scan_sample.txt` (hex `ldb` output for 2 live items + 1 deleted, generated by a script from synthetic codec `Msg` records — not from the user's library)

**Interfaces:**
- Produces: `store.parse_scan(text: str) -> list[tuple[bytes, bytes]]`; `store.items_from_records(records: list[tuple[bytes, bytes]], include_deleted=False) -> list[Item]`; `reader.page_layout(...)` unchanged signature; on `StoreError` it calls `library.snapshot(refresh=True)` once and retries.

- [ ] **Step 1: Failing tests:** `test_parse_scan_reads_hex_pairs`, `test_items_skip_deleted_by_default`, `test_items_sorted_by_sequence`, `test_page_items_retries_with_fresh_snapshot` (monkeypatch `store.scan_group` to raise `StoreError` first call, return sample second; assert `snapshot` called with `refresh=True`).
- [ ] **Step 2:** Run → fail.
- [ ] **Step 3:** Split `scan_group` into subprocess call + `parse_scan`; move record grouping into `items_from_records`; add retry in `reader.page_layout`.
- [ ] **Step 4:** `uv run pytest -q` → pass; `uv run gnmcp regions Demo` still prints 2 regions (manual check on the dev machine).
- [ ] **Step 5:** Commit "Make store parsing testable; retry once on a stale snapshot".

### Task 3: Transcript cache and search

**Files:**
- Create: `src/gnmcp/transcripts.py`, `src/gnmcp/search.py`, `tests/test_transcripts.py`, `tests/test_search.py`

**Interfaces:**
- Produces:
  - `Transcript(document: str, page: int, page_id: str, content_version: str, markdown: str, saved_at: str)`
  - `TranscriptStore(root: Path)`: `.save(t: Transcript) -> None` (file `transcripts/<page_id>.md`, front matter in simple `key: value` lines between `---`), `.get(page_id) -> Transcript | None`, `.status(page_id, current_version) -> Literal["none", "fresh", "stale"]`, `.all() -> list[Transcript]`
  - `Hit(document: str, page: int, source: Literal["transcript", "typed", "handwriting"], snippet: str)`; `search(snap: Path, store: TranscriptStore, query: str, limit: int = 20) -> list[Hit]` — case-insensitive substring over transcripts, typed text and MyScript text of the user's documents; transcript hits first; snippet = ±80 chars around the first match.
- [ ] **Step 1: Failing tests:** `test_save_and_get_roundtrip`, `test_transcript_marked_stale_when_page_changes`, `test_markdown_with_front_matter_like_lines_survives` (body containing `---` lines), `test_search_prefers_transcripts`, `test_search_snippet_around_match`, `test_search_ignores_templates`.
- [ ] **Step 2:** Run → fail.
- [ ] **Step 3:** Implement both modules.
- [ ] **Step 4:** `uv run pytest -q` → pass.
- [ ] **Step 5:** Commit "Add transcript cache and search".

### Task 4: Imported-PDF pages in reads

**Files:**
- Create: `src/gnmcp/pdfpage.py`, `tests/test_pdfpage.py`, `tests/data/two_pages.pdf` (generated in the test via weasyprint or committed tiny PDF)
- Modify: `src/gnmcp/reader.py`, `src/gnmcp/render.py`

**Interfaces:**
- Produces: `pdfpage.render_png(path: Path, page: int, width_px: int) -> bytes`; `pdfpage.text(path: Path, page: int) -> str`; `render.items_svg(..., background: tuple[bytes, BBox] | None = None)` draws the PNG under everything; `reader.page_layout` treats an available imported-PDF page with no ink as one region covering the page size (`Background.size`); `PageLayout.pdf_text -> str` (empty when not imported/unavailable).
- [ ] **Step 1: Failing tests:** `test_pdf_text_page_two`, `test_render_png_width`, `test_layout_of_pdf_only_page_is_whole_page` (fake library + background + no ink), `test_unavailable_pdf_reported` (layout has `background.available is False`, no exception).
- [ ] **Step 2:** Run → fail.
- [ ] **Step 3:** Implement with `pypdfium2` (`PdfDocument(path)[page-1].render(scale=...)` → PIL-free PNG via `to_pil` is acceptable only if Pillow is already pulled in; otherwise use `bitmap.to_pil()` and add Pillow to deps — builder's call, note it in the commit).
- [ ] **Step 4:** `uv run pytest -q` → pass.
- [ ] **Step 5:** Commit "Read imported PDF pages with ink on top".

### Task 5: Publish: markdown → PDF, history, import

**Files:**
- Create: `src/gnmcp/publish/__init__.py`, `src/gnmcp/publish/pdf.py`, `src/gnmcp/publish/style.css`, `src/gnmcp/publish/history.py`, `src/gnmcp/publish/goodnotes_import.py`, `tests/test_publish_pdf.py`, `tests/test_history.py`, `tests/test_import.py`

**Interfaces:**
- Produces:
  - `pdf.markdown_to_pdf(markdown: str, title: str) -> bytes` — markdown-it-py `commonmark` + `table`, `html=True` (inline SVG allowed); A4; stylesheet loaded with `importlib.resources`.
  - `Source(document_id: str, document: str, page_id: str, content_version: str)`
  - `Version(title: str, number: int, created_at: str, markdown_path: Path, pdf_path: Path, sources: list[Source], goodnotes_name: str)`
  - `History(root: Path)`: `.key(title) -> str` (casefold, collapse whitespace, strip punctuation at ends), `.add(title, markdown, pdf: bytes, sources) -> Version`, `.latest(title) -> Version | None`, `.get(title, number) -> Version`, `.titles() -> list[tuple[str, int]]` (display title, latest number). Storage: `published/<slug>/<n>.md`, `<n>.pdf`, `index.json`.
  - `goodnotes_import.notebook_name(title: str, when: datetime) -> str` → `"<title> — YYYY-MM-DD HH.MM"` with `/ \ :` and trailing dots removed.
  - `goodnotes_import.import_pdf(pdf_path: Path, name: str, timeout_s: float = 90) -> ImportResult(imported: bool, document_id: str | None, outbox_path: Path | None)` — copies PDF to `<state>/outbox/<name>.pdf`, runs `open -a Goodnotes`, polls `library.snapshot(refresh=True)` every 3 s for a new document named `name`; on success deletes the outbox copy.
- [ ] **Step 1: Failing tests:** `test_pdf_has_title_and_table` (extract text with `pdfpage.text`), `test_inline_svg_renders` (no exception, PDF non-empty), `test_history_versions_increment`, `test_history_title_variants_share_history` (`"System Design Notes"` and `"system design notes "`), `test_import_name_is_sanitised`, `test_import_reports_outbox_when_not_found` (monkeypatch `subprocess.run` and `library.documents` → never appears; `timeout_s=0.1`), `test_import_success_cleans_outbox`.
- [ ] **Step 2:** Run → fail.
- [ ] **Step 3:** Implement; style: readable serif-free body 11pt, code blocks monospace with light background, tables bordered, page numbers in footer.
- [ ] **Step 4:** `uv run pytest -q` → pass. Manual: publish a 2-line test once on the dev machine and check page count in Goodnotes (the earlier import showed 3 page rows for 1 page — record the finding in `docs/storage-format.md` in Task 7).
- [ ] **Step 5:** Commit "Add publishing: markdown to PDF, version history, Goodnotes import".

### Task 6: MCP server

**Files:**
- Create: `src/gnmcp/server.py`, `tests/test_server.py`
- Modify: `src/gnmcp/cli.py` (add `serve`)

**Interfaces:**
- Consumes: everything above.
- Produces: `server.build_server() -> MCPServer` named `"gnmcp"`, and tools:
  - `list_documents() -> str` (markdown table: name, kind, pages, updated, transcripts fresh/stale/none)
  - `page_overview(document: str, page: int = 1) -> list[TextContent | ImageContent]` — region table (id, size, item kinds, typed text truncated to 200 chars), PDF text if any, transcript status, then the overview PNG
  - `read_region(document: str, page: int, region: int) -> list[TextContent | ImageContent]` — exact typed text, then crop PNG
  - `search_notes(query: str) -> str`
  - `get_transcript(document: str, page: int = 1) -> str` (includes "stale" notice when stale)
  - `save_transcript(document: str, page: int, markdown: str) -> str`
  - `list_published() -> str`; `get_published(title: str, version: int | None = None) -> str` (markdown plus which source pages changed since that version)
  - `publish_notebook(title: str, markdown: str, sources: list[str] | None = None) -> str` (sources = document names; all their pages recorded)
  - prompt `improve_notes(document: str) -> str` — the workflow from the spec, in plain steps.
  - In-memory cache of `PageLayout` keyed by `(page_id, snapshot .taken_at)`, max 8 entries.
  - All `LibraryError`/`StoreError`/`RenderError` are raised as `ToolError` with the original message.
- [ ] **Step 1: Failing tests** (use `async with Client(build_server()) as client` and the fake library; ink-dependent tools monkeypatch `store.scan_group` to return the Task 2 sample):
  - `test_tool_list` (exact set of 9 tool names + 1 prompt)
  - `test_list_documents_markdown`
  - `test_page_overview_returns_png_within_limit` (decode PNG header, long edge ≤ 1568)
  - `test_read_region_includes_typed_text`
  - `test_save_then_get_transcript`
  - `test_publish_notebook_records_sources` (monkeypatch `import_pdf`)
  - `test_get_published_lists_changed_sources` (bump `notes_updated_at` after publishing)
  - `test_tools_report_missing_full_disk_access` (`GOODNOTES_LIBRARY` pointing at a dir whose `Databases` raises `PermissionError` via monkeypatch → error text mentions "Full Disk Access")
- [ ] **Step 2:** Run → fail.
- [ ] **Step 3:** Implement `server.py`; `cli.py` gains `gnmcp serve` (calls `build_server().run()`, stdio). Nothing may print to stdout in `serve` mode.
- [ ] **Step 4:** `uv run pytest -q` → pass. Manual: `uv run gnmcp serve` starts and waits on stdin.
- [ ] **Step 5:** Commit "Add MCP server".

### Task 7: Doctor, docs, CI, cleanup for release

**Files:**
- Create: `src/gnmcp/doctor.py`, `tests/test_doctor.py`, `README.md`, `docs/storage-format.md`, `CONTRIBUTING.md`, `.github/workflows/ci.yml`
- Modify: `src/gnmcp/cli.py` (add `doctor`), `.gitignore`

**Interfaces:**
- Produces: `doctor.checks() -> list[Check(name: str, ok: bool, detail: str)]` covering: macOS, Goodnotes.app present, library readable (Full Disk Access), `rocksdb_ldb` ≥ 11, `resvg`, WeasyPrint/pango importable, state dir writable. `gnmcp doctor` prints one line per check and exits 1 if any fail.
- [ ] **Step 1: Failing tests:** `test_doctor_flags_missing_ldb` (PATH without it), `test_doctor_all_ok_with_fakes`.
- [ ] **Step 2:** Run → fail. **Step 3:** Implement. **Step 4:** pass.
- [ ] **Step 5:** README sections: what it does (one paragraph), requirements, install (`brew install rocksdb resvg pango`, `uv tool install` from git / PyPI later), Claude Desktop config snippet using `gnmcp serve`, granting Full Disk Access to Claude, tools list, privacy (read-only, local, never writes to the library), limitations, "not affiliated with Goodnotes", license and codec credit.
- [ ] **Step 6:** `docs/storage-format.md`: the verified storage facts from the spec plus the import findings. `CONTRIBUTING.md`: dev setup, `uv run pytest`, never commit library data.
- [ ] **Step 7:** CI: `ubuntu-latest`, `uv sync`, `apt-get install libpango-1.0-0 libpangoft2-1.0-0`, `uv run pytest -q`. Tests needing `ldb`/`resvg` binaries skip when absent (`pytest.mark.skipif(shutil.which(...) is None)`).
- [ ] **Step 8:** Cleanup pass over all of `src/gnmcp` (excluding `_vendor`): remove leftover prototype comments, dead code, unused imports (`ruff check` with default rules, add ruff to dev deps, exclude `_vendor`); make sure no absolute user paths remain (`grep -rn "/Users/" src tests docs README.md` → nothing).
- [ ] **Step 9:** `uv run pytest -q && uv run ruff check` → clean; `uv run gnmcp doctor` → all OK on the dev machine.
- [ ] **Step 10:** Commit "Add doctor, docs and CI".

### Task 8: End-to-end check in Claude Desktop

- [ ] **Step 1:** Add the server to `~/Library/Application Support/Claude/claude_desktop_config.json` (after showing the user the exact entry and getting a yes), restart Claude Desktop.
- [ ] **Step 2:** With the user: list documents, open SYSTEM DESIGN overview, read one region, publish a short improved section, confirm it appears in Goodnotes and on the iPad.
- [ ] **Step 3:** Fix anything found (each fix gets a test where possible), commit.
