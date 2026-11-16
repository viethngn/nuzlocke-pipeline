// Line-delimited JSON damage calc service. One request per stdin line, one response per stdout line.
import readline from 'node:readline';
import { calculate, Generations, Pokemon, Move, Field } from '@smogon/calc';

const gen = Generations.get(9);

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

function buildPokemon(spec) {
  const o = spec.overrides || {};
  const opts = { level: spec.level };
  for (const k of ['ability', 'item', 'nature', 'ivs', 'evs', 'boosts', 'status', 'curHP']) {
    if (spec[k] !== undefined && spec[k] !== null) opts[k] = spec[k];
  }
  const ov = {};
  if (o.baseStats) ov.baseStats = o.baseStats;
  if (Object.keys(ov).length) opts.overrides = ov;
  const mon = new Pokemon(gen, spec.species, opts);
  if (Array.isArray(o.types) && o.types.length) pinTypes(mon, o.types.slice(0, 2));
  return mon;
}

function buildMove(spec) {
  const o = spec.overrides || {};
  const ov = {};
  for (const k of ['basePower', 'type', 'category']) if (o[k] !== undefined) ov[k] = o[k];
  return new Move(gen, spec.name, Object.keys(ov).length ? { overrides: ov } : {});
}

function handle(line) {
  let req;
  try {
    req = JSON.parse(line);
  } catch (e) {
    return { id: null, ok: false, error: `bad json: ${e.message}` };
  }
  const id = req && req.id !== undefined ? req.id : null;
  try {
    const attacker = buildPokemon(req.attacker);
    const defender = buildPokemon(req.defender);
    const move = buildMove(req.move);
    const field = new Field(req.field || {});
    const result = calculate(gen, attacker, defender, move, field);
    let dmg = result.damage;
    if (typeof dmg === 'number') dmg = [dmg];
    if (Array.isArray(dmg) && Array.isArray(dmg[0])) dmg = dmg[0];
    const damage = Array.from(dmg);
    const min = Math.min(...damage);
    const max = Math.max(...damage);
    const hp = defender.maxHP();
    let koChance = null;
    try {
      koChance = result.kochance();
    } catch (_) {}
    return {
      id, ok: true, damage, min, max,
      minPct: Math.round((min / hp) * 1000) / 10,
      maxPct: Math.round((max / hp) * 1000) / 10,
      desc: result.desc(),
      koChance,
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
