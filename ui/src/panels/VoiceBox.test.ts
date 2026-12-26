// @vitest-environment jsdom
import { render } from "@testing-library/svelte";
import { expect, test } from "vitest";
import VoiceBox from "./VoiceBox.svelte";

// jsdom has no Web Animations; this one never finishes, so an old text that fades out would stay
Element.prototype.animate = () => ({ cancel() {} }) as unknown as Animation;

test("a new text replaces the old one at once", async () => {
  const { container, rerender } = render(VoiceBox, { say: { id: "1", text: "The old note.", action: "switch to Moss" } });
  await rerender({ say: { id: "2", text: "The new note.", action: null } });
  expect(container.querySelector(".text")?.textContent?.trim()).toBe("The new note.");
  expect(container.querySelectorAll(".say")).toHaveLength(1);
});

test.each([["Pebble", "Pebble"], [undefined, "Claude"]])("narrator %s: the label says %s", (narrator, label) => {
  const { container } = render(VoiceBox, { say: { id: "1", text: "A note.", action: null }, narrator });
  expect(container.querySelector(".tab")?.textContent).toBe(label);
});
