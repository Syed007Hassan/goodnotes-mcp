from gnmcp import tools


def test_finds_tool_outside_path(tmp_path, monkeypatch):
    exe = tmp_path / "resvg"
    exe.write_text("#!/bin/sh\n")
    exe.chmod(0o755)
    monkeypatch.setenv("PATH", "/nonexistent")
    monkeypatch.setattr(tools, "SEARCH_DIRS", (str(tmp_path),))
    assert tools.find("resvg") == str(exe)


def test_env_override_wins(tmp_path, monkeypatch):
    exe = tmp_path / "my-ldb"
    exe.write_text("")
    monkeypatch.setenv("GNMCP_LDB", str(exe))
    assert tools.find("rocksdb_ldb", env="GNMCP_LDB") == str(exe)


def test_missing_tool_is_none(monkeypatch):
    monkeypatch.setenv("PATH", "/nonexistent")
    monkeypatch.setattr(tools, "SEARCH_DIRS", ())
    assert tools.find("resvg") is None
