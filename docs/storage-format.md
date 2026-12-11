# Goodnotes for Mac storage, as gnmcp reads it

Observed on Goodnotes 6 for macOS (December 2026). None of this is documented
by Goodnotes; treat it as a description of what works today.

Root: `~/Library/Containers/com.goodnotesapp.x/Data/Library/`. Reading it needs
Full Disk Access for the process doing the reading (for Claude Desktop, the
Claude app).

gnmcp copies the databases below into `~/Library/Caches/gnmcp/snapshots/` and
reads only the copy. SQLite files are copied with their `-wal` and `-shm` files.
Each snapshot is a new folder stamped with the newest source modification time
seen before copying; it is reused until Goodnotes writes again. Attachments
(images, PDFs) are opened read-only where they are, since they are never
modified in place.

## `Databases/projection.sqlite`

| Table | Used for |
|---|---|
| `documents` | `id`, `name`, `document_type` (0 notebook, 4 whiteboard), `updated_at` (ms since epoch), `deleted`. Built-in paper templates are also rows here, with `updated_at = 0`. |
| `pages` | `document_id`, `position` (sort key for page order), `template_id`, `notes_updated_at` (changes when the page's content changes), `deleted`. |
| `templates` | A page's background: `attachment_id`, `page_number` (1-based page within that attachment), `size_width`/`size_height` in points. An empty `template_library_document_id` means an imported PDF; otherwise it is Goodnotes paper (lines, grid). |
| `attachments` | `id` to `path`: the file name under `Attachments/`. Most attachments are stored under a name that differs from their id. |

## `Databases/notes_main.db`

A RocksDB database. Its table format (version 7) is newer than the Python
bindings support, so gnmcp runs RocksDB's `ldb` tool (`brew install rocksdb`,
RocksDB 11 or newer).

Items on a page are stored under keys

    <group>.<normal|deleted>.<item id>.<descriptor|item>

where `<group>` is the page id plus one, treating the UUID as a 128-bit integer.
`descriptor` holds the item's metadata and `item` its payload; both are
protobuf messages decoded by the vendored codec as `Item(meta, payload)`.

Item kinds: pen strokes (including recognised shapes), text boxes and shapes,
sticky notes, lines and arrows, images, and math.

## `Databases/fts.sqlite`

| Table | Content |
|---|---|
| `annotation_text_content` | Goodnotes' handwriting recognition per `page_id`. Words are separated by U+2722, alternative readings by U+250B with the best first. Column order on wide pages is often mixed. |
| `textbox_text_content` | Text of typed text boxes, as indexed for search. |

## `Attachments/`

Images, imported PDFs and paper templates, named by `attachments.path`.
Imported PDFs are downloaded from iCloud on demand, so a PDF may be missing
until its notebook has been opened on this Mac.

## Importing

`open -a Goodnotes file.pdf` imports the PDF as a new notebook named after the
file, without a dialog. In testing the notebook appeared in `projection.sqlite`
within 6 to 60 seconds.
