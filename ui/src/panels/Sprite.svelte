<script lang="ts">
  let { icon, size = 64, alt = "" }: { icon: string | null; size?: number; alt?: string } = $props();
</script>

{#if icon}
  <img class="sprite" src={icon} width={size} height={size} {alt} />
{:else}
  <div class="blank" style="width:{size}px;height:{size}px"></div>
{/if}

<style>
  .blank { flex: none; border-radius: 50%; background: rgba(255, 255, 255, 0.08); }
</style>
