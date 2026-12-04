"""Project paths that do not depend on the working directory."""


def test_accounts_db_moves_from_the_project_root_into_output_once(tmp_path, monkeypatch):
    from core.paths import accounts_db_path

    (tmp_path / "accounts.db").write_bytes(b"cookies")
    target = accounts_db_path(tmp_path)
    assert target == tmp_path / "output" / "accounts.db"
    assert target.read_bytes() == b"cookies" and not (tmp_path / "accounts.db").exists()
    assert accounts_db_path(tmp_path) == target

    other = tmp_path / "busy"
    (other / "accounts.db").parent.mkdir()
    (other / "accounts.db").write_bytes(b"open elsewhere")

    def refuse(*_):
        raise PermissionError("in use")

    monkeypatch.setattr("core.paths.os.replace", refuse)
    assert accounts_db_path(other) == other / "accounts.db"
