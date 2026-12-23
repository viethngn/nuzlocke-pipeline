import { describe, expect, it } from "vitest";
import { connectUrl, hpColor } from "./view";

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
