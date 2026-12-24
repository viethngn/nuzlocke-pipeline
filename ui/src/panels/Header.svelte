<script lang="ts">
  import type { View } from "../view";
  let { header: h }: { header: View["header"] } = $props();
</script>

<section>
  <div class="top px"><span class="story" class:long={h.story.length > 11}>{h.story}</span><span class="ep">Ep {h.episode}{h.attempt > 1 ? ` try ${h.attempt}` : ""}</span></div>
  <div class="stats">
    <div><b class="px">{h.badges}</b><span>{h.badges === 1 ? "badge" : "badges"}</span></div>
    <div><b class="px">{h.cap_lifted ? "off" : (h.cap ?? "?")}</b><span>level cap</span></div>
    <div><b class="px">{h.caught}</b><span>caught</span></div>
    <div class:dead={h.deaths > 0}><b class="px">{h.deaths}</b><span>dead</span></div>
  </div>
</section>

<style>
  section { flex: none; height: 136px; padding-top: 12px; border-bottom: 4px solid var(--reef); }
  .top { display: flex; justify-content: space-between; align-items: baseline; }
  .story { font-size: 30px; line-height: 36px; font-weight: 700; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; min-width: 0; }
  .story.long { font: 700 30px/36px "Barlow Semi Condensed", sans-serif; }
  .ep { font-size: 24px; font-weight: 400; color: var(--glass); white-space: nowrap; margin-left: 16px; }
  .stats { display: grid; grid-template-columns: repeat(4, 1fr); margin-top: 8px; }
  b { display: block; font-weight: 400; font-size: 30px; line-height: 32px; }
  .stats span { display: block; font-size: 24px; line-height: 26px; color: var(--mist); }
  .dead b { color: var(--buoy); }
</style>
