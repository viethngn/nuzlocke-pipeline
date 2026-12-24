<script lang="ts">
  import { untrack, type Snippet } from "svelte";
  import { fade } from "svelte/transition";
  import { ordinal, type FeedItem, type View } from "../view";
  import Sprite from "./Sprite.svelte";
  // A new death or badge takes the panel's place (children) for 8 s; one already in the feed on load does not.
  let { feed, header: h, children }: { feed: FeedItem[]; header: View["header"]; children: Snippet } = $props();

  const newest = $derived(feed.findLast((f) => f.kind === "death" || f.kind === "badge"));
  const id = $derived(newest?.id);
  let done = $state(untrack(() => id));
  const f = $derived(id === done ? undefined : newest);

  $effect(() => {
    if (id === untrack(() => done)) return;
    const shown = id; // depends on the id alone, so other updates do not restart the 8 s
    const timer = setTimeout(() => (done = shown), 8000);
    return () => clearTimeout(timer);
  });
</script>

{#if f?.kind === "death"}
  <section class="death">
    <div class="px kicker">{ordinal(h.deaths)} death of the run</div>
    <div class="row">
      {#if f.mon}<Sprite icon={f.mon.icon} size={96} alt={f.mon.species} />{/if}
      <div>
        <div class="px big">{f.mon ? f.mon.nickname : f.text}</div>
        {#if f.mon}<div class="sub">{f.mon.species}, gone for good</div>{/if}
      </div>
    </div>
  </section>
{:else if f}
  <section class="badge">
    <div class="px kicker">Gym beaten</div>
    <div class="px big">Badge {h.badges}</div>
    {#if h.cap_lifted}<div class="sub">Level cap lifted</div>
    {:else if h.cap != null}<div class="sub">Level cap is now {h.cap}</div>{/if}
  </section>
{:else}
  <div class="panel" in:fade={{ duration: 300 }}>{@render children()}</div>
{/if}

<style>
  .panel { flex: none; }
  section { flex: none; padding: 14px 14px 16px; margin: 14px -18px 4px; }
  .death { background: #000; border: solid var(--buoy); border-width: 8px 0; }
  .badge { background: var(--sand); color: var(--ink); }
  .kicker { font-weight: 700; font-size: 24px; line-height: 30px; }
  .death .kicker { color: var(--buoy); }
  .death :global(.sprite) { filter: grayscale(1) brightness(0.8); }
  .row { display: flex; gap: 16px; align-items: center; margin-top: 8px; }
  .big { font-weight: 700; font-size: 40px; line-height: 44px; overflow-wrap: anywhere; }
  .sub { font-size: 28px; line-height: 34px; }
  .death .sub { color: var(--mist); }
</style>
