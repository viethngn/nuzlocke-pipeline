// Line-delimited JSON damage calc service. One request per stdin line, one response per stdout line.
import readline from 'node:readline';
import { calculate, Generations, Pokemon, Move, Field, toID } from '@smogon/calc';
import mechUtil from '@smogon/calc/dist/mechanics/util.js';

// The ROM's mechanics generation (init.gen, profile.mechanics.gen); Gen 9 until told. A type the generation lacks
// (Fairy before Gen 6) is added by the ROM's full chart in the same init (extraTypes).
let gen, nativeType;
const extraTypes = {};
function useGen(num) {
  gen = Generations.get(num);
  nativeType = gen.types.get.bind(gen.types);
  gen.types.get = (id) => nativeType(id) || extraTypes[id];
}
useGen(9);

function checkTypes(types) {
  for (const t of types) {
    if (t && !gen.types.get(toID(t))) throw new Error(`type ${t} is unknown to the Gen ${gen.num} calc and the ROM chart`);
  }
}

// The game writes these switch-in raises into statStages (battle_util.c; Wind Rider also when Tailwind starts),
// and we send the RAM stages as `boosts`, so calculate() must not add them again. Its callers read these through
// the exports object, so no-ops here remove only the raise: Wind Rider's wind immunity and Tailwind speed stay.
for (const k of ['checkDownload', 'checkWindRider', 'checkEmbody']) {
  if (typeof mechUtil[k] !== 'function') throw new Error(`@smogon/calc has no ${k}: re-check the double-count fix`);
  mechUtil[k] = () => {};
}

// calc deep-merges overrides (arrays by index), so a 1-type override on a 2-type species would keep
// the 2nd type, and calculate() clones its inputs through that merge. Pin the types after every clone.
function pinTypes(mon, types) {
  mon.types = types;
  mon.species.types = types;
  const origClone = Pokemon.prototype.clone;
  mon.clone = function () {
    const c = origClone.call(this);
    pinTypes(c, types);
    return c;
  };
}

// stat_mods {stat: UQ4.12 modifier}: a raw-stat modifier the calc lacks (a Gen 3 badge boost), rounded as the game's
// uq4_12_multiply_by_int_half_down (hns include/fpmath.h:70). Kept through calculate()'s clones as pinTypes is.
function pinStats(mon, mods) {
  for (const [k, m] of Object.entries(mods)) mon.rawStats[k] = mon.stats[k] = Math.floor((m * mon.rawStats[k] + 2047) / 4096);
  const orig = mon.clone;
  mon.clone = function () {
    const c = orig.call(this);
    pinStats(c, mods);
    return c;
  };
}

function buildPokemon(spec) {
  const o = spec.overrides || {};
  const opts = { level: spec.level };
  // abilityOn / alliesFainted / boostedStat: ability facts the calc applies only when told (preview ability_specs)
  for (const k of ['ability', 'item', 'nature', 'ivs', 'evs', 'boosts', 'status', 'curHP', 'gender',
                   'abilityOn', 'alliesFainted', 'boostedStat']) {
    if (spec[k] !== undefined && spec[k] !== null) opts[k] = spec[k];
  }
  const ov = {};
  if (o.baseStats) ov.baseStats = o.baseStats;
  if (Object.keys(ov).length) opts.overrides = ov;
  const mon = new Pokemon(gen, spec.species, opts);
  if (Array.isArray(o.types) && o.types.length) pinTypes(mon, o.types.slice(0, 2));
  if (spec.stat_mods) pinStats(mon, spec.stat_mods);
  checkTypes(mon.types);
  return mon;
}

function buildMove(spec, attacker, hits) {
  const o = spec.overrides || {};
  const ov = {};
  // target: the doubles preview pins spread (x0.75 in Doubles) from the ROM's target bits, not the calc's data
  for (const k of ['basePower', 'type', 'category', 'target']) if (o[k] !== undefined) ov[k] = o[k];
  // Gen 1-3: a damaging move's category is its type's (the calc's own rule); a type the generation lacks keeps the ROM's
  if (gen.num < 4 && ov.category && ov.category !== 'Status' && ov.type && nativeType(toID(ov.type))) delete ov.category;
  if (spec.isCrit === false) ov.willCrit = false;  // surely no crit (Lucky Chant), whatever the calc's own move data says
  if (ov.type) checkTypes([ov.type]);
  const opts = Object.keys(ov).length ? { overrides: ov } : {};
  if (spec.isCrit) opts.isCrit = true;
  const a = attacker || {};
  if (a.ability) opts.ability = a.ability;
  if (a.item) opts.item = a.item;
  if (hits) opts.hits = hits;
  return new Move(gen, spec.name, opts);
}

// [fewest, most] hits of a move whose count the game rolls (only [2, 5] in the data), else null. Skill Link: 5;
// Loaded Dice: 4-5 (expansion 1.9.3). The row takes its min from the fewest and everything else from the most.
function hitRange(spec, attacker) {
  const data = gen.moves.get(toID(spec.name));
  if (!data || !Array.isArray(data.multihit)) return null;
  const [lo, hi] = data.multihit;
  const a = attacker || {};
  if (a.ability === 'Skill Link') return [hi, hi];
  if (a.item === 'Loaded Dice') return [Math.max(lo, 4), hi];
  return [lo, hi];
}

// The game's odds of each rolled hit count (expansion 1.9.3): 2-5 at 35/35/15/15%, Loaded Dice 4-5 at half each;
// Gen 1-4: 3/8, 3/8, 1/8, 1/8.
const HIT_ODDS = { 2: 0.35, 3: 0.35, 4: 0.15, 5: 0.15 };
const OLD_HIT_ODDS = { 2: 0.375, 3: 0.375, 4: 0.125, 5: 0.125 };

// The OHKO chance of a rolled hit count, each count's chance weighted by its odds; text "OHKO on 4 or 5 hits (30%)".
// Unchanged when every count is a sure OHKO. The row's numbers stay at the most hits (the safe side).
// shortcut: only an OHKO is weighted (a 2HKO+ keeps the most-hits text): the count re-rolls every turn, so a
// multi-turn chance needs a convolution over turns; add it if a multi-hit 2HKO decision comes up
function weightedOHKO(ko, req, attacker, defender, field, hits) {
  const loaded = hits[0] === 4;
  let chance = 0;
  const on = [];
  for (let n = hits[0]; n <= hits[1]; n++) {
    let c = 0;
    try {
      const k = calculate(gen, attacker, defender, buildMove(req.move, req.attacker, n), field).kochance();
      c = k.n === 1 ? k.chance : 0;
    } catch (_) {}
    if (typeof c !== 'number') return ko;  // the library could not put a number on it: keep its text
    if (c > 0) on.push(n);
    chance += c * (loaded ? 0.5 : (gen.num < 5 ? OLD_HIT_ODDS : HIT_ODDS)[n]);
  }
  if (chance >= 0.9999) return ko;
  const list = on.length > 1 ? `${on.slice(0, -1).join(', ')} or ${on[on.length - 1]}` : `${on[0]}`;
  const pct = Math.round(chance * 1000) / 10;
  return { ...ko, chance, text: `OHKO on ${list} hits (${pct > 0 ? `${pct}%` : '<0.1%'})` };
}

// [min, max] HP the attacker loses to its own hit (expansion 1.9.3): recoil of the damage dealt (Rock Head: none),
// Mind Blown / Steel Beam half its max HP, Struggle a quarter, Life Orb a tenth; Magic Guard: none. result.recoil()
// gives only a %, rounded down, so the HP comes from the same move data here.
// shortcut: Sheer Force with Life Orb on a move with a secondary costs nothing; this still counts the tenth
function recoilHP(attacker, defender, move, min, max) {
  if (attacker.hasAbility('Magic Guard') || max === 0) return [0, 0];
  const hp = attacker.maxHP();
  let lo = 0, hi = 0;
  if (move.recoil && !attacker.hasAbility('Rock Head')) {
    const [n, d] = move.recoil, cur = defender.curHP();
    [lo, hi] = [min, max].map((x) => Math.max(1, Math.floor((Math.min(x, cur) * n) / d)));
  } else if (move.mindBlownRecoil) {
    lo = hi = Math.ceil(hp / 2);
  } else if (move.struggleRecoil) {
    lo = hi = Math.max(1, Math.floor(hp / 4));
  }
  if (attacker.hasItem('Life Orb')) {
    lo += Math.max(1, Math.floor(hp / 10));
    hi += Math.max(1, Math.floor(hp / 10));
  }
  return [lo, hi];
}

// Battle-state field names -> @smogon/calc names.
const WEATHER = {
  rain: 'Rain', sun: 'Sun', sand: 'Sand', snow: 'Snow', hail: 'Hail',
  heavy_rain: 'Heavy Rain', harsh_sun: 'Harsh Sunshine', strong_winds: 'Strong Winds',
};
const TERRAIN = { electric: 'Electric', grassy: 'Grassy', misty: 'Misty', psychic: 'Psychic' };

function buildSide(s) {
  s = s || {};
  return {
    isReflect: !!s.reflect, isLightScreen: !!s.light_screen,
    isAuroraVeil: !!s.aurora_veil, isTailwind: !!s.tailwind,
    // conditions tracker (Task 8): hazards and per-battler flags the calc knows
    spikes: Number(s.spikes) || 0, isSR: !!s.stealth_rock, steelsurge: !!s.steelsurge,
    isSeeded: !!s.seeded, isSaltCured: !!s.salt_cure, isNightmared: !!s.nightmare,
    isForesight: !!s.foresight, isCharge: !!s.charge, isPowerTrick: !!s.power_trick,
    // doubles partner abilities and Helping Hand (preview calc_field)
    isBattery: !!s.battery, isPowerSpot: !!s.power_spot, isSteelySpirit: !!s.steely_spirit,
    isFlowerGift: !!s.flower_gift, isFriendGuard: !!s.friend_guard, isHelpingHand: !!s.helping_hand,
  };
}

// req.field: {weather, terrain, gameType?, attackerSide: {reflect, ...}, defenderSide: {...}} (names as above).
function buildField(f) {
  f = f || {};
  const o = {};
  if (f.weather && WEATHER[f.weather]) o.weather = WEATHER[f.weather];
  if (f.terrain && TERRAIN[f.terrain]) o.terrain = TERRAIN[f.terrain];
  if (f.gravity) o.isGravity = true;
  if (f.magicRoom) o.isMagicRoom = true;
  if (f.wonderRoom) o.isWonderRoom = true;
  if (f.gameType) o.gameType = f.gameType;  // 'Doubles': spread moves at 0.75
  // a partner's aura or Ruin ability (the calc sees the attacker's and defender's own)
  for (const k of ['isFairyAura', 'isDarkAura', 'isAuraBreak', 'isSwordOfRuin', 'isBeadsOfRuin', 'isTabletsOfRuin',
                   'isVesselOfRuin']) if (f[k]) o[k] = true;
  o.attackerSide = buildSide(f.attackerSide);
  o.defenderSide = buildSide(f.defenderSide);
  return new Field(o);
}

// {"init": {"gen": n, "typeChart": {Attacker: {Defender: mult}}}}: the calc's generation, then chart cells to patch
// (the ROM differences from Gen 9; for another generation the ROM's whole chart). With a gen, answers the names that
// generation knows ({kind: {id: name}}): a name it lacks is sent as a stand-in or flagged, as for Gen 9.
function applyInit(init) {
  if (init.gen !== undefined) useGen(init.gen);
  for (const [atk, row] of Object.entries(init.typeChart || {})) {
    const id = toID(atk);
    const t = gen.types.get(id) || (extraTypes[id] = { kind: 'Type', id, name: atk, effectiveness: {} });
    for (const [def, mult] of Object.entries(row)) t.effectiveness[def] = mult;
  }
  if (init.gen === undefined) return undefined;
  const names = {};
  for (const k of ['species', 'moves', 'abilities', 'items']) {
    names[k] = Object.fromEntries([...gen[k]].map((x) => [x.id, x.name]));
  }
  return names;
}

// Why a 0-damage move does nothing: a type immunity (the calc's own chart), else the defender's ability when the
// same calc with a no-effect ability (Ball Fetch) does damage, else plain "no effect".
function noEffectReason(attacker, defender, move, field) {
  const types = defender.types.filter(Boolean);
  const ring = defender.hasItem('Ring Target');
  const isForesight = !!(field.defenderSide && field.defenderSide.isForesight);
  if (types.some((t) => mechUtil.getMoveEffectiveness(gen, move, t, isForesight, field.isGravity, ring) === 0)) {
    return `type immunity: ${move.type} does not affect ${types.join('/')}`;
  }
  if (defender.ability && defender.ability !== 'Ball Fetch') {
    const d = defender.clone();
    d.ability = 'Ball Fetch';
    try {
      if (calculate(gen, attacker, d, move, field).range()[1] > 0) return `ability: ${defender.ability}`;
    } catch (_) {}
  }
  return 'no effect';
}

function handle(line) {
  let req;
  try {
    req = JSON.parse(line);
  } catch (e) {
    return { id: null, ok: false, error: `bad json: ${e.message}` };
  }
  const id = req && req.id !== undefined ? req.id : null;
  if (req && req.init) {
    try {
      const names = applyInit(req.init);
      return { id, ok: true, init: true, ...(names ? { names } : {}) };
    } catch (e) {
      return { id, ok: false, error: String((e && e.message) || e) };
    }
  }
  try {
    const attacker = buildPokemon(req.attacker);
    const defender = buildPokemon(req.defender);
    const hits = hitRange(req.move, req.attacker);
    const move = buildMove(req.move, req.attacker, hits && hits[1]);
    const field = buildField(req.field);
    const result = calculate(gen, attacker, defender, move, field);
    // a rolled hit count: min from the fewest hits; max, damage, desc and KO from the most (risk averse)
    const fewest = hits && hits[0] !== hits[1]
      ? calculate(gen, attacker, defender, buildMove(req.move, req.attacker, hits[0]), field) : result;
    let dmg = result.damage;
    if (typeof dmg === 'number') dmg = [dmg];
    // multi-hit / Parental Bond: one sorted 16-roll row per hit; sum them per roll, as result.range() and desc do
    if (Array.isArray(dmg) && Array.isArray(dmg[0])) dmg = dmg[0].map((_, i) => dmg.reduce((s, row) => s + row[i], 0));
    const damage = Array.from(dmg);
    const min = fewest.range()[0], max = result.range()[1];
    const hp = defender.maxHP();
    // desc() and kochance() throw on zero damage: a move that does nothing is a normal 0% row with the reason
    const extra = hits ? { hits } : {};
    if (max === 0) return { id, ok: true, damage, min, max, minPct: 0, maxPct: 0, desc: '', koChance: null, ...extra,
                            recoil: [0, 0],
                            noEffect: noEffectReason(attacker, defender, move, field) };
    let koChance = null;
    try {
      koChance = result.kochance();
    } catch (_) {}
    if (koChance && koChance.n === 1 && hits && hits[0] !== hits[1]) koChance = weightedOHKO(koChance, req, attacker,
                                                                                         defender, field, hits);
    // a 2HKO or slower at the most hits: name the fewest-hits case too (our rows must not read the best case only);
    // chance and n are the fewest-hits ones, the safe side for a reader of our odds
    // shortcut: the two ends only, not the turn-by-turn mix of re-rolled counts; weight it if the ends are too far apart
    else if (koChance && koChance.text && koChance.n > 1 && hits && hits[0] !== hits[1]) {
      let few = null;
      try {
        few = fewest.kochance();
      } catch (_) {}
      if (!few || !few.text) {
        const fmax = fewest.range()[1], t = Math.ceil(defender.curHP() / fmax), slow = Math.ceil(defender.curHP() / min);
        few = { n: slow, text: t === slow ? `guaranteed ${t}HKO` : `possible ${t}HKO (guaranteed ${slow}HKO)` };
      }
      koChance = { chance: few.chance, n: few.n,
                   text: `${koChance.text} at ${hits[1]} hits; ${few.text} at ${hits[0]} hits` };
    }
    // the library writes no text past 9 hits: count the hits from the rolls and the target's current HP
    // shortcut: ignores end-of-turn damage and healing, which the library counts within 9 hits
    if (!koChance || !koChance.text) {
      const cur = defender.curHP();
      const fast = Math.ceil(cur / max), slow = min > 0 ? Math.ceil(cur / min) : null;
      koChance = { n: fast, text: fast === slow ? `guaranteed ${fast}HKO`
                                 : `possible ${fast}HKO` + (slow ? ` (guaranteed ${slow}HKO)` : '') };
    }
    return {
      id, ok: true, damage, min, max,
      minPct: Math.floor((min * 1000) / hp) / 10,
      maxPct: Math.floor((max * 1000) / hp) / 10,
      desc: result.desc(),
      koChance,
      recoil: recoilHP(attacker, defender, move, min, max),
      recoilMost: recoilHP(attacker, defender, move, defender.curHP(), defender.curHP())[1],  // a hit for all it has left
      // the 16 rolls of a one-hit move; a multi-hit sum per roll index is not the game's roll spread
      ...(Array.isArray(result.damage) && !Array.isArray(result.damage[0]) ? { rolls: damage } : {}),
      ...extra,
    };
  } catch (e) {
    return { id, ok: false, error: String((e && e.message) || e) };
  }
}

const rl = readline.createInterface({ input: process.stdin });
rl.on('line', (line) => {
  if (!line.trim()) return;
  process.stdout.write(JSON.stringify(handle(line)) + '\n');
});
