"""Group page items into readable regions.

Works on plain bounding boxes, so it's the same for notebooks, whiteboards
and any item kind:

1. cluster: items whose boxes come within `gap` points of each other join
   one region (union-find over a spatial grid). Tiny specks (dots, stray
   marks) then join the nearest region close by.
2. merge_close: overlapping regions merge, and nearby ones are packed
   together while the result still fits max_w x max_h.
3. split_oversized: a region bigger than max_w x max_h is cut recursively
   (XY-cut) at the widest blank band near its middle, or, for one dense
   block, where the fewest items cross. Keeps crops legible at a fixed scale.
4. order: regions are numbered column by column, top to bottom.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

BBox = tuple[float, float, float, float]  # x0, y0, x1, y1


@dataclass
class Region:
    id: int
    bbox: BBox
    members: list[int]  # indices into the input boxes


def union(boxes: list[BBox]) -> BBox:
    return (min(b[0] for b in boxes), min(b[1] for b in boxes),
            max(b[2] for b in boxes), max(b[3] for b in boxes))


def cluster(boxes: list[BBox], gap: float) -> list[list[int]]:
    parent = list(range(len(boxes)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    half = gap / 2
    grown = [(x0 - half, y0 - half, x1 + half, y1 + half) for x0, y0, x1, y1 in boxes]
    cell = max(gap * 4, 64.0)
    grid: dict[tuple[int, int], list[int]] = defaultdict(list)
    for i, (x0, y0, x1, y1) in enumerate(grown):
        for cx in range(int(x0 // cell), int(x1 // cell) + 1):
            for cy in range(int(y0 // cell), int(y1 // cell) + 1):
                bucket = grid[(cx, cy)]
                for j in bucket:
                    ri, rj = find(i), find(j)
                    if ri == rj:
                        continue
                    a, b = grown[i], grown[j]
                    if a[0] <= b[2] and b[0] <= a[2] and a[1] <= b[3] and b[1] <= a[3]:
                        parent[ri] = rj
                bucket.append(i)

    groups: dict[int, list[int]] = defaultdict(list)
    for i in range(len(boxes)):
        groups[find(i)].append(i)
    return list(groups.values())


def _best_gap(members: list[int], boxes: list[BBox], axis: int) -> float | None:
    """Middle of the widest blank band across `axis`, preferring the central 60%."""
    lo, hi = axis, axis + 2
    spans = sorted((boxes[i][lo], boxes[i][hi]) for i in members)
    start, end = spans[0][0], max(s[1] for s in spans)
    gaps = []
    reach = spans[0][1]
    for a, b in spans[1:]:
        if a > reach:
            gaps.append((reach, a))
        reach = max(reach, b)
    if not gaps:
        return None
    extent = end - start
    central = [g for g in gaps if start + 0.2 * extent <= (g[0] + g[1]) / 2 <= end - 0.2 * extent]
    g = max(central or gaps, key=lambda g: g[1] - g[0])
    return (g[0] + g[1]) / 2


def _sparsest(members: list[int], boxes: list[BBox], axis: int, bins: int = 60) -> float:
    """Position across `axis`, within the central 60%, crossed by the fewest items."""
    lo, hi = axis, axis + 2
    start = min(boxes[i][lo] for i in members)
    end = max(boxes[i][hi] for i in members)
    a, b = start + 0.2 * (end - start), end - 0.2 * (end - start)
    step = (b - a) / bins
    if step <= 0:
        return (start + end) / 2
    counts = [0] * (bins + 1)
    for i in members:
        first = max(0, int((boxes[i][lo] - a) // step))
        last = min(bins, int((boxes[i][hi] - a) // step))
        for k in range(first, last + 1):
            counts[k] += 1
    best = min(range(bins + 1), key=lambda k: (counts[k], abs(k - bins / 2)))
    return a + best * step


def split_oversized(members: list[int], boxes: list[BBox], max_w: float, max_h: float) -> list[list[int]]:
    x0, y0, x1, y1 = union([boxes[i] for i in members])
    over = {0: (x1 - x0) / max_w, 1: (y1 - y0) / max_h}
    if over[0] <= 1 and over[1] <= 1:
        return [members]
    axes = [a for a in sorted(over, key=over.get, reverse=True) if over[a] > 1]

    for axis in axes:
        cut = _best_gap(members, boxes, axis)
        if cut is not None:
            a = [i for i in members if boxes[i][axis + 2] <= cut]
            b = [i for i in members if boxes[i][axis + 2] > cut]
            if a and b:
                return (split_oversized(a, boxes, max_w, max_h)
                        + split_oversized(b, boxes, max_w, max_h))

    # One dense block, no blank band. Prefer a horizontal cut (between text
    # lines) whenever the height overflows; cut where the least ink crosses.
    axis = 1 if over[1] > 1 else 0
    cut = _sparsest(members, boxes, axis)
    centre = lambda i: (boxes[i][axis] + boxes[i][axis + 2]) / 2  # noqa: E731
    a = [i for i in members if centre(i) <= cut]
    b = [i for i in members if centre(i) > cut]
    if not a or not b:
        return [members]  # a single huge item (e.g. an image) can't be split
    return split_oversized(a, boxes, max_w, max_h) + split_oversized(b, boxes, max_w, max_h)


def order(bboxes: list[BBox]) -> list[int]:
    """Reading order: group regions into columns by x-overlap, then
    left-to-right columns, top-to-bottom within each."""
    columns: list[dict] = []
    for i in sorted(range(len(bboxes)), key=lambda i: (bboxes[i][0], bboxes[i][1])):
        x0, _, x1, _ = bboxes[i]
        w = max(x1 - x0, 1.0)
        for col in columns:
            overlap = min(x1, col["x1"]) - max(x0, col["x0"])
            if overlap >= 0.5 * min(w, col["x1"] - col["x0"]):
                col["members"].append(i)
                col["x0"], col["x1"] = min(col["x0"], x0), max(col["x1"], x1)
                break
        else:
            columns.append({"x0": x0, "x1": x1, "members": [i]})
    columns.sort(key=lambda c: c["x0"])
    return [i for c in columns for i in sorted(c["members"], key=lambda i: bboxes[i][1])]


def _attach_specks(groups: list[list[int]], boxes: list[BBox], gap: float) -> list[list[int]]:
    speck = max(gap, 30.0)
    reach = max(gap * 4, 120.0)
    bbs = [union([boxes[i] for i in g]) for g in groups]
    is_speck = [len(g) <= 3 and max(b[2] - b[0], b[3] - b[1]) < speck
                for g, b in zip(groups, bbs, strict=True)]
    keep = [k for k in range(len(groups)) if not is_speck[k]]
    if not keep:
        return groups
    merged = {k: list(groups[k]) for k in keep}
    for k in range(len(groups)):
        if not is_speck[k]:
            continue
        dist = {j: _distance(bbs[j], bbs[k]) for j in keep}
        j = min(dist, key=dist.get)
        if dist[j] <= reach:
            merged[j].extend(groups[k])
        else:
            merged[k] = list(groups[k])
    return list(merged.values())


def _distance(a: BBox, b: BBox) -> float:
    dx = max(b[0] - a[2], a[0] - b[2], 0)
    dy = max(b[1] - a[3], a[1] - b[3], 0)
    return (dx * dx + dy * dy) ** 0.5


def _overlap_area(a: BBox, b: BBox) -> float:
    w = min(a[2], b[2]) - max(a[0], b[0])
    h = min(a[3], b[3]) - max(a[1], b[1])
    return w * h if w > 0 and h > 0 else 0.0


def merge_close(groups: list[list[int]], boxes: list[BBox], max_w: float, max_h: float,
                reach: float, force_overlaps: bool = True) -> list[list[int]]:
    """Merge groups whose boxes overlap (always, unless force_overlaps=False), then
    pack groups within `reach` of each other, closest first, while the combined
    box still fits max_w x max_h."""
    groups = [list(g) for g in groups]
    bbs = [union([boxes[i] for i in g]) for g in groups]
    while True:
        best = None
        idx = sorted(range(len(groups)), key=lambda k: bbs[k][0])
        for p, i in enumerate(idx):
            a = bbs[i]
            for j in idx[p + 1:]:
                b = bbs[j]
                if b[0] > a[2] + reach:
                    break  # sorted by left edge: nothing further right can be in reach
                ov = _overlap_area(a, b) if force_overlaps else 0.0
                if ov > 0:
                    key = (0, -ov)
                else:
                    d = _distance(a, b)
                    if d > reach:
                        continue
                    u = union([a, b])
                    if u[2] - u[0] > max_w or u[3] - u[1] > max_h:
                        continue
                    key = (1, d)
                if best is None or key < best[0]:
                    best = (key, min(i, j), max(i, j))
        if best is None:
            return groups
        _, i, j = best
        groups[i].extend(groups.pop(j))
        bbs[i] = union([bbs[i], bbs.pop(j)])


def layout(boxes: list[BBox], gap: float = 40.0, max_w: float = 1100.0,
           max_h: float = 1100.0) -> list[Region]:
    if not boxes:
        return []
    groups = _attach_specks(cluster(boxes, gap), boxes, gap)
    groups = merge_close(groups, boxes, max_w, max_h, reach=3 * gap)
    parts = [p for g in groups for p in split_oversized(g, boxes, max_w, max_h)]
    # re-pack slivers left by splitting, without undoing the splits
    parts = merge_close(parts, boxes, max_w, max_h, reach=3 * gap, force_overlaps=False)
    bbs = [union([boxes[i] for i in p]) for p in parts]
    return [Region(id=n + 1, bbox=bbs[k], members=sorted(parts[k]))
            for n, k in enumerate(order(bbs))]
