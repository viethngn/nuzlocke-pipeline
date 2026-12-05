"""bridge.lua: a reply whose send fails drops the client, and drop_client pumps the next client's job. The caller must
not then clear `current`, or that job (maybe a held press) is lost with no reply. No Lua runtime here: the guard is
checked in the source (shortcut: text check, upgrade to a Lua harness if one is added)."""
import re
from pathlib import Path

SRC = (Path(__file__).resolve().parent.parent / "pipeline" / "bridge" / "bridge.lua").read_text()


def _body(start: str) -> str:
    i = SRC.index(start)
    return SRC[i:SRC.index("\nend", i)]


def test_pump_clears_current_only_when_it_is_still_the_finished_job():
    body = _body("local function pump()")
    assert "local job = current" in body and "if current == job then current = nil end" in body
    assert not re.search(r"run_job\(current\)\) then return end\s*current = nil", body)


def test_frame_error_branch_clears_current_only_when_it_is_still_that_job():
    body = SRC[SRC.index('callbacks:add("frame"'):]
    err = body[body.index("if not ok then"):body.index("elseif done then")]
    assert "if current == job then current = nil end" in err and "\n            current = nil" not in err
