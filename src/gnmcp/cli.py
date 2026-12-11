"""Command line: run the MCP server, or try the reader on any document.

  gnmcp serve                        run the MCP server over stdio (for Claude Desktop)
  gnmcp doctor                       check that everything gnmcp needs is installed
  gnmcp docs                         list your notebooks and whiteboards
  gnmcp regions "Meeting notes"      overview + one PNG per region, every page
  gnmcp regions Physics --page 3     a single page
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
import time
from datetime import datetime
from pathlib import Path

from . import library, reader


def _slug(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "-", s).strip("-").lower() or "untitled"


def cmd_docs(args) -> None:
    snap = library.snapshot(args.refresh)
    for d in library.documents(snap):
        when = datetime.fromtimestamp(d.updated_at).strftime("%Y-%m-%d %H:%M")
        print(f"{d.name:<34} {d.kind:<11} {d.page_count:>3} page(s)  updated {when}")


def cmd_regions(args) -> None:
    snap = library.snapshot(args.refresh)
    doc = library.find_document(snap, args.document)
    pages = library.pages(snap, doc.id)
    if args.page:
        pages = [p for p in pages if p.index == args.page]
        if not pages:
            sys.exit(f"{doc.name} has pages 1..{doc.page_count}")
    root = Path(args.out) / _slug(doc.name)
    print(f"{doc.name} ({doc.kind}, {doc.page_count} page(s)) -> {root}")

    for page in pages:
        t0 = time.time()
        pl = reader.page_layout(snap, page, gap=args.gap, max_size=args.max)
        pdir = root / f"p{page.index:03d}"
        bg = pl.background
        pdf_note = ""
        if bg and bg.imported:
            missing = "" if bg.available else ", not downloaded yet: open the notebook in Goodnotes once"
            pdf_note = f" [imported PDF page {bg.pdf_page}{missing}]"
        if not pl.regions:
            print(f"  page {page.index}: no ink{pdf_note}")
            continue
        if (pdir / "regions").exists():
            shutil.rmtree(pdir / "regions")
        reader.render_overview(pl, pdir / "overview.png")
        meta = []
        for r in pl.regions:
            png = reader.render_region(pl, r, pdir / "regions" / f"r{r.id:02d}.png")
            w, h = r.bbox[2] - r.bbox[0], r.bbox[3] - r.bbox[1]
            meta.append({"id": r.id, "bbox": [round(v) for v in r.bbox], "size_pt": [round(w), round(h)],
                         "items": pl.region_kinds(r), "typed_text": pl.region_text(r),
                         "png": str(png.relative_to(pdir))})
        (pdir / "regions.json").write_text(json.dumps({
            "document": doc.name, "page": page.index, "page_id": page.id,
            "items": dict(pl.kinds), "undrawable": dict(pl.undrawable),
            "structural_strokes": pl.structural,
            "background": None if not bg else {"attachment": bg.attachment_id, "pdf_page": bg.pdf_page,
                                               "imported_pdf": bg.imported, "available": bg.available},
            "regions": meta}, indent=1))
        hw = library.handwriting_text(snap, page.id)
        if hw:
            (pdir / "handwriting.txt").write_text(hw)
        undrawable = f", undrawable {dict(pl.undrawable)}" if pl.undrawable else ""
        print(f"  page {page.index}: {sum(pl.kinds.values())} items -> {len(pl.regions)} regions "
              f"({time.time() - t0:.1f}s, {pl.structural} structural strokes{undrawable}){pdf_note}")


def cmd_serve(args) -> None:
    from .server import build_server

    build_server().run("stdio")


def cmd_doctor(args) -> None:
    from . import doctor

    results = doctor.checks()
    print(doctor.format_checks(results))
    if not all(c.ok for c in results):
        sys.exit(1)


def main(argv=None) -> None:
    p = argparse.ArgumentParser(prog="gnmcp")
    p.add_argument("--refresh", action="store_true", help="re-copy the Goodnotes databases")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("serve", help="run the MCP server over stdio").set_defaults(fn=cmd_serve)
    sub.add_parser("doctor", help="check the setup").set_defaults(fn=cmd_doctor)
    sub.add_parser("docs", help="list documents").set_defaults(fn=cmd_docs)
    r = sub.add_parser("regions", help="split pages into regions and render them")
    r.add_argument("document", help="name (or part of it) or id")
    r.add_argument("--page", type=int, help="1-based page number (default: all)")
    r.add_argument("--out", default="out")
    r.add_argument("--gap", type=float, default=reader.DEFAULT_GAP, help="points between separate regions")
    r.add_argument("--max", type=float, default=reader.DEFAULT_MAX, help="max region width/height in points")
    r.set_defaults(fn=cmd_regions)
    args = p.parse_args(argv)
    try:
        args.fn(args)
    except (library.LibraryError, RuntimeError) as e:
        sys.exit(f"error: {e}")


if __name__ == "__main__":
    main()
