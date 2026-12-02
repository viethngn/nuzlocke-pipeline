# Writing a Nuzlocke story

Every story skill reads this file. It is about the craft of turning a run into fiction, for any run on any ROM. The
teller, the cast, the tone, the format and the reader of a particular story come from that story's brief and its
`invented.md`, never from here.

The examples below are made up. Flint, Moss and the species in them belong to the test fixtures, not to a real run.
Each pair shows a move, not a register. Many of the stronger lines here happen to be quiet, and a story may want
loud, comic or chatty pages instead. The brief and its `voice_samples` set the register; copy the move.

## The log is a skeleton

The run log is true, and the story keeps it true: who was caught, who died, and when. The
log is also thousands of lines long, and almost none of it belongs on a page. Nobody needs the walk to the Mart or
the fourth Tackle in a row. Choose the few moments that change the teller and let the rest go. Leaving material out
is the job.

Order on the page follows the feeling. An episode can open the morning after a death and reach back for the battle
later, or never show the battle at all. A page with no citation is normal: it is invented around the facts.

A page that walks the log reads like this:

> Moss and Flint left Dune Town. On Route 1 Moss beat a Gustling with Vine Lash and grew to level 6. Then Moss
> evolved into a Sprouthorn.

The same facts, chosen and placed by someone who cares about them:

> An hour after he changed, Moss was still catching his new horns on the low branches of Route 1.

Numbers belong where they hurt. "Level 7" tells the reader nothing. "Four HP" on the turn before a crit can carry a
page. If every beat has a number in it, the reader stops seeing any of them.

## A teller with wants

The teller wants something and hides something, and the narration is how events look from inside those
wants. A report of
what happened has no teller. The same death reads differently through a starter who blames itself and through a trainer
who swore this run would be careful.

A report, then a teller:

> Flint fainted to the Gustling's Gust. He was gone. Moss felt very sad.

> I'd told him to stay behind me. He never once did.

A louder teller makes the same move with a different voice:

> Flint's whole plan, every fight, was run at it and yell. I used to tell him that wasn't a plan. It worked
> right up until it didn't, and now I'm the one stuck doing the yelling.

The teller only knows what they have lived through. You have the whole log in view, including how the run ends; the
teller does not. Write from what they know right now, what they would notice and what they would miss.

The player's own narration in the log ("ok, going for the catch") is mood. Take what the player feared
or hoped and give it to the teller in the teller's words. With `teller: none` in the brief there is still a point of
view, set by the brief's `pov`.

## Nuzlocke as a source of story

The genre's rules are what make a run worth telling. Each one has a trap.

**Deaths are permanent**, so attachment is the engine. A nickname, a moment of trust before the loss: that is where
the pages go. Spend them before the death, and few after. The trap is giving every death the same
treatment, a last stand and a eulogy. A long run has quiet deaths and stupid ones. Let some of them be
small.

The speech, then the quiet version:

> As Flint fell, he looked back one last time, and in his eyes Moss saw everything they had been through.

> The Gustling was already gone. Moss was still holding Flint's half of the berry.

**One chance per area** turns every encounter into a small gamble. A catch that took four balls and a prayer can hold
a page. Ten routine catches can share a line, or vanish. The trap is narrating every throw.

> Four balls. FOUR. The last one I threw like it owed me money, and the Pebblet climbed in out of what I can
> only call pity.

**The wipe** hangs over the whole run. Once the reader knows the rule, they carry it for you. A careless moment on
a page reminds them better than any line that says so. Mention it on every page and it stops meaning anything.

**Earlier tries, the graveyard and reused names** are memory. A name given again is a choice somebody made, and the
teller may have feelings about it. Bring the dead back when something in the present calls them up, one at a time.
A roll call of the fallen is a trap.

> The new one answered to Flint by the second day. Nobody said where the name came from, and Moss didn't ask.

## Range

An episode told at one distance and one speed reads as machine-made, however good each line is.

The place that hurts and the place that breathes should not sound alike. Which way each one goes is a choice,
and the choice should change from episode to episode. A loss can come up close and slow, or from far off in a
single plain sentence, or in one long run-on that never stops for breath. If every blow lands in clipped short
lines, that is a habit too. Where it breathes, a day can pass in a paragraph and the teller can wander or joke.

Often one moment wants playing out nearly turn by turn while everything around it is compressed. The reader feels
the change of speed.

Most episodes have room for a risk the brief allows: the big moment seen from an odd angle, a joke in the middle of
grief, a scene where nobody's feeling is said at all. Don't force one where nothing fits.

Find one image and let it do the work. A simile in every paragraph is a habit, and readers hear habits.

## Failure modes

These are the ways a language model pulls a story out of shape. They come from upstream (see `NOTICE`), bent toward
Nuzlocke. None of them is fixed by doing the opposite. Each needs judgement about what the page is for.

**Writing past the scope.** The shape asked for the loss, and the draft adds the burial and a teaser for next
week. Stop where the shape stops. A scene that settles itself leaves the next one nothing to build on.

**One voice for everyone.** The narration sits in a competent, even register, and every character is articulate and
emotionally fluent. A starter that has been through three gyms does not talk like a rival on Route 1. Some
characters deflect; some only manage half a sentence.

**Info-dumps.** "In a Nuzlocke, any Pokémon that faints is considered dead and must be released." The reader learns
the rule faster from a teller who flinches every time someone drops to red HP.

**Named feelings.** "Moss was furious." Show it through something only Moss would do. Naming is fine in transitions
and time skips, where the feeling is not the point. At the peaks, never.

**Tension resolved early.** After a death, a comforting realisation. After a loss, a silver lining. Grief does not
get its lesson in the same scene, and maybe not at all. When the urge to soften comes, ask whether the brief wants
this to stay open. It usually does.

**Commentary after the moment.** The death lands, and then a line explains what it meant. Say what happened, show
the first specific reaction, and stop.

**Settling what the author left open.** If the brief or `invented.md` leaves a motive or a judgement unresolved, keep
it unresolved. Write scenes that hold more than one reading.

**Over-intense language.** Operatic pitch at every peak. "I miss him" lands harder than a paragraph of aching
emptiness. One sharp image beats three adequate ones.

**Characters who all reason the same way.** When the cast talks, each mind should come through on its own terms.
If you could swap two speakers' lines without anyone noticing, one of them has no voice yet.

**Drift from the voice samples.** The brief's `voice_samples` set the register: sentence length and how often the
teller jokes. Match them even where your own default would read smoother. Take voice from them, never
facts.

## Machine signals

Use these when reviewing a page, as things to look into. They are not a ban list. One instance can be a choice; a
pattern across a page is a tic, and readers notice tics.

- Clean but hollow prose: every sentence correct, none surprising.
- A tidy summary ending: "For the first time, Moss understood that..."
- Negation pairs: "It wasn't fear. It was something quieter." Cut the denial and show the thing.
- Stock physical tells: clenched fists, a breath catching. Any character in any story has them.
- Unearned good feeling: grief handled with resilience, a dark turn reframed as growth.
- Emotional inflation: a chat about berries given the weight of a betrayal.
- Every sentence built on one template, the same clause order and length paragraph after paragraph.
- Familiar metaphor families on repeat: weight for grief, light for understanding.
- Em dashes used as the default joint between clauses.

Nuzlocke has its own:

- Page order equals log order.
- A number or a citation in every beat.
- Every death on the same template.
- The episode opens on a roster table, or the team is listed after each fight.
- Narration in the player's play-by-play voice.

Word lists ("delve", "tapestry") are a taste preference at most. They are not evidence of anything.

## Review questions

These are for reviewing a page that exists. Never draft from them.

Readers get several kinds of reward from fiction, and a page should be giving at least one: being carried along
inside the story, pleasure in the words themselves, minds the reader works out from behaviour, a pace that fits the
moment, or wanting to know what happens next. Ask which one this page gives. If none, the page is in trouble however
clean it reads.

Then ask what the reader would lose if this beat or this line went. If nothing, it can go.

And ask what stays unsaid. A page where everything is said leaves the reader nothing to do.

## Formats

The format is structure only; it decides nothing about voice or content. Who speaks where (captions, bubbles,
thought) comes from the brief's `conventions`. Drafts use exactly this layout, because a metrics script reads it.

**panel-4.** One `## Page N` heading per page (`## Page 1`, `## Page 2`, ...). Under it, four numbered panels, `1.` to
`4.`. Each panel is one drawable action. Its text follows on indented lines, labelled the way the brief's
conventions say.

```
## Page 3

1. The ridge path in fog. Wren walks ahead. The new Cobble lags behind, nose in the grass.
2. Wren stops and waits without turning round.
   Caption: He's slower than he lets on.
3. Cobble trots past him, pleased with himself.
4. Something moves in the fog above them. [run-b:e000431]
```

**prose.** One `## <scene title>` heading per scene, then paragraphs. No panel numbers.

## Citations

A citation points a page back at the log entry it uses: `[eNNNNNN]` when the brief lists one run,
`[<run-id>:eNNNNNN]` when it lists more. It goes at the end of the panel or paragraph, outside any text the reader
sees: never inside a caption, a bubble or a sentence of prose.

Cite the log beats the shape lists, where the page uses them: a catch, a nickname, an evolution, a death, a badge, a
wipe. Cite a battle turn or a line of NPC dialogue only when the page quotes it or turns on it. Invented material has
no citation, and most panels and paragraphs have none.

A cited fact is never bent to suit the story. A death stays a death, and the species is the one the log gives at
that moment. If the story needs something the log does not say, invent it openly
or ask the author.
