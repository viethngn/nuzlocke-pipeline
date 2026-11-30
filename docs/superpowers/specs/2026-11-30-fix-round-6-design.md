# Fix round 6: design

**Why:** after round 5 (D-203 to D-205), four faults still matter before a real run, and the late game has walls `travel_to` cannot cross (Dive to the 8th gym, Sky Pillar). The user asked to fix items 1 to 7 of the round 5 report (2026-11-30). Research: `.superpowers/sdd/2026-11-30-fix-round-6/research.md`. The rules of `2026-11-22-fix-round-design.md` (goals, anti-goals, "done, per round") apply unchanged.

## Scope
1. **Doubles preview, our right seat (item 321).** When one of our battlers reads no moves, take its moves and PP from the party mon matched by personality (the match `_doubles_preview_of` already makes). If there is still none, the row is empty with a warning in the foe side's "unread" wording. The ability is not filled from the party.
2. **Unusable gifts (D-177, D-202 4). User ruling:** an unusable gift that arrives in the party gets a result note telling the player to box it now; `team` and `get_state` repeat the warning while it stays. If a battle still forces one out (only unusable gifts left), the run ends as a white-out. This supersedes `unusable_fielded_forced`.
3. **A current that crosses a map edge (item 317).** A silent lock read right after a carried step is part of the ride: keep reading (still bounded) until the map has loaded, then judge the settled state. `script_lock` always carries a hint.
4. **Trainer sight fix 9ca2e63:** a live check only.
5. **Dive, and cracked floors.**
   - Dive: dive and emerge edges follow the engine rule by tile behaviour (dive from diveable deep water when the map has a dive connection; emerge from any underwater tile that allows it), not "water on both maps". An underwater map is one floor for walking. `setdivewarp` map scripts give edges. `travel_to` takes a dive leg: on the tile, press A, the Dive prompt (identified by its text), the map change; emerge the same way. The underwater avatar bit is measured live before it is trusted. Seaweed encounters are judged like water.
   - Cracked floors become a `bike` gate (the Mach Bike) so walks never step on one. **Bike riding is not built (user, 2026-11-30).**
6. **Sky Pillar (item 319).** A map whose scripts swap the layout on every path is built from the swapped layout, in the graph and in travel, from one stored decision. Swaps behind a real condition stay as today.
7. **The first boat.** The static segment stays the safe late value. `area_info` with a live state adds a "reachable now" note when a variable-gated way that holds now (read live) reaches the area.

## Not in scope
Bike riding; a live alternative-layout reader for conditional swaps; the static variable-chain solver; item 320 and 322 text faults.

## Done
As in the round design: failing test first, full suite green, a live session on a test run (story `pipeline-tests`, minimal dev cheats) covering 1 to 7, live-run notes and decision log updated, merging the user's call.
