"""Page-level reading: items -> regions -> crops. Shared by the CLI and the MCP server."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from . import library, pdfpage, render, store
from .geometry import item_bbox
from .regions import BBox, Region, layout, union

# Tuned for handwriting: 40pt bridges the spacing between words and lines of
# one block but not the space between blocks. Regions up to 1500pt still get
# at least 1 px/pt in a 1568px crop, enough for writing ~20pt tall.
DEFAULT_GAP = 40.0
DEFAULT_MAX = 1500.0
# Ink longer than this is a divider, frame, arrow or long highlight, not
# writing. It's drawn in every crop it crosses but doesn't shape regions
# (otherwise it bridges unrelated blocks or becomes a region of its own).
STRUCTURAL_PT = 600.0
_PAD = 12.0
# Stand-in for an imported PDF page in `laid_out`; it has no item of its own.
PDF_PAGE = -1


def is_structural(item, bbox) -> bool:
    return (item.kind in ("stroke", "line")
            and max(bbox[2] - bbox[0], bbox[3] - bbox[1]) > STRUCTURAL_PT)


@dataclass
class PageLayout:
    page: library.PageRef
    items: list
    bboxes: list
    regions: list[Region]
    laid_out: list[int] = field(default_factory=list)  # item index per layout box
    kinds: Counter = field(default_factory=Counter)
    undrawable: Counter = field(default_factory=Counter)
    structural: int = 0
    background: library.Background | None = None
    pdf_text: str = ""
    files: dict[str, Path] = field(default_factory=dict)  # attachment id -> file

    def attachment(self, attachment_id: str) -> Path:
        return self.files.get(attachment_id, library.attachments_dir() / attachment_id)

    @property
    def pdf_box(self) -> BBox | None:
        """Page-space box of the imported PDF page, when its file is on disk."""
        bg = self.background
        if bg is None or not bg.imported or not bg.available or bg.size is None:
            return None
        return (0.0, 0.0, float(bg.size[0]), float(bg.size[1]))

    @property
    def extent(self):
        return union([r.bbox for r in self.regions]) if self.regions else None

    def region(self, region_id: int) -> Region:
        for r in self.regions:
            if r.id == region_id:
                return r
        raise KeyError(f"page {self.page.index} has regions 1..{len(self.regions)}")

    def region_text(self, region: Region) -> list[str]:
        """Exact text of typed text boxes and sticky notes in the region, in drawing order."""
        out = []
        for i in region.members:
            if self.laid_out[i] == PDF_PAGE:
                continue
            it = self.items[self.laid_out[i]]
            if it.kind in ("box", "sticky"):
                try:
                    rt = it.typed().text
                except (ValueError, IndexError, KeyError, AttributeError, TypeError):
                    continue
                if rt is not None and rt.text.strip():
                    out.append(rt.text)
        return out

    def region_kinds(self, region: Region) -> dict[str, int]:
        return dict(Counter("pdf_page" if self.laid_out[i] == PDF_PAGE else self.items[self.laid_out[i]].kind
                            for i in region.members))


def page_layout(snap: Path, page: library.PageRef, gap: float = DEFAULT_GAP,
                max_size: float = DEFAULT_MAX) -> PageLayout:
    try:
        items = store.page_items(snap, page.id)
    except store.StoreError:
        # Goodnotes may have compacted files while the snapshot was copied.
        items = store.page_items(library.snapshot(refresh=True), page.id)
    bboxes = [item_bbox(it) for it in items]
    kinds = Counter(it.kind for it in items)
    undrawable = Counter(it.kind for it, b in zip(items, bboxes, strict=True) if b is None)
    drawable = [i for i, b in enumerate(bboxes) if b is not None]
    laid_out = [i for i in drawable if not is_structural(items[i], bboxes[i])]
    pl = PageLayout(page, items, bboxes, [], laid_out, kinds, undrawable,
                    structural=len(drawable) - len(laid_out),
                    background=library.page_background(snap, page.id),
                    files=library.attachment_files(snap) if kinds["image"] or kinds["math"] else {})
    boxes = [bboxes[i] for i in laid_out]
    if pl.pdf_box is not None:
        # The PDF page joins the layout as one box, so ink on it shares its region.
        laid_out.append(PDF_PAGE)
        boxes.append(pl.pdf_box)
        pl.pdf_text = pdfpage.text(pl.background.path, pl.background.pdf_page)
    pl.regions = layout(boxes, gap=gap, max_w=max_size, max_h=max_size)
    return pl


def _padded(b, p=_PAD):
    return b[0] - p, b[1] - p, b[2] + p, b[3] + p


def _background(pl: PageLayout, view: BBox, size: tuple[str, int]) -> tuple[bytes, BBox] | None:
    box = pl.pdf_box
    if box is None:
        return None
    flag, px = size
    px_per_pt = px / ((view[2] - view[0]) if flag == "-w" else (view[3] - view[1]))
    png = pdfpage.render_png(pl.background.path, pl.background.pdf_page,
                             max(1, min(round(box[2] * px_per_pt), 6000)))
    return png, box


def render_region(pl: PageLayout, region: Region, out: Path) -> Path:
    view = _padded(region.bbox)
    size = render.size_args(view)
    svg = render.items_svg(pl.items, pl.bboxes, view, pl.attachment,
                           background=_background(pl, view, size))
    return render.svg_to_png(svg, out, size)


def render_overview(pl: PageLayout, out: Path, long_edge_px: int = render.MAX_EDGE_PX) -> Path:
    view = _padded(pl.extent, 40)
    size = render.size_args(view, max_scale=10, max_edge=long_edge_px)
    overlay = render.region_overlay(pl.regions, view)
    svg = render.items_svg(pl.items, pl.bboxes, view, pl.attachment, overlay,
                           background=_background(pl, view, size))
    return render.svg_to_png(svg, out, size)
