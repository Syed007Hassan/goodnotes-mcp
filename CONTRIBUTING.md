# Contributing

## Setup

```sh
brew install rocksdb resvg pango
uv sync
uv run pytest
uv run ruff check
```

Tests build a small fake library in a temporary folder and never read your
real Goodnotes library. Tests that need `resvg` or Pango are skipped when they
aren't installed.

To try the reader on your own library:

```sh
uv run gnmcp docs
uv run gnmcp regions "Document name" --page 1 --out out/
```

`out/` is git-ignored. Don't commit anything rendered from a real library, and
don't add real notes as test fixtures; build synthetic ones as `tests/conftest.py`
does.

## Layout

| Module | Role |
|---|---|
| `library.py` | Snapshot of the databases; documents, pages, backgrounds, text |
| `store.py` | Page items from RocksDB via `ldb` |
| `geometry.py`, `regions.py` | Item bounding boxes; splitting a page into regions |
| `render.py`, `pdfpage.py` | SVG and PNG rendering; imported PDF pages |
| `reader.py` | Page layout and crops, shared by the CLI and the server |
| `transcripts.py`, `search.py` | Transcript cache and search |
| `publish/` | Markdown to PDF, version history, import into Goodnotes |
| `server.py`, `cli.py`, `doctor.py` | MCP server, command line, setup checks |

`src/gnmcp/_vendor/goodnotes` is a vendored copy of goodnotes-codec. Keep it
unmodified; fix problems upstream and update the copy.

## Changes to the storage format

If a Goodnotes update breaks reading, start with `docs/storage-format.md` and
update it along with the fix.
