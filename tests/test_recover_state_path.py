from pathlib import Path

import pytest

from pipeline.run import saves as S


class Client:
    def __init__(self):
        self.loaded = []

    def save_state(self, path):
        Path(path).write_bytes(b"verified")

    def load_state(self, path):
        self.loaded.append(str(path))


@pytest.fixture
def dirs(tmp_path, monkeypatch):
    run, cwd = tmp_path / "run", tmp_path / "cwd"
    (run / "saves").mkdir(parents=True)
    cwd.mkdir()
    monkeypatch.chdir(cwd)
    return run, cwd


def test_bare_name_resolves_to_verified_run_save_even_with_a_cwd_copy(dirs):
    run, cwd = dirs
    (cwd / "x.ss0").write_bytes(b"unrelated")
    (run / "x.ss0").write_bytes(b"unrelated")
    client = Client()
    path = S.save_stop_checkpoint(client, run, name="x.ss0")

    assert S.recover(client, run, "r", state="x.ss0") == path.resolve()
    assert client.loaded == [str(path.resolve())]


def test_cwd_relative_subpath_to_an_external_file_is_refused(dirs):
    run, cwd = dirs
    (cwd / "elsewhere").mkdir()
    (cwd / "elsewhere" / "y.ss0").write_bytes(b"external")
    client = Client()
    S.save_stop_checkpoint(client, run, name="y.ss0")

    with pytest.raises(ValueError, match="this run's saves directory"):
        S.recover(client, run, "r", state="elsewhere/y.ss0")
    assert client.loaded == []


def test_relative_run_saves_path_and_absolute_path_are_supported(dirs):
    run, _ = dirs
    client = Client()
    path = S.save_stop_checkpoint(client, run, name="stop-x.ss0")

    assert S.recover(client, run, "r", state="saves/stop-x.ss0") == path.resolve()
    assert S.recover(client, run, "r", state=str(path.resolve())) == path.resolve()
    assert client.loaded == [str(path.resolve()), str(path.resolve())]


def test_path_inside_run_but_outside_saves_is_refused(dirs):
    run, _ = dirs
    (run / "sub").mkdir()
    f = run / "sub" / "z.ss0"
    f.write_bytes(b"unrelated")
    client = Client()

    with pytest.raises(ValueError, match="this run's saves directory"):
        S.recover(client, run, "r", state="sub/z.ss0")
    assert client.loaded == []


def test_symlink_to_a_checkpoint_from_another_run_is_refused(dirs):
    run, cwd = dirs
    client = Client()
    other = S.save_stop_checkpoint(client, cwd, name="other.ss0")
    local = run / "saves" / other.name
    local.symlink_to(other)
    with pytest.raises(ValueError, match="this run's saves directory"):
        S.recover(client, run, "r", state=local.name)
    assert client.loaded == []


def test_missing_path_error_names_the_path_as_typed(dirs):
    run, _ = dirs
    c = Client()
    with pytest.raises(FileNotFoundError, match=r"no such state: nope/q\.ss0"):
        S.recover(c, run, "r", state="nope/q.ss0")
    assert c.loaded == []
