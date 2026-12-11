# gnmcp

An MCP server that lets Claude read your Goodnotes notebooks and whiteboards on
macOS, and publish improved versions of your notes back to Goodnotes as new
notebooks. Your original notes are never modified.

It reads handwriting the way a person would: each page is split into regions
and Claude looks at them as images. Typed text boxes are read exactly, and
imported PDFs are read along with any ink on top of them. Clean transcripts
are cached locally, so a page is only read again after it changes.

Publishing turns markdown (tables, code blocks and inline SVG diagrams are
supported) into a PDF and imports it into Goodnotes, where it syncs to your
other devices like any other notebook. Each publish of the same title is kept
as a new version, and the next round of improvements only needs to look at the
source pages that changed since then.

gnmcp is not affiliated with or endorsed by Goodnotes.

## Requirements

- macOS with Goodnotes for Mac (Goodnotes 6), signed in to the same library as
  your other devices
- Python 3.11 or newer and [uv](https://docs.astral.sh/uv/)
- Homebrew packages: `brew install rocksdb resvg pango 1jehuang/mmdr/mmdr`
  (`mmdr` draws Mermaid diagrams offline; it comes from its author's tap)

## Install

```sh
uv tool install git+https://github.com/OWNER/gnmcp
gnmcp doctor
```

`gnmcp doctor` checks each requirement and says what to fix. Tools are looked
up on `PATH` and in Homebrew's folders (Apple silicon and Intel); set
`GNMCP_LDB` to use a specific `ldb` binary.

### Claude Desktop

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

If a tool still reports that macOS is blocking access, the permission was
given to a different program than the one that runs gnmcp.

## Tools

| Tool | What it does |
|---|---|
| `list_documents` | Notebooks and whiteboards, newest first, with transcript status |
| `page_overview` | A page with numbered regions, plus a table of what each contains |
| `read_region` | One region at full resolution, with the exact text of typed text boxes |
| `search_notes` | Search transcripts, typed text and Goodnotes' handwriting recognition |
| `get_transcript` / `save_transcript` | The cached markdown transcript of a page |
| `preview_notebook` | Render pages of a notebook as images without publishing, to check the layout |
| `publish_notebook` | Render markdown to PDF and import it as a new notebook |
| `list_published` / `get_published` | Published versions, and which source pages changed since |

The `improve_notes` prompt runs the whole loop: read a document (reusing
transcripts and earlier versions), write improved notes, and publish them after
you approve.

## Privacy and safety

- gnmcp only reads the library. Its databases are read from a copy taken into
  `~/Library/Caches/gnmcp`; images and PDFs are opened read-only in place. It
  never writes to Goodnotes' files.
- The only change it makes to your library is importing a published PDF, which
  it does by asking the Goodnotes app to open it.
- Nothing is sent over the network by gnmcp. Your notes reach Claude only as the
  results of the tools above.
- Transcripts and published versions are stored in
  `~/Library/Application Support/gnmcp`.

## Limitations

- macOS only; it reads Goodnotes for Mac's local library.
- Notes written on a published notebook are not read back yet. Keep writing on
  your original notebooks and publish again.
- The storage format is undocumented and may change with Goodnotes updates.
  See [docs/storage-format.md](docs/storage-format.md) for what gnmcp relies on.

## Development

See [CONTRIBUTING.md](CONTRIBUTING.md).

## License

MIT. Includes [goodnotes-codec](https://github.com/Taylor-Nilsen/goodnotes-codec)
by Taylor Nilsen (MIT), vendored unmodified in `src/gnmcp/_vendor/goodnotes`.
