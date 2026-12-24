<script lang="ts">
  import { hpColor } from "../view";
  // risk: % of max HP the foe's best hit can take
  let { hp, max, risk = null }: { hp: number | null; max: number | null; risk?: number | null } = $props();
  const width = $derived(hp != null && max ? Math.min(100, (100 * hp) / max) : 0);
  const cut = $derived(Math.min(risk ?? 0, width));
</script>

{#if hp == null || max == null}
  <div class="track unknown"></div>
{:else}
  <div class="track bar" class:empty={hp <= 0}>
    <div class={hpColor(hp, max)} style="width:{width}%"></div>
    {#if risk}<div class="risk" style="left:{width - cut}%;width:{cut}%"></div>{/if}
  </div>
{/if}

<style>
  .track { position: relative; flex: 1; height: 16px; background: var(--kelp); outline: 2px solid var(--reef); }
  .bar div { position: absolute; left: 0; top: 0; bottom: 0; transition: width 0.4s, left 0.4s; }
  .empty div { transition-duration: 0.6s; }
  .good { background: var(--good); }
  .warn { background: var(--sand); }
  .bad { background: var(--buoy); }
  .bar .risk { background: repeating-linear-gradient(135deg, var(--buoy) 0 4px, #5a1f1c 4px 8px); }
  .unknown { background: repeating-linear-gradient(135deg, var(--kelp) 0 6px, var(--abyss) 6px 12px); }
</style>
