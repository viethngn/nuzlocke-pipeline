<script lang="ts">
  import { hpColor } from "../view";
  let { hp, max }: { hp: number; max: number } = $props();
</script>

<div class="bar"><div class={hpColor(hp, max)} style="width:{max > 0 ? (100 * hp) / max : 0}%"></div></div>

<style>
  .bar { height: 10px; background: #1b2338; border: 1px solid #44506e; }
  .bar div { height: 100%; transition: width 0.4s; }
  .good { background: #3fd06b; }
  .warn { background: #f2c230; }
  .bad { background: #e5484d; }
</style>
