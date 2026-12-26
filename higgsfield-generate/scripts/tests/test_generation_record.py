#!/usr/bin/env python3
"""Check the generation record with made-up jobs only; no account and no paid call."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))
import record_generation as record  # noqa: E402

SCRIPT = SCRIPTS / "record_generation.py"
AT = "2026-12-28T09:30:00Z"


def cli(*args):
    return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True)


class GenerationRecordTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="generation-record-")
        self.folder = Path(self.temp.name)
        self.ledger = self.folder / "final.mp4.generations.jsonl"

    def tearDown(self):
        self.temp.cleanup()

    def lines(self):
        return [json.loads(line) for line in self.ledger.read_text().splitlines()]

    def test_ledger_sits_beside_the_assembly_receipt(self):
        out = self.folder / "final.mp4"
        self.assertEqual(record.ledger_path_for(out), self.ledger)
        self.assertEqual(cli("path", "--out", str(out)).stdout.strip(), str(self.ledger))

    def test_add_writes_piece_job_model_credits_and_time(self):
        done = cli("add", "--out", str(self.folder / "final.mp4"), "--piece", "sample piece",
                   "--job-id", "job-1", "--model", "sample_model", "--credits", "12.5", "--at", AT)
        self.assertEqual(done.returncode, 0, done.stderr)
        row = self.lines()[0]
        self.assertEqual((row["piece"], row["job_id"], row["model"], row["credits"],
                          row["recorded_at"]),
                         ("sample piece", "job-1", "sample_model", 12.5, AT))
        self.assertEqual(row["credits_source"], "stated")
        self.assertEqual(row["event"], "generation")

    def test_unknown_credits_are_recorded_as_unknown_not_zero(self):
        cli("add", "--ledger", str(self.ledger), "--piece", "p", "--job-id", "j", "--model", "m")
        row = self.lines()[0]
        self.assertIsNone(row["credits"])
        self.assertEqual(row["credits_source"], "unknown")

    def test_the_same_line_is_not_written_twice(self):
        for _ in range(2):
            done = cli("add", "--ledger", str(self.ledger), "--piece", "p", "--job-id", "j",
                       "--model", "m", "--credits", "3")
        self.assertIn("already there", done.stdout)
        self.assertEqual(len(self.lines()), 1)

    def test_bad_values_are_refused_in_plain_sentences(self):
        cases = [
            (("--piece", " ", "--job-id", "j", "--model", "m"), "piece is missing"),
            (("--piece", "p", "--job-id", "j", "--model", "m", "--credits", "-1"), "zero or more"),
            (("--piece", "p", "--job-id", "j", "--model", "m", "--credits", "lots"), "must be a number"),
            (("--piece", "p", "--job-id", "j", "--model", "m", "--at", "yesterday"), "time must look"),
        ]
        for args, message in cases:
            done = cli("add", "--ledger", str(self.ledger), *args)
            self.assertEqual(done.returncode, 2)
            self.assertIn(message, done.stderr)
        self.assertFalse(self.ledger.exists())
        done = cli("add", "--piece", "p", "--job-id", "j", "--model", "m")
        self.assertIn("Say where the record goes", done.stderr)

    def test_from_job_reads_one_job_a_list_and_a_results_file(self):
        shapes = {
            "one.json": {"id": "a", "job_set_type": "sample_video", "status": "completed",
                         "credits": 40, "result_url": "https://example.test/a.mp4"},
            "list.json": [{"id": "b", "model": "sample_image", "status": "completed",
                           "result": {"url": "https://example.test/b.png"}},
                          {"job_id": "c", "job_set_type": "sample_image", "status": "failed",
                           "cost": {"credits": 2}}],
            "results.json": {"results": [{"id": "d", "status": "completed",
                                          "output_slot": "frame-001"}]},
        }
        for name, payload in shapes.items():
            (self.folder / name).write_text(json.dumps(payload))
        done = cli("from-job", "--ledger", str(self.ledger), "--piece", "p", "--at", AT,
                   "--job-json", str(self.folder / "one.json"),
                   "--job-json", str(self.folder / "list.json"))
        self.assertEqual(done.returncode, 0, done.stderr)
        rows = {row["job_id"]: row for row in self.lines()}
        self.assertEqual(rows["a"]["credits"], 40)
        self.assertEqual(rows["a"]["credits_source"], "job")
        self.assertEqual(rows["a"]["result_url"], "https://example.test/a.mp4")
        self.assertEqual(rows["b"]["result_url"], "https://example.test/b.png")
        self.assertIsNone(rows["b"]["credits"])
        self.assertEqual((rows["c"]["status"], rows["c"]["credits"]), ("failed", 2))
        missing_model = cli("from-job", "--ledger", str(self.ledger), "--piece", "p",
                            "--job-json", str(self.folder / "results.json"))
        self.assertEqual(missing_model.returncode, 2)
        self.assertIn("Pass the model with --model", missing_model.stderr)
        named = cli("from-job", "--ledger", str(self.ledger), "--piece", "p", "--model", "m",
                    "--job-json", str(self.folder / "results.json"))
        self.assertEqual(named.returncode, 0, named.stderr)
        self.assertEqual(self.lines()[-1]["slot"], "frame-001")

    def test_from_job_refuses_a_file_with_no_job(self):
        empty = self.folder / "empty.json"
        empty.write_text("{}")
        done = cli("from-job", "--ledger", str(self.ledger), "--piece", "p",
                   "--job-json", str(empty))
        self.assertEqual(done.returncode, 2)
        self.assertIn("No job was found", done.stderr)

    def test_from_timeline_records_every_frame_job(self):
        timeline = {"frames": [
            {"n": n, "output_slot": f"frame-{n:03d}", "frame_job_id": f"id-{n}",
             "frame_url": f"https://example.test/{n}.png"} for n in (1, 2, 3)]}
        results = {"results": [{"id": "id-2", "job_set_type": "sample_image",
                                "status": "completed", "credits": 1.5}]}
        (self.folder / "bound.json").write_text(json.dumps(timeline))
        (self.folder / "results.json").write_text(json.dumps(results))
        done = cli("from-timeline", "--ledger", str(self.ledger), "--piece", "story",
                   "--timeline", str(self.folder / "bound.json"),
                   "--results", str(self.folder / "results.json"), "--model", "fallback_model")
        self.assertEqual(done.returncode, 0, done.stderr)
        rows = self.lines()
        self.assertEqual([row["job_id"] for row in rows], ["id-1", "id-2", "id-3"])
        self.assertEqual([row["model"] for row in rows],
                         ["fallback_model", "sample_image", "fallback_model"])
        self.assertEqual(rows[1]["credits"], 1.5)
        self.assertEqual(rows[0]["slot"], "frame-001")
        unbound = {"frames": [{"n": 1, "output_slot": "frame-001"}]}
        (self.folder / "unbound.json").write_text(json.dumps(unbound))
        refused = cli("from-timeline", "--ledger", str(self.ledger), "--piece", "story",
                      "--timeline", str(self.folder / "unbound.json"))
        self.assertEqual(refused.returncode, 2)
        self.assertIn("has no job id", refused.stderr)

    def test_merge_copies_another_ledger_once(self):
        session = self.folder / "session.jsonl"
        for job, piece in (("j1", "one"), ("j2", "two")):
            cli("add", "--ledger", str(session), "--piece", piece, "--job-id", job, "--model", "m")
        for _ in range(2):
            done = cli("merge", "--ledger", str(self.ledger), "--from", str(session),
                       "--piece", "one")
            self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual([row["job_id"] for row in self.lines()], ["j1"])
        missing = cli("merge", "--ledger", str(self.ledger), "--from", str(self.folder / "none"))
        self.assertEqual(missing.returncode, 2)

    def test_a_damaged_ledger_is_reported_and_left_alone(self):
        self.ledger.write_text("not json\n")
        done = cli("add", "--ledger", str(self.ledger), "--piece", "p", "--job-id", "j",
                   "--model", "m")
        self.assertEqual(done.returncode, 2)
        self.assertIn("Line 1", done.stderr)
        self.assertEqual(self.ledger.read_text(), "not json\n")

    def test_summary_counts_a_published_piece_once_in_its_week(self):
        add = ("add", "--ledger", str(self.ledger), "--model", "m")
        cli(*add, "--piece", "made and live", "--job-id", "j1", "--status", "submitted")
        cli(*add, "--piece", "made and live", "--job-id", "j1", "--credits", "10")
        cli(*add, "--piece", "made and live", "--job-id", "j2", "--credits", "5")
        cli(*add, "--piece", "made, never live", "--job-id", "j3")
        cli(*add, "--piece", "failed then live", "--job-id", "j4", "--status", "failed")
        publish = ("publish", "--ledger", str(self.ledger))
        cli(*publish, "--piece", "made and live", "--url", "https://example.test/one",
            "--published-on", "2026-12-30")
        cli(*publish, "--piece", "made and live", "--url", "https://example.test/again",
            "--published-on", "2027-01-06")
        cli(*publish, "--piece", "failed then live", "--url", "https://example.test/two",
            "--published-on", "2026-12-31")
        cli(*publish, "--piece", "no generation here", "--url", "https://example.test/three",
            "--published-on", "2026-12-31")
        result = json.loads(cli("summary", str(self.ledger), "--json").stdout)
        self.assertEqual(result["generations"], 4)
        self.assertEqual(result["completed"], 3)
        self.assertEqual(result["credits"], 15)
        self.assertEqual(result["credits_unknown"], 2)
        self.assertEqual(result["published_pieces_by_week"], {"2026-12-28": ["made and live"]})
        text = cli("summary", str(self.ledger)).stdout
        self.assertIn("Week of 2026-12-28: 1 published piece(s)", text)

    def test_publish_needs_a_full_link_and_a_real_day(self):
        bad_link = cli("publish", "--ledger", str(self.ledger), "--piece", "p", "--url", "soon")
        self.assertIn("full public address", bad_link.stderr)
        bad_day = cli("publish", "--ledger", str(self.ledger), "--piece", "p",
                      "--url", "https://example.test/p", "--published-on", "next week")
        self.assertIn("publishing day must look like", bad_day.stderr)
        self.assertFalse(self.ledger.exists())

    def test_week_starts_on_monday(self):
        self.assertEqual(record.week_of("2027-01-03"), "2026-12-28")
        self.assertEqual(record.week_of("2027-01-04"), "2027-01-04")

    def test_each_skill_carries_the_same_copy(self):
        root = SCRIPTS.parents[1]
        copies = sorted(root.glob("higgsfield-*/scripts/record_generation.py"))
        self.assertGreaterEqual(len(copies), 2, "the faceless-video skill needs its own copy")
        for copy in copies:
            self.assertEqual(copy.read_bytes(), SCRIPT.read_bytes(),
                             f"{copy} differs; copy the file again so both skills agree")
        guides = sorted(root.glob("higgsfield-*/references/generation-record.md"))
        self.assertEqual(len(guides), len(copies))
        for guide in guides:
            self.assertEqual(guide.read_bytes(), guides[0].read_bytes(),
                             f"{guide} differs; copy the file again so both skills agree")


if __name__ == "__main__":
    unittest.main()
