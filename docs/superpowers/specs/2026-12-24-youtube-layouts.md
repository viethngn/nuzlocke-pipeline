> Layout reference by the Fable design agent, 2026-12-24. Where it differs from
> `2026-12-24-youtube-video-design.md` ("Changes to the layout reference"), that file wins.

# Overlay design: long video (1920×1080) and Short (1080×1920)

Mockups: `long.html`, `short.html` (shared mock data in `data.js`, images and fonts in `assets/`).
Open with `?state=battle|area|start|death|badge|end` and, for `end`, `&result=badge|won|lost`.
`short.html` also takes `&t=<seconds>` (frame at that time) and `&guides=1` (safe-area mask).
Screenshots at exact size are in `shots/`, phone-size copies in `shots/phone/` (long at 844 px wide, short at 390 px wide).

## The idea

The game talks to the player through its text box. The overlay gives the agent a text box of its own: a cream
"Claude" box with a tab, cut from the same cloth as the game's dialogue box, and the only light surface on a
dark sea-green ground. Whatever the agent is saying now (the reason for this turn, or its newest note) is in that
box and nowhere else, so the viewer always knows where to look for the thinking. The second thing worth looking
at is the damage bar: every move is drawn on the foe's HP scale, with a white mark where the foe's HP is now, so
"this move kills" and "this one does not" are visible without reading a number; our own HP bar carries a hatched
red piece for the worst hit that can come back. Everything else is quiet: flat panels, two typefaces, three
signal colours (teal = the agent's choice, red = death and danger, gold = badge and KO).

The long layout is a control room: game at full height on the left, the agent's column on the right, team along
the bottom. The Short is a single centred stack under the game: one headline, one number, one thought, six faces.

## Shared tokens

| Token | Value | Use |
|---|---|---|
| `--abyss` | `#0c2027` | ground of every panel (opaque) |
| `--kelp` | `#173640` | raised surface, bar tracks, chosen row |
| `--reef` | `#2b5560` | rules, outlines, neutral chips |
| `--glass` | `#7fd6c2` | the agent's choice: chosen row, voice box border and tab, active team slot |
| `--foam` | `#f4f1e1` | text on dark; voice box paper |
| `--ink` | `#12262d` | text on foam, sand, glass, good |
| `--mist` | `#a9c3c4` | secondary text |
| `--buoy` | `#ff5a4d` | death, danger, HP ≤ 20 % |
| `--sand` | `#f3c24f` | badge, KO text, guaranteed-kill bar, HP ≤ 50 %, status chip |
| `--good` | `#5bd37c` | HP > 50 %, "caught" |

HP colour thresholds are unchanged (`hpColor` in `ui/src/view.ts`).

Fonts (both on @fontsource, both must be bundled as files for HyperFrames, where neither is available by name):
- **Silkscreen** 400/700 (already a dependency): short labels and numbers only. It is about 0.8 em wide per
  character, so it is never used for nicknames or sentences.
- **Barlow Semi Condensed** 500/700 (`@fontsource/barlow-semi-condensed`, new): every sentence and every name.
  It earns its place by width: about 0.44 em per character with a tall x-height, so a 440 px column holds
  33 characters at 28 px where system-ui held about 28 at the same size, and a 12-character nickname fits a
  240 px team slot at 28 px.

No all-caps styling is applied in CSS; Silkscreen has no lower case of its own.

### Sprites
Icons are 32×32. **Seaglass finding:** the art sits in the middle 16×16 of the file (measured on four icons:
bounding boxes x 8-24, y 11-27), so a plain 2× icon looks 32 px small. The mockups draw the icon at twice the box
size and crop to the box (`overflow:hidden`, negative margin of half the box): a 64 px box shows 4× pixels, a
96 px box 6×. Whole-number scale either way. This inset is a per-ROM fact: other ROMs may fill the whole 32×32.
`Sprite.svelte` needs a `zoom` prop (1 or 2) fed from per-ROM data; default 1.

---

# Long video, 1920×1080

Runs live in OBS as a transparent browser page over the game capture and is recorded into the picture.

## Game rectangle (the Short's crop)

**x 0, y 0, w 1440, h 960** (6× of 240×160, exact 3:2). The page draws nothing inside it during play: no
border, no shadow, no toast, no moment banner. The column's 4 px rule is inside the column (x 1440-1443).
The only thing that ever covers it is the episode end card, which appears after the episode's last event.
ffmpeg crop for the Short's footage: `crop=1440:960:0:0`.

## Regions

| Region | x | y | w | h | Notes |
|---|---|---|---|---|---|
| Game (transparent) | 0 | 0 | 1440 | 960 | never drawn on |
| Team bar | 0 | 960 | 1440 | 120 | six slots of 240; 4 px top rule inside |
| Column | 1440 | 0 | 480 | 1080 | 4 px left rule, 18 px side padding: content x 1462-1902 (440 wide), bottom padding 16 |
| Run strip | 1440 | 0 | 480 | 136 | fixed |
| Panel | 1462 | 136 | 440 | auto | battle about 450 with four moves; area about 230; moment about 190 |
| Voice box | 1462 | after panel + 30 | 440 | auto | at most 10 lines |
| Feed | 1462 | after voice + 16 | 440 | rest, to y 1064 | newest at the bottom |
| End card | 0 | 0 | 1920 | 1080 | only at episode end |

The column is a flex column (`run`, `panel`, `voice` fixed by content; `feed` takes what is left), so the feed is
what gives way when the reason is long.

## What each region shows

**Run strip.** Line 1: `header.story` (Silkscreen 700 30 px, clipped at 300 px) and "Ep N" (`header.episode`,
Silkscreen 24, glass); " try N" is added only when `header.attempt > 1`. Line 2: four cells, number over word:
`badges`, level cap (`cap`, or "off" when `cap_lifted`, or "?" when null), `caught`, `deaths` (number turns
buoy when > 0). Number Silkscreen 400 30 px, word Barlow 24 px mist.

**Panel, battle** (`card.mode == "battle"`).
- Two side rows of 68 px: sprite 64 box, name (Barlow 700 28; ours = nickname, foe = species), "Lv N" right
  (Barlow 24 mist), then HP bar 16 px high and the number (ours "41/76", foe "100%"; "HP ?" with a hatched track
  when null). Ours' bar carries the hatched red piece: width `foe_max` % of the bar, ending at current HP.
  A side that is null (`ours` before the first turn, `foe` in a trainer battle before the first turn) is left out.
- Move rows, one per `rows[]` item, about 62 px each: line 1 move name (Barlow 700 26, ellipsis), range
  "52-62%" (Silkscreen 24), `ko` text (Silkscreen 700 24, sand). Line 2 the damage bar, 440×12: darker fill
  0..min, bright fill min..max, hatched area right of the foe's current HP, 4 px foam mark at `foe.hp_pct`
  (at 100 when null). The chosen row has a kelp ground and a 6 px glass bar on its left, and brighter fills.
  When `min >= foe.hp_pct` the fills turn sand (certain kill). A row with `min == null` shows "no damage" and no bar.
  `rows` empty (doubles, or a switch): the block is left out.
- Threat line (Barlow 24): "Flaaffy hits back for up to 14%"; when `foe_max` ≥ our HP in % of max it reads
  "Flaaffy can kill this turn: up to N%" in buoy, bold. Left out when `foe_max` is null.
  `minPct`/`maxPct` are % of the target's **max** HP (`pipeline/mcp_server.py` battle_preview docstring), which is
  what both bars assume.

**Panel, area** (`card.mode == "area"`). Area name (Silkscreen 700 30; `card.area ?? header.area ?? "Exploring"`),
"Goal: …" (`header.goal`, one line, ellipsis; left out when null), then the encounter: sprite 96 box, nickname or
species (Barlow 700 32), species under it when there is a nickname, outcome chip (open reads "in battle";
caught is green; fainted, fled, ran are red). No encounter: "No encounter here yet." Nothing from an encounter
table is ever shown.

**Panel, moment.** For 8 s after a `death` or `badge` feed item arrives, the panel is replaced (still inside the
column, never over the game):
- death: black slab the full column width with 8 px buoy rules above and below; "2nd death of the run"
  (`header.deaths` as an ordinal, Silkscreen 700 24 buoy), greyscale sprite 96, nickname (Silkscreen 700 40,
  may wrap), "Zigzagoon, gone for good" (Barlow 28 mist). Without `feed[].mon` (see new fields) it shows the feed
  text and no sprite.
- badge: sand slab, ink text: "Gym beaten", "Badge N" (Silkscreen 700 40), "Level cap is now N" (or "Level cap lifted").

**Voice box.** Cream box, 4 px glass border, ink then reef outer lines, "Claude" tab (Silkscreen 700 24) on its
top-left. Content: in battle, `card.reason`; when `rows` has no chosen row but `card.action` is set ("switch to
Gust", "threw Great Ball", doubles' two moves) the action is a Silkscreen 700 24 headline above the reason.
Out of battle, or in battle with no reason yet: the newest feed item of kind narration or decision. Nothing to
say: the box is left out. Text Barlow 500 28/36; over 220 characters 26/33.

**Feed.** Items of 26/32 px with a 6 px left rule: narration glass rule and foam text; decision reef rule, mist
text; catch green rule; death buoy rule and bold buoy text; badge and run_end sand. No kind tags (the reducer
already prefixes decisions with their kind). The item currently in the voice box is not repeated. Empty feed:
empty space.

**Team bar.** One slot per `team[]` member, max 6, left to right; missing slots get a faint diagonal hatch.
Slot: name line (Barlow 700 28, ellipsis; status chip Silkscreen 700 24 on sand at the right when
`status` is set), then sprite 64 box, HP bar 144×16, and under it "Lv N" (mist) and "41/76" (bold), Barlow 24.
`hp == null`: hatched track and "HP ?". Fainted (`hp <= 0`): name struck through in buoy, sprite greyscale,
empty track, "dead" in buoy. A dead member is never dimmed to near-invisible: the loss should stay readable.

**End card** (`view.end`), full frame, abyss ground:

| Part | x | y | w | h |
|---|---|---|---|---|
| Text block | 192 | 108 | 820 | to about 920 |
| Seat for the video element | 1088 | 150 | 640 | 360 |
| Line under it | 1088 | 522 | 640 | 34 |
| Seat for the subscribe element | 1258 | 590 | 300 | 300 (circle) |

Text block top to bottom: "Episode N" (Silkscreen 30 glass); result (Silkscreen 700 76: "Badge N won" and "Run
won" sand, "Run lost" buoy); the goodbye in a voice box (Barlow 32/42, max 5 lines; left out when null);
"The team" (run lost: "Still standing"; left out when nobody is alive) with sprite 96 boxes, name (Barlow 700 24,
130 px cell), "Lv N"; "Fell this episode" with greyscale sprites, name in buoy, species; "Caught this episode: …".
"See you next stream" is gone. The seats are 4 px dashed reef outlines with a quiet label; YouTube's own
elements are placed on them in Studio, so the page draws nothing clickable. Everything sits inside the inner
80 % of the frame (x 192-1728, y 108-972). The card must stay up at least 20 s before the recording stops
(the existing `--auto-stop` waits 45 s after the card, which is enough; it should now stop the recording).

## Type sizes (long)
Smallest text: **24 px** (Silkscreen labels; Barlow stat words, levels, HP numbers, threat line). Sentences are
26 or 28 px. At 844 px wide (a phone held sideways) 24 px is 10.5 px on screen; checked in `shots/phone/`.

## Overflow (long)
- Story: clipped at 300 px. Nicknames: 12 characters fit every place they appear at the stated size; anything
  longer ends in an ellipsis.
- Reason: ≤ 220 characters at 28 px, above that 26 px; clamped at 10 lines (about 340 characters). A 300-character
  reason with four move rows leaves room for one feed item.
- Feed: the container clips from the top (`justify-content:flex-end; overflow:hidden`) with a 40 px fade mask at
  the top edge, so a half-visible old item fades instead of being cut.
- Move names: ellipsis. Goal: one line, ellipsis.

## Motion (long; live page, CSS transitions and Svelte transitions are fine here)
| What | Motion | Time |
|---|---|---|
| Feed item arrives | slide in from the right 60 px + fade (existing `fly`) | 300 ms |
| HP bar width, hatched piece | width | 400 ms (existing) |
| Damage bars on a new turn | fills grow from 0 | 400 ms ease-out |
| Voice box text changes | cross-fade of the text only; the box resizes without animation | 150 ms |
| Moment slab | cuts in (no fade: it should feel like a hit), holds 8 s, fades back to the panel | 0 / 8 s / 300 ms |
| Team slot dies | sprite to greyscale, HP to zero | 600 ms |
| End card | fade in (existing) | 800 ms |
Nothing loops and nothing moves while the game is idle.

## Safe zones (long)
- TV overscan and the player's own chrome: all text is at least 10 px from the frame edge; the bottom 120 px is
  the team bar, which YouTube's progress bar covers only while the controls are shown.
- End screen: YouTube allows end-screen elements in the last 5-20 s of videos of 25 s or more, up to four in a
  16:9 video (YouTube Help, "Add end screens to videos", https://support.google.com/youtube/answer/6388789).
  It gives no pixel sizes. The seat sizes (video about 613×343, round elements about 298 px at 1080p) and the
  "inner 80 %" rule are from a third-party tool (https://www.collabpals.com/tools/youtube-end-screen-previewer):
  not verified against Studio; check once in the Studio end-screen editor and nudge the two seat rectangles.

## Svelte panels
| File | Verdict |
|---|---|
| `App.svelte` | change: column becomes one flex container holding Header, panel, VoiceBox, Feed; body font Barlow; `.panel` translucent ground replaced by opaque abyss |
| `Header.svelte` | change: two lines, four number-over-word cells; goal moves to the area panel |
| `TeamBar.svelte` | change: name line with status chip, dead state, "HP ?", hatched empty slots |
| `DecisionCard.svelte` | change, and split: battle panel (sides, move rows with a new `DamageBar`), area panel. The reason leaves it |
| new `VoiceBox.svelte` | reason / action headline / newest note |
| new `Moment.svelte` | death and badge slabs, 8 s timer keyed on the feed item id (a page reload does not replay it) |
| `Feed.svelte` | change: no tags, new colours, top fade mask, skips the item shown in the voice box |
| `HpBar.svelte` | change: `risk` prop (hatched piece), unknown state, 16 px |
| `Sprite.svelte` | change: crop wrapper and `zoom` prop |
| `EndCard.svelte` | rewrite to the table above; "See you next stream" dropped |

---

# Short, 1080×1920

Rendered after recording in HyperFrames. Footage is the game rectangle cropped from the long recording. The
overlay is a template (sub-composition) filled with variables; timed parts carry a start and a duration.

## Regions

| Region | x | y | w | h | In the must-read area? |
|---|---|---|---|---|---|
| Game footage | 60 | 128 | 960 | 640 | no (picture) |
| Hook | 120 | 776 | 660 | 92 | yes |
| Call | 120 | 872 | 660 | 108 | yes |
| Voice tab | 132 | 1004 | auto | 36 | yes |
| Voice box | 120 | 1034 | 660 | 214 | yes (ends at 1248) |
| Team row | 126 | 1272 | 828 | 116 | no (faces and bars) |
| Run line | 120 | 1404 | 660 | 36 | no (nice to have) |
| Nothing | 0 | 1440 | 1080 | 480 | app title, channel, sound |

All regions are absolutely placed with fixed sizes, so nothing reflows between frames.

**Game at 4× (960×640), not the pipeline's full-width 1080×720.** 1080 wide is 4.5× the game's pixels, so game
pixels would alternate between 4 and 5 screen pixels and the text would shimmer. 960 is exactly two thirds of the
1440 recording (each game pixel 6 → 4), so it stays sharp; scale with `flags=neighbor` or area. If full width is
wanted anyway, use x 0, y 48, 1080×720: its bottom edge is still y 768 and nothing else moves.

## What each region shows

**Hook** (static for the whole clip). `clip.hook` when given, else by state: end card → result text; death or
badge moment → the feed item's text; battle → "{ours.nickname} vs {foe.species}"; else the area name.
Silkscreen 700: up to 17 characters 44/52 on one line, otherwise 34/44 on two lines (about 24 characters a
line, so 48 in all; the clip tool should refuse longer hooks). Colour: foam; buoy for death and run lost; sand
for badge and run won. It is on screen from the first frame with no entrance, because the first second decides.

**Call** (one timed part per view).
- battle: the chosen move only: name (Barlow 700 40), range (Silkscreen 32), `ko` (Silkscreen 700 32 sand);
  the damage bar 660×20 with the foe's HP mark; then one line (Barlow 30): "Undertow 41/76, Flaaffy hits for up to
  14%" (lethal: "…, Flaaffy can kill this turn (N%)" in buoy bold). This line repeats our HP and the foe's
  reach because the game's own HP boxes sit partly outside the safe area. No chosen row: `card.action` as a
  Silkscreen 700 36 line, plus the same line under it.
- area: sprite 96 box, nickname or species (Barlow 700 44), species and outcome chip (Silkscreen 700 28).
  No encounter: area name and "No encounter here yet".
- death moment: black slab with 6 px buoy rules, greyscale sprite 64 box, nickname (Silkscreen 700 40),
  "Zigzagoon, 2nd death of the run" (Barlow 30).
- badge moment: sand slab, "Badge N", "Level cap is now N".
- end: "Fell this episode" and up to six greyscale sprite 64 boxes, or "Nobody fell this episode" in green.

**Voice box.** Same box as the long layout, fixed 660×214. Text: `card.reason` in battle, else the newest
narration or decision, or `end.goodbye`. Up to 140 characters: Barlow 36/45, four lines. Longer: 30/37, five
lines. Over 215 characters the text is cut at sentence ends into pages that each fit; the tab then reads
"Claude 1/2". A 300-character reason is two pages and never shrinks below 30 px or ends in an ellipsis.

**Team row.** One sprite 96 box per member in a 138 px cell with a 120×12 HP bar under it; no names (the game
picture and the call carry them). Active member: 4 px glass frame and the hatched worst-hit piece on its bar.
`hp == null`: hatched track. Dead: greyscale sprite, buoy-hatched bar. 1 to 6 members, left-aligned.

**Run line.** "Salt Road  Ep 3  2 badges  1 dead" (Silkscreen 28 mist; the dead count is buoy when > 0).

## Type sizes (short)
Smallest text: **28 px** (Silkscreen: run line, voice tab, outcome chip). Sentences 30 or 36 px. At 390 px wide
30 px is 10.8 px on screen; checked in `shots/phone/`.

## Safe zones (short)
House rule from the HyperFrames pipeline, used for all must-read text: **y 288-1248; x from 120; right limit
888 above y 840 and 780 below it.** Hook, call and voice box all sit in x 120-780, y 776-1248.

Own research: Google's "Universal Video Ad Safe Zones" sheet for vertical 1080×1920 gives top 288, bottom 672,
left 48, right 192 (https://services.google.com/fh/files/misc/universalsafezones-youtube.pdf, read from the
drawing). That is the same vertical band (288-1248). It differs in two places: it allows text from x 48, and it
keeps x 888 for the whole height, where the house rule starts at 120 and narrows to 780 below y 840. The house rule
is stricter (it also has to clear TikTok and Reels), so it is followed; nothing here needs the extra width.
YouTube publishes no safe zone for organic Shorts; third-party figures (top 120-220, bottom 288-420, right
about 190) disagree with each other by 100-200 px and were not used for placement.

Outside the must-read area on purpose:
- The game picture's top 160 px (y 128-288). In a battle the foe's HP box is there (about y 160-290). It is
  footage, the house rule lets footage fill the frame, and the essentials are repeated in the call. Starting the
  game at 288 instead would push the voice box out of the safe area.
- The game's right edge, x 888-1020, y 288-768 (the battle menu's right column).
- Team row and run line (y 1272-1440): below 1248, readable on Shorts in practice, possibly covered on other apps.

## Template structure (how `short.html` is laid out)
1. **Root composition only:** `<img class="game" id="game">` stands in for the game video. Not part of the template.
2. **Sub-composition:** `#hook`, the timed parts, `#team`, `#run`. All CSS above the first `<script>` ports as is;
   colours are the `:root` custom properties.
3. **`VARS`** (object in the script): `hook`, `hookKind` (""|death|badge|won|lost), `story`, `episode`, `badges`,
   `deaths`, `speaker` ("Claude"), `game` (footage).
4. **`EVENTS`** (array): `{kind: "call"|"team"|"voice", start, duration, …}` in seconds of clip time. Each becomes
   one element with `data-start` and `data-duration`. A voice page is one event; the next page starts where the
   last ended. A clip of several turns is several views in a row, each view's events offset by its start.
5. **`seek(T)`** draws the whole frame for clip time T and stands in for the HyperFrames timeline. No CSS
   transition, animation or timer is used anywhere in the file.

The attribute names `data-start` / `data-duration` are my assumption of the HyperFrames convention; adjust to
the pipeline's contract.

## Motion (short): every value is a function of clip time
`local = T - start` of the part; `ease(x) = 1 - (1 - clamp01(x))³`.

| Part | Property | Function |
|---|---|---|
| any timed part | visible | `start <= T < start + duration` (the last part of the clip holds) |
| call: damage fills | `transform: scaleX(p)`, origin left, on `.dmg .fill` | `p = ease(local / 0.4)` |
| team: hatched worst-hit piece | `scaleX(p)`, origin right | `p = ease(local / 0.4)` |
| voice: typing | characters shown | `min(len, floor(local × 60))`; the untyped tail is in the DOM, transparent, so lines never re-wrap |
| voice: page length | duration | `max(3, characters / 17)` s (reading speed 17 characters a second) |
| moment slab (death, badge) | visible | hard cut at its start: no fade |
| team: a member dies | greyscale 0→1, HP width → 0 | `ease(local / 0.6)` from the death's start |
| hook | none | on from frame 0 |

Clip pacing: put the key event (the death, the last hit, the ball clicking shut) after the reason has been
readable for one page length; the hook covers the first second.

## Mid-battle starts
No new field is needed. The clip exporter replays `events.jsonl` from the start of the run through the existing
reducers (`view.apply`, `card.update`, `episode.on_event`) up to the clip's first frame, so team, card and counts
are complete from frame 0; it then emits one view per event inside the clip with `at = event.t - clip start`
(events carry `t`, an ISO time, and `frame`). Until the first `turn` of a battle `card.ours` and `rows` are
empty: the call region then shows nothing and the hook falls back to the area name, so cut clips to start at or
after a `turn` event.

---

# New data fields (short list)

1. **`FeedItem.mon: {nickname, species, icon} | null`**, set for `death`, `catch` and `evolution` items. Lets
   the death slab (both layouts) show who fell with a sprite. Source: `pipeline/ui/view.py` `apply()` already
   calls `species(data["species"])` for these events and throws the icon away. Without it the slab shows text only.
2. **`clip: {hook: string | null, kind: "death"|"badge"|"catch"|"turn"|"run_end"}`**, Short only, never in the
   live view. The hook is editorial text written when the clip is chosen in the HyperFrames pipeline (a template
   variable). Without it the fallbacks above apply.

Not a field but a type fix: `header.cap` can be `null` (`new_view` starts it as `None`); `view.ts` says `number`.

# Not verified
- YouTube Studio's real end-screen element sizes and positions (third-party figures used for the two seats).
- Where the Shorts app draws on a real phone: no device test; placement follows the house rule and Google's ad sheet.
- HyperFrames attribute names and how its check command treats the footage and the team row outside the safe area.
- The sprite crop on ROMs other than Seaglass, and on Seaglass icons beyond the eight copied here.
- The mock's death and badge frames are real frames from an unrelated run, so the names in the picture do not
  match the invented overlay data; the battle frame's own nickname ("Undertow") was reused so picture and overlay agree.
- Doubles battles and the "action headline" voice box are specified but have no screenshot.
