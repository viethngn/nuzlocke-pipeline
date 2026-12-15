<script lang="ts">
  import { fly } from "svelte/transition";
  import type { FeedItem } from "../view";
  let { feed }: { feed: FeedItem[] } = $props();
</script>

<section class="panel">
  {#each feed as f (f.id)}
    <div class="item {f.kind}" in:fly={{ x: 60, duration: 300 }}>
      {#if f.kind !== "narration"}<span class="label tag">{f.kind.replace("_", " ")}</span>{/if}
      {f.text}
    </div>
  {/each}
</section>

<style>
  /* newest last, pinned to the bottom; old items scroll off the top */
  section { left: 1440px; top: 530px; width: 480px; height: 550px; padding: 12px 16px;
    display: flex; flex-direction: column; justify-content: flex-end; overflow: hidden; gap: 8px; }
  .item { flex: none; padding: 6px 10px; border-left: 4px solid #44506e; background: rgba(255, 255, 255, 0.04); }
  .narration { border-color: #8fd3ff; font-style: italic; }
  .tag { display: block; font-size: 12px; color: #8a96b4; text-transform: uppercase; }
  .catch { border-color: #3fd06b; }
  .death { border-color: #e5484d; color: #ff8a8a; background: rgba(229, 72, 77, 0.14); }
  .death .tag { color: #ff6b6b; }
  .badge, .run_end { border-color: #f2c230; color: #ffd966; background: rgba(242, 194, 48, 0.12); }
  .badge .tag, .run_end .tag { color: #f2c230; }
</style>
