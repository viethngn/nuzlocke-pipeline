<script lang="ts">
  import { isLethal, pct, type Card, type View } from "../view";
  import Sprite from "./Sprite.svelte";
  import HpBar from "./HpBar.svelte";
  import DamageBar from "./DamageBar.svelte";
  let { card, header }: { card: Card; header: View["header"] } = $props();
</script>

{#snippet side(icon: string | null, species: string, name: string, level: number, hp: number | null, max: number | null,
  text: string, risk: number | null)}
  <div class="side">
    <Sprite {icon} size={64} alt={species} />
    <div class="who">
      <div class="top"><span class="name">{name}</span><span class="lv">Lv {level}</span></div>
      <div class="hp"><HpBar {hp} {max} {risk} /><span class="num">{hp == null || max == null ? "HP ?" : text}</span></div>
    </div>
  </div>
{/snippet}

<section>
  {#if card.mode === "battle"}
    {@const { ours, foe } = card}
    {@const left = foe?.hp_pct ?? 100}
    {#if !ours && !foe && !card.rows.length}<div class="px area">Trainer battle</div>{/if}
    {#if ours}{@render side(ours.icon, ours.species, ours.nickname, ours.level, ours.hp, ours.max_hp,
      `${ours.hp}/${ours.max_hp}`, card.foe_max)}{/if}
    {#if foe}{@render side(foe.icon, foe.species, foe.species, foe.level, foe.hp_pct, 100, pct(left), null)}{/if}
    {#if card.rows.length}
      <!-- keyed on the turn, so its damage bars grow once and a feed update does not replay them -->
      {#key JSON.stringify([card.rows, card.reason, left])}
        <div class="moves">
          {#each card.rows as r}
            <div class="move" class:chosen={r.chosen}>
              <div class="line">
                <span class="name">{r.move}</span>
                <span class="px range">{r.min == null || r.max == null ? "no damage" : `${Math.round(r.min)}-${pct(r.max)}`}</span>
                {#if r.ko}<span class="px ko">{r.ko}</span>{/if}
              </div>
              {#if r.min != null && r.max != null}<DamageBar min={r.min} max={r.max} {left} chosen={r.chosen} />{/if}
            </div>
          {/each}
        </div>
      {/key}
    {/if}
    {#if foe && card.foe_max != null}
      {#if isLethal(ours, card.foe_max)}
        <div class="threat lethal">{foe.species} can kill this turn: up to {pct(card.foe_max)}</div>
      {:else}
        <div class="threat">{foe.species} hits back for up to <b>{pct(card.foe_max)}</b></div>
      {/if}
    {/if}
  {:else}
    {@const e = card.encounter}
    <div class="px area">{card.area ?? header.area ?? "Exploring"}</div>
    {#if header.goal}<div class="goal">Goal: {header.goal}</div>{/if}
    {#if e}
      <div class="enc">
        <Sprite icon={e.icon} size={96} alt={e.species} />
        <div class="who">
          <div class="name">{e.nickname ?? e.species}</div>
          {#if e.nickname}<div class="species">{e.species}</div>{/if}
          <span class="px outcome {e.outcome}">{e.outcome === "open" ? "in battle" : e.outcome}</span>
        </div>
      </div>
    {:else}
      <div class="none">No encounter here yet.</div>
    {/if}
  {/if}
</section>

<style>
  section { flex: none; padding: 14px 0 12px; }
  .side { display: flex; gap: 12px; align-items: center; height: 68px; }
  .side + .side { margin-top: 6px; }
  .who { flex: 1; min-width: 0; }
  .top { display: flex; justify-content: space-between; align-items: baseline; gap: 8px; }
  .hp { display: flex; align-items: center; gap: 10px; margin-top: 6px; }
  .num { font-weight: 700; font-size: 24px; line-height: 24px; min-width: 76px; text-align: right; white-space: nowrap; }
  .moves { margin-top: 12px; }
  .move { padding: 5px 8px 9px; margin: 0 -8px; }
  .line { display: flex; align-items: baseline; gap: 10px; }
  .move .name { flex: 1; min-width: 150px; font-size: 26px; color: var(--mist); }
  .range, .ko { font-size: 24px; line-height: 30px; white-space: nowrap; }
  .range { flex: none; font-weight: 400; color: var(--mist); }
  .ko { min-width: 0; overflow: hidden; text-overflow: ellipsis; font-weight: 700; color: var(--sand); }
  .chosen { background: var(--kelp); box-shadow: inset 6px 0 0 var(--glass); }
  .chosen .name, .chosen .range { color: var(--foam); }
  .threat { margin-top: 8px; font-size: 24px; line-height: 30px; color: var(--mist); }
  .threat b, .lethal { color: var(--buoy); font-weight: 700; }
  .area { font-weight: 700; font-size: 30px; line-height: 36px; }
  .goal { color: var(--mist); margin-top: 2px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .enc { display: flex; gap: 14px; align-items: center; margin-top: 12px; padding: 8px; background: var(--kelp); }
  .enc .name { font-size: 32px; line-height: 36px; }
  .species, .none { color: var(--mist); }
  .none { margin-top: 12px; }
  .outcome { display: inline-block; font-weight: 700; font-size: 24px; line-height: 30px; padding: 0 8px; background: var(--reef); }
  .caught { background: var(--good); color: var(--ink); }
  .fainted, .fled, .ran { background: var(--buoy); color: var(--ink); }
</style>
