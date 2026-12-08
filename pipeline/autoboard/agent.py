"""Run the configured AI agent CLI on one onboarding question and read its ANSWER line."""
import json
import os
import shlex
import signal
import subprocess
from dataclasses import dataclass
from pathlib import Path

from pipeline.paths import REPO, ROMS

CONFIG = REPO / ".nuz" / "agent.json"
# shortcut: one fixed value for {model} (used by the codex preset), set a full template to pick another model
MODEL = "gpt-5-codex"
PRESETS: dict[str, list[str]] = {
    "claude": ["claude", "-p", "--model", "sonnet", "--mcp-config", "{mcp_config}",
               "--strict-mcp-config", "--allowedTools", "mcp__nuz__*"],
    # unverified: written from Codex's docs (codex exec, -c TOML overrides, "-" reads the prompt from stdin)
    "codex": ["codex", "exec", "-m", "{model}",
              "-c", 'mcp_servers.nuz.command="uv"',
              "-c", 'mcp_servers.nuz.args=["run","--directory","{repo}","python","-m","pipeline.mcp_server"]',
              "-c", 'mcp_servers.nuz.env={NUZ_ROM_ID="{rom_id}"}',
              "-"],
}
REMINDER = "\n\nYour reply had no ANSWER line. End your reply with one line: ANSWER: <your answer>\n"


@dataclass
class AgentReply:
    answer: str | None
    transcript: Path
    ok: bool
    why: str | None


def write_mcp_config(rom_id: str, call_dir: Path) -> Path:
    nuz = json.loads((REPO / ".mcp.json").read_text())["mcpServers"]["nuz"]
    nuz["env"] = {**nuz.get("env", {}), "NUZ_ROM_ID": rom_id}
    args = nuz["args"]
    args[args.index("--directory") + 1] = str(REPO)
    call_dir.mkdir(parents=True, exist_ok=True)
    path = call_dir / "mcp.json"
    path.write_text(json.dumps({"mcpServers": {"nuz": nuz}}, indent=2))
    return path


def agent_command(rom_id: str, call_dir: Path, setting: str | None = None) -> list[str]:
    if setting is None:
        setting = os.environ.get("NUZ_AGENT") or (
            json.loads(CONFIG.read_text())["command"] if CONFIG.exists() else "claude")
    template = PRESETS.get(setting) or shlex.split(setting)
    values = {"{mcp_config}": str(call_dir / "mcp.json"), "{rom_id}": rom_id,
              "{model}": MODEL, "{repo}": str(REPO)}
    out = []
    for arg in template:
        for key, value in values.items():
            arg = arg.replace(key, value)
        out.append(arg)
    return out


def _answer(stdout: str) -> str | None:
    """Text after the last `ANSWER:` line (markdown `**`, `>` or backticks around it allowed); None when missing or
    empty."""
    lines = [l.lstrip(" \t*`>") for l in stdout.splitlines()]
    lines = [l[len("ANSWER:"):].strip(" \t*`") for l in lines if l.startswith("ANSWER:")]
    return (lines[-1] or None) if lines else None


def ask_agent(rom_id: str, prompt: str, *, kind: str, timeout: float = 3600,
              setting: str | None = None) -> AgentReply:
    call_dir = ROMS / rom_id / "onboarding" / "calls"
    write_mcp_config(rom_id, call_dir)
    transcript = call_dir / f"{len(list(call_dir.glob('*.txt'))) + 1}-{kind}.txt"
    try:
        cmd = agent_command(rom_id, call_dir, setting)
    except (ValueError, KeyError, TypeError) as e:     # a broken .nuz/agent.json (bad JSON, no "command")
        transcript.write_text(f"--- prompt ---\n{prompt}\n--- cannot start agent: bad {CONFIG}: {e!r} ---\n")
        return AgentReply(None, transcript, False, f"cannot start agent: bad {CONFIG}: {e!r}")
    log = [f"$ {shlex.join(cmd)}\n"]
    reply = AgentReply(None, transcript, False, "no ANSWER line")
    for text in (prompt, prompt + REMINDER):
        log.append(f"--- prompt ---\n{text}\n")
        try:                # its own process group: a timeout kills the MCP server it started too
            proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                    text=True, cwd=REPO, start_new_session=True)
        except OSError as e:                            # FileNotFoundError: the agent binary is missing
            log.append(f"--- cannot start agent: {e} ---\n")
            reply.why = f"cannot start agent: {e}"
            break
        try:
            out, err = proc.communicate(text, timeout=timeout)
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGKILL)
            out, err = proc.communicate()
            log.append(f"--- stdout ---\n{out}\n--- stderr ---\n{err}\n--- timeout after {timeout}s ---\n")
            reply.why = f"timeout after {timeout}s"
            break
        done = subprocess.CompletedProcess(cmd, proc.returncode, out, err)
        log.append(f"--- stdout ---\n{done.stdout}\n--- stderr ---\n{done.stderr}\n--- exit {done.returncode} ---\n")
        if done.returncode:
            reply.why = f"agent exited {done.returncode}"
            break
        if (answer := _answer(done.stdout)) is not None:
            reply = AgentReply(answer, transcript, True, None)
            break
    transcript.write_text("".join(log))
    return reply
