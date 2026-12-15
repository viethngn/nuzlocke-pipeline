// @vitest-environment jsdom
import { render } from "@testing-library/svelte";
import { expect, test } from "vitest";
import TeamBar from "./TeamBar.svelte";
import type { Member } from "../view";

const mon = (nickname: string, hp: number | null, max_hp: number | null): Member =>
  ({ nickname, species: "Rattata", icon: null, level: 5, hp, max_hp, status: null });

test("null HP: no bar, no text, not fainted; 0 HP: fainted", () => {
  const { container } = render(TeamBar, { team: [mon("Ok", 30, 40), mon("Moss", null, null), mon("Kelp", 0, 40)] });
  const [ok, moss, kelp] = Array.from(container.querySelectorAll<HTMLElement>(".slot"));

  expect(ok.querySelector(".bar")).not.toBeNull();
  expect(ok.textContent).toContain("30/40");
  expect(ok.classList.contains("fainted")).toBe(false);

  expect(moss.querySelector(".bar")).toBeNull();
  expect(moss.textContent).not.toContain("null");
  expect(moss.textContent).not.toContain("/");
  expect(moss.classList.contains("fainted")).toBe(false);

  expect(kelp.classList.contains("fainted")).toBe(true);
});
