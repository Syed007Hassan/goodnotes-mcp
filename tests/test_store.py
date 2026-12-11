import pytest

from conftest import item_records, scan_text
from gnmcp import library, reader, store

GROUP = "00000000-0000-0000-0000-000000000002"
RECORDS = item_records(GROUP, [("b", "normal", 2, 7), ("a", "normal", 1, 21), ("c", "deleted", 3, 7)])


def test_parse_scan_reads_hex_pairs():
    assert store.parse_scan(scan_text(RECORDS[:2]) + "noise line\n") == RECORDS[:2]


def test_items_skip_deleted_by_default():
    items = store.items_from_records(RECORDS)
    assert sorted(it.id for it in items) == ["a", "b"]
    assert len(store.items_from_records(RECORDS, include_deleted=True)) == 3


def test_items_sorted_by_sequence():
    assert [it.kind for it in store.items_from_records(RECORDS)] == ["box", "stroke"]


def test_page_items_retries_with_fresh_snapshot(fake_library, monkeypatch):
    _, (page_id,) = fake_library.add_document("Board")
    snap = library.snapshot()
    calls, refreshes = [], []

    def flaky_scan(s, group):
        calls.append(s)
        if len(calls) == 1:
            raise store.StoreError("Corruption: block checksum mismatch")
        return RECORDS

    real_snapshot = library.snapshot
    monkeypatch.setattr(store, "scan_group", flaky_scan)
    def tracking_snapshot(refresh=False):
        refreshes.append(refresh)
        return real_snapshot(refresh)

    monkeypatch.setattr(library, "snapshot", tracking_snapshot)
    pl = reader.page_layout(snap, library.PageRef(page_id, "doc", 1))
    assert refreshes == [True] and len(calls) == 2
    assert len(pl.items) == 2


def test_page_items_gives_up_after_one_retry(fake_library, monkeypatch):
    _, (page_id,) = fake_library.add_document("Board")
    monkeypatch.setattr(store, "scan_group", lambda s, g: (_ for _ in ()).throw(store.StoreError("bad")))
    with pytest.raises(store.StoreError):
        reader.page_layout(library.snapshot(), library.PageRef(page_id, "doc", 1))
