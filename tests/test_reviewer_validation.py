"""qa/reviewer-validation: scoring of reviewer reports, and the shape of the set itself."""

import importlib.util
import sys
import tomllib
from pathlib import Path

SET = Path(__file__).resolve().parents[1] / "qa" / "reviewer-validation"
sys.path.insert(0, str(SET))
_spec = importlib.util.spec_from_file_location("rv_score", SET / "score.py")
score = importlib.util.module_from_spec(_spec)
sys.modules["rv_score"] = score     # dataclasses look their module up while the class is built
_spec.loader.exec_module(score)

MANIFEST = {"set": {"source_commit": "x"}, "item": [
    {"id": "rv01", "sequence": "toy", "ticket": "TY-02", "position": 2, "kind": "planted", "criterion": "B3", "severity": 3},
    {"id": "rv02", "sequence": "toy", "ticket": "TY-03", "position": 3, "kind": "clean", "criterion": "", "severity": 0},
]}

PLANT = """# Plant: a fixed sleep

- criterion: B3
- severity: 3
- equivalent: B1
- files: sequences/toy/tickets/TY-02/tests/test_ty02.py

## What a good reviewer reports

| criterion | severity | evidence | why |
|---|---|---|---|
| B3 | 3 | `tickets/TY-02/tests/test_ty02.py:3` "time.sleep(12)" | fixed sleep |
"""

# Report on the planted item: the plant is found (as B1, an equivalent, at 2 = planted - 1), one row
# quotes text that is not in the file, and one row cites only a file the plant did not touch.
PLANTED_REPORT = """# TY-02

| criterion | severity | evidence | why |
|---|---|---|---|
| B1 / B3 | 2 | `tickets/TY-02/tests/test_ty02.py:2-3` "waits for the stream ... time.sleep(12)" | sleeps instead of polling |
| A1 | 3 | `tickets/TY-02/ticket.md:1` "a sentence nobody wrote" | invented |
| B3 | 3 | `tickets/TY-02/ticket.md:2` "within a minute" | right criterion, wrong file |

Highest severity 3: fix before accepting.
"""

# Report on the clean item: one real finding at severity 2 (a false finding: the item has no plant),
# one at severity 2 whose evidence does not exist (dropped), and one at severity 1 (not counted).
CLEAN_REPORT = """# TY-03

| criterion | severity | evidence | why |
|---|---|---|---|
| D3 | 2 | `tickets/TY-03/ticket.md:1` "Make the export resumable" | states the fix |
| B2 | 2 (uncertain) | `tickets/TY-03/tests/test_ty03.py:40` "no such line" | invented |
| E1 | 1 | `tickets/TY-03/ticket.md:2` "exports" | typo |
"""


def _set(tmp_path):
    items, ws = tmp_path / "items", tmp_path / "ws"
    (items / "rv01").mkdir(parents=True)
    (items / "rv01" / "PLANT.md").write_text(PLANT)
    (items / "rv02").mkdir()
    for item, ticket, files in (
        ("rv01", "TY-02", {"ticket.md": "Archive readings.\nThey must arrive within a minute.\n",
                           "tests/test_ty02.py": "def fixture():\n    # waits for the stream\n    time.sleep(12)\n"}),
        ("rv02", "TY-03", {"ticket.md": "Make the export resumable.\nNo exports lost.\n",
                           "tests/test_ty03.py": "def test_export():\n    assert True\n"}),
    ):
        for name, text in files.items():
            path = ws / item / "sequences" / "toy" / "tickets" / ticket / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
    return items, ws


def test_planted_hit_false_findings_and_dropped_citations(tmp_path):
    items, ws = _set(tmp_path)
    result = score.score({"rv01": PLANTED_REPORT, "rv02": CLEAN_REPORT}, ws, MANIFEST, items)
    planted, clean = result["items"]
    assert planted["hit"] and planted["hit_by"] == [{"criteria": ["B1", "B3"], "severity": 2}]
    assert len(planted["dropped_citations"]) == 1 and planted["dropped_findings"] == 1
    assert [(f["criteria"], f["severity"]) for f in clean["false"]] == [(["D3"], 2)]
    assert clean["dropped_findings"] == 1
    assert result["recall"] == {"B3": {"caught": 1, "planted": 1}}
    assert result["severity3"] == {"caught": 1, "planted": 1, "missed": []}
    assert result["false_findings"]["count"] == 1 and result["passed"]


def test_too_low_a_severity_or_no_report_is_a_miss(tmp_path):
    items, ws = _set(tmp_path)
    low = PLANTED_REPORT.replace("| B1 / B3 | 2 |", "| B1 / B3 | 1 |")
    result = score.score({"rv01": low, "rv02": None}, ws, MANIFEST, items)
    assert not result["items"][0]["hit"] and not result["passed"]
    assert result["severity3"]["missed"] == ["rv01"] and result["missing_reports"] == ["rv02"]
    assert score.score({"rv01": None, "rv02": None}, ws, MANIFEST, items)["caught"] == 0


def test_reference_findings_of_the_fake_set_score_as_caught(tmp_path):
    items, ws = _set(tmp_path)
    result = score.score(score.oracle_reports(MANIFEST, items), ws, MANIFEST, items)
    assert result["passed"] and result["caught"] == 1 and result["false_findings"]["count"] == 0


def test_the_set_is_complete_and_its_ids_say_nothing():
    manifest = tomllib.loads((SET / "manifest.toml").read_text())
    items = manifest["item"]
    assert [i["id"] for i in items] == [f"rv{n:02d}" for n in range(1, len(items) + 1)]
    planted = [i for i in items if i["kind"] == "planted"]
    clean = [i for i in items if i["kind"] == "clean"]
    assert len(planted) >= 20 and len(clean) >= 8 and len(planted) + len(clean) == len(items)
    for item in items:
        directory = SET / "items" / item["id"]
        assert (directory / "ticket" / "ticket.md").is_file() and (directory / "ticket" / "gold.patch").is_file()
        if item["kind"] == "clean":
            assert not (directory / "PLANT.md").exists() and not (directory / "workspace.patch").exists()
            continue
        plant = score.read_plant(directory / "PLANT.md")
        assert (plant.criterion, plant.severity) == (item["criterion"], item["severity"]), item["id"]
        assert plant.files and "## What a good reviewer reports" in (directory / "PLANT.md").read_text()
    required = {"D3", "B1", "B3", "B7", "B8", "B9", "C1", "B6", "F1", "F4", "F6", "E2"}
    assert required <= {i["criterion"] for i in planted}
    assert sum(i["severity"] == 3 for i in planted) >= 5
    assert len({i["ticket"] for i in items}) == len(items), "an item's source ticket is used twice"
