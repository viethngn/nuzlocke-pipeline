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
  expect(kelp.textContent).toContain("dead");
  expect(kelp.textContent).not.toContain("0/40");
});

test("two members with the same nickname both show", () => {
  const { container } = render(TeamBar, { team: [mon("Moss", 30, 40), mon("Moss", 10, 40)] });
  expect(container.querySelectorAll(".slot:not(.empty)")).toHaveLength(2);
});

test("a status badge has its status as a class; a dead mon has no badge", () => {
  const names = ["psn", "tox", "par", "slp", "frz", "frb"];
  const { container } = render(TeamBar, { team: names.map((status) => ({ ...mon(status, 9, 40), status })) });
  const badges = Array.from(container.querySelectorAll(".status"));
  expect(badges.map((b) => b.textContent)).toEqual(names);
  badges.forEach((b, i) => expect(b.classList.contains(names[i])).toBe(true));

  const dead = render(TeamBar, { team: [{ ...mon("Kelp", 0, 40), status: "brn" }] });
  expect(dead.container.querySelector(".status")).toBeNull();
});
