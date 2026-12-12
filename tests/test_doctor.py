from gnmcp import doctor, store
from gnmcp.publish import pdf


def by_name(checks):
    return {c.name: c for c in checks}


def test_doctor_flags_missing_ldb(fake_library, monkeypatch):
    def missing():
        raise store.StoreError("RocksDB's ldb tool was not found. Install it with: brew install rocksdb")
    monkeypatch.setattr(store, "_ldb", missing)
    check = by_name(doctor.checks())["RocksDB ldb"]
    assert not check.ok and "brew install rocksdb" in check.detail


def test_doctor_flags_old_ldb(fake_library, monkeypatch):
    monkeypatch.setattr(store, "_ldb", lambda: "/usr/bin/rocksdb_ldb")
    monkeypatch.setattr(doctor, "_version_line", lambda cmd: "ldb from RocksDB 8.1.1")
    check = by_name(doctor.checks())["RocksDB ldb"]
    assert not check.ok and "11" in check.detail


def test_doctor_reports_library_access(fake_library, monkeypatch):
    assert by_name(doctor.checks())["Goodnotes library"].ok

    def denied(_):
        raise PermissionError("Operation not permitted")
    monkeypatch.setattr(doctor.os, "listdir", denied)
    check = by_name(doctor.checks())["Goodnotes library"]
    assert not check.ok and "Full Disk Access" in check.detail


def test_doctor_all_ok_with_fakes(fake_library, monkeypatch):
    monkeypatch.setattr(doctor, "_goodnotes_app", lambda: "/Applications/Goodnotes.app")
    monkeypatch.setattr(doctor, "_version_line", lambda cmd: {
        "ldb": "ldb from RocksDB 11.14.0", "resvg": "0.51.0", "mmdr": "mmdr 0.2.2"}[
            next(k for k in ("ldb", "resvg", "mmdr") if k in cmd[0])])
    monkeypatch.setattr(store, "_ldb", lambda: "/usr/bin/rocksdb_ldb")
    monkeypatch.setattr(doctor.tools, "find", lambda *names, env=None: f"/usr/bin/{names[0]}")
    monkeypatch.setattr(pdf, "markdown_to_pdf", lambda md, title: b"%PDF-1.7")
    monkeypatch.setattr(doctor.sys, "platform", "darwin")
    failed = [c for c in doctor.checks() if not c.ok]
    assert failed == []


def test_format_marks_failures():
    out = doctor.format_checks([doctor.Check("A", True, "fine"), doctor.Check("B", False, "broken")])
    assert out.splitlines() == ["ok    A: fine", "FAIL  B: broken"]


def test_missing_mmdr_is_reported(monkeypatch):
    monkeypatch.setattr(doctor.tools, "find", lambda *names, env=None: None)
    check = by_name(doctor.checks())["Mermaid diagrams"]
    assert not check.ok and "brew install 1jehuang/mmdr/mmdr" in check.detail
