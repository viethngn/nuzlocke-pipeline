import pytest


@pytest.fixture(autouse=True)
def _tmp_active_run(tmp_path, monkeypatch):
    """MCP play tools record into a throwaway run, never the real .nuz/session.json run."""
    from pipeline.run import context
    from pipeline.run.context import RunRef

    monkeypatch.setattr(context, "active_run", lambda: RunRef("test-rom", "run-test", tmp_path / "run"))