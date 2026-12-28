export interface Member {
  nickname: string;
  species: string;
  icon: string | null;
  level: number;
  hp: number | null;
  max_hp: number | null;
  status: string | null;
}

export interface Row { move: string; min: number | null; max: number | null; ko: string | null; chosen: boolean }

export type Card =
  | {
      mode: "battle";
      ours: Omit<Member, "status"> | null;
      foe: { species: string; icon: string | null; level: number; hp_pct: number | null } | null;
      rows: Row[];
      action: string | null;
      foe_max: number | null;
      reason: string | null;
      /** The narration to show before the reason; action: whether the card's action belongs with it. */
      said?: { id: string; action: boolean } | null;
    }
  | {
      mode: "area";
      area: string | null;
      encounter: {
        species: string;
        icon: string | null;
        outcome: "caught" | "fainted" | "fled" | "ran" | "open";
        nickname: string | null;
      } | null;
    };

export interface FeedItem {
  id: string;
  kind: "narration" | "decision" | "catch" | "evolution" | "badge" | "death" | "run_end";
  text: string;
  mood: string | null;
  mon: { nickname: string; species: string; icon: string | null } | null;
}

export interface End {
  episode: number;
  result: "badge" | "won" | "lost";
  badge: number;
  catches: string[];
  deaths: { nickname: string; species: string; icon: string | null }[];
  team: Member[];
  goodbye: string | null;
}

export interface View {
  header: {
    story: string; attempt: number; episode: number; badges: number; cap: number | null; cap_lifted: boolean;
    deaths: number; caught: number; goal: string | null; area: string | null;
    narrator: string;
  };
  team: Member[];
  card: Card;
  feed: FeedItem[];
  end: End | null;
  last_id: string | null;
}

export function hpColor(hp: number, max: number): "good" | "warn" | "bad" {
  const r = max > 0 ? hp / max : 0;
  return r > 0.5 ? "good" : r > 0.2 ? "warn" : "bad";
}

export const pct = (n: number): string => `${Math.round(n)}%`;

/** The foe's best hit (% of our max HP) takes everything we have left. */
export function isLethal(ours: { hp: number | null; max_hp: number | null } | null, foeMax: number | null): boolean {
  return ours?.hp != null && !!ours.max_hp && foeMax != null && foeMax >= (100 * ours.hp) / ours.max_hp;
}

export function ordinal(n: number): string {
  const t = n % 100;
  return n + (t > 10 && t < 14 ? "th" : ["th", "st", "nd", "rd"][n % 10] ?? "th");
}

/** Largest whole number (at least 1) that keeps a w x h icon inside the box. */
export function iconScale(w: number, h: number, box: number): number {
  return w > 0 && h > 0 ? Math.max(1, Math.floor(box / Math.max(w, h))) : 1;
}

/** What the voice box says; id is the feed item it came from (null: this turn's reason). */
export interface Say { id: string | null; text: string; action: string | null }

export function currentSay({ card, feed }: Pick<View, "card" | "feed">): Say | null {
  if (card.mode === "battle") {
    // a chosen move is already marked in the rows; any other action gets a headline
    const action = card.rows.some((r) => r.chosen) ? null : card.action;
    const { said } = card;
    const told = said && feed.find((f) => f.id === said.id);
    if (told) return { id: told.id, text: told.text, action: said.action ? action : null };
    if (card.reason || action) return { id: null, text: card.reason ?? "", action };
  }
  const f = feed.findLast((f) => f.kind === "narration" || f.kind === "decision");
  return f?.text ? { id: f.id, text: f.text, action: null } : null;
}

/** The longest start of text that fits: up to a sentence end, or a word end when that would drop more than half. */
export function cutText(text: string, fits: (length: number) => boolean): string {
  if (fits(text.length)) return text;
  const ends = (re: RegExp) => [...text.matchAll(re)].map((m) => m.index + m[0].length).filter(fits);
  const words = ends(/\S+(?=\s)/g);
  const word = words.at(-2) ?? words.at(-1) ?? 0; // one word less leaves room for the "…"
  const sentence = ends(/[.!?]["')\]]*(?=\s+[^a-z\s])/g).at(-1) ?? 0;
  return sentence >= word / 2 ? text.slice(0, sentence) : `${text.slice(0, word).replace(/[.…]+$/, "")}…`;
}

export function connectUrl(loc: { protocol: string; host: string }): string {
  return `${loc.protocol === "https:" ? "wss" : "ws"}://${loc.host}/ws`;
}
