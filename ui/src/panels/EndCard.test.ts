// @vitest-environment jsdom
import { render } from "@testing-library/svelte";
import { expect, test } from "vitest";
import EndCard from "./EndCard.svelte";
import type { End } from "../view";

// jsdom has no Web Animations
Element.prototype.animate = () => ({ cancel() {}, finished: Promise.resolve() }) as unknown as Animation;

const full: End = {
  episode: 3, result: "badge", badge: 2, catches: ["Kelp"],
  deaths: [{ nickname: "Moss", species: "Shroomish", icon: null }],
  team: [{ nickname: "Kelp", species: "Wingull", icon: null, level: 12, hp: 20, max_hp: 30, status: null }],
  goodbye: "On to the next town.",
};

test.each(["badge", "won", "lost"] as const)("%s: no stream, subscribe or next video text", (result) => {
  const { container } = render(EndCard, { end: { ...full, result }, narrator: "Pebble" });
  expect(container.textContent).toContain("On to the next town.");
  expect(container.querySelector(".tab")?.textContent).toBe("Pebble");
  expect(container.textContent).not.toMatch(/stream|subscribe|next video/i);
});

test("empty team, no goodbye, a catch without a name", () => {
  // the server sends null for a catch that has no nickname
  const catches = [null, "Kelp"] as unknown as string[];
  const { container } = render(EndCard, { end: { ...full, team: [], deaths: [], goodbye: null, catches } });
  expect(container.textContent).toContain("Badge 2 won");
  expect(container.textContent).toContain("Caught this episode: Kelp");
  expect(container.textContent).not.toMatch(/null|undefined|The team|Fell|Claude/);
});
