import importlib.util
import json
import subprocess
import sys
from pathlib import Path

_SCRIPT = Path(__file__).parent.parent / ".claude/skills/story-review/scripts/metrics.py"
_spec = importlib.util.spec_from_file_location("metrics", _SCRIPT)
metrics = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(metrics)


def page(n, panels):
    return f"## Page {n}\n\n" + "\n".join(f"{i}. {p}" for i, p in enumerate(panels, 1)) + "\n\n"


# Made up: 2 pages, one citation, no digits outside it.
AUTHORED = """## Page 1

1. A ferry dock at dusk. Tansy sits on a crate, boots swinging.
   Caption: Nobody told me the boat leaves without you.
2. The rope slaps the water. She doesn't look up.
3. Wren lands on the crate beside her, wet and proud of it.
4. Tansy laughs before she can stop herself.

## Page 2

1. The far shore, grey and close.
2. Wren is gone from the crate. [e004210]
3. Tansy holds the empty ball a long while.
   Bubble: "You were supposed to be faster than this."
4. She puts it in her coat, not the bag.
"""


def test_log_walk_draft_smells():
    d = page(1, ["Pell wakes [e000001]", "Lv 5 [e000002]", "3 turns [e000004]", "KO 12 HP [e000005]"]) * 3
    m = metrics.metrics(d)
    assert m["cited_share"] == 1.0 and m["log_order_share"] >= 0.75 and m["top_template_share"] == 1.0


def test_authored_draft_reads_clean():
    m = metrics.metrics(AUTHORED)
    assert m["pages"] == 2 and m["digits_per_page"] == 0 and m["cited_share"] <= 0.25
    assert m["log_order_share"] == 0 and m["top_template_share"] == 0.5


def test_empty_and_headingless_text():
    assert metrics.metrics("")["pages"] == 0
    m = metrics.metrics("Just prose.\n\nMore prose."); assert m["pages"] == 1 and m["cited_share"] == 0


def test_prose_scenes_count_paragraphs_and_numbers():
    d = "## The quay\n\nShe had 4 HP left. [e000009]\n\nThe gulls didn't care.\n\n## Later\n\nRain.\n"
    m = metrics.metrics(d)
    assert m["pages"] == 2 and m["digits_per_page"] == 0.5 and m["cited_share"] == round(1 / 3, 3)


def test_runs_order_qualified_ids():
    d = page(1, ["a [late:e000001]", "b [early:e000900]", "c", "d"])
    assert metrics.metrics(d, runs=["early", "late"])["log_order_share"] == 0
    assert metrics.metrics(d, runs=["late", "early"])["log_order_share"] == 1


def test_cli_prints_json(tmp_path):
    f = tmp_path / "ep.md"; f.write_text(AUTHORED)
    out = subprocess.run([sys.executable, str(_SCRIPT), str(f), "--runs", "a,b"], capture_output=True, text=True,
                         check=True).stdout
    assert json.loads(out)["pages"] == 2
