<script lang="ts">
  import type { Card } from "../view";
  import Sprite from "./Sprite.svelte";
  import HpBar from "./HpBar.svelte";
  let { card }: { card: Card } = $props();
  const pct = (n: number | null) => (n == null ? "" : `${Math.round(n)}%`);
</script>

<section class="panel">
  {#if card.mode === "battle"}
    <div class="label title">Battle</div>
    <div class="vs">
      {#if card.ours}
        <div class="side">
          <Sprite icon={card.ours.icon} size={56} alt={card.ours.species} />
          <div><div class="name">{card.ours.nickname}</div><div class="label sub">Lv {card.ours.level}</div>
            {#if card.ours.hp != null && card.ours.max_hp != null}<HpBar hp={card.ours.hp} max={card.ours.max_hp} />{/if}</div>
        </div>
      {/if}
      {#if card.foe}
        <div class="side">
          <Sprite icon={card.foe.icon} size={56} alt={card.foe.species} />
          <div><div class="name">{card.foe.species}</div><div class="label sub">Lv {card.foe.level}</div>
            {#if card.foe.hp_pct != null}<HpBar hp={card.foe.hp_pct} max={100} />{/if}</div>
        </div>
      {/if}
    </div>
    {#if card.action}<div class="action">{card.action}</div>{/if}
    <table>
      <tbody>
        {#each card.rows as r}
          <tr class:chosen={r.chosen}>
            <td>{r.chosen ? "▶ " : ""}{r.move}</td>
            <td class="label num">{r.min == null ? "—" : `${pct(r.min)}-${pct(r.max)}`}</td>
            <td class="label ko">{r.ko ?? ""}</td>
          </tr>
        {/each}
      </tbody>
    </table>
    {#if card.foe_max != null}<div class="label threat">Foe hits up to {pct(card.foe_max)}</div>{/if}
    {#if card.reason}<div class="reason">{card.reason}</div>{/if}
  {:else}
    <div class="label title">{card.area ?? "Exploring"}</div>
    {#if card.encounter}
      <div class="side enc">
        <Sprite icon={card.encounter.icon} size={96} alt={card.encounter.species} />
        <div>
          <div class="name">{card.encounter.nickname ?? card.encounter.species}</div>
          <div class="label sub outcome {card.encounter.outcome}">{card.encounter.outcome}</div>
        </div>
      </div>
    {/if}
  {/if}
</section>

<style>
  section { left: 1440px; top: 120px; width: 480px; height: 410px; padding: 12px 16px; overflow: hidden; }
  .title { font-size: 18px; color: #8fd3ff; margin-bottom: 8px; }
  .vs { display: flex; gap: 12px; }
  .side { flex: 1; display: flex; align-items: center; gap: 8px; min-width: 0; }
  .side > div { flex: 1; min-width: 0; }
  .name { font-weight: 700; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .sub { font-size: 13px; color: #c3cbe0; margin-bottom: 4px; }
  .action { margin-top: 10px; font-weight: 700; color: #f2c230; }
  table { width: 100%; margin-top: 10px; border-collapse: collapse; font-size: 17px; }
  td { padding: 3px 4px; }
  .num { text-align: right; font-size: 14px; }
  .ko { text-align: right; font-size: 13px; color: #ff9f6b; width: 60px; }
  tr.chosen { background: rgba(143, 211, 255, 0.16); color: #fff; font-weight: 700; }
  .threat { margin-top: 6px; font-size: 13px; color: #ff9f6b; }
  .reason { margin-top: 8px; font-style: italic; color: #dfe5f2; }
  .enc { margin-top: 20px; }
  .outcome { text-transform: uppercase; font-size: 16px; }
  .caught { color: #3fd06b; }
  .fainted, .fled, .ran { color: #ff6b6b; }
</style>
