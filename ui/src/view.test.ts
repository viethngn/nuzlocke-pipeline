import { describe, expect, it } from "vitest";
import { connectUrl, currentSay, cutText, hpColor, iconScale, isLethal, ordinal, type Card, type FeedItem } from "./view";

describe("hpColor", () => {
  it("is good above 50%", () => {
    expect(hpColor(51, 100)).toBe("good");
    expect(hpColor(100, 100)).toBe("good");
  });
  it("is warn above 20% up to 50%", () => {
    expect(hpColor(50, 100)).toBe("warn");
    expect(hpColor(21, 100)).toBe("warn");
  });
  it("is bad at 20% or below", () => {
    expect(hpColor(20, 100)).toBe("bad");
    expect(hpColor(1, 100)).toBe("bad");
    expect(hpColor(0, 100)).toBe("bad");
  });
  it("is bad when max is zero or negative", () => {
    expect(hpColor(5, 0)).toBe("bad");
    expect(hpColor(5, -10)).toBe("bad");
  });
});

describe("connectUrl", () => {
  it("uses ws on http", () => {
    expect(connectUrl({ protocol: "http:", host: "localhost:8765" })).toBe("ws://localhost:8765/ws");
  });
  it("uses wss on https", () => {
    expect(connectUrl({ protocol: "https:", host: "example.com" })).toBe("wss://example.com/ws");
  });
});

describe("isLethal", () => {
  it("counts a hit that takes exactly what is left", () => {
    expect(isLethal({ hp: 20, max_hp: 80 }, 25)).toBe(true);
    expect(isLethal({ hp: 20, max_hp: 80 }, 24.9)).toBe(false);
  });
  it("is false when a number is unknown", () => {
    expect(isLethal(null, 100)).toBe(false);
    expect(isLethal({ hp: null, max_hp: null }, 100)).toBe(false);
    expect(isLethal({ hp: 20, max_hp: null }, 100)).toBe(false);
    expect(isLethal({ hp: 20, max_hp: 80 }, null)).toBe(false);
  });
});

it("ordinal", () => {
  expect([1, 2, 3, 4, 11, 12, 13, 21, 111].map(ordinal)).toEqual(
    ["1st", "2nd", "3rd", "4th", "11th", "12th", "13th", "21st", "111th"]);
});

describe("iconScale", () => {
  it("is the largest whole number that fits the box", () => {
    expect(iconScale(16, 17, 64)).toBe(3);
    expect(iconScale(16, 16, 64)).toBe(4);
    expect(iconScale(32, 20, 96)).toBe(3);
  });
  it("is never under 1", () => {
    expect(iconScale(100, 20, 64)).toBe(1);
    expect(iconScale(0, 0, 64)).toBe(1);
  });
});

describe("currentSay", () => {
  const item = (id: string, kind: FeedItem["kind"]): FeedItem => ({ id, kind, text: `text ${id}`, mood: null, mon: null });
  const battle = (chosen: boolean, action: string | null, reason: string | null): Card => ({
    mode: "battle", ours: null, foe: null, foe_max: null, action, reason,
    rows: [{ move: "Tackle", min: 1, max: 2, ko: null, chosen }],
  });
  const area: Card = { mode: "area", area: null, encounter: null };
  const feed = [item("1", "narration"), item("2", "decision"), item("3", "catch")];

  it("gives the reason in battle, without repeating a chosen move", () => {
    expect(currentSay({ card: battle(true, "Tackle", "It kills."), feed })).toEqual({ id: null, text: "It kills.", action: null });
  });
  it("gives the action as a headline when no row is chosen", () => {
    expect(currentSay({ card: battle(false, "switch to Moss", null), feed })).toEqual({ id: null, text: "", action: "switch to Moss" });
  });
  it("otherwise gives the newest narration or decision", () => {
    const newest = { id: "2", text: "text 2", action: null };
    expect(currentSay({ card: area, feed })).toEqual(newest);
    expect(currentSay({ card: battle(false, null, null), feed })).toEqual(newest);
    expect(currentSay({ card: area, feed: [...feed, item("4", "narration")] })?.id).toBe("4");
  });
  it("gives the narration of the battle card before its reason", () => {
    const say = (action: boolean, chosen = false, id = "1") =>
      currentSay({ card: { ...battle(chosen, "switch to Moss", "It kills."), said: { id, action } } as Card, feed });
    expect(say(true)).toEqual({ id: "1", text: "text 1", action: "switch to Moss" });
    expect(say(false)).toEqual({ id: "1", text: "text 1", action: null }); // an earlier turn's headline
    expect(say(true, true)).toEqual({ id: "1", text: "text 1", action: null });
    // it has left the feed, or there is none: the reason, as before
    expect(say(false, false, "gone")).toEqual({ id: null, text: "It kills.", action: "switch to Moss" });
    expect(currentSay({ card: { ...battle(true, null, "It kills."), said: null } as Card, feed })?.text).toBe("It kills.");
  });
  it("is null when there is nothing to say", () => {
    expect(currentSay({ card: area, feed: [] })).toBeNull();
    expect(currentSay({ card: area, feed: [item("3", "catch")] })).toBeNull();
  });
});

describe("cutText", () => {
  const upTo = (max: number) => (length: number) => length <= max;
  it("keeps a text that fits", () => {
    expect(cutText("One. Two.", upTo(9))).toBe("One. Two.");
  });
  it("ends at the last sentence that fits", () => {
    expect(cutText("We won it. Moss held on. Then came the storm.", upTo(35))).toBe("We won it. Moss held on.");
    expect(cutText('Moss said "go on." We went on and on.', upTo(25))).toBe('Moss said "go on."');
  });
  it("ends at a whole word when a sentence would drop too much", () => {
    const text = "No. The long road east starts tomorrow";
    const cut = cutText(text, upTo(26));
    expect(cut).toBe("No. The long road…");
    expect(cut.length).toBeLessThanOrEqual(26);
  });
  it("does not add its ellipsis to one that is there", () => {
    expect(cutText("It took a turn to win and then... we left town", upTo(36))).toBe("It took a turn to win and then…");
  });
  it("does not end a sentence inside a number", () => {
    expect(cutText("It took 3.5 turns to win and then we left town", upTo(36))).toBe("It took 3.5 turns to win and then…");
  });
});
