<script lang="ts">
  import { connectUrl, currentSay, type View } from "./view";
  import sample from "./sample-view.json";
  import Header from "./panels/Header.svelte";
  import TeamBar from "./panels/TeamBar.svelte";
  import DecisionCard from "./panels/DecisionCard.svelte";
  import Moment from "./panels/Moment.svelte";
  import VoiceBox from "./panels/VoiceBox.svelte";
  import Feed from "./panels/Feed.svelte";
  import EndCard from "./panels/EndCard.svelte";

  let view = $state<View | null>(null);
  let room = $state(0); // px left for the voice box and the feed
  const say = $derived(view && currentSay(view));
  const params = new URLSearchParams(location.search);

  if (params.has("sample")) {
    // ?sample=battle|area|start|death|badge|end, and &result=won|lost for the end card
    const base = sample.battle as View;
    const name = params.get("sample") ?? "";
    const part = (name in sample ? sample[name as keyof typeof sample] : {}) as Partial<View>;
    const v = { ...base, ...part, header: { ...base.header, ...part.header } };
    if (name === "end") {
      const result = params.get("result") ?? "";
      v.end = (result in sample.ends ? sample.ends[result as keyof typeof sample.ends] : sample.ends.badge) as View["end"];
    }
    // a moment only shows for an item that arrives, so the feed comes a tick after the rest
    view = { ...v, feed: base.feed };
    setTimeout(() => (view = v));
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
    <aside>
      <Header header={view.header} />
      <Moment feed={view.feed} header={view.header}>
        <DecisionCard card={view.card} header={view.header} />
      </Moment>
      <div class="notes" bind:clientHeight={room}>
        {#if say}<VoiceBox {say} {room} narrator={view.header.narrator} />{/if}
        <Feed feed={view.feed} skip={say?.id ?? null} />
      </div>
    </aside>
    <TeamBar team={view.team} />
    {#if view.end}<EndCard end={view.end} narrator={view.header.narrator} />{/if}
  </main>
{/if}

<style>
  :global(:root) {
    --abyss: #0c2027; /* ground of every panel */
    --kelp: #173640; /* raised surfaces, bar tracks */
    --reef: #2b5560; /* rules, outlines */
    --glass: #7fd6c2; /* the agent's choice */
    --foam: #f4f1e1; /* text on dark; voice box paper */
    --ink: #12262d; /* text on light */
    --mist: #a9c3c4; /* secondary text */
    --buoy: #ff5a4d; /* death, danger */
    --sand: #f3c24f; /* badge, KO, warning */
    --good: #5bd37c;
  }
  :global(html), :global(body) { margin: 0; background: transparent; overflow: hidden; }
  :global(body) { font: 500 26px/34px "Barlow Semi Condensed", system-ui, sans-serif; color: var(--foam); }
  :global(*) { box-sizing: border-box; }
  :global(.px) { font-family: "Silkscreen", monospace; }
  :global(.name) { font-weight: 700; font-size: 28px; line-height: 30px; white-space: nowrap; overflow: hidden;
    text-overflow: ellipsis; }
  :global(.lv) { font-size: 24px; line-height: 28px; color: var(--mist); white-space: nowrap; }
  main { position: relative; width: 1920px; height: 1080px; }
  /* x 0-1440, y 0-960 is the game: only the end card may cover it */
  aside { position: absolute; left: 1440px; top: 0; width: 480px; height: 1080px; background: var(--abyss);
    border-left: 4px solid var(--reef); padding: 0 18px 16px; display: flex; flex-direction: column; }
  .notes { flex: 1 1 0; min-height: 0; display: flex; flex-direction: column; }
</style>
