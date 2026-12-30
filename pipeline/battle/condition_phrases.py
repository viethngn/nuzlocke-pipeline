"""Battle-text phrases for the conditions tracker (D-063/D-065).

Same convention as `field.py`: every phrase carries `rom`, the longest placeholder-free fragment of the
string as stored in Seaglass 3.0 (`\\n` for a line break), or None when it is only a fallback for another
hack or the expansion wording. `tests/test_condition_phrases_rom.py` re-checks every `rom` fragment.

The ROM stores names and sides as placeholders, so a rendered line is "<Foe |Wild |Ally |>NAME's MOVE was
disabled!" (prefix for the opponent only) and side words ("your team", "the opposing team") come from the
placeholder for team-wide effects. `who` says which side a phrase is about:
  first   the battler named first on the line (the victim for "X was seeded!", the user for "X planted ...")
  other   the opponent of that battler ("X made Y drowsy!", "X laid a CURSE on Y!")
  line    the side words on the line (hazards, team effects)
  fo      first, and when that side has none of the thing, the other (Rapid Spin vs Defog)
  both    both battlers (Perish Song)
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class CP:
    kind: str          # vol_start | vol_end | side_start | side_end | field_start | field_end | clear_hazard | hidden
    name: str          # tracked name ("taunt", "spikes", "gravity", ...)
    match: str         # lowercase substring of the whitespace-normalised line
    rom: str | None    # ROM fragment this was confirmed against (None = fallback only)
    who: str = "first"
    also: tuple = ()   # extra substrings that must all be present
    not_: tuple = ()   # substrings that must be absent
    turns: int | None = None   # turns left at the start (Gen 9 duration)
    lasts: str | None = None   # display when the length is not fixed ("4-5")
    approx: bool = False       # an item/ability can change the length


P = CP

# -- volatiles: start (or "is still active" lines, which are idempotent)
VOL_START: tuple[CP, ...] = (
    P("vol_start", "leech_seed", "was seeded!", "was seeded!"),
    P("vol_start", "leech_seed", "health is sapped by leech seed", "sapped by LEECH SEED!"),
    P("vol_start", "taunt", "fell for the taunt!", "fell for\\nthe Taunt!", turns=3),
    P("vol_start", "encore", "got an encore!", "got\\nan ENCORE!", turns=3),
    P("vol_start", "torment", "was subjected to torment!", "to torment!"),
    P("vol_start", "torment", "is tormented!", "is tormented!"),
    P("vol_start", "infatuation", "fell in love!", "fell in love!"),
    P("vol_start", "infatuation", "is in love with", "is in love\\nwith"),
    P("vol_start", "infatuation", "fell in love from the", "fell in love\\nfrom the"),
    P("vol_start", "confusion", "became confused!", "became\\nconfused!", lasts="2-5"),
    P("vol_start", "confusion", "became confused due to fatigue", "became\\nconfused due to fatigue!",
      lasts="2-5"),
    P("vol_start", "confusion", "is confused!", "is\\nconfused!", lasts="2-5"),
    P("vol_start", "uproar", "caused an uproar!", "caused\\nan UPROAR!", turns=3),
    P("vol_start", "uproar", "is making an uproar!", "is making\\nan UPROAR!", turns=3),
    P("vol_start", "drowsy", "drowsy!", "drowsy!", who="other", also=("made",), turns=2),
    P("vol_start", "cant_escape", "can't escape now!", "can't\\nescape now!"),
    P("vol_start", "octolock", "can no longer escape because of", "can no longer escape\\nbecause of",
      also=("octolock",)),
    P("vol_start", "cant_escape", "can no longer escape because of", "can no longer escape\\nbecause of",
      not_=("octolock",)),
    P("vol_start", "no_retreat", "can no longer escape because it used",
      "can no longer escape\\nbecause it used"),
    P("vol_start", "bound", "was squeezed by", "was squeezed by", lasts="4-5", approx=True),
    P("vol_start", "bound", "got trapped by a snap trap", "got trapped\\nby a snap trap!", lasts="4-5",
      approx=True),
    P("vol_start", "bound", "was trapped in the vortex", "was trapped\\nin the vortex!", lasts="4-5",
      approx=True),
    P("vol_start", "bound", "was trapped by sand tomb", "was trapped\\nby SAND TOMB!", lasts="4-5",
      approx=True),
    P("vol_start", "bound", "was wrapped by", "was WRAPPED by", lasts="4-5", approx=True),
    P("vol_start", "bound", "clamped", "CLAMPED", lasts="4-5", approx=True),
    P("vol_start", "bound", "has been afflicted with an infestation", "has been afflicted\\nwith an infestation by",
      lasts="4-5", approx=True),
    P("vol_start", "bound", "became trapped by swirling magma", "became\\ntrapped by swirling magma!",
      lasts="4-5", approx=True),
    P("vol_start", "curse", "laid a curse on", "laid a CURSE on", who="other"),
    P("vol_start", "curse", "is afflicted by the curse!", "is afflicted\\nby the CURSE!"),
    P("vol_start", "nightmare", "fell into a nightmare!", "fell into\\na NIGHTMARE!"),
    P("vol_start", "nightmare", "is locked in a nightmare!", "is locked\\nin a NIGHTMARE!"),
    P("vol_start", "substitute", "made a substitute!", "made\\na SUBSTITUTE!"),
    P("vol_start", "substitute", "already has a substitute!", "already\\nhas a SUBSTITUTE!"),
    P("vol_start", "ingrain", "planted its roots!", "planted its roots!"),
    P("vol_start", "ingrain", "absorbed nutrients with its roots", "absorbed\\nnutrients with its roots!"),
    P("vol_start", "aqua_ring", "veil of water!", "veil of water!"),
    P("vol_start", "salt_cure", "is being salt cured!", "is being salt cured!"),
    P("vol_start", "syrup_bomb", "got covered in sticky syrup!", "in sticky syrup!", turns=3),
    P("vol_start", "focus_energy", "is getting pumped!", "is getting\\npumped!"),
    P("vol_start", "gastro_acid", "ability was suppressed!", "ability\\nwas suppressed!"),
    P("vol_start", "smack_down", "fell straight down!", "fell\\nstraight down!"),
    P("vol_start", "magnet_rise", "levitated on electromagnetism!", "levitated on\\nelectromagnetism!",
      turns=5),
    P("vol_start", "telekinesis", "was hurled into the air!", "was hurled\\ninto the air!", turns=3),
    P("vol_start", "heal_block", "was prevented from healing!", "prevented from healing!", turns=5),
    P("vol_start", "embargo", "can't use items anymore!", "can't use\\nitems anymore!", turns=5),
    P("vol_start", "charge", "began charging power!", "began\\ncharging power!", turns=2),
    P("vol_start", "laser_focus", "concentrated intensely!", "concentrated intensely!", turns=2),
    P("vol_start", "throat_chop", "due to throat chop!", "due to Throat Chop!", turns=2, approx=True),
    P("vol_start", "power_trick", "switched its attack and defense!", "Attack and Defense!"),
    P("vol_start", "imprison", "sealed the opponent's move(s)!", "sealed the\\nopponent's move(s)!"),
    P("vol_start", "bide", "is storing energy!", "is storing\\nenergy!"),
    P("vol_start", "destiny_bond", "is trying to take its foe with it!",
      "is trying\\nto take its foe with it!"),
    P("vol_start", "tar_shot", "became weaker to fire!", "weaker to fire!"),
    P("vol_start", "transformed", "transformed into", "transformed\\ninto", not_=("type", "using")),
    P("vol_start", "foresight", "was identified!", "was\\nidentified!"),
    P("vol_start", "foresight", "identified", "identified\\n", who="other", not_=("was identified",)),
)

# -- volatiles: end
VOL_END: tuple[CP, ...] = (
    P("vol_end", "taunt", "shook off the taunt!", "shook off\\nthe taunt!"),
    P("vol_end", "taunt", "wore off", "wore off!", also=("taunt",)),
    P("vol_end", "encore", "encore ended!", "ENCORE\\nended!"),
    P("vol_end", "encore", "wore off", "wore off!", also=("encore",)),
    P("vol_end", "disable", "is disabled no more!", "is disabled\\nno more!"),
    P("vol_end", "torment", "tormented no more!", "tormented no more!"),
    P("vol_end", "infatuation", "got over its infatuation!", "its infatuation!"),
    P("vol_end", "confusion", "snapped out of confusion!", "out of confusion!"),
    P("vol_end", "uproar", "calmed down.", "calmed down."),
    P("vol_end", "heal_block", "cured of its heal block!", "its heal block!"),
    P("vol_end", "heal_block", "wore off", "wore off!", also=("heal block",)),
    P("vol_end", "embargo", "can use items again!", "use items again!"),
    P("vol_end", "throat_chop", "can use sound-based moves again!", "sound-based moves again!"),
    P("vol_end", "telekinesis", "freed from the telekinesis!", "from the telekinesis!"),
    P("vol_end", "magnet_rise", "wore off", "wore off!", also=("electromagnetism",)),
    P("vol_end", "magnet_rise", "wore off", "wore off!", also=("magnet rise",)),
    P("vol_end", "bound", "was freed from", "was freed\\nfrom", not_=("sky drop", "telekinesis")),
    P("vol_end", "bound", "got free of", "got free of"),
    P("vol_end", "leech_seed", "shed leech seed!", "shed\\nLEECH SEED!"),
    P("vol_end", "leech_seed", "got free of", "got free of"),
    P("vol_end", "substitute", "substitute faded!", "SUBSTITUTE faded!"),
    P("vol_end", "bide", "unleashed energy!", "unleashed\\nenergy!"),
    P("vol_end", "drowsy", "fell asleep!", "fell asleep!"),
    P("vol_end", "drowsy", "went to sleep!", "went\\nto sleep!"),
    P("vol_end", "nightmare", "woke up!", "woke up!"),
)

# -- side-wide: hazards and extra team effects (screens/tailwind/safeguard/mist stay in field.py)
SIDE: tuple[CP, ...] = (
    P("side_start", "spikes", "spikes were scattered all around", "Spikes were scattered all around",
      who="line", not_=("poison",)),
    P("side_start", "spikes", "spikes were scattered on the ground", None, who="line", not_=("poison",)),
    P("side_start", "toxic_spikes", "poison spikes were scattered", "Poison Spikes were scattered all",
      who="line"),
    P("side_start", "stealth_rock", "pointed stones float in the air", "Pointed stones float in the air",
      who="line"),
    P("side_start", "sticky_web", "a sticky web spreads out", "A sticky web spreads out on the",
      who="line"),
    P("side_start", "sticky_web", "a sticky web has been laid out", None, who="line"),
    P("side_start", "steelsurge", "sharp-pointed steel floats", "Sharp-pointed steel floats", who="line"),
    P("side_start", "steelsurge", "sharp-pointed pieces of steel started floating", None, who="line"),
    P("side_end", "spikes", "spikes disappeared from the ground", "spikes disappeared from\\nthe ground",
      who="line", not_=("poison",)),
    P("side_end", "toxic_spikes", "poison spikes disappeared", "poison spikes disappeared", who="line"),
    P("side_end", "stealth_rock", "pointed stones disappeared", "pointed stones disappeared", who="line"),
    P("side_end", "sticky_web", "sticky web has disappeared", "sticky web has disappeared from",
      who="line"),
    P("side_end", "steelsurge", "sharp steel disappeared", "sharp steel disappeared from", who="line"),
    P("side_end", "steelsurge", "pieces of steel surrounding", None, who="line", also=("disappeared",)),
    P("clear_hazard", "spikes", "blew away spikes!", "blew away\\nspikes!", who="fo"),
    P("clear_hazard", "toxic_spikes", "blew away toxic spikes!", "blew away\\nToxic Spikes!", who="fo"),
    P("clear_hazard", "sticky_web", "blew away sticky web!", "blew away\\nSticky Web!", who="fo"),
    P("clear_hazard", "stealth_rock", "blew away stealth rock!", "blew away\\nStealth Rock!", who="fo"),
    P("clear_hazard", "steelsurge", "blew away sharp steel!", "blew away\\nsharp steel!", who="fo"),
    # used on turn T it lands at the end of T + 2, on whoever is there: 1 left = at the end of this turn
    P("side_start", "future_sight", "foresaw an attack!", "foresaw\\nan attack!", who="other", turns=3),
    P("side_start", "future_sight", "as its destiny!", "as its destiny!", who="other", also=(" chose ",), turns=3),
    P("side_end", "future_sight", " attack!", None, also=(" took the ",), not_=("took the attack!",)),
    P("side_start", "lucky_chant", "from critical hits!", "from critical hits!", who="line",
      also=("shielded",), turns=5),
    P("side_end", "lucky_chant", "lucky chant wore off!", "Lucky Chant\\nwore off!", who="line"),
    P("side_start", "rainbow", "a rainbow appeared in the sky", "A rainbow appeared in the sky", who="line",
      turns=4),
    P("side_end", "rainbow", "rainbow on", "The rainbow on", who="line", also=("disappeared",)),
    P("side_start", "sea_of_fire", "a sea of fire enveloped", "A sea of fire enveloped", who="line",
      turns=4),
    P("side_end", "sea_of_fire", "sea of fire around", "The sea of fire around", who="line",
      also=("disappeared",)),
    P("side_start", "swamp", "a swamp enveloped", "A swamp enveloped", who="line", turns=4),
    P("side_end", "swamp", "swamp around", "The swamp around", who="line", also=("disappeared",)),
    P("side_start", "gmax_vine_lash", "team got trapped with vines!", "team got trapped\\nwith vines!",
      who="line", turns=4),
    P("side_start", "gmax_vine_lash", "pokémon got trapped with vines!", None, who="line", turns=4),
    P("side_start", "gmax_cannonade", "caught in a vortex of water!", "caught\\nin a vortex of water!",
      who="line", turns=4),
    P("side_start", "gmax_wildfire", "team was surrounded by flames!", "team was surrounded\\nby flames!",
      who="line", turns=4),
    P("side_start", "gmax_wildfire", "pokémon were surrounded by fire!", None, who="line", turns=4),
    P("side_start", "gmax_volcalith", "team was surrounded by rocks!", "team was surrounded\\nby rocks!",
      who="line", turns=4),
    P("side_start", "gmax_volcalith", "pokémon became surrounded by rocks!", None, who="line", turns=4),
)

# -- field-wide
FIELD: tuple[CP, ...] = (
    P("field_start", "gravity", "gravity intensified!", "Gravity intensified!", turns=5),
    P("field_end", "gravity", "gravity returned to normal!", "Gravity returned to normal!"),
    P("field_start", "wonder_room", "defense and sp. def stats are swapped",
      "Defense and Sp. Def stats are swapped!", turns=5, also=("bizarre area",)),
    P("field_end", "wonder_room", "wonder room wore off", "Wonder Room wore off"),
    P("field_start", "magic_room", "held items lose their effects", "held items lose their effects!",
      turns=5, also=("bizarre area",)),
    P("field_start", "magic_room", "hold items lost their effects", "Hold items lost their effects!",
      turns=5),
    P("field_end", "magic_room", "magic room wore off", "Magic Room wore off"),
    P("field_start", "ion_deluge", "a deluge of ions showers the battlefield!", "deluge of ions showers",
      turns=1),
    P("field_start", "fairy_lock", "no one will be able to run away during the next turn!",
      "No one will be able to run away", turns=2),
    P("field_start", "water_sport", "fire's power was weakened!", "Fire's power was\\nweakened!", turns=5),
    P("field_end", "water_sport", "the effects of water sport have faded.",
      "The effects of Water Sport have faded."),
    P("field_start", "mud_sport", "electricity's power was weakened!", "Electricity's power was\\nweakened!",
      turns=5),
    P("field_end", "mud_sport", "the effects of mud sport have faded.", "The effects of Mud Sport have faded."),
)

# -- the charging turn of a semi-invulnerable move: the user is out of reach until its move lands. `name` is the
# state; the ROM gives every such move one effect (EFFECT_SEMI_INVULNERABLE), so only this line tells them apart.
HIDDEN: tuple[CP, ...] = (
    P("hidden", "underground", "dug a hole!", "dug a hole!"),
    P("hidden", "underground", "burrowed its way under the ground!", None),
    P("hidden", "air", "flew up high!", "flew\\nup high!"),
    P("hidden", "air", "sprang up!", "sprang up!"),
    P("hidden", "underwater", "hid underwater!", "hid\\nunderwater!"),
    P("hidden", "vanished", "vanished instantly!", "vanished\\ninstantly!"),
)

ALL: tuple[CP, ...] = VOL_START + VOL_END + SIDE + FIELD + HIDDEN

# Names that Baton Pass keeps; everything else is cleared on a switch.
BATON_PASSABLE = {"confusion", "leech_seed", "curse", "embargo", "heal_block", "ingrain", "magnet_rise",
                  "perish", "power_trick", "substitute", "telekinesis", "aqua_ring", "focus_energy",
                  "gastro_acid", "laser_focus"}

# Switch / faint lines. (match, side, rom) with side "you" | "foe"; the ROM prefixes the team words. A match starting
# with "^" counts only at the start of the page (the game prints "Go! X!" as its own page; anywhere else a nickname
# like "Mango! ..." or a trainer's line would fake a switch).
SWITCH_IN: tuple[tuple[str, str, str | None], ...] = (
    ("sent out", "foe", "sent\\nout"),
    ("^go! ", "you", None),
    ("^do it! ", "you", None),
    ("go for it,", "you", "Go for it,"),
    ("get 'em,", "you", "Get 'em,"),
)
SWITCH_OUT: tuple[tuple[str, str, str | None], ...] = (
    ("withdrew", "foe", "withdrew"),
    ("come back!", "you", "come back!"),
)
# Roar / Whirlwind / Dragon Tail / Red Card: a switch-in of the side the line names ("Foe X" or our X).
DRAGGED_IN = ("was dragged out", "was\\ndragged out!")
# Truant's phase lines (match, rom). A hack that words them differently leaves the turn unread: a loaf line
# missed while "must recharge" is read keeps the foe's phase unknown (it keeps its move).
LOAF = ("is loafing around", "is\\nloafing around!")
RECHARGE = ("must recharge", "must\\nrecharge!")
