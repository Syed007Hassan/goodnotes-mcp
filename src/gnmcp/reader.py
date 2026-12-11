"""Page-level reading: items -> regions -> crops. Shared by the CLI and the MCP server."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from . import library, render, store
from .geometry import item_bbox
from .regions import Region, layout, union

# Defaults tuned for handwriting: ~40pt clears word/line spacing inside a
# block but not the space between blocks; 1500pt keeps crops at >=1 px/pt (fine for handwriting ~20pt+ tall).
DEFAULT_GAP = 40.0
DEFAULT_MAX = 1500.0
# Ink longer than this is a divider, frame, arrow or long highlight, not
# writing. It's drawn in every crop it crosses but doesn't shape regions
# (otherwise it bridges unrelated blocks or becomes a region of its own).
STRUCTURAL_PT = 600.0
_PAD = 12.0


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
        return dict(Counter(self.items[self.laid_out[i]].kind for i in region.members))


def page_layout(snap: Path, page: library.PageRef, gap: float = DEFAULT_GAP,
                max_size: float = DEFAULT_MAX) -> PageLayout:
    try:
        items = store.page_items(snap, page.id)
    except store.StoreError:
        # Goodnotes may have compacted files while the snapshot was copied.
        items = store.page_items(library.snapshot(refresh=True), page.id)
    bboxes = [item_bbox(it) for it in items]
    kinds = Counter(it.kind for it in items)
    undrawable = Counter(it.kind for it, b in zip(items, bboxes) if b is None)
    drawable = [i for i, b in enumerate(bboxes) if b is not None]
    laid_out = [i for i in drawable if not is_structural(items[i], bboxes[i])]
    regions = layout([bboxes[i] for i in laid_out], gap=gap, max_w=max_size, max_h=max_size)
    return PageLayout(page, items, bboxes, regions, laid_out, kinds, undrawable,
                      structural=len(drawable) - len(laid_out),
                      background=library.page_background(snap, page.id))


def _padded(b, p=_PAD):
    return b[0] - p, b[1] - p, b[2] + p, b[3] + p


def render_region(pl: PageLayout, region: Region, out: Path) -> Path:
    view = _padded(region.bbox)
    svg = render.items_svg(pl.items, pl.bboxes, view, library.attachments_dir())
    return render.svg_to_png(svg, out, render.fit_width_px(view))


def render_overview(pl: PageLayout, out: Path, long_edge_px: int = 2000) -> Path:
    view = _padded(pl.extent, 40)
    overlay = render.region_overlay(pl.regions, view)
    svg = render.items_svg(pl.items, pl.bboxes, view, library.attachments_dir(), overlay)
    return render.svg_to_png(svg, out, render.fit_width_px(view, max_scale=10, max_edge=long_edge_px))
