#!/usr/bin/env python3
"""Carrying the generation record: lines are added and never removed. Needs only Python."""
import json
import tempfile
import unittest
from pathlib import Path

import helpers  # noqa: F401  (puts the scripts folder on the path)
import ml_record

# Every job id, model name and link below is example data, made up for these tests.


def job(job_id, status="completed", at="2026-01-01T00:00:00Z", **more):
    return {"event": "generation", "piece": "example-piece", "job_id": job_id, "model": "example-model",
            "status": status, "recorded_at": at, **more}


class Carry(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="motion-layer-record-")
        self.source, self.target = Path(self.temp.name) / "base.jsonl", Path(self.temp.name) / "sub" / "out.jsonl"
        self.addCleanup(self.temp.cleanup)

    def write(self, path, rows):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(json.dumps(row) + "\n" for row in rows))

    def test_a_new_record_holds_the_lines_exactly_as_they_were_written(self):
        text = '{"job_id":"example-1",  "event":"generation","status":"completed"}\n\n{"event":"published","url":"https://example.com/a"}\n'
        self.source.write_text(text)
        self.assertEqual(ml_record.carry(self.source, self.target), {"added": 2, "already_there": 0, "older_left_out": 0})
        self.assertEqual(self.target.read_text(), text.replace("\n\n", "\n"))

    def test_nothing_already_there_is_removed_and_nothing_is_written_twice(self):
        link = {"event": "published", "piece": "example-piece", "url": "https://example.com/the-post"}
        self.write(self.target, [job("example-1"), link])
        self.write(self.source, [job("example-1", at="2026-02-02T00:00:00Z", source="another file"), job("example-2")])
        before = self.target.read_text()
        self.assertEqual(ml_record.carry(self.source, self.target), {"added": 1, "already_there": 1, "older_left_out": 0})
        self.assertTrue(self.target.read_text().startswith(before))
        self.assertEqual([row.get("job_id") for row in ml_record.read_ledger(self.target)], ["example-1", None, "example-2"])
        self.assertEqual(ml_record.carry(self.source, self.target), {"added": 0, "already_there": 2, "older_left_out": 0})
        self.assertEqual(len(ml_record.read_ledger(self.target)), 3)

    def test_an_ending_is_never_followed_by_an_older_or_unfinished_line(self):
        self.write(self.target, [job("example-1", "completed", "2026-01-05T00:00:00Z", credits=12)])
        self.write(self.source, [job("example-1", "submitted", "2026-01-09T00:00:00Z"),
                                 job("example-1", "completed", "2026-01-02T00:00:00Z", credits=9),
                                 job("example-1", "failed", "2026-01-06T00:00:00Z")])
        self.assertEqual(ml_record.carry(self.source, self.target), {"added": 1, "already_there": 0, "older_left_out": 2})
        self.assertEqual([row["status"] for row in ml_record.read_ledger(self.target)], ["completed", "failed"])

    def test_a_file_that_does_not_end_in_a_new_line_is_not_run_together(self):
        self.target.parent.mkdir(parents=True)
        self.target.write_text(json.dumps(job("example-1")))
        self.write(self.source, [job("example-2")])
        ml_record.carry(self.source, self.target)
        self.assertEqual([row["job_id"] for row in ml_record.read_ledger(self.target)], ["example-1", "example-2"])

    def test_a_bad_line_stops_the_copy_and_leaves_the_file_as_it_was(self):
        self.write(self.target, [job("example-1")])
        before = self.target.read_text()
        for bad in ("not json\n", "[1, 2]\n"):
            self.source.write_text(json.dumps(job("example-2")) + "\n" + bad)
            with self.assertRaises(ml_record.RecordError) as caught:
                ml_record.carry(self.source, self.target)
            self.assertIn("Line 2 of", str(caught.exception))
            self.assertEqual(self.target.read_text(), before)
        self.write(self.source, [job("example-2")])
        self.target.write_text(before + "not json\n")
        with self.assertRaises(ml_record.RecordError):
            ml_record.carry(self.source, self.target)
        self.assertEqual(self.target.read_text(), before + "not json\n")

    def test_the_rules_match_the_generate_skill_s_record(self):
        """This skill keeps its own copy of the rules, because each skill installs alone. Hold the two together."""
        other = helpers.REPO / "higgsfield-generate" / "scripts" / "record_generation.py"
        if not other.is_file():
            self.skipTest("the generate skill is not installed beside this one")
        import importlib.util
        spec = importlib.util.spec_from_file_location("record_generation", other)
        module = importlib.util.module_from_spec(spec)
        import sys
        sys.modules["record_generation"] = module
        spec.loader.exec_module(module)
        self.assertEqual(ml_record.UNFINISHED, set(module.UNFINISHED_STATUSES))
        rows = [job("example-1", "completed", "2026-01-05T00:00:00Z"), job("example-2", "running", "2026-01-05T00:00:00Z")]
        incoming = [job("example-1", "submitted", "2026-01-09T00:00:00Z"), job("example-2", "succeeded", "2026-01-01T00:00:00Z"),
                    job("example-3", "queued"), dict(rows[1], source="x")]
        self.write(self.target, rows)
        self.write(self.source, incoming)
        keep, older = module.rows_to_merge(rows, incoming)
        added, skipped = module.append_rows(Path(self.temp.name) / "theirs.jsonl", rows + keep)
        counts = ml_record.carry(self.source, self.target)
        self.assertEqual(counts["older_left_out"], older)
        self.assertEqual([(r["job_id"], r["status"]) for r in ml_record.read_ledger(self.target)],
                         [(r["job_id"], r["status"]) for r in module.read_ledger(Path(self.temp.name) / "theirs.jsonl")])


if __name__ == "__main__":
    unittest.main(verbosity=1)
