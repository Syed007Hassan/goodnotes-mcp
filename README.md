# gnmcp

An MCP server that lets Claude read your Goodnotes notebooks and whiteboards on
macOS, and publish improved versions of your notes back to Goodnotes as new
notebooks. Your original notes are never modified.

![How gnmcp fits between Claude Desktop and Goodnotes](docs/images/architecture.png)

gnmcp is not affiliated with or endorsed by Goodnotes.

## What you can ask Claude

Once gnmcp is connected to Claude Desktop:

- "List my Goodnotes notebooks."
- "Read my *System Design* whiteboard and summarise what's on it."
- "Search my notes for *consistent hashing*."
- "Turn my *AI Engineering* notes into a revision notebook with block diagrams,
  and publish it to Goodnotes."
- "I've added notes to the board since the last version. Update the notebook."

The `improve_notes` prompt (in Claude Desktop's prompt menu) runs the whole
loop for one document: read it, write improved notes, preview them, and publish
after you approve.

## How it works

### Reading

![Reading a notebook](docs/images/reading-flow.png)

Goodnotes stores handwriting as ink strokes, not text, so gnmcp reads it the
way a person would. Each page is split into regions (clusters of nearby ink,
text and images), and Claude looks at them as images: first the whole page
with numbered regions, then single regions at full resolution.

- Typed text boxes are read exactly from the library, not from images.
- Imported PDF pages are rendered with any ink written on top of them, and
  their text is included.
- Clean transcripts are cached locally, tagged with the page's version. A page
  is only read again after it changes.

### Publishing

![Publishing improved notes](docs/images/publishing-flow.png)

Claude writes the improved notes as markdown. gnmcp renders it to a PDF and
asks the Goodnotes app to import it, so it becomes a new notebook that syncs to
your iPad and iPhone like any other. You can write on it, but its content is a
printed page rather than editable Goodnotes text.

Every publish under the same title is kept as a numbered version, along with
the source pages it was made from. For the next version, `get_published`
reports which source pages were edited, added or removed, so only those need
to be read again.

### Visual notes

Besides headings, lists, tables and code blocks, the markdown supports
diagrams, callouts and side-by-side cards. This page in a published notebook:

![A published page with a diagram, a callout and two cards](docs/images/visual-notes-example.png)

is written as:

````markdown
# Example

```mermaid
flowchart LR
  Q[Question] --> R[Retriever] --> L[LLM] --> A[Answer]
  R <--> V[(Vector DB)]
```

::: sayit
RAG fetches relevant documents at question time and puts them in the prompt.
:::

:::: cards
::: card RAG
Fresh, citable facts.
:::
::: card Fine-tuning
Style and format; knowledge goes stale.
:::
::::
````

- Mermaid diagrams (flowcharts, sequence diagrams, mind maps, timelines and
  more) are drawn offline by [mmdr](https://github.com/1jehuang/mermaid-rs-renderer).
- Callouts: `tip`, `note`, `warning`, `takeaway` and `sayit` ("Say it in 30
  seconds"). A title after the name replaces the default one.
- Layouts: `cards` holding `card` blocks, or `columns` holding `column` blocks.
  The outer fence needs one more colon than the inner ones.
- Inline HTML and SVG also work.

Claude is given this guide in the tool description, and checks its work with
`preview_notebook` before publishing.

## Requirements

- macOS with Goodnotes for Mac (Goodnotes 6), signed in to the same library as
  your other devices
- Python 3.11 or newer and [uv](https://docs.astral.sh/uv/)
- Homebrew packages:

  ```sh
  brew install rocksdb resvg pango 1jehuang/mmdr/mmdr
  ```

  | Package | Used for |
  |---|---|
  | `rocksdb` | its `ldb` tool reads the ink database |
  | `resvg` | renders page regions to images |
  | `pango` | text layout for PDF output (WeasyPrint) |
  | `mmdr` | Mermaid diagrams, from its author's tap |

## Install

```sh
uv tool install git+https://github.com/Syed007Hassan/goodnotes-mcp
gnmcp doctor
```

`gnmcp doctor` checks each requirement and says what to fix:

```text
ok    macOS: ok
ok    Goodnotes app: /Applications/Goodnotes.app
ok    Goodnotes library: ~/Library/Containers/com.goodnotesapp.x/Data/Library/Databases
ok    RocksDB ldb: ldb from RocksDB 11.14.0
ok    resvg: /opt/homebrew/bin/resvg 0.51.0
ok    Mermaid diagrams: /opt/homebrew/bin/mmdr mmdr 0.2.2
ok    PDF rendering: WeasyPrint and Pango work
ok    State folder: ~/Library/Application Support/gnmcp
```

### Connect to Claude Desktop

Add the server to `~/Library/Application Support/Claude/claude_desktop_config.json`,
using the full path printed by `which gnmcp`:

```json
{
  "mcpServers": {
    "gnmcp": {
      "command": "/Users/you/.local/bin/gnmcp",
      "args": ["serve"]
    }
  }
}
```

### Allow access to the Goodnotes library

Goodnotes keeps its library inside a protected app container, so macOS has to
allow access. Claude Desktop starts MCP servers as separate processes that
don't inherit its own permissions, so the access has to go to the program named
in `command` above:

1. Open System Settings > Privacy & Security > Full Disk Access and click +.
2. Press Command-Shift-G, paste the path of the program to allow, press Enter
   and click Open:
   - if `command` is a binary such as `uv`, that binary;
   - if `command` is the `gnmcp` script, the Python that runs it:
     `python3 -c "import os; print(os.path.realpath('$(head -1 $(which gnmcp) | cut -c3-)'))"`
     prints its path.
3. Quit Claude Desktop with Command-Q and open it again.

## Tools

| Tool | What it does |
|---|---|
| `list_documents` | Notebooks and whiteboards, newest first, with transcript status |
| `page_overview` | A page with numbered regions, plus a table of what each contains |
| `read_region` | One region at full resolution, with the exact text of typed text boxes |
| `search_notes` | Search transcripts, typed text and Goodnotes' handwriting recognition |
| `get_transcript` / `save_transcript` | The cached markdown transcript of a page |
| `preview_notebook` | Render pages of a notebook as images without publishing |
| `publish_notebook` | Render markdown to PDF and import it as a new notebook |
| `list_published` / `get_published` | Published versions, and which source pages changed since |

## Command line

```sh
gnmcp doctor                          # check the setup
gnmcp docs                            # list documents
gnmcp regions "Physics" --page 2      # render a page's regions to images
gnmcp --refresh docs                  # re-copy the databases first
```

## Configuration

All optional.

| Variable | Default | Meaning |
|---|---|---|
| `GOODNOTES_LIBRARY` | `~/Library/Containers/com.goodnotesapp.x/Data/Library` | Goodnotes library to read |
| `GNMCP_CACHE` | `~/Library/Caches/gnmcp` | Snapshot copies of the databases |
| `GNMCP_STATE` | `~/Library/Application Support/gnmcp` | Transcripts and published versions |
| `GNMCP_LDB` | found on `PATH` or in Homebrew | A specific `ldb` binary |

## Privacy and safety

- gnmcp only reads the library. Its databases are read from a copy taken into
  the cache folder; images and PDFs are opened read-only in place. It never
  writes to Goodnotes' files.
- The only change it makes to your library is importing a published PDF, which
  it does by asking the Goodnotes app to open it.
- Nothing is sent over the network by gnmcp, and PDF rendering cannot fetch
  remote resources. Your notes reach Claude only as the results of the tools
  above.

## Troubleshooting

| Symptom | Fix |
|---|---|
| "macOS is blocking access" | Full Disk Access was given to a different program than the one in `command`. See [Allow access](#allow-access-to-the-goodnotes-library). |
| The server doesn't appear in Claude Desktop | Check `~/Library/Logs/Claude/mcp-server-gnmcp.log`, and that `command` is a full path. |
| A page looks out of date | Goodnotes may not have saved yet. Ask again in a few seconds; gnmcp re-copies the databases when they change. |
| "Mermaid diagrams need mmdr" | `brew install 1jehuang/mmdr/mmdr` |
| PDF rendering fails | `brew install pango`, then `gnmcp doctor`. |

## Limitations

- macOS only; it reads Goodnotes for Mac's local library.
- Published notebooks are PDFs: you can write on them, but their text and
  diagrams aren't editable Goodnotes elements.
- Notes written on a published notebook are not read back yet. Keep writing on
  your original notebooks and publish again.
- The storage format is undocumented and may change with Goodnotes updates.
  See [docs/storage-format.md](docs/storage-format.md) for what gnmcp relies on.

## Development

See [CONTRIBUTING.md](CONTRIBUTING.md).

## License

MIT. Includes [goodnotes-codec](https://github.com/Taylor-Nilsen/goodnotes-codec)
by Taylor Nilsen (MIT), vendored unmodified in `src/gnmcp/_vendor/goodnotes`.
