<script lang="ts">
  import type { Member } from "../view";
  import Sprite from "./Sprite.svelte";
  import HpBar from "./HpBar.svelte";
  let { team }: { team: Member[] } = $props();
</script>

<section>
  <!-- unnamed members share their species name, so the key adds how many before it have the same one -->
  {#each team.slice(0, 6) as m, i (m.nickname + team.slice(0, i).filter((o) => o.nickname === m.nickname).length)}
    {@const dead = m.hp != null && m.hp <= 0}
    <div class="slot" class:fainted={dead}>
      <div class="top">
        <span class="name">{m.nickname}</span>
        {#if m.status && !dead}<span class="px status {m.status}">{m.status}</span>{/if}
      </div>
      <div class="row">
        <Sprite icon={m.icon} size={64} alt={m.species} {dead} />
        <div class="info">
          <HpBar hp={m.hp} max={dead ? (m.max_hp ?? 1) : m.max_hp} />
          <div class="nums">
            <span>Lv {m.level}</span>
            <b>{dead ? "dead" : m.hp == null || m.max_hp == null ? "HP ?" : `${m.hp}/${m.max_hp}`}</b>
          </div>
        </div>
      </div>
    </div>
  {/each}
  {#each { length: Math.max(0, 6 - team.length) }}<div class="slot empty"></div>{/each}
</section>

<style>
  section { position: absolute; left: 0; top: 960px; width: 1440px; height: 120px; background: var(--abyss);
    border-top: 4px solid var(--reef); display: flex; }
  .slot { width: 240px; padding: 6px 10px 0; border-right: 2px solid var(--kelp); }
  .top { display: flex; justify-content: space-between; align-items: center; gap: 6px; }
  .name { flex: 1; min-width: 0; }
  .status { flex: none; font-weight: 700; font-size: 24px; line-height: 26px; background: var(--sand); color: var(--ink);
    padding: 0 4px; }
  /* the game's own status badge colours */
  .status.psn, .status.tox { background: #c562c5; }
  .status.par { background: #bdbd18; }
  .status.slp { background: #a4a48b; }
  .status.frz, .status.frb { background: #8bb4e6; }
  .status.brn { background: #e67352; }
  .row { display: flex; gap: 10px; align-items: center; margin-top: 2px; }
  .info { flex: 1; min-width: 0; }
  .nums { display: flex; justify-content: space-between; margin-top: 8px; font-size: 24px; line-height: 26px; }
  .nums span { color: var(--mist); }
  .fainted .name { color: var(--buoy); text-decoration: line-through; text-decoration-thickness: 3px; }
  .fainted b { color: var(--buoy); }
  .empty { background: repeating-linear-gradient(135deg, transparent 0 10px, rgba(43, 85, 96, 0.25) 10px 12px); }
</style>
