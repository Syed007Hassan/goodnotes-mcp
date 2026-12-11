"""Render page items (or a crop of them) to SVG and PNG.

Reuses the codec's per-item SVG writers. PNGs come from `resvg`
(Homebrew: resvg), which handles multi-megabyte SVGs in well under a second.
"""
from __future__ import annotations

import base64
import html
import subprocess
from collections.abc import Callable
from pathlib import Path

from . import tools
from ._vendor.goodnotes import svg as gsvg
from ._vendor.goodnotes.model import Image, Item

BBox = tuple[float, float, float, float]

# Claude's vision input is downscaled past ~1568px on the long edge.
MAX_EDGE_PX = 1568

_DEFS = ('<defs><marker id="arrow1" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="5" markerHeight="5" '
         'orient="auto-start-reverse" markerUnits="strokeWidth"><path d="M 0 0 L 10 5 L 0 10" fill="none" '
         'stroke="context-stroke" stroke-width="1.5"/></marker>'
         '<marker id="arrow2" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="4" markerHeight="4" '
         'orient="auto-start-reverse" markerUnits="strokeWidth"><path d="M 0 0 L 10 5 L 0 10 Z" '
         'fill="context-stroke"/></marker></defs>')


class RenderError(RuntimeError):
    pass


def _intersects(a: BBox, b: BBox) -> bool:
    return a[0] <= b[2] and b[0] <= a[2] and a[1] <= b[3] and b[1] <= a[3]


def items_svg(items: list[Item], bboxes: list[BBox | None], view: BBox,
              attachment: Callable[[str], Path], overlay: str = "",
              background: tuple[bytes, BBox] | None = None) -> str:
    """SVG of the items whose box meets `view` (images under ink, as Goodnotes draws).

    `background` is a PNG and the page-space box it covers, drawn under everything.
    """
    x0, y0, x1, y1 = view
    visible = [(it, b) for it, b in zip(items, bboxes, strict=True) if b is not None and _intersects(b, view)]
    under, over = [], []
    if background is not None:
        png, (bx0, by0, bx1, by1) = background
        href = "data:image/png;base64," + base64.b64encode(png).decode()
        under.append(f'<image x="{bx0:.2f}" y="{by0:.2f}" width="{bx1 - bx0:.2f}" '
                     f'height="{by1 - by0:.2f}" href="{href}"/>')
    for it, _ in visible:
        k = it.kind
        try:
            if k in ("image", "math"):
                img = it.typed() if k == "image" else Image(it)
                aid = img.attachment if k == "image" else (img.b.str(4) or "")
                path = attachment(aid)
                under.append(gsvg._image_svg(img, path.read_bytes() if path.is_file() else None))
            elif k == "stroke":
                over.append(gsvg._stroke_svg(it.typed()))
            elif k == "box":
                over.append(gsvg._box_svg(it.typed()))
            elif k == "sticky":
                over.append(gsvg._sticky_svg(it.typed()))
            elif k == "line":
                over.append(gsvg._line_svg(it.typed(), "arrow"))
        except (ValueError, IndexError, KeyError, AttributeError, TypeError) as e:
            over.append(f"<!-- {k} {it.id}: {html.escape(str(e))} -->")
    w, h = x1 - x0, y1 - y0
    return (f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
            f'viewBox="{x0:.2f} {y0:.2f} {w:.2f} {h:.2f}" width="{w:.0f}" height="{h:.0f}">{_DEFS}'
            f'<rect x="{x0:.2f}" y="{y0:.2f}" width="{w:.2f}" height="{h:.2f}" fill="white"/>'
            f'{"".join(under)}{"".join(over)}{overlay}</svg>')


def svg_to_png(svg: str, out: Path, size: tuple[str, int]) -> Path:
    """Render with resvg; `size` is ("-w" or "-h", pixels) as from size_args()."""
    exe = tools.find("resvg")
    if exe is None:
        raise RenderError("resvg not found. Install it with: brew install resvg")
    out.parent.mkdir(parents=True, exist_ok=True)
    src = out.with_suffix(".svg")
    src.write_text(svg)
    res = subprocess.run([exe, size[0], str(size[1]), str(src), str(out)],
                         capture_output=True, text=True, timeout=120)
    src.unlink(missing_ok=True)
    if res.returncode != 0:
        raise RenderError(f"resvg failed: {res.stderr.strip()[:300]}")
    return out


def size_args(view: BBox, max_scale: float = 2.5, max_edge: int = MAX_EDGE_PX) -> tuple[str, int]:
    """resvg size for `view`: long edge <= max_edge px, at most max_scale px per point.

    The long edge is the one set and clamped, so rounding never exceeds the limit.
    """
    w, h = view[2] - view[0], view[3] - view[1]
    scale = min(max_scale, max_edge / max(w, h, 1.0))
    if w >= h:
        return "-w", max(1, min(max_edge, round(w * scale)))
    return "-h", max(1, min(max_edge, round(h * scale)))


def region_overlay(regions, page_extent: BBox) -> str:
    """Numbered outlines drawn on top of an overview."""
    size = max(page_extent[2] - page_extent[0], page_extent[3] - page_extent[1])
    sw, fs = size / 500, size / 70
    parts = []
    for r in regions:
        x0, y0, x1, y1 = r.bbox
        parts.append(f'<rect x="{x0:.1f}" y="{y0:.1f}" width="{x1 - x0:.1f}" height="{y1 - y0:.1f}" '
                     f'fill="none" stroke="#e5484d" stroke-width="{sw:.1f}"/>'
                     f'<text x="{x0:.1f}" y="{y0 + fs:.1f}" font-family="Helvetica" font-weight="bold" '
                     f'font-size="{fs:.1f}" fill="#e5484d" stroke="white" stroke-width="{sw / 2:.1f}" '
                     f'paint-order="stroke">{r.id}</text>')
    return "".join(parts)
