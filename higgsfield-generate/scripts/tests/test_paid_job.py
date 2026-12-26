#!/usr/bin/env python3
"""Check the paid-job safeguards against a stand-in command-line tool.

The stand-in is a small script written into a temporary folder. It never reaches the
network, so these tests need no account and spend nothing.
"""
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))
import paid_job  # noqa: E402

SCRIPT = SCRIPTS / "paid_job.py"
GUIDE = SCRIPTS.parent / "references" / "paid-job-safeguards.md"

STAND_IN = r'''#!/usr/bin/env python3
import json, os, sys
args = sys.argv[1:]
folder = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(folder, "calls.log"), "a") as log:
    log.write(json.dumps(args) + "\n")
plan = json.load(open(os.path.join(folder, "plan.json")))
key = " ".join(args[:2])
step = plan.get(key, {"code": 1, "stderr": "unplanned call: " + key})
sys.stdout.write(step.get("stdout", ""))
sys.stderr.write(step.get("stderr", ""))
sys.exit(step.get("code", 0))
'''
SCHEMA = {"aspect_ratios": ["16:9", "9:16", "1:1"], "durations": {"min": 4, "max": 15},
          "parameters": [{"name": "resolution", "enum": ["480p", "720p", "1080p"]}]}
REQUEST = ["--prompt", "a quiet street", "--start-image", "first.png", "--duration", "8",
           "--aspect_ratio", "9:16", "--resolution", "720p"]


def out(payload):
    return {"stdout": json.dumps(payload)}


class PaidJobTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="paid-job-")
        self.folder = Path(self.temp.name)
        self.tool = self.folder / "higgsfield"
        self.tool.write_text(STAND_IN)
        self.tool.chmod(self.tool.stat().st_mode | stat.S_IEXEC)
        self.quote = self.folder / "quote.json"
        self.ledger = self.folder / "session.generations.jsonl"
        self.plan({})

    def tearDown(self):
        self.temp.cleanup()

    def plan(self, steps):
        (self.folder / "plan.json").write_text(json.dumps(steps))

    def calls(self):
        log = self.folder / "calls.log"
        return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []

    def submitted(self):
        return [call for call in self.calls() if call[:2] in (["generate", "create"],
                                                              ["generate", "workflow"])]

    def run_cli(self, *args):
        env = {**os.environ, "HIGGSFIELD_BIN": str(self.tool)}
        return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True,
                              text=True, env=env)

    def make_quote(self, request=REQUEST, cost=out({"credits": 42}), schema=SCHEMA,
                   job_type="image_to_video"):
        self.plan({"model get": out(schema), "generate cost": cost})
        return self.run_cli("quote", "--piece", "sample piece", "--model", "sample_video",
                            "--job-type", job_type, "--out", str(self.quote), "--", *request)

    def rows(self):
        return [json.loads(line) for line in self.ledger.read_text().splitlines()]

    # --- safeguard 1: the media each job type needs

    def test_every_job_type_names_its_missing_media_exactly(self):
        for name, spec in paid_job.JOB_TYPES.items():
            flags = {"prompt": ["words"]} if spec["prompt"] else {}
            expected = [slot["missing"] for slot in spec["slots"] if slot["min"]]
            self.assertEqual(paid_job.check_media(name, flags), expected, name)
            for message in expected:
                self.assertTrue(message.endswith(".") and "--" in message, message)

    def test_missing_prompt_and_surplus_media_have_their_own_messages(self):
        self.assertEqual(paid_job.check_media("text_to_image", {}), [paid_job.PROMPT_MESSAGE])
        five = {"image": ["a", "b", "c", "d", "e"]}
        self.assertEqual(paid_job.check_media("image_to_3d", five),
                         ["This 3D job takes at most four pictures. Remove the extra ones."])
        with_media = {"prompt": ["x"], "image": ["a.png"]}
        self.assertIn("takes no pictures", paid_job.check_media("text_to_video", with_media)[0])
        svg = {"prompt": ["x"], "output_format": ["svg"], "image_references": ["a.png"]}
        self.assertEqual(paid_job.check_media("text_to_image", svg), [paid_job.SVG_MESSAGE])

    def test_a_complete_request_passes_and_image_counts_as_a_start_frame(self):
        ready = paid_job.parse_flags(["--prompt", "x", "--image", "a.png"])
        self.assertEqual(paid_job.check_media("image_to_video", ready), [])
        both = paid_job.parse_flags(["--prompt=x", "--start-image", "a", "--end-image", "b"])
        self.assertEqual(paid_job.check_media("first_last_frame", both), [])

    def test_check_command_prints_the_message_and_calls_nothing(self):
        done = self.run_cli("check", "--job-type", "image_to_video", "--", "--prompt", "x")
        self.assertEqual(done.returncode, 2)
        self.assertEqual(done.stdout.strip(), "This image-to-video job needs a start frame. "
                                              "Pass it with --start-image <path-or-id>.")
        self.assertEqual(self.calls(), [])

    def test_the_guide_lists_every_exact_message(self):
        guide = GUIDE.read_text()
        messages = [paid_job.PROMPT_MESSAGE, paid_job.SVG_MESSAGE]
        for name, spec in paid_job.JOB_TYPES.items():
            self.assertIn(f"`{name}`", guide)
            messages += [slot[key] for slot in spec["slots"] for key in ("missing", "too_many")
                         if slot[key]]
        for message in messages:
            self.assertIn(message, guide, "the guide is missing this message")

    # --- safeguard 2: changed settings are shown before spending

    def test_settings_the_model_would_change_are_predicted(self):
        flags = paid_job.parse_flags(["--duration", "30", "--aspect_ratio", "4:5",
                                      "--resolution", "4k", "--prompt", "x"])
        changes = {c["key"]: c for c in paid_job.predict_changes(flags, SCHEMA)}
        self.assertEqual(changes["duration"]["to"], "15")
        self.assertEqual(changes["aspect_ratio"]["to"], "1:1")
        self.assertIsNone(changes["resolution"]["to"])
        self.assertEqual(paid_job.describe_change(changes["duration"]),
                         "You asked for duration 30. The model will use 15 instead.")
        self.assertIn("does not accept that value. It accepts: 480p, 720p, 1080p.",
                      paid_job.describe_change(changes["resolution"]))
        accepted = paid_job.parse_flags(REQUEST)
        self.assertEqual(paid_job.predict_changes(accepted, SCHEMA), [])

    def test_changes_reported_by_higgsfield_are_read_in_each_shape(self):
        flags = {"aspect_ratio": ["99:99"]}
        as_map = paid_job.reported_changes({"adjustments": {"aspect_ratio": "16:9"}}, flags)
        self.assertEqual(as_map, [{"key": "aspect_ratio", "from": "99:99", "to": "16:9",
                                   "source": "Higgsfield"}])
        as_list = paid_job.reported_changes(
            [{"adjustments": [{"key": "duration", "from": 30, "to": 15}]}], {})
        self.assertEqual((as_list[0]["from"], as_list[0]["to"]), (30, 15))

    def test_run_refuses_until_the_person_has_seen_the_changes(self):
        request = ["--prompt", "x", "--start-image", "a.png", "--duration", "30"]
        quoted = self.make_quote(request)
        self.assertEqual(quoted.returncode, 0, quoted.stderr)
        self.assertIn("You asked for duration 30. The model will use 15 instead.", quoted.stdout)
        refused = self.run_cli("run", "--quote", str(self.quote), "--ledger", str(self.ledger),
                               "--approved-credits", "42")
        self.assertEqual(refused.returncode, 2)
        self.assertIn("The model will use 15 instead.", refused.stderr)
        self.assertIn("Nothing was submitted.", refused.stderr)
        self.assertEqual(self.submitted(), [])

    # --- safeguard 3: the cost is quoted first

    def test_quote_asks_the_cost_command_and_spends_nothing(self):
        done = self.make_quote()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("This job is quoted at 42 credit(s).", done.stdout)
        self.assertIn("The model accepts every setting as asked.", done.stdout)
        self.assertIn(["generate", "cost", "sample_video", *REQUEST, "--json"], self.calls())
        self.assertEqual(self.submitted(), [])
        saved = json.loads(self.quote.read_text())
        self.assertEqual((saved["credits"], saved["piece"]), (42, "sample piece"))

    def test_quote_reads_the_credit_figure_in_each_shape(self):
        for payload, expected in [(7, 7), ({"credits": 7.5}, 7.5), ({"cost": {"total": 3}}, 3),
                                  ([{"credits": 2}, {"credits": 3}], 5), ({"note": "x"}, None),
                                  (-1, None), (True, None)]:
            self.assertEqual(paid_job.quote_credits(payload), expected, payload)

    def test_quote_with_missing_media_stops_before_any_call(self):
        done = self.make_quote(["--prompt", "x"])
        self.assertEqual(done.returncode, 2)
        self.assertIn("needs a start frame", done.stdout)
        self.assertEqual(self.calls(), [])
        self.assertFalse(self.quote.exists())

    def test_run_refuses_without_a_quote_or_without_agreed_credits(self):
        no_quote = self.run_cli("run", "--quote", str(self.quote), "--ledger", str(self.ledger))
        self.assertIn("Run the quote command first", no_quote.stderr)
        self.make_quote()
        for extra in ([], ["--approved-credits", "41"]):
            refused = self.run_cli("run", "--quote", str(self.quote), "--ledger",
                                   str(self.ledger), *extra)
            self.assertEqual(refused.returncode, 2)
            self.assertIn("quoted at 42 credit(s)", refused.stderr)
        self.assertEqual(self.submitted(), [])

    def test_run_refuses_an_edited_or_old_quote(self):
        self.make_quote()
        saved = json.loads(self.quote.read_text())
        self.quote.write_text(json.dumps({**saved, "flags": saved["flags"] + ["--duration", "15"]}))
        edited = self.run_cli("run", "--quote", str(self.quote), "--ledger", str(self.ledger),
                              "--approved-credits", "42")
        self.assertIn("changed after it was made", edited.stderr)
        self.quote.write_text(json.dumps({**saved, "quoted_at": "2026-01-01T00:00:00Z"}))
        old = self.run_cli("run", "--quote", str(self.quote), "--ledger", str(self.ledger),
                           "--approved-credits", "42")
        self.assertIn("more than 30 minutes old", old.stderr)
        self.assertEqual(self.submitted(), [])

    def test_a_job_with_no_quote_needs_the_person_to_agree(self):
        done = self.make_quote(cost={"code": 1, "stderr": "cost estimation is unavailable"})
        self.assertEqual(done.returncode, 3)
        self.assertIn("No cost quote is available", done.stdout)
        refused = self.run_cli("run", "--quote", str(self.quote), "--ledger", str(self.ledger))
        self.assertEqual(refused.returncode, 3)
        self.assertIn("--accept-unquoted", refused.stderr)
        self.assertEqual(self.submitted(), [])

    # --- safeguard 4: stop on a real failure, keep the job id

    def run_quoted(self, wait_step, create=out(["job-1"])):
        self.make_quote()
        self.plan({"generate create": create, "generate wait": wait_step})
        return self.run_cli("run", "--quote", str(self.quote), "--ledger", str(self.ledger),
                            "--approved-credits", "50")

    def test_a_completed_job_is_recorded_with_its_quote(self):
        done = self.run_quoted(out([{"id": "job-1", "job_set_type": "sample_video",
                                     "status": "completed",
                                     "result_url": "https://example.test/job-1.mp4"}]))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("Result: https://example.test/job-1.mp4", done.stdout)
        self.assertEqual(len(self.submitted()), 1)
        self.assertNotIn("--wait", self.submitted()[0])
        first, last = self.rows()[0], self.rows()[-1]
        self.assertEqual((first["status"], first["job_id"]), ("submitted", "job-1"))
        self.assertEqual((last["status"], last["credits"], last["credits_source"],
                          last["quoted_credits"], last["piece"]),
                         ("completed", 42, "quote", 42, "sample piece"))

    def test_a_failed_job_stops_at_once_and_keeps_the_id(self):
        for step in (out([{"id": "job-1", "status": "failed"}]),
                     {"code": 1, "stderr": 'Job ended with status "failed"'},
                     {"code": 1, "stderr": "nsfw"}):
            if self.ledger.exists():
                self.ledger.unlink()
            (self.folder / "calls.log").unlink(missing_ok=True)
            done = self.run_quoted(step)
            self.assertEqual(done.returncode, 4, done.stdout + done.stderr)
            self.assertIn("Job job-1 failed and waiting has stopped", done.stdout)
            self.assertEqual(len([c for c in self.calls() if c[:2] == ["generate", "wait"]]), 1)
            self.assertEqual(len(self.submitted()), 1)
            last = self.rows()[-1]
            self.assertEqual((last["job_id"], last["status"], last["credits"]),
                             ("job-1", "failed", None))

    def test_a_timeout_keeps_the_id_and_says_how_to_wait_again(self):
        done = self.run_quoted({"code": 1, "stderr": "Timeout after 10m"})
        self.assertEqual(done.returncode, 5)
        self.assertIn("do not submit it again", done.stdout)
        self.assertIn("rejoin --job-id job-1", done.stdout)
        self.assertEqual(self.rows()[-1]["status"], "running")
        self.assertEqual(len(self.submitted()), 1)
        self.plan({"generate wait": out({"id": "job-1", "status": "completed", "credits": 40})})
        again = self.run_cli("rejoin", "--job-id", "job-1", "--piece", "sample piece",
                             "--model", "sample_video", "--ledger", str(self.ledger),
                             "--quoted-credits", "42")
        self.assertEqual(again.returncode, 0, again.stderr)
        last = self.rows()[-1]
        self.assertEqual((last["status"], last["credits"], last["credits_source"]),
                         ("completed", 40, "job"))
        self.assertEqual(len(self.submitted()), 1)

    def test_a_wait_that_names_no_status_reads_the_job_once(self):
        self.make_quote()
        self.plan({"generate create": out(["job-1"]),
                   "generate wait": {"stdout": "https://example.test/job-1.mp4\n"},
                   "generate get": out({"id": "job-1", "status": "completed", "credits": 41})})
        done = self.run_cli("run", "--quote", str(self.quote), "--ledger", str(self.ledger),
                            "--approved-credits", "50")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(len([c for c in self.calls() if c[:2] == ["generate", "get"]]), 1)
        self.assertEqual((self.rows()[-1]["status"], self.rows()[-1]["credits"]),
                         ("completed", 41))

    def test_a_rejected_submission_is_a_real_failure(self):
        done = self.run_quoted({}, create={"code": 1, "stderr": "Higgsfield API error (HTTP 402)"})
        self.assertEqual(done.returncode, 4)
        self.assertIn("The job was not accepted", done.stderr)
        self.assertFalse(self.ledger.exists())

    def test_an_unreadable_submission_reply_forbids_a_blind_retry(self):
        done = self.run_quoted({}, create={"code": 1, "stderr": "connection reset by peer"})
        self.assertEqual(done.returncode, 5)
        self.assertIn("Do not submit it again", done.stderr)
        self.assertIn("higgsfield generate list --json", done.stderr)

    def test_outcomes_are_sorted_into_stop_or_keep_waiting(self):
        stop = ["Session expired.", "Missing required params: prompt", "Unknown params: foo",
                "Invalid values: aspect_ratio=99:99 (allowed: 16:9)", "ip_detected",
                "Higgsfield API error (HTTP 403)", "not enough credits"]
        keep = ["Timeout after 10m", "Higgsfield API error (HTTP 429)",
                "Higgsfield API error (HTTP 503)", "Failed to decode response. Body: <html>", ""]
        for text in stop:
            self.assertEqual(paid_job.classify(1, "", text)[0], "failed", text)
        for text in keep:
            self.assertEqual(paid_job.classify(1, "", text)[0], "unfinished", text)
        running = json.dumps([{"id": "j", "status": "in_progress"}])
        self.assertEqual(paid_job.classify(0, running, "")[0], "unfinished")
        self.assertEqual(paid_job.classify(127, "", "")[0], "failed")

    def test_job_ids_are_found_in_each_reply_shape(self):
        for payload in (["a", "b"], {"job_ids": ["a", "b"]}, [{"id": "a"}, {"job_id": "b"}]):
            self.assertEqual(paid_job.job_ids(payload), ["a", "b"], payload)
        self.assertEqual(paid_job.job_ids({"id": "a"}), ["a"])
        self.assertEqual(paid_job.job_ids({"note": "x"}), [])

    def test_a_workflow_uses_the_workflow_commands(self):
        self.plan({"workflow get": out({}), "generate cost": out({"credits": 9})})
        quoted = self.run_cli("quote", "--piece", "p", "--model", "sample_workflow", "--workflow",
                              "--job-type", "video_edit", "--out", str(self.quote), "--",
                              "--prompt", "x", "--video", "clip.mp4")
        self.assertEqual(quoted.returncode, 0, quoted.stdout + quoted.stderr)
        self.assertIn(["generate", "cost", "workflow", "sample_workflow", "--prompt", "x",
                       "--video", "clip.mp4", "--json"], self.calls())
        self.plan({"generate workflow": out({"id": "w-1"}),
                   "generate wait": out({"id": "w-1", "status": "completed"})})
        done = self.run_cli("run", "--quote", str(self.quote), "--ledger", str(self.ledger),
                            "--approved-credits", "9")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(self.rows()[-1]["model"], "sample_workflow")


if __name__ == "__main__":
    unittest.main()
