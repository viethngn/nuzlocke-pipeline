"""The live onboarding phases: launch (a test run + mGBA), intro (the agent plays to the overworld) and discover
(discover()'s questions answered by the agent), plus the flag signature the `flags` step needs."""

from __future__ import annotations

import json
from pathlib import Path

import yaml

from pipeline import paths
from pipeline.autoboard.agent import ask_agent
from pipeline.dev import TEST_STORY
from pipeline.emu.client import EmuClient
from pipeline.launch.launch import _read_session, port_in_use, start
from pipeline.rom.discover import discover
from pipeline.rom.extract.scan import badge_flags, flag_bases
from pipeline.rom.onboard import new_run
from pipeline.rom.profile import ProfileError, load_profile
from pipeline.rom.tables import from_layout
from pipeline.run.context import _write_run_json, load_run_json, rules_hash
from pipeline.run.saves import newest_state

RUN_ID = "autoboard-1"
# The onboarding run tests tools, not a Nuzlocke: a gift after its area is used must not lock the battle tools (D-546).
RELAXED = {"whiteout": "continue_with_penalty",
           "encounters": {"first_per_area": False, "dupes_clause": False, "static_and_gift_count": False},
           "level_cap": {"enabled": False}, "nicknames": {"required": False}}
BRIEF = Path(__file__).with_name("brief.md")
INTRO = ("Play from the title screen to the overworld: start a New Game, get at least one Pokémon in the party and at "
         "least one Poké Ball in the bag (once the party can be read, `dev_give_item` may give the balls). Stop on "
         "the overworld with no text box open, then save the game (START > SAVE) so a restart keeps it, and answer "
         "`ready` (then your New Game choices, if any), or `stuck: <why>`.")


class AgentFailed(Exception):
    """The agent gave no usable answer to a discover question."""


def _prompt(task: str) -> str:
    return f"{BRIEF.read_text()}\n# Your task\n\n{task}\n"


def relax_rules(run: Path) -> None:
    """Write RELAXED into the test run's rules.yaml (every launch: an older autoboard run gets it too) and keep
    run.json's rules_hash in step."""
    rules = yaml.safe_load((run / "rules.yaml").read_text()) or {}
    for k, v in RELAXED.items():
        rules[k] = {**(rules.get(k) or {}), **v} if isinstance(v, dict) else v
    (run / "rules.yaml").write_text(yaml.safe_dump(rules, sort_keys=False))
    info = load_run_json(run)
    info["rules_hash"] = rules_hash(run)
    _write_run_json(run, info)


def phase_launch(ctx) -> bool:
    from pipeline.autoboard.driver import _real_run    # driver imports this module

    if real := _real_run():
        ctx.state.notes.append(f"launch: refused: a real run is active ({real})")
        return False
    run = paths.rom_dir(ctx.rom_id) / "runs" / RUN_ID
    if (run / "run.json").exists():
        info = load_run_json(run)
        if info.get("story") != TEST_STORY or info.get("status") != "active":
            ctx.state.notes.append(f"launch: run {RUN_ID} exists but is not an active {TEST_STORY} run "
                                   f"(story {info.get('story')!r}, status {info.get('status')!r})")
            return False
    else:
        new_run(ctx.rom_id, RUN_ID, story=TEST_STORY)
    relax_rules(run)
    s = _read_session()
    if (s.get("rom_id"), s.get("run_id")) == (ctx.rom_id, RUN_ID) and s.get("port") and port_in_use(s["port"]):
        return True                                      # resumed: this run's mGBA is still up
    # a relaunch (stop.sh, a crash, a reboot) picks up where the run left off: the newest state, else the battery save
    recover = "launch" in ctx.state.done and newest_state(run) is not None
    try:
        start(ctx.rom_id, RUN_ID, recover=recover, reason="autoboard resume" if recover else None)
    except SystemExit as e:
        ctx.state.notes.append(f"launch: mGBA did not start: {e}")
        return False
    return True


def _party_size(rom_id: str) -> int | str:
    """The party size read from RAM, or why it cannot be read (then the agent's answer stands)."""
    try:
        prof = load_profile(rom_id)
        if "gPlayerParty" not in prof.symbols:
            return "the profile has no gPlayerParty yet"
        from pipeline.state.reader import read_state
        c = EmuClient()
        try:
            return len(read_state(c, prof).party)
        finally:
            c.close()
    except Exception as e:  # noqa: BLE001 - an unreadable state leaves the answer to stand, with why in the notes
        return f"{type(e).__name__}: {e}"


def phase_intro(ctx) -> bool:
    reply = ask_agent(ctx.rom_id, _prompt(INTRO), kind="intro", setting=ctx.state.agent)
    if not reply.ok:
        ctx.state.notes.append(f"intro: agent failed: {reply.why} (transcript {reply.transcript})")
        return False
    if not reply.answer.lower().startswith("ready"):
        ctx.state.notes.append(f"intro: agent answered {reply.answer!r} (transcript {reply.transcript})")
        return False
    # shortcut: the Poké Balls are taken on the agent's word, read the bag here once the doctor loop needs it
    party = _party_size(ctx.rom_id)
    if party == 0:
        ctx.state.notes.append(f"intro: agent answered ready but the party read from RAM is empty "
                               f"(transcript {reply.transcript})")
        return False
    ctx.state.notes.append(f"intro: {reply.answer} (party from RAM: {party}; transcript {reply.transcript})")
    return True


def agent_ask(ctx, step: str, when: str | None = None):
    """discover()'s `ask` for one step: the question goes to the agent, its answer comes back (`enter` -> "").
    `when`: the state the step needs, as doctor names it."""
    need = f"The step needs this state first: {when}.\n\n" if when else ""
    def ask(question: str) -> str:
        reply = ask_agent(ctx.rom_id, _prompt(f"Discover step `{step}` asks the question below. {need}Get the game "
                                              f"into the state it asks for, then answer it.\n\n{question}"),
                          kind="discover", setting=ctx.state.agent)
        if not reply.ok or reply.answer.lower().startswith("stuck"):
            raise AgentFailed(f"{reply.why or reply.answer} (transcript {reply.transcript})")
        ctx.state.notes.append(f"discover {step}: {question!r} -> {reply.answer!r}")
        return "" if reply.answer.lower() == "enter" else reply.answer
    return ask


def flag_signature(rom_id: str) -> dict | None:
    """roms/<id>/flag_signature.json, written from the profile's flag ids (1.15.2 on: the engine data's, with the ROM's
    patch, when the profile has none) when absent: set the "Pokémon received"
    system flag (SYSTEM_FLAGS + 0, set before the starter), clear every badge flag. None when those ids are unknown."""
    f = paths.rom_dir(rom_id) / "flag_signature.json"
    if f.exists():
        return json.loads(f.read_text())
    try:
        prof = load_profile(rom_id)
    except ProfileError:
        return None
    m, engine = prof.mechanics or {}, from_layout(prof)     # else scan's fallback is vanilla's ids: a guess
    got = (flag_bases(prof) if engine else m.get("flag_bases") or {}).get("system_flags")
    badges = badge_flags(prof) if engine else m.get("badge_flags")
    if got is None or not badges:       # step_flags needs a set flag: no signature, the doctor loop says so
        return None
    sig = {"note": "written by nuz onboard --auto from the profile"
                   + (" and its engine data" if engine else "") + ": flag_bases.system_flags (the Pokémon "
                   "received flag) set, badge_flags clear (a save after the intro, before any badge)",
           "set": [got], "clear": list(badges), "badge_flags": list(badges)}
    f.write_text(json.dumps(sig, indent=1) + "\n")
    return sig


def _progress(rom_id: str) -> dict:
    try:
        return json.loads((paths.rom_dir(rom_id) / "discovery.json").read_text())
    except (OSError, ValueError):
        return {}


def phase_discover(ctx) -> bool:
    if flag_signature(ctx.rom_id) is None:
        ctx.state.notes.append("discover: no flag signature: the profile has no flag_bases.system_flags or "
                               "badge_flags; the flags step is left to the doctor loop")

    def ask(q: str) -> str:     # discover's Progress names the asking step in discovery.json before it asks
        return agent_ask(ctx, (_progress(ctx.rom_id).get("question") or {}).get("step", "?"))(q)

    for n in (1, 2):            # one retry: discover saved what the earlier steps found
        (paths.rom_dir(ctx.rom_id) / "discovery.json").unlink(missing_ok=True)    # never read an older run's
        try:
            discover(ctx.rom_id, ask=ask)
            return True
        except (Exception, SystemExit) as e:     # noqa: BLE001 - find_rom and friends exit; the note keeps why
            step = next((s["name"] for s in _progress(ctx.rom_id).get("steps", []) if s.get("status") == "failed"),
                        None)
            key = f"discover:{step}" if step else "discover"
            ctx.state.attempts[key] = ctx.state.attempts.get(key, 0) + 1
            ctx.state.notes.append(f"discover: attempt {n} failed in step {step or '(before any step)'}: "
                                   f"{type(e).__name__}: {e}")
    return False
