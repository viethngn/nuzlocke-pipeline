import json
import sys

import pytest

from pipeline.autoboard import agent
from pipeline.paths import REPO


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(agent, "ROMS", tmp_path / "roms")
    monkeypatch.setattr(agent, "CONFIG", tmp_path / "agent.json")
    monkeypatch.delenv("NUZ_AGENT", raising=False)


def fake(tmp_path, body):
    script = tmp_path / "fake_agent.py"
    script.write_text(
        "import sys, pathlib\n"
        f"c = pathlib.Path({str(tmp_path / 'count')!r})\n"
        "c.write_text(str(int(c.read_text() or 0) + 1) if c.exists() else '1')\n"
        "print(sys.stdin.read())\n" + body
    )
    return f"{sys.executable} {script} {{mcp_config}}"


def test_answer_is_text_after_last_ANSWER_line(tmp_path):
    setting = fake(tmp_path, "print('ANSWER: 1')\nprint('thinking')\nprint('ANSWER: 3')\n")
    reply = agent.ask_agent("x-1", "pick a number", kind="intro", setting=setting)
    assert reply.ok and reply.answer == "3"
    assert reply.transcript.exists()
    assert reply.transcript.name == "1-intro.txt"
    assert "pick a number" in reply.transcript.read_text()


def test_missing_answer_line_retries_once_then_fails(tmp_path):
    reply = agent.ask_agent("x-1", "q", kind="discover", setting=fake(tmp_path, "print('no idea')\n"))
    assert (tmp_path / "count").read_text() == "2"
    assert reply.ok is False and "no ANSWER line" in reply.why


def test_timeout_is_a_failed_reply(tmp_path):
    setting = fake(tmp_path, "import time; time.sleep(5)\n")
    reply = agent.ask_agent("x-1", "q", kind="intro", timeout=0.5, setting=setting)
    assert reply.ok is False and "timeout" in reply.why


def test_mcp_config_sets_rom_id_and_leaves_tracked_file_alone(tmp_path):
    before = (REPO / ".mcp.json").read_bytes()
    cfg = agent.write_mcp_config("x-1", tmp_path)
    nuz = json.loads(cfg.read_text())["mcpServers"]["nuz"]
    assert nuz["env"]["NUZ_ROM_ID"] == "x-1"
    assert nuz["args"][nuz["args"].index("--directory") + 1] == str(REPO)
    assert (REPO / ".mcp.json").read_bytes() == before


def test_default_is_claude_sonnet(tmp_path):
    cmd = agent.agent_command("x", tmp_path)
    assert cmd[:4] == ["claude", "-p", "--model", "sonnet"]
    assert cmd[cmd.index("--mcp-config") + 1] == str(tmp_path / "mcp.json")


def test_setting_from_env_then_config(tmp_path, monkeypatch):
    (tmp_path / "agent.json").write_text(json.dumps({"command": "claude -p --model opus --x {rom_id}"}))
    assert agent.agent_command("r", tmp_path) == ["claude", "-p", "--model", "opus", "--x", "r"]
    monkeypatch.setenv("NUZ_AGENT", "codex")
    cmd = agent.agent_command("r", tmp_path)
    assert cmd[:2] == ["codex", "exec"] and 'mcp_servers.nuz.env={NUZ_ROM_ID="r"}' in cmd


def test_missing_binary_or_bad_config_is_a_failed_reply(tmp_path):
    reply = agent.ask_agent("x-1", "q", kind="intro", setting="/no/such/agent-binary")
    assert reply.ok is False and reply.why.startswith("cannot start agent:") and reply.transcript.exists()
    (tmp_path / "agent.json").write_text("{not json")
    reply = agent.ask_agent("x-1", "q", kind="intro")
    assert reply.ok is False and reply.why.startswith("cannot start agent:") and reply.transcript.exists()


def test_empty_answer_retries_once_then_fails(tmp_path):
    reply = agent.ask_agent("x-1", "q", kind="discover", setting=fake(tmp_path, "print('ANSWER:   ')\n"))
    assert (tmp_path / "count").read_text() == "2"
    assert reply.ok is False and "no ANSWER line" in reply.why


def test_markdown_wrapped_answer_line(tmp_path):
    reply = agent.ask_agent("x-1", "q", kind="discover", setting=fake(tmp_path, "print('  **ANSWER:** 5')\n"))
    assert reply.ok and reply.answer == "5"


@pytest.mark.parametrize("line, want", [('`ANSWER: ["a"]`', '["a"]'), ("ANSWER: `enter`", "enter"),
                                        ("**ANSWER: 3**", "3"), ("> ANSWER: 4", "4")])
def test_answer_in_markdown_or_backticks(line, want):
    assert agent._answer(f"thinking\n{line}\n") == want


def test_timeout_kills_the_process_group_and_keeps_partial_output(tmp_path):
    import time

    # the grandchild holds the agent's stdout open: without a process-group kill, reading it waits for its sleep
    body = ("import subprocess, time\nsubprocess.Popen([sys.executable, '-c', 'import time; time.sleep(10)'])\n"
            "print('partial work', flush=True)\ntime.sleep(10)\n")
    t = time.monotonic()
    reply = agent.ask_agent("x-1", "q", kind="intro", timeout=1, setting=fake(tmp_path, body))
    assert time.monotonic() - t < 5
    assert reply.ok is False and "timeout" in reply.why
    assert "partial work" in reply.transcript.read_text()
