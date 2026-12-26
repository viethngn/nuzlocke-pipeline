<script lang="ts">
  import { tick } from "svelte";
  import { fade } from "svelte/transition";
  import { cutText, type Say } from "../view";
  // room: px the box may take, tab and margins included (0: not known yet).
  // big: the end card's goodbye; its box shrinks to the space left, and the text is cut to match.
  let { say, big = false, room = 0, narrator = "Claude" }: { say: Say; big?: boolean; room?: number; narrator?: string } =
    $props();
  const long = $derived(say.text.length > (big ? 230 : 220));

  let action = $state<HTMLElement>();
  let actionHeight = $state(0);
  $effect(() => {
    say.action; // re-measure when it changes: a long one wraps
    actionHeight = action ? action.offsetHeight + 8 : 0;
  });
  // 88: margins 30 + 16, borders 8, padding 34
  const lines = $derived(room ? Math.max(1, Math.min(10, Math.floor((room - 88 - actionHeight) / (long ? 33 : 36)))) : 10);

  let box: HTMLElement;
  let text = $state<HTMLElement>();
  let shown = $derived(say.text);
  async function fit(full: string) {
    shown = full;
    await tick();
    const node = text?.firstChild;
    if (!node || full !== say.text || box.scrollHeight <= box.clientHeight) return;
    const bottom = box.getBoundingClientRect().bottom;
    const range = document.createRange();
    range.setStart(node, 0);
    shown = cutText(full, (n) => {
      range.setEnd(node, n);
      return range.getBoundingClientRect().bottom <= bottom;
    });
  }
  $effect(() => {
    if (!big) return;
    const full = say.text;
    fit(full);
    document.fonts?.ready.then(() => fit(full)); // widths change if the font arrives late
  });
</script>

<section class:long class:big>
  <span class="px tab">{narrator}</span>
  <div class="text" bind:this={box}>
    {#key `${say.action}\n${say.text}`}
      <div in:fade={{ duration: 150 }}>
        {#if say.action}<div class="px action" bind:this={action}>{say.action}</div>{/if}
        {#if say.text}<div class="say" bind:this={text} style:-webkit-line-clamp={big ? "none" : lines}>{shown}</div>{/if}
      </div>
    {/key}
  </div>
</section>

<style>
  section { flex: none; position: relative; margin-top: 30px; background: var(--foam); color: var(--ink);
    border: 4px solid var(--glass); box-shadow: 0 0 0 4px var(--ink), 0 0 0 6px var(--reef); padding: 20px 16px 14px; }
  .tab { position: absolute; left: 10px; top: -24px; font-weight: 700; font-size: 24px; line-height: 30px;
    background: var(--glass); color: var(--ink); padding: 0 10px; box-shadow: 0 0 0 4px var(--ink);
    max-width: calc(100% - 20px); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .action { font-weight: 700; font-size: 24px; line-height: 30px; overflow-wrap: anywhere; }
  .action + .say { margin-top: 8px; }
  .say { font-size: 28px; line-height: 36px; overflow-wrap: anywhere; display: -webkit-box; -webkit-box-orient: vertical;
    overflow: hidden; }
  .long .say { font-size: 26px; line-height: 33px; }
  .big { flex: 0 1 auto; min-height: 0; margin-top: 44px; display: flex; flex-direction: column; }
  .big .text { min-height: 0; overflow: hidden; }
  .big .say { display: block; font-size: 32px; line-height: 42px; }
  .big.long .say { font-size: 26px; line-height: 34px; }
</style>
