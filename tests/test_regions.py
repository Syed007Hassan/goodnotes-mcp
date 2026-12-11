from gnmcp.regions import cluster, layout, order, split_oversized


def words(x, y, n, w=40, h=20, dx=50):
    """n word-sized boxes on one line starting at (x, y)."""
    return [(x + i * dx, y, x + i * dx + w, y + h) for i in range(n)]


def test_cluster_joins_close_and_separates_far():
    boxes = words(0, 0, 5) + words(0, 30, 5) + words(2000, 0, 3)
    groups = sorted(sorted(g) for g in cluster(boxes, gap=40))
    assert groups == [list(range(10)), [10, 11, 12]]


def test_cluster_gap_threshold():
    a, b = (0, 0, 100, 20), (130, 0, 230, 20)   # 30pt apart
    assert len(cluster([a, b], gap=40)) == 1
    assert len(cluster([a, b], gap=20)) == 2


def test_split_oversized_cuts_at_blank_band():
    # two paragraphs stacked, 100pt blank band between them; total height > max
    top = [b for r in range(10) for b in words(0, r * 30, 6)]
    bottom = [b for r in range(10) for b in words(0, 400 + r * 30, 6)]
    boxes = top + bottom
    parts = split_oversized(list(range(len(boxes))), boxes, max_w=1000, max_h=500)
    assert sorted(len(p) for p in parts) == [60, 60]
    assert set(parts[0]) in (set(range(60)), set(range(60, 120)))


def test_split_oversized_hard_cuts_dense_block():
    # one dense column 2000pt tall with no blank bands
    boxes = [b for r in range(100) for b in words(0, r * 20, 3, h=20)]
    parts = split_oversized(list(range(len(boxes))), boxes, max_w=1000, max_h=600)
    assert len(parts) >= 4
    assert sorted(i for p in parts for i in p) == list(range(len(boxes)))


def test_split_leaves_single_huge_item_alone():
    boxes = [(0, 0, 3000, 3000)]
    assert split_oversized([0], boxes, max_w=1000, max_h=1000) == [[0]]


def test_order_reads_columns_top_to_bottom_then_left_to_right():
    left_top, left_bottom = (0, 0, 400, 300), (20, 500, 380, 800)
    right_top = (900, 0, 1300, 300)
    assert order([right_top, left_bottom, left_top]) == [2, 1, 0]


def test_layout_numbers_regions_in_reading_order_and_keeps_all_items():
    boxes = words(1000, 0, 4) + words(0, 0, 4) + words(0, 600, 4)
    regions = layout(boxes, gap=40, max_w=1000, max_h=1000)
    assert [r.id for r in regions] == [1, 2, 3]
    assert regions[0].bbox[0] == 0 and regions[0].bbox[1] == 0
    assert regions[2].bbox[0] == 1000
    assert sorted(i for r in regions for i in r.members) == list(range(12))


def test_layout_attaches_tiny_specks_to_nearby_region():
    boxes = words(0, 0, 5) + [(260, 5, 263, 8)]      # a dot just after the line
    regions = layout(boxes, gap=10, max_w=1000, max_h=1000)
    assert len(regions) == 1 and len(regions[0].members) == 6


def test_merge_combines_overlapping_groups():
    from gnmcp.regions import merge_close
    boxes = [(0, 0, 300, 300), (250, 250, 500, 500)]   # overlapping boxes, different clusters
    assert merge_close([[0], [1]], boxes, max_w=400, max_h=400, reach=0) == [[0, 1]]


def test_merge_packs_nearby_blocks_up_to_max_size():
    from gnmcp.regions import merge_close
    # four 200x200 blocks in a row, 100pt apart: pairs fit in 500 wide, triples don't
    boxes = [(x, 0, x + 200, 200) for x in (0, 300, 600, 900)]
    groups = merge_close([[0], [1], [2], [3]], boxes, max_w=500, max_h=500, reach=150)
    assert sorted(sorted(g) for g in groups) == [[0, 1], [2, 3]]


def test_merge_leaves_far_blocks_apart():
    from gnmcp.regions import merge_close
    boxes = [(0, 0, 100, 100), (1000, 0, 1100, 100)]
    assert len(merge_close([[0], [1]], boxes, max_w=2000, max_h=2000, reach=150)) == 2


def test_layout_has_no_heavily_overlapping_regions():
    # two interleaved clusters that geometrically overlap
    a = [(x, 0, x + 10, 10) for x in range(0, 400, 100)]
    b = [(x, 50, x + 10, 60) for x in range(50, 450, 100)]
    regions = layout(a + b, gap=20, max_w=1000, max_h=1000)
    assert len(regions) == 1


def test_tall_narrow_crop_stays_within_limit():
    from gnmcp import render

    flag, px = render.size_args((0, 0, 24, 1524))
    assert (flag, px) == ("-h", 1568)
    flag, px = render.size_args((0, 0, 1, 3000), max_edge=1568)
    assert flag == "-h" and px <= 1568
    assert render.size_args((0, 0, 3000, 100)) == ("-w", 1568)
