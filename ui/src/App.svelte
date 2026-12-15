<script lang="ts">
  import { connectUrl, type View } from "./view";
  import sample from "./sample-view.json";
  import Header from "./panels/Header.svelte";
  import TeamBar from "./panels/TeamBar.svelte";
  import DecisionCard from "./panels/DecisionCard.svelte";
  import Feed from "./panels/Feed.svelte";
  import EndCard from "./panels/EndCard.svelte";

  let view = $state<View | null>(null);
  const params = new URLSearchParams(location.search);

  if (params.has("sample")) {
    const v = sample as View;
    // ?sample=end previews the end card
    view = params.get("sample") === "end"
      ? { ...v, end: { episode: 3, result: "badge", badge: 2, catches: ["Tide"],
          deaths: [{ nickname: "Shell", species: "Wurmple", icon: null }], team: v.team,
          goodbye: "Two badges down. Pebble carried us through the dojo; Shell stays on the pier. Next: the long sail east." } }
      : v;
  } else {
    // keeps the last view while the socket is down; retries every 2 s
    const connect = () => {
      const ws = new WebSocket(connectUrl(location));
      ws.onmessage = (e) => {
        const msg = JSON.parse(e.data);
        if (msg.type === "view") view = msg.view;
      };
      ws.onclose = () => setTimeout(connect, 2000);
    };
    connect();
  }
</script>

{#if view}
  <main>
    <TeamBar team={view.team} />
    <Header header={view.header} />
    <DecisionCard card={view.card} />
    <Feed feed={view.feed} />
    {#if view.end}<EndCard end={view.end} />{/if}
  </main>
{/if}

<style>
  :global(html), :global(body) { margin: 0; background: transparent; overflow: hidden; }
  :global(body) { font: 18px/1.35 system-ui, sans-serif; color: #f2f4f8; }
  :global(.label) { font-family: "Silkscreen", monospace; letter-spacing: 0.04em; }
  :global(.panel) { position: absolute; box-sizing: border-box; background: rgba(12, 18, 32, 0.86);
    border: 2px solid #2c3a5c; }
  :global(img.sprite) { image-rendering: pixelated; }
  main { position: relative; width: 1920px; height: 1080px; }
</style>
