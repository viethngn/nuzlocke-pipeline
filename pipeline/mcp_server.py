"""Minimal MCP server: goal-level state + raw key escape hatch. Run: python -m pipeline.mcp_server"""

from __future__ import annotations

import atexit
import dataclasses
import os

try:
    from mcp.server.fastmcp import FastMCP
except ImportError:  # mcp 2.x renamed FastMCP to MCPServer
    from mcp.server.mcpserver import MCPServer as FastMCP

from pipeline.emu.client import BridgeError, BridgeTimeout, EmuClient, KeyPress
from pipeline.rom.profile import ProfileError, load_profile
from pipeline.exec.executor import Executor
from pipeline.launch.launch import find_rom
from pipeline.state.reader import check_rom, read_state
from pipeline.world.rom_image import RomImage
from pipeline.world.behaviors import is_tall_grass
from pipeline.world.world import nearest_tiles, exits

mcp = FastMCP("nuz")
_ctx: dict = {}


def _get_ctx():
    """Return (client, profile, executor); builds them once, after check_rom."""
    if "client" not in _ctx:
        rom_id = os.environ.get("NUZ_ROM_ID")
        if not rom_id:
            raise ProfileError("NUZ_ROM_ID is not set")
        profile = load_profile(rom_id)
        client = EmuClient()
        check_rom(client, profile)
        try:
            rom = RomImage(find_rom(rom_id))
        except SystemExit as e:  # find_rom exits on a missing/ambiguous ROM
            raise ProfileError(str(e)) from e
        _ctx["profile"], _ctx["client"] = profile, client
        _ctx["executor"] = Executor(client, profile, rom)
        atexit.register(_close_ctx)
    return _ctx["client"], _ctx["profile"], _ctx["executor"]


def _close_ctx() -> None:
    """Shutdown: stop the calc subprocess the battle actor started (one per server context)."""
    ex = _ctx.get("executor")
    if ex is not None:
        try:
            ex.close()
        except Exception:  # noqa: BLE001 - shutting down
            pass


BATTLE_HINT = "battle started: call battle_turn({'advance': true}) to reach the action menu"


def _with_battle_hint(out: dict) -> dict:
    """A goal that stopped because a battle began points at the next call; nothing is pressed for it."""
    if isinstance(out, dict) and out.get("reason") == "battle":
        out["hint"] = BATTLE_HINT + (f"\n{out['hint']}" if out.get("hint") else "")
    return out


class _LazyTables:
    """ROM tables of the battle actor, resolved on first use (it builds the calc service)."""

    def __getattr__(self, name):
        return getattr(_get_ctx()[2].battle.tables, name)


def _recorder():
    """The Recorder of the active run (one per run id), or one with run=None when no run is active."""
    from pipeline.run.context import active_run
    from pipeline.run.recorder import Recorder

    run = active_run()
    key = (run.rom_id, run.run_id) if run else None
    rec = _ctx.get("recorder")
    if rec is None or _ctx.get("recorder_key") != key:
        c, p, _ = _get_ctx()
        from pipeline.run.saves import SavePolicy

        engine = None
        if run:
            from pipeline import paths
            from pipeline.nuzlocke.engine import RulesEngine
            from pipeline.nuzlocke.rules import load_rules

            engine = RulesEngine(run.dir, load_rules(run.dir), paths.rom_dir(run.rom_id) / "extracted")
        rec = Recorder(c, p, _LazyTables(), run, saves=SavePolicy(c, run.dir) if run else None, engine=engine)
        _ctx["recorder"], _ctx["recorder_key"] = rec, key
    return rec


def _play(tool: str, args: dict, fn):
    """Run a play tool through the recorder; the tool's own result is unchanged apart from event_ids."""
    def run():
        _get_ctx()
        return _recorder().around(tool, args, fn)
    return _guard(run)


def _guard(fn):
    try:
        return fn()
    except (ProfileError, BridgeError, BridgeTimeout, OSError) as e:
        return {"error": str(e) or type(e).__name__}


def _add_battle_block(ex, out: dict) -> None:
    try:
        block = ex.battle_block()
    except Exception as e:  # noqa: BLE001 - the plain state is still useful
        block = {"error": f"{type(e).__name__}: {e}"}
    if block is not None:
        out["battle"] = block


@mcp.tool()
def get_state(detail: bool = False) -> dict:
    """Current game state: mode, map, position, party. In a battle it also has `battle`: {phase, you: {name, hp, status}, foe: {...}, prompt_kind (when a yes/no prompt is open)}. detail=True adds objects, on-screen text,
    the map's exits (warps and connections) and the nearest walkable tall-grass tiles."""

    def run():
        c, p, ex = _get_ctx()
        st = read_state(c, p)
        if not detail:
            out = st.summary()
            if st.mode == "battle":
                _add_battle_block(ex, out)
            return out
        out = dataclasses.asdict(st)
        if st.mode == "battle":
            _add_battle_block(ex, out)
        if st.mode in ("overworld", "dialogue"):
            world = ex.world_cache.get(c, p, ex.rom, st)
            out["exits"] = exits(world)
            out["tall_grass"] = nearest_tiles(world, (st.x, st.y), is_tall_grass)
        return out

    return _guard(run)


@mcp.tool()
def press_buttons(seq: list[dict]) -> dict:
    """Raw escape hatch: [{"keys": ["A"], "hold": 6, "release": 6}, ...]. Returns frame and state. Recorded as a manual_input event."""

    def run():
        c, p, _ = _get_ctx()
        steps = [
            KeyPress(tuple(s["keys"]), int(s.get("hold", 6)), int(s.get("release", 6)))
            for s in seq
        ]
        frame = c.press(steps)
        return {"frame": frame, "state": read_state(c, p).summary()}

    return _play("press_buttons", {"seq": seq}, lambda: _guard(run))


@mcp.tool()
def walk_to(x: int, y: int, avoid_grass: bool = True, reason: str | None = None) -> dict:
    """Walk to map tile (x, y), re-planning around obstacles and stopping early on a battle, dialogue or map change. A warp/door tile, or an off-map tile next to a connection (e.g. y = -1 for north), can be the target to change maps. Returns {status, reason, ...} with status done/failed/interrupted. Optional `reason`: a short note on why, recorded as a decision event."""
    args = {"x": x, "y": y, "avoid_grass": avoid_grass, "reason": reason}
    return _play("walk_to", args, lambda: _guard(lambda: _with_battle_hint(_get_ctx()[2].walk_to(x, y, avoid_grass=avoid_grass))))


@mcp.tool()
def interact(direction: str | None = None, reason: str | None = None) -> dict:
    """Face direction (up/down/left/right, lowercase; default the current facing) and press A on whatever is there, then advance any dialogue until it ends or a prompt opens. Returns {status, reason, ...} with the text seen. Optional `reason` is recorded as a decision event."""
    return _play("interact", {"direction": direction, "reason": reason}, lambda: _guard(lambda: _with_battle_hint(_get_ctx()[2].interact(direction))))


@mcp.tool()
def advance_dialog() -> dict:
    """Press A through the open dialogue until it closes or a choice prompt opens. Returns {status, reason, ...} with the text seen."""
    return _play("advance_dialog", {}, lambda: _guard(lambda: _with_battle_hint(_get_ctx()[2].advance_dialog())))


@mcp.tool()
def choose(option: int, reason: str | None = None) -> dict:
    """Pick an option in the open prompt menu; option is the 0-based menu index (0 = top entry). Returns {status, reason, ...} after the selection resolves. Optional `reason` is recorded as a decision event."""
    return _play("choose", {"option": option, "reason": reason}, lambda: _guard(lambda: _with_battle_hint(_get_ctx()[2].choose(option))))


@mcp.tool()
def battle_preview() -> dict:
    """Damage numbers for the current battle, read-only (presses nothing; refuses with {"error": ...} outside a battle). `mine` and `theirs` list each side's known moves: minPct/maxPct as % of the target's max HP (`ko` accounts for its current HP), `expected_pct` (average roll x hit chance x chance to act, the number to compare moves by), ko text, hit and crit_chance, `critMaxPct` (max roll on a crit) and secondary `effects`; blocked or useless moves say why. `order` says who moves first and why (speed, priority, Trick Room); `speed` is the plain speed comparison. `act` is each side's chance to act this turn (sleep, paralysis, confusion, flinch). `boosts` are the non-zero stat stages per side ({"you": {"atk": -1}, ...}; absent when none). `conditions` are the statuses, screens, hazards and locks the tracker inferred from battle text and RAM; `field` is weather and terrain. `end_of_turn` is the residual damage and healing expected after the moves. `warnings` flags things that change the call (a foe about to heal, a move lock, uncertain stats). The foe's moves come from RAM and its EVs are inferred, so treat its numbers as estimates. Choose moves from these numbers, then call battle_turn."""
    return _guard(lambda: _get_ctx()[2].battle_preview())


@mcp.tool()
def battle_turn(action: dict, reason: str | None = None) -> dict:
    """Make one battle decision and press through the resulting text. action is exactly one of: {"move": 0-3} (a slot of your active Pokemon), {"switch": 1-5} (a party slot), {"run": true} (wild battles only), {"advance": true} (press A through battle text, e.g. the intro after a battle starts, up to the action menu), or {"evolution": "allow"|"cancel"} (answer an evolution scene it stopped at: allow lets it evolve, cancel presses B to stop it; the scene's packet shows the stats and moves before and after, and cancelling is permanent for that level-up).
    Stops at the next decision: done/turn with the next preview as state_summary (same fields as battle_preview, including `boosts`: non-zero stat stages per side; minPct/maxPct are % of the target's max HP, `ko` accounts for its current HP) when the action menu is back; done/battle_won|battle_lost|ran|caught|foe_fled when the battle ends (state_summary is the overworld state); interrupted/choice_prompt with prompt_kind and text for a prompt (learn_move: call learn_move; use_next, nickname, shift: call answer_prompt); interrupted/evolution with a packet; interrupted/choose_switch at the party menu; interrupted/unknown_screen when the screen is not recognised (nothing is pressed); failed with a reason (not_my_turn, illegal_action, bad_action, menu_desync, not_discovered, timeout) when nothing or only the cursor moved. new_events lists level-ups, learned moves, evolutions and battle_end. Optional `reason` (1-3 sentences: why this move over the others, from the preview numbers) is recorded as a decision event with the preview."""
    return _play("battle_turn", {"action": action, "reason": reason}, lambda: _guard(lambda: _get_ctx()[2].battle_turn(action)))


@mcp.tool()
def catch(ball: str, reason: str | None = None) -> dict:
    """Throw a ball at the wild Pokemon: opens the bag, goes to the Poke Balls pocket, selects `ball` by its in-game name (e.g. "Poké Ball") and uses it. Needs the action menu of a wild battle and that ball in the bag; refuses trainer battles. Stops like battle_turn: done/turn if it broke free (next preview), done/caught when caught, interrupted/choice_prompt for the nickname prompt (answer with answer_prompt), failed/not_discovered if the bag is not yet discovered for this ROM (nothing pressed). The Nuzlocke rules engine refuses the throw (rule_blocked, nothing pressed) when the encounter's area is used, it is a dupe, or the run is over; the result's `rules` block says what it decided. Optional `reason` is recorded as a decision event."""
    return _play("catch", {"ball": ball, "reason": reason}, lambda: _guard(lambda: _get_ctx()[2].catch(ball)))


@mcp.tool()
def learn_move(forget: int | None, reason: str) -> dict:
    """Answer the open "Delete a move to make room for X?" prompt. forget is the move slot 0-3 to replace, or None to keep the current moves and skip the new one. Before choosing, read the prompt packet from the previous result: the new move's coverage against the foe types you expect, STAB, fit with the Pokemon's attack/special stats, what the other moves already cover, and the moves it will learn later. Then give a 1-3 sentence `reason`; it is recorded in the event log. HM moves cannot be forgotten (failed/forget_refused, pick another slot). Stops like battle_turn: done/turn or battle end after the text, or interrupted/choice_prompt if another prompt follows. failed/not_discovered when the forget screen is not yet discovered (nothing pressed)."""
    return _play("learn_move", {"forget": forget, "reason": reason}, lambda: _guard(lambda: _get_ctx()[2].learn_move(forget, reason)))


@mcp.tool()
def answer_prompt(answer: str, reason: str = "") -> dict:
    """Answer a battle yes/no prompt that has no tool of its own: "Use next POKéMON?" (use_next), "Give a nickname to the captured X?" (nickname), "Do you want to change POKéMON?" (shift). answer is "yes" (A) or "no" (B); `reason` is a short note for the log. Refuses (pressing nothing) when no such prompt is open, and for learn-move prompts, which belong to learn_move. After the answer it continues like battle_turn and stops at the next decision, prompt, party menu (choose_switch) or the end of the battle."""
    return _play("answer_prompt", {"answer": answer, "reason": reason}, lambda: _guard(lambda: _get_ctx()[2].answer_prompt(answer, reason)))


@mcp.tool()
def narrate(text: str, mood: str | None = None) -> dict:
    """Say something in your own voice for the run log (the comic writer and the UI read it): what you are thinking, a plan, a reaction. `mood` is an optional one-word tone (tense, proud, worried...). Presses nothing. Needs an active run."""

    def run():
        _get_ctx()
        return _recorder().narrate(text, mood)

    return _guard(run)


if __name__ == "__main__":
    mcp.run()
