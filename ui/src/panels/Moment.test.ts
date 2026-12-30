// @vitest-environment jsdom
import { render } from "@testing-library/svelte";
import { createRawSnippet, tick } from "svelte";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import Moment from "./Moment.svelte";
import type { FeedItem, View } from "../view";

const header: View["header"] = {
  story: "Test", attempt: 1, episode: 1, badges: 0, cap: null, cap_lifted: false, deaths: 2, caught: 0, goal: null, area: null,
  narrator: "Claude",
};
const children = createRawSnippet(() => ({ render: () => "<p>the panel</p>" }));
const death: FeedItem = {
  id: "2", kind: "death", text: "Moss the Shroomish fell", mood: null, mon: { nickname: "Moss", species: "Shroomish", icon: null },
};
const note = (id: string): FeedItem => ({ id, kind: "narration", text: "A note.", mood: null, mon: null });

beforeEach(() => {
  vi.useFakeTimers();
  // jsdom has no Web Animations
  Element.prototype.animate = vi.fn(() => ({ cancel() {}, finished: Promise.resolve() }) as unknown as Animation);
});
afterEach(() => vi.useRealTimers());

const pass = async (ms: number) => { vi.advanceTimersByTime(ms); await tick(); };

test("a death already in the feed on load is not shown", async () => {
  const { container, rerender } = render(Moment, { feed: [note("1"), death], header, children });
  expect(container.textContent).toContain("the panel");
  await rerender({ feed: [note("1"), death, note("3")] });
  expect(container.textContent).toContain("the panel");
  expect(container.querySelector(".death")).toBeNull();
});

test("a new death takes the panel's place for 8 s, whatever else arrives", async () => {
  const { container, rerender } = render(Moment, { feed: [note("1")], header, children });
  await rerender({ feed: [note("1"), death] });
  expect(container.querySelector(".death")?.textContent).toContain("2nd death of the run");
  expect(container.textContent).toContain("Shroomish, gone for good");
  expect(container.textContent).not.toContain("the panel");

  await pass(5000);
  await rerender({ feed: [note("1"), { ...death }, note("3")], header: { ...header, caught: 1 } });
  await pass(2999);
  expect(container.querySelector(".death")).not.toBeNull();
  await pass(1);
  expect(container.querySelector(".death")).toBeNull();
  expect(container.textContent).toContain("the panel");
});
