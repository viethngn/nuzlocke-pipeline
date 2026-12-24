"""A clip's frames -> the HyperFrames pages of a Short: the root index.html and compositions/overlay.html."""
from __future__ import annotations

import json
import re
import textwrap
from html import escape
from itertools import groupby
from math import floor
from pathlib import Path
from typing import Callable

Icon = Callable[[str], tuple[str, int, int] | None]

SPEAKER = "Claude"
BIG, PAGE = 140, 215  # characters: up to BIG in large type, up to PAGE in one box
READ_CPS, MIN_PAGE_S = 17, 3.0
HOOK_ONE_LINE = 17
FLASH_S = 0.1  # one turn logs several events within milliseconds: a state shorter than this only flickers
GSAP = '<script src="https://cdn.jsdelivr.net/npm/gsap@3.15.0/dist/gsap.min.js"></script>'

# Reads the times from the tags, so a part moved in the editor keeps its motion.
SCRIPT = """
    const tl = gsap.timeline({ paused: true });
    const each = (sel, fn) => document.querySelectorAll(sel).forEach((el) => fn(el, +el.closest(".clip").dataset.start));
    each(".dmg .fill, .hp .risk", (el, at) => tl.fromTo(el, { scaleX: 0 }, { scaleX: 1, duration: 0.4, ease: "power2.out" }, at));
    each(".dying .hp i", (el, at) => tl.fromTo(el, { scaleX: 1 }, { scaleX: 0, duration: 0.6, ease: "power2.out" }, at));
    each(".dying .sprite", (el, at) => tl.fromTo(el, { filter: "grayscale(0) brightness(1)" },
      { filter: "grayscale(1) brightness(0.6)", duration: 0.6, ease: "power2.out" }, at));
    each(".voice .say", (el, at) => {
      let typed = 0;
      for (const word of el.children) {
        tl.set(word, { opacity: 1 }, at + typed / 60);
        typed += word.textContent.length + 1;
      }
    });
    window.__timelines["overlay"] = tl;
"""


def pages(text: str) -> list[str]:
    """`text` in pages that each fit the voice box, cut at sentence ends (a longer sentence at a space)."""
    out: list[str] = []
    for sentence in re.split(r"(?<=[.!?;:]) ", " ".join(text.split())):
        for piece in textwrap.wrap(sentence, PAGE, break_on_hyphens=False):
            if out and len(out[-1]) + 1 + len(piece) <= PAGE:
                out[-1] += " " + piece
            else:
                out.append(piece)
    return out


def default_hook(frame: dict) -> str:
    view, moment = frame["view"], frame["moment"]
    card, end = view["card"], view["end"]
    if end:
        return f"Badge {end['badge']} won" if end["result"] == "badge" else f"Run {end['result']}"
    if moment:
        return moment["text"]
    if card["mode"] == "battle" and card["ours"] and card["foe"]:
        return f"{card['ours']['nickname']} vs {card['foe']['species']}"
    return card.get("area") or view["header"]["area"] or view["header"]["story"]


def _pct(n: float) -> str:
    return f"{floor(n + 0.5)}%"  # rounds like the live page


def _ordinal(n: int) -> str:
    return f"{n}{'th' if 10 < n % 100 < 14 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def _sprite(url: str | None, box: int, alt: str, icon: Icon) -> str:
    size = f'style="width:{box}px;height:{box}px"'
    got = icon(url) if url else None
    if not got:
        return f'<span class="sprite blank" {size}></span>'
    src, w, h = got
    k = max(1, box // max(w, h))
    return (f'<span class="sprite" {size}><img src="{escape(src)}" width="{w * k}" height="{h * k}" '
            f'alt="{escape(alt or "")}"></span>')


def _threat(card: dict) -> str:
    ours, foe, top = card["ours"], card["foe"], card["foe_max"]
    bits, lethal = [], False
    if ours:
        known = ours["hp"] is not None and ours["max_hp"]
        bits.append(f"{escape(ours['nickname'])} {ours['hp']}/{ours['max_hp']}" if known
                    else f"{escape(ours['nickname'])} HP ?")
        lethal = bool(known) and top is not None and top >= 100 * ours["hp"] / ours["max_hp"]
    if foe and top is not None:
        bits.append(f"{escape(foe['species'])} " + (f"can kill this turn ({_pct(top)})" if lethal
                                                    else f"hits for up to <b>{_pct(top)}</b>"))
    return f'<div class="threat{" lethal" if lethal else ""}" data-layout-allow-overflow>{", ".join(bits)}</div>' if bits else ""


def _battle(card: dict) -> str:
    row = next((r for r in card["rows"] if r["chosen"]), None)
    if not (row or card["action"] or card["ours"] or card["foe"]):
        return '<div class="enc"><div class="name">Trainer battle</div></div>'
    if not row:
        return (f'<div class="act" data-layout-allow-overflow>{escape(card["action"])}</div>' if card["action"] else "") + _threat(card)
    low, high = row["min"], row["max"]
    foe = card["foe"]
    left = foe["hp_pct"] if foe and foe["hp_pct"] is not None else 100
    bar, text = "", "no damage"
    if low is not None:
        high = low if high is None else high
        text = f"{_pct(low)[:-1]}-{_pct(high)}"
        a, b = min(low, 100), min(high, 100)
        bar = (f'<div class="dmg"><i class="gone" style="width:{100 - left}%"></i><div class="fill">'
               f'<i class="sure" style="width:{a}%"></i><i class="roll" style="left:{a}%;width:{b - a:.1f}%"></i></div>'
               f'<i class="left" style="left:{left}%"></i></div>')
    ko = f'<span class="ko">{escape(row["ko"])}</span>' if row["ko"] else ""
    return (f'<div class="mv{" kill" if low is not None and low >= left else ""}"><div class="l1">'
            f'<span class="move" data-layout-allow-overflow>{escape(row["move"] or "")}</span><span class="range">{text}</span>{ko}</div>{bar}</div>'
            + _threat(card))


def _call(frame: dict, icon: Icon) -> str:
    view, moment = frame["view"], frame["moment"]
    card, head, end = view["card"], view["header"], view["end"]
    if moment and moment["kind"] == "death":
        mon = moment["mon"]
        nth = f"{_ordinal(head['deaths'])} death of the run"
        return (f'<div class="slab death">{_sprite(mon["icon"], 64, mon["species"], icon) if mon else ""}<div>'
                f'<div class="big">{escape(mon["nickname"] if mon else moment["text"])}</div>'
                f'<div class="sub">{escape(mon["species"]) + ", " if mon else ""}{nth}</div></div></div>')
    if moment:
        cap = ("Level cap lifted" if head["cap_lifted"] else f"Level cap is now {head['cap']}" if head["cap"] is not None
               else f"{head['deaths']} dead so far")
        return (f'<div class="slab badge"><div><div class="big">Badge {head["badges"]}</div>'
                f'<div class="sub">{cap}</div></div></div>')
    if end:
        fallen = "".join(_sprite(d["icon"], 64, d["species"], icon) for d in end["deaths"][:6])
        return (f'<div class="fell"><div class="lbl">Fell this episode</div>{fallen}</div>' if fallen
                else '<div class="fell none"><div class="lbl">Nobody fell this episode</div></div>')
    if card["mode"] == "battle":
        return _battle(card)
    enc = card["encounter"]
    if not enc:
        return (f'<div class="enc"><div><div class="name">{escape(card["area"] or head["area"] or "Exploring")}</div>'
                '<div class="sub">No encounter here yet</div></div></div>')
    outcome = escape(enc["outcome"] or "over")
    return (f'<div class="enc">{_sprite(enc["icon"], 96, enc["species"], icon)}<div>'
            f'<div class="name">{escape(enc["nickname"] or enc["species"])}</div><div class="sub">'
            f'{escape(enc["species"]) if enc["nickname"] else ""}<span class="chip {outcome}">'
            f'{"in battle" if outcome == "open" else outcome}</span></div></div></div>')


def _slots(frame: dict) -> list[dict]:
    view = frame["view"]
    card, end = view["card"], view["end"]
    ours = card["ours"] if card["mode"] == "battle" and not end else None
    out = []
    for m in (end["team"] if end else view["team"])[:6]:
        # before its first hit the card knows our mon only by its species
        active = bool(ours) and ours["nickname"] in (m["nickname"], m["species"]) and ours["species"] == m["species"]
        now = ours if active and ours["hp"] is not None else m
        out.append({"nickname": m["nickname"], "species": m["species"], "icon": m["icon"], "hp": now["hp"],
                    "max_hp": now["max_hp"], "active": active, "risk": card["foe_max"] or 0 if active else 0,
                    "dead": any(x["hp"] is not None and x["hp"] <= 0 for x in (m, now))})
    return out


def _team(slots: list[dict], before: list[dict], icon: Icon) -> str:
    alive = {s["nickname"]: s for s in before if not s["dead"]}
    out = []
    for s in slots:
        dying = s["dead"] and s["nickname"] in alive
        last = alive[s["nickname"]] if dying else s  # a dying mon's bar drains from its last HP
        bar, known = "", last["hp"] is not None and last["max_hp"]
        if known and (dying or not s["dead"]):
            w = min(100 * last["hp"] / last["max_hp"], 100)
            bar = f'<i class="{"good" if w > 50 else "warn" if w > 20 else "bad"}" style="width:{w:.1f}%"></i>'
            risk = min(s["risk"], w)
            if risk and not dying:
                bar += f'<i class="risk" style="left:{w - risk:.1f}%;width:{risk:.1f}%"></i>'
        cls = "slot" + " dead" * s["dead"] + " dying" * dying + " active" * s["active"]
        out.append(f'<div class="{cls}">{_sprite(s["icon"], 96, s["species"], icon)}'
                   f'<div class="hp{"" if known or s["dead"] else " unknown"}">{bar}</div></div>')
    return "".join(out)


def _episodes(frames: list[dict]) -> list[int]:
    """The episode per frame: a badge's own from its moment until its end card has come and gone."""
    out, held, carded = [], None, False
    for f in frames:
        head, end, moment = f["view"]["header"], f["view"]["end"], f["moment"]
        if moment and moment["kind"] == "badge":
            held, carded = head["badges"], carded or bool(end)
        elif end:
            carded = True
        elif carded:
            held, carded = None, False
        out.append(end["episode"] if end else head["episode"] if held is None else held)
    return out


def _run(frame: dict, episode: int) -> str:
    head = frame["view"]["header"]
    badges, dead = head["badges"], head["deaths"]
    return (f'<span class="story{" long" if len(head["story"]) > 11 else ""}" data-layout-allow-overflow>{escape(head["story"])}</span><span>Ep {episode}</span>'
            f'<span>{badges} {"badge" if badges == 1 else "badges"}</span>'
            f'<span class="{"dead" if dead else ""}">{dead} dead</span>')


def _say(frame: dict) -> str:
    view = frame["view"]
    if view["end"]:
        return view["end"]["goodbye"] or ""
    return view["card"].get("reason") or next(
        (f["text"] for f in reversed(view["feed"]) if f["kind"] in ("narration", "decision")), None) or ""


def _voice(spans: list[tuple], length: float) -> list[tuple]:
    """(start, end, class, markup) per page; pages follow each other and the last holds until the next text."""
    out = []
    for start, end, text in _merge(spans, _say):
        ps = pages(text)
        for i, p in enumerate(ps, 1):
            stop = end if i == len(ps) else min(end, round(start + max(MIN_PAGE_S, len(p) / READ_CPS), 3))
            if stop <= start:
                break
            number = f'<span class="page">{i}/{len(ps)}</span>' if len(ps) > 1 else ""
            words = " ".join(f"<span>{escape(w)}</span>" for w in p.split())
            out.append((start, stop, "voice big" if len(ps) == 1 and len(p) <= BIG else "voice",
                        f'<div class="tab"><span data-var-text="speaker">{SPEAKER}</span>{number}</div>'
                        f'<div class="say">{words}</div>'))
            start = stop
    return out


def _merge(spans: list[tuple], make: Callable) -> list[tuple]:
    """(start, end, made) with equal neighbours joined and empty ones left out."""
    out = []
    for made, group in groupby(((s, e, make(f)) for s, e, f in spans), key=lambda x: x[2]):
        group = list(group)
        if made:
            out.append((group[0][0], group[-1][1], made))
    return out


def _clip(id_: str, cls: str, start: float, end: float, lane: int, html: str, extra: str = "") -> str:
    return (f'    <div id="{id_}" class="clip {cls}" data-start="{start:g}" data-duration="{round(end - start, 3):g}" '
            f'data-track-index="{lane}"{extra}>{html}</div>')


def render(frames: list[dict], length: float, hook: str | None, icon: Icon) -> str:
    """compositions/overlay.html; without a `hook` the clip's own strongest moment names it."""
    frames = [f for f in frames if length - f["start"] >= FLASH_S] or frames[:1]  # nor one that starts as the clip ends
    key = next((f for f in frames if f["view"]["end"]), None) or next((f for f in frames if f["moment"]), frames[0])
    hook = hook or default_hook(key)
    kind = key["view"]["end"]["result"] if key["view"]["end"] else key["moment"]["kind"] if key["moment"] else ""
    kept: list[tuple[float, dict]] = []
    for f in frames:
        start = round(f["start"], 3)
        if kept and start - kept[-1][0] < FLASH_S:
            start = kept.pop()[0]
        kept.append((start, f))
    ends = [s for s, _ in kept[1:]] + [round(length, 3)]
    spans = [(s, e, f) for (s, f), e in zip(kept, ends) if e > s]

    parts = [_clip("hook", f"hook {escape(kind)}{' two' if len(hook) > HOOK_ONE_LINE else ''}", 0, length, 0,
                   f'<span data-var-text="hook">{escape(hook)}</span>')]
    for i, (s, e, html) in enumerate(_merge(spans, lambda f: _call(f, icon)), 1):
        parts.append(_clip(f"call-{i}", "call", s, e, 1, html))
    for i, (s, e, cls, html) in enumerate(_voice(spans, length), 1):
        parts.append(_clip(f"voice-{i}", cls, s, e, 2, html))
    before: list[dict] = []
    for i, (s, e, slots) in enumerate(_merge(spans, _slots), 1):
        parts.append(_clip(f"team-{i}", "team", s, e, 3, _team(slots, before, icon)))
        before = slots
    timed = [(s, e, (f, ep)) for (s, e, f), ep in zip(spans, _episodes([f for _, _, f in spans]))]
    for i, (s, e, html) in enumerate(_merge(timed, lambda x: _run(*x)), 1):
        parts.append(_clip(f"run-{i}", "run", s, e, 4, html))

    variables = json.dumps([{"id": "hook", "type": "string", "label": "Hook", "default": hook},
                            {"id": "speaker", "type": "string", "label": "Speaker", "default": SPEAKER}])
    css = Path(__file__).with_name("short.css").read_text()
    body = "\n".join(parts)
    return f"""<template>
  <style>
{css}  </style>
  <div id="root" data-composition-id="overlay" data-width="1080" data-height="1920" data-composition-variables="{escape(variables)}">
{body}
  </div>
  <script>{SCRIPT}  </script>
</template>
"""


def index(length: float) -> str:
    """The root index.html: the game footage with its sound, and the overlay over it."""
    return f"""<!doctype html>
<html lang="en" data-resolution="portrait">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width=1080, height=1920" />
    {GSAP}
    <style>
      * {{ margin: 0; padding: 0; box-sizing: border-box; }}
      html, body, #root {{ width: 1080px; height: 1920px; overflow: hidden; background: #0c2027; }}
      #root {{ position: relative; }}
      #screen {{ position: absolute; left: 60px; top: 104px; width: 960px; height: 640px; outline: 4px solid #2b5560; }}
      #game {{ position: absolute; left: 0; top: 0; width: 960px; height: 640px; }}
      #overlay {{ position: absolute; inset: 0; z-index: 1; }}
    </style>
  </head>
  <body>
    <div id="root" data-composition-id="main" data-start="0" data-duration="{length:g}" data-fps="30" data-width="1080" data-height="1920">
      <div id="screen">
        <video id="game" class="clip" src="assets/game.mp4" data-start="0" data-duration="{length:g}" data-track-index="0" data-has-audio="true" playsinline></video>
      </div>
      <div id="overlay" data-composition-id="overlay" data-composition-src="compositions/overlay.html" data-start="0" data-duration="{length:g}" data-track-index="1" data-track-kind="graphics" data-width="1080" data-height="1920"></div>
    </div>
    <script>
      window.__timelines["main"] = gsap.timeline({{ paused: true }});
    </script>
  </body>
</html>
"""
