"""Page contents from the RocksDB store (notes_main.db).

Keys look like  <group id>.<normal|deleted>.<item id>.<descriptor|item>
where the group id is the page id + 1 (as a 128-bit integer). The
`descriptor` record is the item's metadata and `item` its payload; together
they're exactly the codec's Item(meta, payload).

Goodnotes uses a newer RocksDB table format than the Python bindings
support, so this shells out to RocksDB's own `ldb` tool (Homebrew: rocksdb).
"""
from __future__ import annotations

import os
import shutil
import subprocess
from collections import defaultdict
from pathlib import Path

from ._vendor.goodnotes.model import Item, Msg, uuid_plus


class StoreError(RuntimeError):
    pass


def _ldb() -> str:
    for cand in (os.environ.get("GNMCP_LDB"), shutil.which("rocksdb_ldb"),
                 "/opt/homebrew/opt/rocksdb/bin/rocksdb_ldb", shutil.which("ldb")):
        if cand and Path(cand).exists():
            return cand
    raise StoreError("RocksDB's ldb tool was not found. Install it with: brew install rocksdb")


def _hex(s: str) -> str:
    return "0x" + s.encode().hex().upper()


def scan_group(snap: Path, group_id: str) -> list[tuple[bytes, bytes]]:
    """All (key, value) records under one group id."""
    cmd = [_ldb(), f"--db={snap / 'notes_main.db'}", "--hex", "scan",
           f"--from={_hex(group_id + '.')}", f"--to={_hex(group_id + '/')}"]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        raise StoreError(f"ldb failed: {res.stderr.strip()[:500]}")
    return parse_scan(res.stdout)


def parse_scan(text: str) -> list[tuple[bytes, bytes]]:
    """Parse `ldb --hex scan` output (one `0xKEY ==> 0xVALUE` per line)."""
    out = []
    for line in text.splitlines():
        k, sep, v = line.partition(" ==> ")
        if sep and k.startswith("0x") and v.startswith("0x"):
            out.append((bytes.fromhex(k[2:]), bytes.fromhex(v[2:])))
    return out


def items_from_records(records: list[tuple[bytes, bytes]], include_deleted: bool = False) -> list[Item]:
    """Pair descriptor and item records into decoded items, in drawing order."""
    grouped: dict[tuple[str, str], dict[str, bytes]] = defaultdict(dict)
    for key, value in records:
        parts = key.decode("ascii", "replace").split(".")
        if len(parts) != 4:
            continue
        _, state, item_id, part = parts
        grouped[(state, item_id)][part] = value

    items = []
    for (state, _), rec in grouped.items():
        if (state != "normal" and not include_deleted) or "item" not in rec:
            continue
        meta = Msg.parse(rec["descriptor"]) if "descriptor" in rec else None
        items.append(Item(meta, Msg.parse(rec["item"])))
    items.sort(key=lambda it: it.sequence)
    return items


def page_items(snap: Path, page_id: str, include_deleted: bool = False) -> list[Item]:
    """Decoded items on a page, in drawing order."""
    return items_from_records(scan_group(snap, uuid_plus(page_id)), include_deleted)
