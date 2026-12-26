#!/usr/bin/env python3
"""Check the model-notes comparison with a made-up model list; no account is needed."""
import json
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
                                  "not_in_live_list": ["sample_gone"]})

    def test_the_catalogue_marks_each_unconfirmed_id_with_the_exact_label(self):
        catalog = (REFERENCES / "model-catalog.md").read_text()
        waiting = notes.unconfirmed_ids(catalog)
        self.assertEqual(len(waiting), 15)
        self.assertEqual(len(set(waiting)), 15)
        for line in catalog.splitlines():
            if notes.UNCONFIRMED in line and line.startswith("|"):
                self.assertTrue(line.rstrip().endswith(f"| {LABEL} |"), line)
        inputs = (REFERENCES / "media-inputs.md").read_text()
        self.assertIn(LABEL, inputs)
        for model in waiting:
            self.assertIn(f"`{model}`", inputs, "media-inputs.md must list the same ids")

    def test_an_unconfirmed_model_is_never_a_default(self):
        skill = (SCRIPTS.parent / "SKILL.md").read_text()
        for model in notes.unconfirmed_ids((REFERENCES / "model-catalog.md").read_text()):
            self.assertNotIn(f"`{model}`", skill, f"{model} is routed to before it is confirmed")

    def test_the_command_reports_and_signals_a_needed_change(self):
        script = SCRIPTS / "check_model_notes.py"
        with tempfile.TemporaryDirectory(prefix="model-notes-") as temp:
            saved = Path(temp) / "models.json"
            saved.write_text(json.dumps([{"job_set_type": "seedance_2_6"},
                                         {"job_set_type": "sample_never_named"}]))
            done = subprocess.run([sys.executable, str(script), "--models", str(saved), "--json"],
                                  capture_output=True, text=True)
            self.assertEqual(done.returncode, 1, done.stderr)
            result = json.loads(done.stdout)
            self.assertEqual(result["not_named"], ["sample_never_named"])
            self.assertEqual(result["now_confirmed"], ["seedance_2_6"])
            self.assertEqual(len(result["not_in_live_list"]), 14)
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
