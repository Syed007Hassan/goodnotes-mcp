"""Bounding boxes of decoded page items, in page points."""
from __future__ import annotations

from ._vendor.goodnotes.model import Image, Item, read_point

BBox = tuple[float, float, float, float]


def _points_bbox(points) -> BBox | None:
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    if not xs:
        return None
    return min(xs), min(ys), max(xs), max(ys)


def _pad(b: BBox, p: float) -> BBox:
    return b[0] - p, b[1] - p, b[2] + p, b[3] + p


def _shape_bbox(shape) -> BBox | None:
    """Auto-straightened ink: same descriptor fields the codec's renderer uses."""
    w = (shape.float(15) or 2.0) / 2
    if shape.sub(3) is not None:  # rectangle: centre, size
        (cx, cy), (rw, rh) = read_point(shape.path(3, 1)), read_point(shape.path(3, 2))
        return _pad((cx - rw / 2, cy - rh / 2, cx + rw / 2, cy + rh / 2), w)
    if shape.sub(4) is not None:  # ellipse: centre, radii (rotation ignored: use the circumcircle)
        e = shape.sub(4)
        (cx, cy), (rx, ry) = read_point(e.sub(1)), read_point(e.sub(2))
        r = max(rx, ry)
        return _pad((cx - r, cy - r, cx + r, cy + r), w)
    poly = shape.sub(1)
    pts = [read_point(p) for p in poly.subs(1)] if poly is not None else []
    b = _points_bbox(pts)
    return _pad(b, w) if b else None


def item_bbox(item: Item) -> BBox | None:
    """None when the item has no known geometry (or the codec can't decode it)."""
    kind = item.kind
    try:
        t = item.typed()
        if kind == "stroke":
            if t.shape is not None:
                b = _shape_bbox(t.shape)
                if b:
                    return b
            pts = [pt for cmd in t.commands for pt in cmd[1:]]
            b = _points_bbox(pts)
            return _pad(b, max(t.thickness, 1.0) / 2) if b else None
        if kind in ("box", "sticky"):
            (x, y), (w, h) = t.origin, t.size
            return (x, y, x + w, y + h) if w > 0 and h > 0 else None
        if kind == "line":
            b = _points_bbox(t.points)
            return _pad(b, max(t.width, 1.0)) if b else None
        if kind in ("image", "math"):
            img = t if kind == "image" else Image(item)
            (cx, cy), (w, h) = img.center, img.size
            return (cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2) if w > 0 and h > 0 else None
    except (ValueError, IndexError, KeyError, AttributeError, TypeError):
        return None
    return None
