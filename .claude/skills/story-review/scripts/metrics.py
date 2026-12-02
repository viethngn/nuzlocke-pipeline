"""Smell metrics for a story draft: numbers for the author, never a pass or a fail.

Reads the layout in story-craft.md "## Formats": `## <heading>` per page or scene, then numbered panels (`1.`) or
paragraphs. Citations are `[eNNNNNN]` or `[<run-id>:eNNNNNN]`.

    python metrics.py DRAFT [--runs a,b]
"""
import argparse
import json
import re
from collections import Counter
from pathlib import Path

CITE = re.compile(r"\[(?:([\w.-]+):)?e(\d{6})\]")
PANEL = re.compile(r"^\d+\.\s")
NUMBER = re.compile(r"\d+")
SPEECH = re.compile(r"[\"“”]")  # shortcut: only quoted speech counts; unquoted bubble labels are not seen


def pages(text):
    if text.startswith("---\n"):  # front matter, if any
        text = text.split("\n---\n", 1)[-1]
    parts = re.split(r"(?m)^## .*$", text)
    if len(parts) > 1:
        parts = parts[1:]  # a title or note before the first page is not a page
    return [p for p in parts if p.strip()]


def units(page):
    """Panels when the page has numbered lines, otherwise paragraphs."""
    lines = page.strip().splitlines()
    if any(PANEL.match(l) for l in lines):
        out = []
        for l in lines:
            if PANEL.match(l):
                out.append(PANEL.sub("", l))
            elif out:
                out[-1] += "\n" + l
        return out
    return [p for p in re.split(r"\n\s*\n", page.strip()) if p.strip()]


def numbers(unit):
    return len(NUMBER.findall(CITE.sub("", unit)))


def metrics(text, runs=None):
    runs = list(runs or [])
    pgs = [units(p) for p in pages(text)]
    allu = [u for p in pgs for u in p]
    cites = [m for u in allu for m in CITE.finditer(u)]
    # Bare ids are run 0; qualified ids follow --runs, then unknown run ids in sorted order.
    order = runs + sorted({m[1] for m in cites if m[1] and m[1] not in runs})
    keys = [(order.index(m[1]) if m[1] else 0, int(m[2])) for m in cites]
    pairs = list(zip(keys, keys[1:]))
    sigs = Counter(tuple((bool(CITE.search(u)), numbers(u) > 0, bool(SPEECH.search(u))) for u in p) for p in pgs)
    share = lambda a, b: round(a / b, 3) if b else 0.0
    return {
        "pages": len(pgs),
        "digits_per_page": share(sum(numbers(u) for u in allu), len(pgs)),
        "cited_share": share(sum(bool(CITE.search(u)) for u in allu), len(allu)),
        "log_order_share": share(sum(b > a for a, b in pairs), len(pairs)),
        "top_template_share": share(sigs.most_common(1)[0][1], len(pgs)) if pgs else 0.0,
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("draft", type=Path)
    ap.add_argument("--runs", default="", help="the brief's run ids in order, comma-separated")
    a = ap.parse_args()
    print(json.dumps(metrics(a.draft.read_text(), [r for r in a.runs.split(",") if r]), indent=2))


if __name__ == "__main__":
    main()
