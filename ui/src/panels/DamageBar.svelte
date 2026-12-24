<script lang="ts">
  // One move on the foe's max-HP scale (0-100). left: the foe's HP now.
  let { min, max, left, chosen = false }: { min: number; max: number; left: number; chosen?: boolean } = $props();
  const lo = $derived(Math.min(min, 100));
  const hi = $derived(Math.min(max, 100));
</script>

<div class="dmg" class:chosen class:kill={min >= left}>
  <div class="gone" style="width:{100 - left}%"></div>
  <div class="fills">
    <div class="sure" style="width:{lo}%"></div>
    <div class="roll" style="left:{lo}%;width:{hi - lo}%"></div>
  </div>
  <div class="mark" style="left:{left}%"></div>
</div>

<style>
  .dmg { position: relative; height: 12px; margin-top: 5px; background: #0a1a1f; }
  .dmg div { position: absolute; top: 0; bottom: 0; }
  .gone { right: 0; background: repeating-linear-gradient(135deg, #24444d 0 4px, #0a1a1f 4px 8px); }
  .fills { left: 0; width: 100%; transform-origin: left; animation: grow 0.4s ease-out; }
  .sure { left: 0; background: #3f7d77; }
  .roll { background: var(--mist); }
  .chosen .sure { background: #4fa596; }
  .chosen .roll { background: var(--glass); }
  .kill .sure, .kill .roll { background: var(--sand); }
  .dmg .mark { top: -4px; bottom: -4px; width: 4px; margin-left: -2px; background: var(--foam); }
  @keyframes grow { from { transform: scaleX(0); } }
</style>
