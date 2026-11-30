import pytest

from pipeline.run.context import active_run as _real_active_run


@pytest.fixture(autouse=True)
def _tmp_active_run(tmp_path, monkeypatch):
    """MCP play tools record into a throwaway run, never the real .nuz/session.json run."""
    from pipeline.run import context
    from pipeline.run.context import RunRef

    monkeypatch.setattr(context, "active_run", lambda: RunRef("test-rom", "run-test", tmp_path / "run"))


@pytest.fixture
def real_active_run(monkeypatch):
    """For a test that patches launch.SESSION and writes its own session file: the real active_run reads it."""
    from pipeline.run import context

    monkeypatch.setattr(context, "active_run", _real_active_run)
