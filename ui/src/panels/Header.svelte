<script lang="ts">
  import type { View } from "../view";
  let { header: h }: { header: View["header"] } = $props();
</script>

<section class="panel">
  <div class="top label"><span>{h.story}</span><span>Ep {h.episode} · Try {h.attempt}</span></div>
  <div class="stats label">
    <span>Badges {h.badges}</span>
    <span>Cap {h.cap_lifted ? "off" : h.cap}</span>
    <span>Caught {h.caught}</span>
    <span class:dead={h.deaths > 0}>Deaths {h.deaths}</span>
  </div>
  <div class="goal">{h.goal ?? h.area ?? ""}</div>
</section>

<style>
  section { left: 1440px; top: 0; width: 480px; height: 120px; padding: 10px 16px; }
  .top { display: flex; justify-content: space-between; font-size: 17px; color: #8fd3ff; }
  .top span:first-child { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .top span:last-child { flex-shrink: 0; margin-left: 12px; }
  .stats { display: flex; justify-content: space-between; margin-top: 8px; font-size: 15px; }
  .dead { color: #ff6b6b; }
  .goal { margin-top: 8px; font-size: 16px; color: #c3cbe0; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
</style>
