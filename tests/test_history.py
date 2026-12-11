import pytest

from gnmcp.publish.history import History, Source

SRC = [Source("D1", "SYSTEM DESIGN", "P1", "1700000000000.0")]


def test_history_versions_increment(tmp_path):
    h = History(tmp_path)
    v1 = h.add("System Design Notes", "# v1", b"%PDF-1", SRC, "System Design Notes — 2026-12-11 10.00")
    v2 = h.add("System Design Notes", "# v2", b"%PDF-2", SRC, "System Design Notes — 2026-12-12 10.00")
    assert (v1.number, v2.number) == (1, 2)
    assert h.latest("System Design Notes").markdown_path.read_text() == "# v2"
    assert h.get("System Design Notes", 1).pdf_path.read_bytes() == b"%PDF-1"
    assert h.latest("System Design Notes").sources == SRC


def test_history_title_variants_share_history(tmp_path):
    h = History(tmp_path)
    h.add("System Design Notes", "# v1", b"%PDF", SRC, "n1")
    h.add("system  design notes ", "# v2", b"%PDF", SRC, "n2")
    h.add("System Design Notes.", "# v3", b"%PDF", SRC, "n3")
    assert h.titles() == [("System Design Notes", 3)]


def test_history_unknown_title(tmp_path):
    h = History(tmp_path)
    assert h.latest("Nope") is None
    with pytest.raises(KeyError):
        h.get("Nope", 1)


@pytest.mark.parametrize("a, b", [("系统设计", "机器学习"), ("C++", "C#"),
                                  ("System Design", "System-Design")])
def test_different_titles_keep_separate_histories(tmp_path, a, b):
    h = History(tmp_path)
    h.add(a, "# a", b"%PDF", SRC, "n")
    h.add(b, "# b", b"%PDF", SRC, "n")
    assert h.latest(a).markdown_path.read_text() == "# a"
    assert sorted(h.titles()) == sorted([(a, 1), (b, 1)])
