from pathlib import Path

import pytest

from pipeline.run import saves as S


class Client:
    def __init__(self):
        self.loaded = []

    def load_state(self, path):
        self.loaded.append(str(path))


@pytest.fixture
def dirs(tmp_path, monkeypatch):
    run, cwd = tmp_path / "run", tmp_path / "cwd"
    (run / "saves").mkdir(parents=True)
    cwd.mkdir()
    monkeypatch.chdir(cwd)
    return run, cwd


def test_cwd_relative_path_wins(dirs):
    run, cwd = dirs
    (cwd / "x.ss0").write_bytes(b"c")
    (run / "saves" / "x.ss0").write_bytes(b"s")
    (run / "x.ss0").write_bytes(b"r")
    c = Client()
    assert S.recover(c, run, "r", state="x.ss0") == Path("x.ss0")
    assert c.loaded == ["x.ss0"]


def test_cwd_relative_subpath_is_found(dirs):
    run, cwd = dirs
    (cwd / "elsewhere").mkdir()
    (cwd / "elsewhere" / "y.ss0").write_bytes(b"c")
    c = Client()
    S.recover(c, run, "r", state="elsewhere/y.ss0")
    assert c.loaded == [str(Path("elsewhere/y.ss0"))]


def test_bare_name_found_in_saves(dirs):
    run, _ = dirs
    f = run / "saves" / "stop-x.ss0"
    f.write_bytes(b"s")
    c = Client()
    assert S.recover(c, run, "r", state="stop-x.ss0") == f
    assert c.loaded == [str(f)]


def test_run_folder_join_still_works(dirs):
    run, _ = dirs
    (run / "sub").mkdir()
    f = run / "sub" / "z.ss0"
    f.write_bytes(b"r")
    c = Client()
    assert S.recover(c, run, "r", state="sub/z.ss0") == f
    assert c.loaded == [str(f)]


def test_missing_path_error_names_the_path_as_typed(dirs):
    run, _ = dirs
    c = Client()
    with pytest.raises(FileNotFoundError, match=r"no such state: nope/q\.ss0"):
        S.recover(c, run, "r", state="nope/q.ss0")
    assert c.loaded == []
