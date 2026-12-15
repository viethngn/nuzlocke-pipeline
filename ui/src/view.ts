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
    story: string; attempt: number; episode: number; badges: number; cap: number; cap_lifted: boolean;
    deaths: number; caught: number; goal: string | null; area: string | null;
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

export function connectUrl(loc: { protocol: string; host: string }): string {
  return `${loc.protocol === "https:" ? "wss" : "ws"}://${loc.host}/ws`;
}
