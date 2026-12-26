// @vitest-environment jsdom
import { render } from "@testing-library/svelte";
import { expect, test } from "vitest";
import DecisionCard from "./DecisionCard.svelte";
import type { Card, View } from "../view";

type Battle = Extract<Card, { mode: "battle" }>;
const header: View["header"] = {
  story: "Test", attempt: 1, episode: 1, badges: 0, cap: null, cap_lifted: false, deaths: 0, caught: 0, goal: null, area: null,
  narrator: "Claude",
};
const ours = { nickname: "Moss", species: "Shroomish", icon: null, level: 10, hp: 20, max_hp: 80 };
const foe = { species: "Rattata", icon: null, level: 9, hp_pct: 50 };
const card = (over: Partial<Battle>): Battle =>
  ({ mode: "battle", ours, foe, rows: [], action: null, foe_max: null, reason: null, ...over });
const show = (over: Partial<Battle>) => render(DecisionCard, { card: card(over), header }).container;

test.each<[string, Partial<Battle>]>([
  ["no ours", { ours: null, foe_max: 30 }],
  ["no foe", { foe: null, foe_max: 30 }],
  ["neither", { ours: null, foe: null }],
  ["unknown HP", { ours: { ...ours, hp: null, max_hp: null }, foe: { ...foe, hp_pct: null }, foe_max: 30 }],
  ["unknown damage", { rows: [{ move: "Growl", min: null, max: null, ko: null, chosen: true }] }],
])("%s: no null, undefined or NaN in the page", (_, over) => {
  expect(show(over).innerHTML.replace(/<!--.*?-->/g, "")).not.toMatch(/null|undefined|NaN/);
});

test("the lethal line replaces the normal one", () => {
  const safe = show({ foe_max: 24 });
  expect(safe.textContent).toContain("Rattata hits back for up to 24%");
  expect(safe.textContent).not.toContain("can kill");

  const lethal = show({ foe_max: 25 });
  expect(lethal.textContent).toContain("Rattata can kill this turn: up to 25%");
  expect(lethal.textContent).not.toContain("hits back");
});

test("names are text, not HTML", () => {
  const c = show({ ours: { ...ours, nickname: "<b>Salt</b> & Co" }, foe: { ...foe, species: "<b>Foe</b>" } });
  const names = Array.from(c.querySelectorAll(".name"));
  expect(names.map((n) => n.textContent)).toEqual(["<b>Salt</b> & Co", "<b>Foe</b>"]);
  expect(c.querySelector(".name b")).toBeNull();
});

test("a trainer battle before its first turn says so", () => {
  expect(show({ ours: null, foe: null }).textContent).toContain("Trainer battle");
  expect(show({ ours: null }).textContent).not.toContain("Trainer battle");
});

test("a long KO label keeps the move name and the range", () => {
  // the widths themselves need a real browser
  const ko = "guaranteed 2HKO after Leech Seed recovery";
  const line = show({ rows: [{ move: "Double Kick", min: 40, max: 50, ko, chosen: true }] }).querySelector(".line")!;
  expect(Array.from(line.children, (e) => e.textContent)).toEqual(["Double Kick", "40-50%", ko]);
});
