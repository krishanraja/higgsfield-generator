#!/usr/bin/env python3
"""Check the model-notes comparison with a made-up model list; no account is needed."""
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))
import check_model_notes as notes  # noqa: E402

REFERENCES = SCRIPTS.parent / "references"
LABEL = "seen in the live list on 26 Dec 2026, not yet confirmed with the CLI"
CATALOG = """| Model id | Kind | What the live list showed | Status |
|---|---|---|---|
| `sample_new_video` | video | Made up. | seen in the live list on 26 Dec 2026, not yet confirmed with the CLI |
| `sample_gone` | image | Made up. | seen in the live list on 26 Dec 2026, not yet confirmed with the CLI |
| `sample_profiled` | image | Made up. | confirmed |
"""


class ModelNotesTest(unittest.TestCase):
    def test_live_ids_are_read_from_each_list_shape(self):
        expected = ["sample_a", "sample_b"]
        shapes = [["sample_b", "sample_a"],
                  [{"job_set_type": "sample_a", "name": "Sample A"}, {"id": "sample_b"}],
                  {"models": [{"id": "sample_a"}, {"id": "sample_b"}]},
                  {"sample_a": {}, "sample_b": {}}]
        for shape in shapes:
            self.assertEqual(notes.live_ids(shape), expected, shape)
        self.assertEqual(notes.live_ids({"note": "nothing here"}), ["note"])
        self.assertEqual(notes.live_ids("text"), [])

    def test_compare_sorts_ids_into_three_lists(self):
        live = ["sample_new_video", "sample_profiled", "sample_unseen"]
        result = notes.compare(live, CATALOG, {"sample_new_video", "sample_gone",
                                               "sample_profiled"})
        self.assertEqual(result, {"not_named": ["sample_unseen"],
                                  "now_confirmed": ["sample_new_video"],
                                  "not_in_live_list": ["sample_gone"],
                                  "used_before_confirmed": []})

    def test_the_catalogue_marks_each_unconfirmed_id_with_the_exact_label(self):
        # No count is fixed here: confirming a model and moving its row out of the table
        # is the next step for these notes, and it must not turn this test red.
        catalog = (REFERENCES / "model-catalog.md").read_text()
        inputs = (REFERENCES / "media-inputs.md").read_text()
        waiting = notes.unconfirmed_ids(catalog)
        self.assertEqual(len(set(waiting)), len(waiting), "an id is listed twice")
        for line in catalog.splitlines():
            if notes.UNCONFIRMED in line and line.startswith("|"):
                self.assertTrue(line.rstrip().endswith(f"| {LABEL} |"), line)
        listed = [line for line in inputs.splitlines() if notes.UNCONFIRMED in line]
        if not waiting:
            self.assertEqual(listed, [], "media-inputs.md still lists ids as not confirmed")
            return
        self.assertEqual(len(listed), 1, "media-inputs.md needs one line that lists the ids")
        self.assertIn(LABEL, listed[0])
        self.assertEqual(sorted(re.findall(r"`([a-z0-9_]+)`", listed[0])), sorted(waiting),
                         "media-inputs.md must list exactly the ids the catalogue marks")
        stated = re.search(r"The (\d+) below are the ones that were written down", catalog)
        if stated:
            self.assertEqual(int(stated.group(1)), len(waiting),
                             "the catalogue's sentence gives a different count from its table")

    def test_an_unconfirmed_model_is_never_a_default(self):
        skill = (SCRIPTS.parent / "SKILL.md").read_text()
        catalog = (REFERENCES / "model-catalog.md").read_text()
        waiting = notes.unconfirmed_ids(catalog)
        for model in waiting:
            self.assertNotIn(f"`{model}`", skill, f"{model} is routed to before it is confirmed")
        routing = notes.routing_text(skill, catalog)
        self.assertIn("Preferred defaults", catalog)
        self.assertIn("`seedance_2_5`", routing, "the preferred defaults were not read")
        self.assertIn("### Video — auto-pick", routing, "the picking flow was not read")
        self.assertNotIn(LABEL, routing, "the not-yet-confirmed table is not a routing rule")
        self.assertEqual(notes.routed_ids(waiting, routing), [],
                         "an id that is not yet confirmed is used as a default or in a "
                         "routing rule in model-catalog.md or SKILL.md")

    def test_a_default_that_is_not_confirmed_is_caught_wherever_defaults_live(self):
        waiting = notes.unconfirmed_ids(CATALOG)
        plain = "# Notes\n\nPreferred defaults for examples:\n- **Video:** `sample_profiled`.\n\n---\n"
        flow = "\n## Picking flow\n\n### Video\n- Default → `sample_profiled`.\n\n## Media roles\n"
        table = "\n## Seen, not yet confirmed\n\n" + CATALOG
        self.assertEqual(notes.routed_ids(waiting, notes.routing_text("", plain + flow + table)), [])
        in_defaults = plain.replace("`sample_profiled`", "`sample_new_video`")
        self.assertEqual(notes.routed_ids(waiting, notes.routing_text("", in_defaults + flow + table)),
                         ["sample_new_video"])
        in_flow = flow.replace("`sample_profiled`", "`sample_gone`")
        self.assertEqual(notes.routed_ids(waiting, notes.routing_text("", plain + in_flow + table)),
                         ["sample_gone"])
        in_skill = "Default video model: `sample_new_video`."
        self.assertEqual(notes.routed_ids(waiting, notes.routing_text(in_skill, plain + flow + table)),
                         ["sample_new_video"])
        after_flow = plain + flow + "A later section names `sample_gone`.\n" + table
        self.assertEqual(notes.routed_ids(waiting, notes.routing_text("", after_flow)), [])
        result = notes.compare([], CATALOG, set(), notes.routing_text(in_skill, plain))
        self.assertEqual(result["used_before_confirmed"], ["sample_new_video"])

    def test_the_command_reports_and_signals_a_needed_change(self):
        script = SCRIPTS / "check_model_notes.py"
        with tempfile.TemporaryDirectory(prefix="model-notes-") as temp:
            saved = Path(temp) / "models.json"
            waiting = notes.unconfirmed_ids((REFERENCES / "model-catalog.md").read_text())
            entries = [{"job_set_type": "sample_never_named"}]
            entries += [{"job_set_type": waiting[0]}] if waiting else []
            saved.write_text(json.dumps(entries))
            done = subprocess.run([sys.executable, str(script), "--models", str(saved), "--json"],
                                  capture_output=True, text=True)
            self.assertEqual(done.returncode, 1, done.stderr)
            result = json.loads(done.stdout)
            self.assertEqual(result["not_named"], ["sample_never_named"])
            self.assertEqual(result["now_confirmed"], waiting[:1])
            self.assertEqual(result["not_in_live_list"], waiting[1:])
            self.assertEqual(result["used_before_confirmed"], [])
            plain = subprocess.run([sys.executable, str(script), "--models", str(saved)],
                                   capture_output=True, text=True)
            self.assertIn("1 live id(s) are not named in these notes: sample_never_named.",
                          plain.stdout)
            saved.write_text("not json")
            bad = subprocess.run([sys.executable, str(script), "--models", str(saved)],
                                 capture_output=True, text=True)
            self.assertEqual(bad.returncode, 2)
            self.assertIn("could not be read as JSON", bad.stderr)


if __name__ == "__main__":
    unittest.main()
