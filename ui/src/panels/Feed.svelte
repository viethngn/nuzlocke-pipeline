<script lang="ts">
  import { fly } from "svelte/transition";
  import type { FeedItem } from "../view";
  // skip: the item the voice box is saying now
  let { feed, skip = null }: { feed: FeedItem[]; skip?: string | null } = $props();
</script>

<section>
  {#each feed.filter((f) => f.id !== skip) as f (f.id)}
    <div class="item {f.kind}" in:fly={{ x: 60, duration: 300 }}>{f.text}</div>
  {/each}
</section>

<style>
  /* newest last, pinned to the bottom; old items fade out at the top */
  section { flex: 1; min-height: 0; margin-top: 16px; display: flex; flex-direction: column; justify-content: flex-end;
    gap: 10px; overflow: hidden; mask-image: linear-gradient(to bottom, transparent 0, #000 40px); }
  .item { flex: none; padding: 2px 0 2px 14px; border-left: 6px solid var(--reef); color: var(--mist); line-height: 32px;
    overflow-wrap: anywhere; }
  .narration { border-color: var(--glass); color: var(--foam); }
  .catch { border-color: var(--good); }
  .death { border-color: var(--buoy); color: var(--buoy); font-weight: 700; }
  .badge, .run_end { border-color: var(--sand); color: var(--sand); font-weight: 700; }
</style>
