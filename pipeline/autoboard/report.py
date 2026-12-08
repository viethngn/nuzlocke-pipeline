"""roms/<id>/onboarding_report.md: what `nuz onboard --auto` did, read back from the state, doctor, the test run's
events, the agent transcripts and the profile. A part that cannot be read says so (D-074)."""

from __future__ import annotations

import json
from pathlib import Path

from pipeline import paths
from pipeline.paths import REPO
from pipeline.autoboard.agent import _answer, agent_command
from pipeline.autoboard.live import RUN_ID
from pipeline.rom import doctor
from pipeline.rom.profile import load_profile


PERSON_ONLY = doctor.NO_STEP - {"mechanics:engine"}     # the engine still blocks: its own task records it


def needs_person(tool: dict) -> list[str]:
    """The missing needs of a not-ready tool when no discover step can fill any of them, else []."""
    missing = [r["need"] for r in tool["requires"] if not r["present"]]
    return missing if tool["status"] != "ready" and missing and set(missing) <= PERSON_ONLY else []


def _doctor(rom_id: str) -> list[str]:
    rep = doctor.diagnose(rom_id)
    out = [doctor.render(rep).splitlines()[-1], ""]
    person = [t for t in rep["tools"] if needs_person(t)]
    for t in rep["tools"]:
        if t["status"] != "ready" and t not in person:
            why = "; ".join(r["need"] + (f" -> {r['fix']['command']} [{r['fix']['when']}]" if r.get("fix") else "")
                            + (f" ({r['why']})" if r.get("why") else "") for r in t["requires"] if not r["present"])
            out.append(f"- {t['tool']}{' (test cheat, not waited on)' if t['tool'].startswith('dev_') else ''}: "
                       f"{why}")
    out += ["", "Needs a person (never waited on):"] + ([
        f"- {t['tool']}: needs a person: no discover step fills {', '.join(needs_person(t))}" for t in person]
        or ["- none"])
    out += ["", "Unverified (never blocks):"] + ([f"- {u['what']}: {u['why']}" for u in rep["unverified"]] or ["- none"])
    return out


def _cheats(rom_id: str) -> list[str]:
    f = paths.rom_dir(rom_id) / "runs" / RUN_ID / "events.jsonl"
    if not f.exists():
        return ["- none (no test run log)"]
    evs = [json.loads(l) for l in f.read_text().splitlines() if l.strip()]
    return [f"- {e['id']}: {json.dumps(e['data'], ensure_ascii=False)}" for e in evs if e["type"] == "cheat"] \
        or ["- none"]


def _calls(rom_id: str) -> list[str]:
    calls = sorted((paths.rom_dir(rom_id) / "onboarding" / "calls").glob("*.txt"),
                   key=lambda p: int(p.name.split("-", 1)[0]))
    out = []
    for p in calls:
        stdout = p.read_text().rsplit("--- stdout ---", 1)       # the reply, never the prompt (the brief quotes ANSWER:)
        answer = _answer(stdout[1].split("--- stderr ---")[0]) if len(stdout) == 2 else None
        out.append(f"- {p.name.split('-', 1)[1][:-4]}: {answer if answer is not None else '(no answer)'} ({p})")
    return out or ["- none"]


def _story_order(rom_id: str) -> list[str]:
    ao = load_profile(rom_id).area_order or {}
    return [f"- confirmed: {ao.get('confirmed')}, by: {ao.get('by')}, evidence: {ao.get('evidence')}",
            f"- order: {', '.join(ao.get('order') or [])}"]


def _agent(ctx) -> list[str]:
    cmd = agent_command(ctx.rom_id, paths.rom_dir(ctx.rom_id) / "onboarding" / "calls", ctx.state.agent)
    model = next((cmd[i + 1] for i, a in enumerate(cmd[:-1]) if a in ("--model", "-m")), "unread (not in the command)")
    return [f"- setting: {ctx.state.agent or 'default (NUZ_AGENT, .nuz/agent.json or claude)'}",
            f"- command: {' '.join(cmd)}", f"- model: {model}"]


def write_report(ctx, stopped: str | None = None) -> Path:
    from pipeline.autoboard.driver import PHASES    # driver imports this module

    lines = [f"# Onboarding report: {ctx.rom_id}", "", "## Phases", ""]
    lines += [f"- {p}: " + ("passed" if p in ctx.state.done else "stopped" if p == stopped else "not done")
              for p in PHASES if p != "report"]
    for title, fn, arg in (("Doctor", _doctor, ctx.rom_id), ("Cheats used", _cheats, ctx.rom_id),
                           ("Agent calls", _calls, ctx.rom_id), ("Story order", _story_order, ctx.rom_id),
                           ("Agent", _agent, ctx)):
        try:
            body = fn(arg)
        except Exception as e:  # noqa: BLE001 - an unreadable part is reported, the rest still written
            body = [f"- unread: {type(e).__name__}: {e}"]
        lines += ["", f"## {title}", "", *body]
    lines += ["", "## Notes", "", *(f"- {n}" for n in ctx.state.notes)]
    f = paths.rom_dir(ctx.rom_id) / "onboarding_report.md"
    f.parent.mkdir(parents=True, exist_ok=True)        # a static stop can come before the ROM dir exists
    f.write_text(("\n".join(lines) + "\n").replace(f"{REPO}/", ""))      # tracked: no home paths
    return f


def phase_report(ctx) -> bool:
    write_report(ctx)
    return True
