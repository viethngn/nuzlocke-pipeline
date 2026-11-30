"""The start menu reads as dialogue with a prompt open: mark_start_menu names it, summary() shows it (note 344)."""
from types import SimpleNamespace as NS

import pytest

from pipeline.exec.executor import Executor
from pipeline.exec.menus import mark_start_menu
from pipeline.state.reader import GameState


def gs(**kw):
    base = dict(frame=1, mode="dialogue", map_group=0, map_num=1, x=2, y=3, party=[], text="2:36", prompt_open=True,
                cursor=0, box_sig=5)
    return GameState(**{**base, **kw})


def ex_on(screen):
    def read():
        if isinstance(screen, Exception):
            raise screen
        return screen
    return NS(menus=NS(screen=read))


def test_marks_the_open_start_menu_in_place():
    st = gs()
    assert mark_start_menu(st, ex_on("start_menu")) is st and st.screen == "start_menu"
    assert st.mode == "dialogue"          # the mode stays: only the view renames it


@pytest.mark.parametrize("st, screen", [
    (gs(), RuntimeError("menus not discovered")),          # unreadable menus: the plain read stands
    (gs(), "party_menu"),
    (gs(), "overworld"),
    (gs(prompt_open=False), "start_menu"),                # no prompt: never even asked
    (gs(mode="overworld", prompt_open=False, text=""), "start_menu"),
    (gs(mode="overworld"), "start_menu"),
    (gs(screen="match_call"), "start_menu"),              # another screen already named
])
def test_leaves_other_states_alone(st, screen):
    before = st.summary()
    assert mark_start_menu(st, ex_on(screen)) is st
    assert st.summary() == before and st.screen in (None, "match_call")


def test_not_asked_without_a_prompt():
    asked = []
    mark_start_menu(gs(prompt_open=False), NS(menus=NS(screen=lambda: asked.append(1))))
    mark_start_menu(gs(screen="match_call"), NS(menus=NS(screen=lambda: asked.append(1))))
    assert asked == []


def test_summary_shows_a_menu():
    out = gs(screen="start_menu").summary()
    assert out["mode"] == "menu" and out["menu"] == "start"
    for k in ("text", "prompt_open", "cursor", "screen", "box_sig", "call_waits"):
        assert k not in out, k


@pytest.mark.parametrize("st", [gs(), gs(screen="match_call"), gs(mode="overworld", prompt_open=False, text="")])
def test_summary_of_other_states_unchanged(st):
    out = st.summary()
    assert out["mode"] == st.mode and "menu" not in out


def test_executor_state_is_the_marked_state():
    ex = Executor(NS(), None, None, reader=lambda c, p: gs())
    ex._menus_cache = NS(screen=lambda: "start_menu")
    s = ex._state()
    assert s.screen == "start_menu" and s.summary()["mode"] == "menu"
    ex._menus_cache = NS(screen=lambda: "party_menu")
    assert ex._state().screen is None       # a fresh read each call: the earlier mark does not stick
