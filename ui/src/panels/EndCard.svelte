<script lang="ts">
  import { fade } from "svelte/transition";
  import type { End } from "../view";
  import Sprite from "./Sprite.svelte";
  let { end }: { end: End } = $props();
  const result = $derived({ badge: `Badge ${end.badge} won`, won: "Run won", lost: "Run lost" }[end.result]);
</script>

<section transition:fade={{ duration: 800 }}>
  <div class="label ep">Episode {end.episode}</div>
  <div class="label result {end.result}">{result}</div>
  {#if end.goodbye}<p class="goodbye">{end.goodbye}</p>{/if}
  <div class="team">
    {#each end.team as m (m.nickname)}
      <div class="mon"><Sprite icon={m.icon} size={96} alt={m.species} /><div>{m.nickname}</div>
        <div class="label sub">Lv {m.level}</div></div>
    {/each}
  </div>
  <div class="cols">
    {#if end.catches.length}<div><div class="label h">Caught</div>{end.catches.join(", ")}</div>{/if}
    {#if end.deaths.length}
      <div class="fallen"><div class="label h">Fallen</div>
        {#each end.deaths as d}<div>{d.nickname} the {d.species}</div>{/each}</div>
    {/if}
  </div>
  <div class="label bye">See you next stream</div>
</section>

<style>
  section { position: absolute; inset: 0; background: #0b1020; z-index: 10; display: flex; flex-direction: column;
    align-items: center; justify-content: center; gap: 24px; text-align: center; font-size: 24px; }
  .ep { font-size: 32px; color: #8fd3ff; }
  .result { font-size: 64px; }
  .badge, .won { color: #f2c230; }
  .lost { color: #e5484d; }
  .goodbye { max-width: 1100px; margin: 0; font-style: italic; color: #dfe5f2; }
  .team { display: flex; gap: 32px; }
  .mon { display: flex; flex-direction: column; align-items: center; gap: 4px; }
  .sub { font-size: 16px; color: #c3cbe0; }
  .cols { display: flex; gap: 96px; }
  .h { font-size: 18px; color: #8a96b4; margin-bottom: 6px; }
  .fallen { color: #ff8a8a; }
  .bye { margin-top: 24px; font-size: 40px; color: #8fd3ff; }
</style>
