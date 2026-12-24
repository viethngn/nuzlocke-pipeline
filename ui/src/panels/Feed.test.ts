// @vitest-environment jsdom
import { render } from "@testing-library/svelte";
import { expect, test } from "vitest";
import Feed from "./Feed.svelte";
import type { FeedItem } from "../view";

const item = (id: string): FeedItem => ({ id, kind: "narration", text: `text ${id}`, mood: null, mon: null });

test("leaves out the item the voice box is saying", () => {
  const { container } = render(Feed, { feed: [item("1"), item("2"), item("3")], skip: "2" });
  expect(Array.from(container.querySelectorAll(".item"), (e) => e.textContent)).toEqual(["text 1", "text 3"]);
});
