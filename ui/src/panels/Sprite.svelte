<script lang="ts">
  import { iconScale } from "../view";
  let { icon, size = 64, alt = "", dead = false }: { icon: string | null; size?: number; alt?: string; dead?: boolean } = $props();
  let w = $state(0);
  let h = $state(0);
  let broken = $state<string | null>(null); // the icon URL that failed to load
  const scale = $derived(iconScale(w, h, size));
</script>

<div class="sprite" class:dead style="width:{size}px;height:{size}px">
  {#if icon && icon !== broken}
    <!-- 0 px until loaded: the size comes from the trimmed file -->
    <img src={icon} {alt} style="width:{w * scale}px;height:{h * scale}px"
      bind:naturalWidth={w} bind:naturalHeight={h} onerror={() => (broken = icon)} />
  {:else}
    <div class="blank"></div>
  {/if}
</div>

<style>
  .sprite { flex: none; display: flex; align-items: flex-end; justify-content: center; transition: filter 0.6s; }
  .dead { filter: grayscale(1) brightness(0.7); }
  img { display: block; flex: none; image-rendering: pixelated; }
  .blank { width: 100%; height: 100%; background: var(--kelp); }
</style>
