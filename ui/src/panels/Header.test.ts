// @vitest-environment jsdom
import { render } from "@testing-library/svelte";
import { expect, test } from "vitest";
import Header from "./Header.svelte";

test.each([["Salt Road", false], ["Elevenchars", false], ["The Long Way Home", true]])("%s: long name class %s", (story, long) => {
  const header = {
    story, attempt: 1, episode: 1, badges: 0, cap: null, cap_lifted: false, deaths: 0, caught: 0, goal: null, area: null,
    narrator: "Claude",
  };
  const name = render(Header, { header }).container.querySelector(".story")!;
  expect(name.textContent).toBe(story);
  expect(name.classList.contains("long")).toBe(long);
});
