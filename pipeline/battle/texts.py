"""Battle text rules built from the ROM's own battle strings (`extracted/battle_text.json`, `nuz extract --only
battle_text`), today's English literals only as the fallback.

A key's template is turned into a regex: each placeholder `{B_*}` is a lazy group that never crosses the end of a sentence
(a name at the start also takes the "Foe " / "Wild " prefix the ROM renders before it), a line or page break
(`\\n`, `\\l`, `\\p`) is any whitespace, case is ignored, and a template that starts with a placeholder starts at the
line's start or after a sentence's end. A key with no template on this ROM (no file, an old extraction, a string the
step does not carry) matches with its fallback, which is exactly today's rule.
"""

from __future__ import annotations

import json
import re

# our key -> (the STRINGID_* name in `strings` or the `other` key of battle_text.json, None when the ROM's string is
# not carried; the fallback regex: today's literal, searched in the text each site searches)
KEYS: dict[str, tuple[str | None, str]] = {
    # the battle's questions (PROMPTS)
    "delete_a_move": ("STRINGID_TRYTOLEARNMOVE3", "delete a move"),
    "make_room_for": ("STRINGID_TRYTOLEARNMOVE3", "make room for"),
    "stop_learning": ("STRINGID_STOPLEARNINGMOVE", "stop learning"),
    # the same two questions, for the move they name (move_in)
    "learn_which": ("STRINGID_TRYTOLEARNMOVE3", r"make room for (.+?)\?"),
    "stop_which": ("STRINGID_STOPLEARNINGMOVE", r"stop learning (.+?)\?"),
    "use_next": ("STRINGID_USENEXTPKMN", "use next pok"),
    "change_pokemon": ("STRINGID_ENEMYABOUTTOSWITCHPKMN", "change pok"),
    "give_a_nickname": ("STRINGID_GIVENICKNAMECAPTURED", "give a nickname"),
    "nickname_to_the": ("STRINGID_GIVENICKNAMECAPTURED", "nickname to the"),
    # a catch with a full party (expansion, GEN_7 on); no extraction carries STRINGID_SENDCAUGHTMONPARTYORBOX yet
    "add_to_party": (None, r"^add .+? to your party\?"),
    # level-up, Pokédex page, learning, evolution
    "grew_to": ("STRINGID_PKMNGREWTOLV", r"^(.+?) grew to lv\. ?(\d+)"),
    "dex_added": ("STRINGID_PKMNDATAADDEDTODEX", r"^.+? data was added to the pok[eé]dex"),
    "trying_to_learn": ("STRINGID_TRYTOLEARNMOVE1", r"([^.!?…]+?) is trying to learn"),
    "evolving": (None, "is evolving"),          # the evolution scene's string is outside the battle strings
    # intros
    # the wild intros are pool strings named only by their address: both wordings
    "appeared": (None, "appeared!|you encountered a wild "),
    "trainer_intro": ("trainer_intro", r"(?:^|\s)would like to battle"),
    "two_trainers_intro": ("two_trainers_intro", r"(?:^|\s)want to battle"),
    "challenged_by": (None, r"you\s+are\s+challenged\s+by\s+([^!]+)!"),     # an intro naming one or both trainers last
    # move refusals (the game's answer to a move it will not take)
    "no_pp": ("STRINGID_NOPPLEFT", "no pp"),
    "no_moves": ("STRINGID_PKMNHASNOMOVESLEFT", "no move"),
    "disabled": ("STRINGID_PKMNMOVEISDISABLED", "disabled"),
    "gravity": ("STRINGID_GRAVITYPREVENTSUSAGE", "can't use"),
    "throat_chop": ("STRINGID_PKMNCANTUSEMOVETHROATCHOP", "can't use"),
    "cannot_use": ("STRINGID_POKEMONCANNOTUSEMOVE", "cannot use"),
    "cant_select": (None, "can't select"),
    "taunt": ("STRINGID_PKMNCANTUSEMOVETAUNT", "taunt"),
    "torment": ("STRINGID_PKMNCANTUSEMOVETORMENT", "torment"),
    "imprison": ("STRINGID_PKMNCANTUSEMOVESEALED", "imprison"),
    "encore": (None, "encore"),                 # no Encore refusal string: the game holds the move instead
    "choice": (None, "choice"),
    "belch": ("STRINGID_BELCHCANTSELECT", "cannot be used"),
    "cannot_be_used": ("STRINGID_CURRENTMOVECANTSELECT", "cannot be used"),
    # switch refusals: party-menu strings, outside the battle strings
    "cant_be_switched_out": (None, "can't be switched out"),
    "prevents_switching": (None, "prevents switching"),
    "is_preventing_switching": (None, "is preventing switching"),   # 1.15.2 (hns src/battle_message.c:75)
    "cant_switch": (None, "can't switch"),
    "already_in_battle": (None, "already in battle"),
    "already_selected": (None, "already been selected"),
    # the end of a battle
    "lost_out_of_usable": ("STRINGID_PLAYERWHITEOUT", "is out of usable"),
    "lost_blacked_out": (None, "blacked out"),
    "lost_whited_out": ("STRINGID_PLAYERPAIDPRIZEMONEY", "whited out"),
    "lost_panicked": ("STRINGID_PLAYERWHITEOUT2", "panicked and lost"),
    "run_failed": (None, "couldn't get away"),
    "got_away": ("STRINGID_GOTAWAYSAFELY", "got away safely"),
    "foe_fled": ("STRINGID_WILDPKMNFLED", r"^(?=.*fled!)(?=.*wild)|wild [^!?.]* fled from"),
    "fled_from": ("STRINGID_PKMNFLEDFROMBATTLE", "fled from"),
    "fled_using_its": ("STRINGID_PKMNFLEDUSINGITS", "fled using"),
    "fled_using": ("STRINGID_PKMNFLEDUSING", "fled using"),
    "target_fainted": ("STRINGID_TARGETFAINTED", r"^wild .+ fainted!"),
    "attacker_fainted": ("STRINGID_ATTACKERFAINTED", r"^wild .+ fainted!"),
    "defeated": ("STRINGID_PLAYERDEFEATEDTRAINER1", "defeated"),
    "two_defeated": ("STRINGID_TWOENEMIESDEFEATED", "defeated"),
    "referee_defeated": ("STRINGID_DEFEATEDOPPONENTBYREFEREE", "defeated"),
    "prize_money": ("STRINGID_PLAYERGOTMONEY", "for winning"),
    # hits: effectiveness and the heal lines, in hits.HEAL_RE's old order
    "super_effective": ("STRINGID_SUPEREFFECTIVE", "super effective"),
    "heal_ingrain": ("STRINGID_PKMNABSORBEDNUTRIENTS", r"^(.+?) absorbed nutrients with its roots"),
    "heal_aqua_ring": ("STRINGID_AQUARINGHEAL", r"^aqua ring restored (.+?)'s hp"),
    "heal_little_item": ("STRINGID_PKMNSITEMRESTOREDHPALITTLE", r"^(.+)'s (.+?) restored its hp a little"),
    "heal_little_ability": ("STRINGID_PKMNSXRESTOREDHPALITTLE2", r"^(.+)'s (.+?) restored its hp a little"),
    "heal_ability": ("STRINGID_PKMNRESTOREDHPUSING", r"^(.+?) restored hp using its "),
    "heal_berry": ("STRINGID_PKMNSITEMRESTOREDHEALTH", r"^(.+)'s (.+?) restored health"),
    # a move healing its own user (Roost, Recover, Rest): the page of the record hits.py writes from the HP change
    "heal_move": ("STRINGID_PKMNREGAINEDHEALTH", r"^(.+?) regained health"),
    "heal_rest": ("STRINGID_PKMNSLEPTHEALTHY", r"^(.+?) slept and became healthy"),
}

PROMPTS = (("delete_a_move", "learn_move"), ("make_room_for", "learn_move"), ("stop_learning", "stop_learning"),
           ("use_next", "use_next"), ("change_pokemon", "shift"), ("give_a_nickname", "nickname"),
           ("nickname_to_the", "nickname"), ("add_to_party", "add_to_party"))
MOVE_REFUSALS = ("no_pp", "no_moves", "disabled", "gravity", "throat_chop", "cannot_use", "cant_select", "taunt",
                 "torment", "imprison", "encore", "choice", "belch", "cannot_be_used")
SWITCH_REFUSALS = ("cant_be_switched_out", "prevents_switching", "is_preventing_switching", "cant_switch",
                   "already_in_battle", "already_selected")
LOST = ("lost_out_of_usable", "lost_blacked_out", "lost_whited_out", "lost_panicked")
WON = ("defeated", "two_defeated", "referee_defeated", "prize_money")
PLAYER_FLED = ("fled_from", "fled_using_its", "fled_using")
FAINTED = ("target_fainted", "attacker_fainted")
HEALS = ("heal_ingrain", "heal_aqua_ring", "heal_little_item", "heal_little_ability", "heal_ability", "heal_berry")
SELF_HEALS = ("heal_move", "heal_rest")

# keys whose fallback literal was never wrong: a name with "!" or "?" (the naming keyboard has both) breaks the ROM
# rule's placeholder, so either rule matches
EITHER = frozenset(("learn_which", "stop_which", "grew_to", "dex_added", "got_away", *LOST, *WON, *(k for k, _ in PROMPTS)))

_PART = re.compile(r"\{B_\w+\}")
_BREAK = re.compile(r"\n|\\[lp]")
# a name may hold "!" or "?" inside it or at its end ("ZAP!"), but one before a space and more words ends a sentence
NAME = r"((?:[^!?]|[!?](?=\S))+?[!?]*)"
OWNER = r"([^!?]+)"         # a placeholder before "'s" takes the last one: "Sam's Cove's Leftovers"


def template_regex(template: str) -> re.Pattern:
    """A battle string template -> its matcher (see the module docstring)."""
    t = _BREAK.sub(" ", template).strip()
    parts, pos = [], 0
    for m in _PART.finditer(t):
        parts += [re.sub(r"\\\s+|\s+", r"\\s+", re.escape(t[pos:m.start()])),
                  OWNER if t[m.end():].startswith("'s") else NAME]
        pos = m.end()
    parts.append(re.sub(r"\\\s+|\s+", r"\\s+", re.escape(t[pos:])))
    rx = "".join(parts)
    if t.startswith("{"):
        rx = r"(?:^|(?<=[.!?…]\s))" + rx
    if t.endswith("}"):
        rx += r"(?=[!?]|$)"
    return re.compile(rx, re.I)


class Texts:
    """Every key's rule for one ROM: its template's regex, else its fallback literal."""

    def __init__(self, data: dict | None = None):
        strings, other = (data or {}).get("strings") or {}, (data or {}).get("other") or {}
        # does each hand-written phrase fragment occur in the ROM's battle strings; {} (no file): all confirmed
        self.phrase_check: dict = (data or {}).get("phrase_check") or {}
        self._rules: dict[str, re.Pattern] = {}
        self._basis: dict[str, str] = {}
        self._either: dict[str, re.Pattern] = {}
        for key, (src, fallback) in KEYS.items():
            tpl = strings.get(src) or (other.get(src) or {}).get("template") if src else None
            self._basis[key] = "rom" if tpl else "fallback"
            self._rules[key] = template_regex(tpl) if tpl else re.compile(fallback, re.I)
            if tpl and key in EITHER:
                self._either[key] = re.compile(fallback, re.I)

    def match(self, key: str, line: str) -> re.Match | None:
        line = line or ""
        return self._rules[key].search(line) or (self._either[key].search(line) if key in self._either else None)

    def move_in(self, key: str, line: str) -> str | None:
        """The move a learn question names (`learn_which`, `stop_which`): its last name, a template may put the
        Pokémon before it."""
        m = self.match(key, line)
        # "having X learn Y": a nickname may itself hold " learn ", no move does
        return re.split(r"(?:^|\s)learn\s", m[m.lastindex], flags=re.I)[-1].strip() if m else None

    def any(self, keys, line: str) -> bool:
        return any(self.match(k, line) for k in keys)

    def basis(self, key: str) -> str:
        """"rom" when the key's rule is the ROM's template, "fallback" when it is today's literal."""
        return self._basis[key]


FALLBACK = Texts()


def load_texts(rom_id: str | None) -> Texts:
    """The ROM's rules from its extracted battle_text.json; no file (or no ROM id): every key on its fallback."""
    from pipeline import paths

    try:
        return Texts(json.loads((paths.rom_dir(rom_id) / "extracted" / "battle_text.json").read_text()))
    except (OSError, ValueError, TypeError):
        return FALLBACK
