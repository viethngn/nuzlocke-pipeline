"""Battle text rules: the ROM's templates (extracted/battle_text.json), today's literals as the fallback."""
import json

from pipeline import paths
from pipeline.battle.hits import HitTracker, _effectiveness
from pipeline.battle.screen import is_prompt, prompt_kind
from pipeline.battle.texts import FALLBACK, KEYS, MOVE_REFUSALS, Texts, load_texts, template_regex

# made-up wordings: a ROM whose strings are not today's English
DATA = {"strings": {"STRINGID_GOTAWAYSAFELY": "{B_PLAYER_NAME} slipped away!\\p",
                    "STRINGID_PKMNMOVEISDISABLED": "{B_ATK_NAME_WITH_PREFIX}'s {B_CURRENT_MOVE}\nis disabled!\\p",
                    "STRINGID_PKMNCANTUSEMOVETAUNT": "{B_ATK_NAME_WITH_PREFIX} can't use\n{B_CURRENT_MOVE} after the Taunt!\\p",
                    "STRINGID_USENEXTPKMN": "Send in another one?",
                    "STRINGID_SUPEREFFECTIVE": "A crushing blow!",
                    "STRINGID_PKMNSITEMRESTOREDHPALITTLE": "{B_SCR_ACTIVE_NAME_WITH_PREFIX} ate a bit of its\n{B_LAST_ITEM}!"},
        "other": {"trainer_intro": {"addr": "0x0", "template": "{B_TRAINER1_CLASS} {B_TRAINER1_NAME}\nchallenges you!\\p"}}}


def test_without_the_file_every_key_is_todays_literal(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "ROMS", tmp_path)
    tx = load_texts("none")
    assert tx is FALLBACK and {tx.basis(k) for k in KEYS} == {"fallback"}
    assert tx.match("got_away", "got away safely!") and not tx.match("got_away", "hero slipped away!")
    assert tx.any(MOVE_REFUSALS, "zubat fell for the taunt!")     # today's literal is wider than the refusal
    assert load_texts(None) is FALLBACK


def test_the_file_gives_the_roms_rules_and_the_rest_stay_on_their_fallback(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "ROMS", tmp_path)
    (tmp_path / "r" / "extracted").mkdir(parents=True)
    (tmp_path / "r" / "extracted" / "battle_text.json").write_text(json.dumps(DATA))
    tx = load_texts("r")
    assert tx.basis("got_away") == "rom" and tx.basis("trainer_intro") == "rom" and tx.basis("lost_whited_out") == "fallback"
    assert tx.match("got_away", "HERO slipped away!") and not tx.match("got_away", "hero got away!")
    assert tx.match("got_away", "Got away safely!")      # also the fallback: a name with "!" breaks the ROM rule
    assert tx.match("trainer_intro", "YOUNGSTER JOEY challenges you!").groups() == ("YOUNGSTER", "JOEY")
    # the refusal only, never the status line holding the same word
    assert tx.any(MOVE_REFUSALS, "foe zubat can't use tackle after the taunt!")
    assert not tx.any(MOVE_REFUSALS, "zubat fell for the taunt!") and not tx.any(MOVE_REFUSALS, "zubat's tackle was disabled!")


def test_a_placeholder_at_the_start_takes_the_prefix_and_never_a_sentence_before():
    rx = template_regex("{B_DEF_NAME_WITH_PREFIX} fainted!\\p")
    assert rx.search("Foe Zubat fainted!").group(1) == "Foe Zubat"
    assert rx.search("Zubat fainted! Foe Golbat fainted!").group(1) == "Zubat"
    assert rx.search("It hurt itself in confusion! Mr. Mime fainted!").group(1) == "Mr. Mime"
    assert rx.search("Zubat is fainting") is None


def test_a_placeholder_at_the_end_and_a_two_page_template_match_the_line_and_nothing_wider():
    assert template_regex("Go! {B_BUFF1}").search("Go! KELPIE! Foe used X!").group(1) == "KELPIE"
    rx = template_regex("{B_TRAINER1_CLASS} {B_TRAINER1_NAME} is\nabout to use {B_BUFF2}.\\pWill {B_PLAYER_NAME} change\nPOKéMON?")
    m = rx.search("youngster joey is about to use mr. mime. will hero change pokémon?")
    assert m and m.groups() == ("youngster", "joey", "mr. mime", "hero")
    assert rx.search("youngster joey is about to use mr. mime.") is None        # its first page alone
    assert rx.search("joey is about to use zubat! will hero change pokémon?") is None   # no "!" inside a placeholder


def test_prompts_and_effectiveness_read_the_roms_wording():
    tx = Texts(DATA)
    assert prompt_kind("Send in another one?", tx) == "use_next" and prompt_kind("Send in another one?") == "yes_no"
    assert prompt_kind("Use next POKéMON?", tx) == "use_next"       # a prompt also keeps its fallback
    assert is_prompt("Send in another one?", "paging", True, tx) and not is_prompt("Send in another one?", "paging", True)
    assert _effectiveness("a crushing blow!", tx) == "super" and _effectiveness("a crushing blow!") is None
    assert _effectiveness("it's super effective!") == "super"


def test_a_heal_line_in_the_roms_wording_is_a_residual_heal():
    t = HitTracker()
    assert t._residual("Foe Zubat ate a bit of its Leftovers!") is None
    t.texts = Texts(DATA)
    assert t._residual("Foe Zubat ate a bit of its Leftovers!") == ("Foe Zubat", "item", True, 16)
    assert HitTracker()._residual("Zubat's Leftovers restored its HP a little!") == ("Zubat", "item", True, 16)


def test_the_rules_carry_the_roms_phrase_check():
    assert Texts({**DATA, "phrase_check": {"loaf": False}}).phrase_check == {"loaf": False}
    assert FALLBACK.phrase_check == {} and Texts(DATA).phrase_check == {}     # no file / no key: all confirmed


def test_a_name_with_a_bang_or_a_question_mark_keeps_the_fallback_rule():
    tx = Texts({"strings": {"STRINGID_PKMNGREWTOLV": "{B_BUFF1} grew to\nLV. {B_BUFF2}!{WAIT_SE}\\p",
                            "STRINGID_PLAYERWHITEOUT": "{B_PLAYER_NAME} is out of\nusable POKéMON!\\p",
                            "STRINGID_ENEMYABOUTTOSWITCHPKMN":
                                "{B_TRAINER1_CLASS} {B_TRAINER1_NAME} is\nabout to use {B_BUFF2}.\\pWill {B_PLAYER_NAME} "
                                "change\nPOKéMON?"}})
    assert tx.match("grew_to", "zap! grew to lv. 17!").groups() == ("zap!", "17")
    assert tx.match("lost_out_of_usable", "zap! is out of usable pokémon!")
    assert prompt_kind("Youngster Joey is about to use Zubat. Will Zap! change POKéMON?", tx) == "shift"
    assert not tx.match("trying_to_learn", "zap! grew to lv. 17!")      # other keys: the ROM rule alone


def test_an_owner_before_s_takes_the_whole_name():
    t = HitTracker()
    t.texts = Texts({"strings": {"STRINGID_PKMNSITEMRESTOREDHPALITTLE":
                                 "{B_SCR_ACTIVE_NAME_WITH_PREFIX}'s {B_LAST_ITEM}\nrestored its HP a little!"}})
    assert t._residual("Sam's Cove's Leftovers restored its HP a little!") == ("Sam's Cove", "item", True, 16)
