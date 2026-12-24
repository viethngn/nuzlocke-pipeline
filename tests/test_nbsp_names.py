"""Two-word names as expansion 1.15 prints them in battle (0x39 between the words), as nuzmode-test-1 logged them."""
from types import SimpleNamespace

from pipeline.battle.hits import HitTracker
from pipeline.rom.charmap import decode_text, encode_text

ITEMS = {"poké ball"}
MOVES = {"defense curl": SimpleNamespace(target="TARGET_USER", secondary=[])}


def _page(head, name):
    return decode_text(encode_text(head)[:-1] + encode_text(name).replace(b"\x00", b"\x39")[:-1] + encode_text("!"))


def test_a_two_word_move_and_ball_are_found_by_name():
    def mon(nick, pers):
        return {"personality": pers, "species": nick, "nickname": nick, "hp": 16, "max_hp": 16}
    snap = {"you": mon("Daphne", 1), "foe": mon("SENTRET", 2)}
    t = HitTracker(is_item=lambda n: n.lower() in ITEMS, move_row=lambda n: MOVES.get(n.lower()))
    assert t.feed(_page("You used ", "POKé BALL"), snap) == [
        {"type": "battle_item", "user": "You", "item": "POKé BALL", "turn": 1}]
    t.feed(_page("The opposing SENTRET used ", "DEFENSE CURL"), snap)
    assert t.take_hits() == []          # a move on its user, and a ball: no hit on ours
