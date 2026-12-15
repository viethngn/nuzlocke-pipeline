<script lang="ts">
  import type { Member } from "../view";
  import Sprite from "./Sprite.svelte";
  import HpBar from "./HpBar.svelte";
  let { team }: { team: Member[] } = $props();
</script>

<section class="panel">
  {#each team.slice(0, 6) as m (m.nickname)}
    <div class="slot" class:fainted={m.hp != null && m.hp <= 0}>
      <Sprite icon={m.icon} size={64} alt={m.species} />
      <div class="info">
        <div class="name">{m.nickname}</div>
        <div class="label sub">Lv {m.level}{#if m.status}<span class="status">{m.status}</span>{/if}</div>
        {#if m.hp != null && m.max_hp != null}
          <HpBar hp={m.hp} max={m.max_hp} />
          <div class="label hp">{m.hp}/{m.max_hp}</div>
        {/if}
      </div>
    </div>
  {/each}
</section>

<style>
  section { left: 0; top: 960px; width: 1440px; height: 120px; display: flex; padding: 0; }
  .slot { width: 240px; box-sizing: border-box; display: flex; align-items: center; gap: 8px; padding: 0 10px;
    border-right: 1px solid #2c3a5c; }
  .info { flex: 1; min-width: 0; }
  .name { font-weight: 700; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .sub { font-size: 13px; color: #c3cbe0; margin-bottom: 4px; }
  .hp { font-size: 12px; color: #c3cbe0; margin-top: 2px; }
  .status { margin-left: 8px; padding: 0 4px; background: #f2c230; color: #1b2338; text-transform: uppercase; }
  .fainted { opacity: 0.4; }
</style>
