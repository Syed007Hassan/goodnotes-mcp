# gnmcp: local Goodnotes MCP server — design

Date: 2026-12-11 · Status: draft for approval

## Intent

Let Claude Desktop (and other MCP hosts) work with a person's existing Goodnotes
library on their Mac: read their notebooks and whiteboards — mostly handwriting —
and publish improved, neatly formatted versions back into Goodnotes, where they
sync to iPad. The first user keeps interview-prep notes (system design, software
engineering, AI engineering) as large handwritten whiteboards and wants Claude to
keep refining them over months. The project will be open-sourced, so it must work
for other people's libraries, not just this one.

The official Goodnotes MCP can only create standalone documents; it cannot read
or list an existing library. That gap is the reason this exists.

## Goals

- Read any of the user's documents (whiteboards, paged notebooks, imported-PDF
  notebooks) accurately enough for Claude to understand and restate them.
- Publish an improved version as a **new** Goodnotes notebook; keep a version
  history so the next improvement starts from the latest version.
- Installable by others: one package, clear system requirements, a `doctor`
  check, a Claude Desktop config snippet.

## Non-goals (v1)

- Editing existing documents in place, adding pages to them, or deleting
  anything from the Goodnotes library.
- Editable typed text inside the published notebook (option B, native
  `.goodnotes` export, may come later).
- Mermaid diagrams (needs Node). Claude can embed inline SVG instead.
- Windows/iPad-only setups. macOS + Goodnotes for Mac is required (the library
  must be on the machine).
- Our own OCR model.

## Anti-goals (failure even if it "works")

- Any write to Goodnotes' databases or container. Originals must be untouchable.
- Sending notes to any network service. Everything stays local; no telemetry.
- Silently stale reads: if a page changed since it was transcribed, say so.

## Constraints and facts (verified on a real library)

- Library: `~/Library/Containers/com.goodnotesapp.x/Data/Library/`; needs Full
  Disk Access for the host app (Claude Desktop).
- `Databases/projection.sqlite`: documents/pages/templates. User documents are
  rows with `updated_at > 0` (built-in templates are 0). `document_type` 4 =
  whiteboard, 0 = notebook.
- `Databases/notes_main.db`: RocksDB (table format 7 → needs RocksDB ≥ 11's
  `ldb` tool; Python bindings too old). Page items live under key prefix
  `<page_id + 1>.normal.<item>.{descriptor,item}`, decoded by the vendored MIT
  `goodnotes-codec`.
- `Databases/fts.sqlite`: Goodnotes' MyScript handwriting recognition per page
  (noisy, column order mixed) and typed text-box text.
- Imported-PDF pages: template with an attachment and no
  `template_library_document_id`; PDFs download lazily from iCloud.
- Existing read pipeline (`src/gnmcp/`): snapshot → decode → regions (cluster,
  merge, XY-cut ≤1500pt, structural strokes ignored) → crops via `resvg`.
  Verified on 7 documents; ~5 s for a 14k-item whiteboard.

## Approaches considered (for publishing)

- **A. Markdown → PDF → import into Goodnotes (chosen).** Best-looking output
  (headings, code, tables, inline SVG), and PDF import is an official Goodnotes
  feature, so it's robust for other users. Text isn't editable in Goodnotes;
  changes go through Claude as a new version.
- **B. Native `.goodnotes` file with typed text boxes.** Editable text, but
  limited formatting and depends on an unofficial format whose import hasn't
  been tested. Deferred.
- **C. Write into the live library.** Rejected: undocumented sync event log,
  risk of corruption/iCloud conflicts — violates the anti-goals.

The user chose A, and chose "new notebook, original untouched" for updates.

## Design

### Reading model

Handwriting is read by Claude itself from region crops (vision); typed text is
returned exactly from the data; MyScript text is used only for search. A page
is read as: overview (numbered regions) → crops → Claude writes a clean markdown
transcript → saved to a cache keyed by the page's content version, so later
sessions reuse it instead of re-reading crops.

### MCP tools

Read:
- `list_documents()` → name, id, kind, pages, updated, transcript status.
- `page_overview(document, page=1)` → overview image + region table (id, size,
  item kinds, exact typed text) + whether a cached transcript exists / is stale.
- `read_region(document, page, region)` → crop image + exact typed text in it.
  Optional `regions=[...]` batching is the builder's call.
- `search_notes(query)` → page-level hits over cached transcripts, typed text
  and MyScript text, with snippets and which source matched.
- `get_transcript(document, page)` / `save_transcript(document, page, markdown)`.

Write:
- `publish_notebook(title, markdown, sources=[document,...])` → renders PDF,
  imports into Goodnotes as "<title> — <YYYY-MM-DD HH:MM>" (exact naming is the
  builder's call), stores the markdown + PDF as a new version of that title, and
  records which source documents/pages (with their content versions) it was
  built from. *(Builder call: sources are recorded so a later run can tell what
  changed in the originals since the last publish; titles are matched
  case/whitespace-insensitively and `list_published` is shown to Claude before
  publishing, so a history doesn't split by accident.)*
- `list_published()` → titles with versions; `get_published(title, version=latest)`
  → the markdown, so improvements start from the latest version.

Prompt: `improve_notes(document)` — the workflow: check for an existing
published version of this document (start from its markdown if present, and
re-read only pages whose content changed since it) → overview → read regions →
transcribe → draft improved markdown (keeping the user's content, fixing
errors, filling gaps, flagging anything uncertain) → publish.

Tool results never include absolute paths of the user's home beyond what's
needed; errors are actionable (e.g. "grant Full Disk Access to Claude").

### Import into Goodnotes

`open -a Goodnotes <file.pdf>`. Verified 2026-12-11: Goodnotes imports the PDF
straight into the library with no dialog, named after the file, within ~1 min.
(The test produced 3 page rows for a 1-page PDF; to be checked in the app.) The
publish tool confirms the import by polling a fresh snapshot for the new
document; if it doesn't appear in time, it says so and leaves the PDF in an
outbox folder for the user to drag in.

### Local state

`~/Library/Application Support/gnmcp/` (overridable by env var):
- `transcripts/<page_id>.md` with front matter: document, page, content version.
- `published/<title-slug>/<n>.md` and `<n>.pdf`, plus `index.json`.
Snapshot cache stays in `~/Library/Caches/gnmcp/`.

Content version for staleness: page `updated_at`/`notes_updated_at` from
`projection.sqlite` (builder verifies which field changes on ink edits).

### Imported-PDF pages (reading)

*(Builder call.)* Pages whose content is an imported PDF are read with the PDF
page drawn underneath the ink: the PDF page is rasterized with `pypdfium2`
(pip wheels, no system dependency) into overview and crops, and its text layer
is extracted for `read_region`/`search_notes`. If the PDF isn't downloaded yet,
tools say so and tell the user to open the notebook in Goodnotes once. Paper
templates (ruled/grid) are not drawn.

### PDF rendering

markdown-it-py (CommonMark + tables) → HTML with a bundled stylesheet (clean
print style, code blocks, tables, A4/Letter builder's call) → WeasyPrint
(needs Homebrew `pango`). Inline SVG allowed in markdown.

### Packaging and open-source structure

- `pyproject.toml` package (name: see open question), `src/` layout, Python ≥ 3.11,
  deps: `mcp` (2.x, `MCPServer`), `markdown-it-py`, `weasyprint`, `pypdfium2`.
- CLI: `gnmcp serve` (stdio), `gnmcp doctor` (checks Full Disk Access, `ldb`,
  `resvg`, `pango`, Goodnotes installed), existing `docs`/`regions` commands.
- System deps via Homebrew: `rocksdb`, `resvg`, `pango`; documented in README.
- Docs: README (what, install, Claude Desktop config, privacy, disclaimer: not
  affiliated with Goodnotes), `docs/storage-format.md` (the findings above),
  CONTRIBUTING, LICENSE (MIT, compatible with the vendored codec).
- Tests must not need a real library: synthetic fixtures for regions, store
  parsing (sample ldb output), transcript cache, publish (rendering + version
  index, import mocked). CI on GitHub Actions runs the pure-Python tests.
- No user data in the repo; `out/` git-ignored.

## Left to the builder

Exact tool argument names, image sizes, transcript front-matter format, PDF
page size and stylesheet, publish naming, module layout beyond the above,
whether `read_region` batches.

## Decisions from the user

- Name: `gnmcp`. License: MIT.
- The user keeps writing on the original documents; published notebooks are
  clean output, not written on. Each improvement starts from the latest
  published markdown plus whatever changed in the source pages since then.
  Reading ink on published notebooks is a later add-on.
- Code and docs should read as a maintained open-source project: plain
  language, no filler comments or marketing tone.
