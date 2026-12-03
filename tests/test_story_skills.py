"""The story skills stay general: no story leaks in, and the shared files keep the shape the skills cite."""
import json
import re
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).parent.parent
SKILLS = ROOT / ".claude/skills"
CRAFT = SKILLS / "story-craft.md"
RESOURCES = SKILLS / "story-beats/resources"

CRAFT_HEADINGS = [
    "## The log is a skeleton", "## A teller with wants", "## Nuzlocke as a source of story", "## Range",
    "## Failure modes", "## Machine signals", "## Review questions", "## Formats", "## Citations",
]
# Genre words a brief may capitalise mid-sentence; the skills are allowed to use them.
GENRE = {"Pokémon", "Pokemon", "Nuzlocke", "Gym", "Elite", "Four", "Champion", "Center", "Centre", "Mart",
         "Ball", "Poké", "Rival", "Route", "Professor", "Prof"}


def proper_nouns(text, common=""):
    """Capitalised words that are not a plain paragraph's first word and don't follow .!?, minus words this text
    (or `common`) also uses in lower case. Heading, bullet, bold and numbered-line starts count: cast lists use them."""
    found = set()
    for line in text.splitlines():
        marked = re.match(r"\s*(?:#+|>|[-*+]|\d+\.|\*\*)\s*", line)
        line = line[marked.end():] if marked else line
        for m in re.finditer(r"\b[A-Z][\w'’-]*[a-z][\w'’-]*", line):
            before = re.sub(r"[\s\"“‘'(*_\[]+$", "", line[:m.start()])
            if (not before and not marked) or (before and before[-1] in ".!?"):
                continue
            found.add(re.sub(r"['’]s$", "", m.group()))
    lower = text + "\n" + common
    return {w for w in found if w not in GENRE and not re.search(rf"\b{re.escape(w.lower())}\b", lower)}


def real_names():
    common = skill_text()  # a word the skills use in lower case is ordinary vocabulary there, not a leaked name
    names = set()
    for f in [*ROOT.glob("docs/stories/*/brief.md"), *ROOT.glob("docs/stories/*/invented.md")]:
        names |= proper_nouns(f.read_text(), common)
    for f in ROOT.glob("docs/stories/*/brief.md"):
        teller = str((front_matter(f) or {}).get("teller") or "").strip()
        if teller and teller.lower() != "none":
            names.add(teller)
    for run in ROOT.glob("roms/*/runs/*"):
        if run.is_dir():
            names.add(run.name)
        meta = run / "run.json"
        if meta.is_file() and json.loads(meta.read_text()).get("story"):
            names.add(json.loads(meta.read_text())["story"])
    return names


def skill_text():
    files = [f for f in SKILLS.rglob("*") if f.is_file() and "__pycache__" not in f.parts]
    return "\n".join(f.read_text(errors="ignore") for f in files)


def front_matter(path):
    text = path.read_text()
    assert text.startswith("---\n"), f"{path} has no front matter"
    return yaml.safe_load(text.split("---\n", 2)[1])


def test_proper_nouns_finds_names_mid_sentence_only():
    text = "The teller is Quillon. Later, Quillon meets Brasswick at the Gym.\nRun away, the run says."
    assert proper_nouns(text) == {"Quillon", "Brasswick"}


def test_proper_nouns_finds_cast_list_shapes():
    text = '---\nteller: "Quillon"\n---\n## Brasswick\n- Tamsin: reckless, loud.\n**Orrel** jokes a lot.\n'
    assert proper_nouns(text) == {"Quillon", "Brasswick", "Tamsin", "Orrel"}


def test_teller_from_brief_front_matter_is_a_name(tmp_path, monkeypatch):
    brief = tmp_path / "docs/stories/s1/brief.md"
    brief.parent.mkdir(parents=True)
    brief.write_text("---\nruns: []\nteller: the old ferryman\nformat: prose\n---\nPremise.\n")
    monkeypatch.setattr(sys.modules[__name__], "ROOT", tmp_path)
    assert "the old ferryman" in real_names()


def test_no_story_content_in_skills():
    text = skill_text()
    assert not sorted(n for n in real_names() if re.search(rf"(?<![\w-]){re.escape(n)}(?![\w-])", text))


def test_craft_file_has_the_sections_skills_cite():
    headings = [l for l in CRAFT.read_text().splitlines() if l.startswith("## ")]
    for h in CRAFT_HEADINGS:
        assert any(l == h or l.startswith(h + " ") or l.startswith(h + ",") for l in headings), h


def test_craft_formats_state_the_draft_shape():
    formats = CRAFT.read_text().split("\n## Formats", 1)[1].split("\n## Citations", 1)[0]
    assert "## Page N" in formats and "## <scene title>" in formats and "1." in formats and "4." in formats


def test_craft_file_has_no_em_dashes():
    assert "—" not in CRAFT.read_text()


def test_brief_template_has_required_fields():
    fm = front_matter(RESOURCES / "brief-template.md")
    assert {"runs", "teller", "format"} <= set(fm)


def test_brief_example_is_made_up():
    fm = front_matter(RESOURCES / "brief-example.md")
    assert fm["runs"] == ["tests/fixtures/story/roms/fixture-rom-a/runs/try-1",
                          "tests/fixtures/story/roms/fixture-rom-a/runs/try-2"]
    assert all((ROOT / r / "events.jsonl").is_file() for r in fm["runs"])
    assert fm["teller"] and fm["format"] in {"panel-4", "prose"}


BEATS_HEADINGS = ["## Candidate beats", "## Scene openings", "## What the player felt", "## Earlier tries",
                  "## What the log can't tell"]


def test_story_skills_have_front_matter():
    skills = sorted(SKILLS.glob("story-*/SKILL.md"))
    assert skills
    for f in skills:
        fm = front_matter(f)
        assert fm.get("name") == f.parent.name and fm.get("description"), f


def test_story_beats_names_its_script_outputs_and_stop():
    text = (SKILLS / "story-beats/SKILL.md").read_text()
    assert "record.py" in text and "story-craft.md" in text
    for h in BEATS_HEADINGS:
        assert h in text, h
    assert re.search(r"stop and ask the author", text, re.I)


SHAPE_HEADINGS = ["## What changes in the teller", "## Log beats it needs", "## Invented scenes",
                  "## Where it breathes, where it hurts", "## What stays unsaid", "## Setups"]


def test_story_shape_names_its_output_and_rules():
    text = (SKILLS / "story-shape/SKILL.md").read_text()
    assert "story-craft.md" in text and "shapes/<episode>.md" in text
    for h in SHAPE_HEADINGS:
        assert h in text, h
    assert "invented.md" in text and "issues.md" in text
    assert re.search(r"start from the teller", text, re.I)
    assert re.search(r"previous episode", text, re.I) and re.search(r"open setups", text, re.I)
    assert re.search(r"2.3 open questions", text)
    assert re.search(r"never write the draft until the author (agrees|has agreed) the shape", text, re.I)


def test_story_draft_names_its_output_and_rules():
    text = (SKILLS / "story-draft/SKILL.md").read_text()
    assert "story-craft.md" in text and "episodes/<episode>.md" in text
    assert "## Formats" in text and "## Citations" in text
    assert re.search(r"refuse.{0,80}without an agreed shape", text, re.I | re.S)
    assert re.search(r"voice_samples.{0,80}for voice only, never (for )?facts", text, re.I | re.S)
    assert re.search(r"alternate takes?.{0,120}one named variable", text, re.I | re.S)
    assert re.search(r"stop at the shape's end", text, re.I)
    assert re.search(r"never cite invented", text, re.I)


def test_story_draft_does_not_draft_from_review_questions():
    text = (SKILLS / "story-draft/SKILL.md").read_text()
    assert re.search(r"review questions.{0,80}never", text, re.I | re.S)


def test_story_draft_keeps_takes_out_of_episodes():
    text = (SKILLS / "story-draft/SKILL.md").read_text()
    assert "<story folder>/takes/<episode>.md" in text
    assert not re.search(r"episodes/[^`\s]*takes", text)


def test_story_review_names_its_lanes_and_rules():
    text = (SKILLS / "story-review/SKILL.md").read_text()
    assert "story-craft.md" in text and "metrics.py" in text and "episodes/<episode>.md" in text
    for lane in ["editor", "first-time reader", "voice", "machine signals"]:
        assert re.search(lane, text, re.I), lane
    assert "reader" in text and "invented.md" in text and "voice_samples" in text
    assert re.search(r"quote the line", text, re.I) and re.search(r"what the reader loses", text, re.I)
    assert re.search(r"suggest what to try", text, re.I)
    assert re.search(r"never (as )?pass.?/.?fail", text, re.I)
    assert re.search(r"never revise", text, re.I) and re.search(r"two rounds", text, re.I)


def test_story_continuity_names_its_rules():
    text = (SKILLS / "story-continuity/SKILL.md").read_text()
    assert "record.py" in text and "--state-at" in text
    for fact in ["name", "species", "alive", "badges", "deaths"]:
        assert fact in text, fact
    assert "invented.md" in text and "brief" in text and re.search(r"sibling files", text, re.I)
    assert re.search(r"report only", text, re.I) and re.search(r"never fix", text, re.I)
    assert "issues.md" in text and re.search(r"both ids", text, re.I)
    assert re.search(r"later entry counts", text, re.I) and re.search(r"never block", text, re.I)
    assert re.search(r"log beats the brief", text, re.I) and re.search(r"never edit the brief", text, re.I)
    assert "inferred" in text and "unknown" in text
    assert re.search(r"never (as )?a contradiction", text, re.I)
    assert re.search(r"old form after it is a\s+contradiction", text, re.I)


def test_seeded_error_draft_shows_the_wrong_form_on_a_cited_page():
    """The draft carries one seeded error for story-continuity dry runs: page 2 draws Moss as a Sproutling at the
    badge (try-2:e000009), after he evolved (try-2:e000006). Every other cited fact matches the log. The draft itself
    says nothing about it, so a dry run cannot read the answer off the page. Brief: brief-example.md."""
    draft = (ROOT / "tests/fixtures/story/seeded-error-draft.md").read_text()
    page = next(p for p in draft.split("## Page ") if "[try-2:e000009]" in p)
    assert "Sproutling" in page and "Sprouthorn" not in draft
    assert not re.search(r"seeded|error|<!--", draft, re.I)


def test_every_story_skill_asks_for_the_story_folder():
    for f in sorted(SKILLS.glob("story-*/SKILL.md")):
        assert re.search(r"Never guess one\s+under\s+`docs/stories`", f.read_text()), f


def test_unnamed_species_never_reach_a_page():
    for skill in ["story-beats", "story-draft", "story-continuity"]:
        text = (SKILLS / skill / "SKILL.md").read_text()
        assert re.search(r"`#N`.{0,80}does not name", text, re.S), skill


def test_continuity_never_borrows_state_from_another_page():
    text = (SKILLS / "story-continuity/SKILL.md").read_text()
    assert re.search(r"own page or\s+scene, above or below", text) and "previous page's last citation" not in text
