<script lang="ts">
  import { fade } from "svelte/transition";
  import type { End } from "../view";
  import Sprite from "./Sprite.svelte";
  import VoiceBox from "./VoiceBox.svelte";
  let { end, narrator }: { end: End; narrator?: string } = $props();
  const result = $derived({ badge: `Badge ${end.badge} won`, won: "Run won", lost: "Run lost" }[end.result]);
  const size = $derived(end.deaths.length && alive.length ? 64 : 96); // both rows: smaller, so the card fits
  const alive = $derived(end.team.filter((m) => m.hp == null || m.hp > 0));
  const catches = $derived(end.catches.filter(Boolean)); // a catch without a nickname is null
</script>

<!-- the right side stays empty: YouTube's end-screen elements go there (x 1088-1728, y 150-890) -->
<section transition:fade={{ duration: 800 }}>
  <div class="left">
    <div class="px ep">Episode {end.episode}</div>
    <div class="px result {end.result}">{result}</div>
    {#if end.goodbye}<VoiceBox say={{ id: null, text: end.goodbye, action: null }} big {narrator} />{/if}
    {#if alive.length}
      <h2 class="px">{end.result === "lost" ? "Still standing" : "The team"}</h2>
      <div class="mons">
        {#each alive.slice(0, 6) as m}
          <div class="mon"><Sprite icon={m.icon} {size} alt={m.species} /><div class="name">{m.nickname}</div>
            <div class="lv">Lv {m.level}</div></div>
        {/each}
      </div>
    {/if}
    {#if end.deaths.length}
      <h2 class="px">Fell this episode</h2>
      <div class="mons fallen">
        {#each end.deaths.slice(0, 6) as d}
          <div class="mon"><Sprite icon={d.icon} {size} alt={d.species} dead /><div class="name">{d.nickname ?? d.species}</div>
            <div class="lv">{d.species}</div></div>
        {/each}
      </div>
    {/if}
    {#if catches.length}<div class="caught">Caught this episode: {catches.join(", ")}</div>{/if}
  </div>
</section>

<style>
  section { position: absolute; inset: 0; background: var(--abyss); z-index: 10; }
  /* the voice box is the one part that shrinks */
  .left { position: absolute; left: 192px; top: 72px; width: 820px; max-height: 936px; display: flex; flex-direction: column; }
  .left > div, h2 { flex: none; }
  .ep { font-size: 30px; line-height: 36px; font-weight: 400; color: var(--glass); }
  .result { font-size: 76px; line-height: 84px; font-weight: 700; margin-top: 4px; }
  .badge, .won { color: var(--sand); }
  .lost { color: var(--buoy); }
  h2 { font-size: 24px; line-height: 30px; font-weight: 400; color: var(--mist); margin: 24px 0 8px; }
  .mons { display: flex; gap: 8px; }
  .mon { width: 130px; }
  .mon .name { font-size: 24px; line-height: 28px; }
  .fallen .name { color: var(--buoy); }
  .caught { margin-top: 22px; font-size: 28px; color: var(--mist); display: -webkit-box; -webkit-box-orient: vertical;
    -webkit-line-clamp: 2; overflow: hidden; }
</style>
