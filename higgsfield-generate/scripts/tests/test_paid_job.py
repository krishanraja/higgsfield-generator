#!/usr/bin/env python3
"""Check the paid-job safeguards against a stand-in command-line tool.

The stand-in is a small script written into a temporary folder. It never reaches the
network, so these tests need no account and spend nothing.
"""
import contextlib
import datetime as dt
import io
import json
import os
import shlex
import signal
import stat
import subprocess
import sys
import tempfile
import unittest
from fnmatch import fnmatch
from pathlib import Path
from unittest import mock

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))
import paid_job  # noqa: E402

SCRIPT = SCRIPTS / "paid_job.py"
GUIDE = SCRIPTS.parent / "references" / "paid-job-safeguards.md"

STAND_IN = r'''#!/usr/bin/env python3
import json, os, signal, sys
args = sys.argv[1:]
folder = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(folder, "folder.log"), "a") as log:
    log.write(json.dumps([args[:2], sorted(os.listdir(folder))]) + "\n")
with open(os.path.join(folder, "calls.log"), "a") as log:
    log.write(json.dumps(args) + "\n")
plan = json.load(open(os.path.join(folder, "plan.json")))
key = " ".join(args[:2])
step = plan.get(key, {"code": 1, "stderr": "unplanned call: " + key})
for path, text in step.get("write", {}).items():
    with open(path, "w") as damaged:
        damaged.write(text)
if step.get("kill_caller"):
    os.kill(os.getppid(), signal.SIGKILL)
sys.stdout.buffer.write(bytes.fromhex(step.get("stdout_hex", "")))
sys.stdout.write(step.get("stdout", ""))
sys.stderr.write(step.get("stderr", ""))
if step.get("killed"):
    sys.stdout.flush()
    sys.stderr.flush()
    os.kill(os.getpid(), signal.SIGKILL)
sys.exit(step.get("code", 0))
'''
SCHEMA = {"aspect_ratios": ["16:9", "9:16", "1:1"], "durations": {"min": 4, "max": 15},
          "parameters": [{"name": "resolution", "enum": ["480p", "720p", "1080p"]}]}
REQUEST = ["--prompt", "a quiet street", "--start-image", "first.png", "--duration", "8",
           "--aspect_ratio", "9:16", "--resolution", "720p"]


JOB = "0c3a5c1e-1111-4222-8333-944455556666"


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

    def run_quote(self, *extra, approved="50"):
        return self.run_cli("run", "--quote", str(self.quote), "--ledger", str(self.ledger),
                            "--approved-credits", approved, *extra)

    def rewrite_quote(self, **changes):
        """Save a changed quote with a matching hash, as the quote command itself would."""
        saved = {**json.loads(self.quote.read_text()), **changes}
        saved["quote_sha256"] = paid_job.quote_hash(saved)
        self.quote.write_text(json.dumps(saved))

    def summary(self):
        return paid_job.record.summarise(self.rows())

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

    def test_quote_refuses_the_settings_the_script_adds_by_itself(self):
        for extra in (["--wait"], ["--json"], ["--wait-timeout", "20m"], ["--wait", "--json"]):
            done = self.make_quote(REQUEST + extra)
            self.assertEqual(done.returncode, 2, extra)
            self.assertIn("Leave out --", done.stderr)
            for name in (flag for flag in extra if flag.startswith("--")):
                self.assertIn(name, done.stderr)
            self.assertIn("nothing was spent.", done.stderr)
        self.assertEqual(self.calls(), [])
        self.assertFalse(self.quote.exists())

    def test_every_reference_that_shows_a_generate_command_points_to_the_safeguards(self):
        import re
        shown = [path for path in sorted(GUIDE.parent.glob("*.md"))
                 if re.search(r"higgsfield generate (create|workflow) ", path.read_text())
                 and path.name not in ("paid-job-safeguards.md", "generation-record.md")]
        self.assertTrue(shown)
        for path in shown:
            self.assertIn("Do not run one as written: quote and run it with "
                          "`scripts/paid_job.py`", path.read_text(), path.name)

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
        self.quote.write_text(json.dumps(saved))
        self.rewrite_quote(quoted_at="2026-01-01T00:00:00Z")
        old = self.run_cli("run", "--quote", str(self.quote), "--ledger", str(self.ledger),
                           "--approved-credits", "42")
        self.assertIn("more than 30 minutes old", old.stderr)
        self.rewrite_quote(quoted_at="2099-01-01T00:00:00Z")
        future = self.run_quote(approved="42")
        self.assertEqual(future.returncode, 2)
        self.assertIn("dated in the future", future.stderr)
        self.assertEqual(self.submitted(), [])

    def test_a_change_to_any_part_of_the_quote_is_refused(self):
        self.make_quote(["--prompt", "x", "--start-image", "a.png", "--duration", "30"])
        saved = json.loads(self.quote.read_text())
        self.assertEqual(saved["quote_sha256"], paid_job.quote_hash(saved))
        edits = {"credits": 1, "changes": [], "quoted_at": "2099-01-01T00:00:00Z",
                 "piece": "another piece", "job_type": "text_to_image", "model": "other_model",
                 "workflow": True, "schema_read": False, "quote_id": "another"}
        self.assertEqual(set(edits) | {"flags"}, set(paid_job.QUOTE_FIELDS))
        for field, value in edits.items():
            self.quote.write_text(json.dumps({**saved, field: value}))
            refused = self.run_quote("--accept-changes", approved="1")
            self.assertEqual(refused.returncode, 2, field)
            self.assertIn("changed after it was made", refused.stderr, field)
        self.assertEqual(self.submitted(), [])
        self.assertFalse(self.ledger.exists())

    def test_a_quote_that_is_not_whole_is_refused_in_a_plain_sentence(self):
        self.make_quote()
        for change in ({"flags": "--prompt x"}, {"credits": "many"}, {"credits": -1},
                       {"job_type": "made_up"}, {"quoted_at": "soon"}, {"changes": ["x"]}):
            self.rewrite_quote(**change)
            refused = self.run_quote()
            self.assertEqual(refused.returncode, 2, change)
            self.assertIn("is not complete. Quote the job again; nothing was submitted.",
                          refused.stderr, change)
            self.assertNotIn("Traceback", refused.stderr)
            self.make_quote()
        self.quote.write_text("not json")
        self.assertIn("There is no quote at", self.run_quote().stderr)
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
        # The quote is kept as the quote. It is not written as the credits used.
        self.assertEqual((last["status"], last["credits"], last["credits_source"],
                          last["quoted_credits"], last["piece"]),
                         ("completed", None, "unknown", 42, "sample piece"))
        totals = self.summary()
        self.assertEqual((totals["credits"], totals["credits_quoted"],
                          totals["credits_quoted_generations"], totals["credits_unknown"]),
                         (0, 42, 1, 0))

    # --- nothing is submitted until it can be recorded; nothing submitted is ever lost

    def test_a_damaged_record_stops_the_job_before_it_is_submitted(self):
        self.make_quote()
        self.ledger.write_text("this line is not JSON\n")
        self.plan({"generate create": out(["job-1"])})
        refused = self.run_quote()
        self.assertEqual(refused.returncode, 2)
        self.assertIn("Line 1 of", refused.stderr)
        self.assertIn("nothing was submitted.", refused.stderr)
        self.assertNotIn("nothing was written", refused.stderr)
        self.assertEqual(self.calls()[2:], [], "no call may follow the quote's two calls")
        self.assertEqual(self.submitted(), [])
        self.assertEqual(self.ledger.read_text(), "this line is not JSON\n")

    def test_a_record_that_cannot_be_written_stops_the_job_before_it_is_submitted(self):
        self.make_quote()
        self.plan({"generate create": out(["job-1"])})
        blocker = self.folder / "a-file-not-a-folder"
        blocker.write_text("x")
        for ledger in (blocker / "deeper" / "ledger.jsonl", self.folder):
            refused = self.run_cli("run", "--quote", str(self.quote), "--ledger", str(ledger),
                                   "--approved-credits", "50")
            self.assertEqual(refused.returncode, 2, ledger)
            self.assertIn("cannot be written", refused.stderr)
            self.assertIn("Nothing was submitted.", refused.stderr)
        self.assertEqual(self.submitted(), [])

    def test_a_blank_piece_or_model_is_refused_when_quoting_and_when_running(self):
        for piece, model in ((" ", "sample_video"), ("sample piece", " "),
                             ("two\nlines", "sample_video")):
            self.plan({"model get": out(SCHEMA), "generate cost": out({"credits": 42})})
            quoted = self.run_cli("quote", "--piece", piece, "--model", model, "--job-type",
                                  "image_to_video", "--out", str(self.quote), "--", *REQUEST)
            self.assertEqual(quoted.returncode, 2, (piece, model))
            self.assertIn("Nothing was submitted.", quoted.stderr)
            self.assertFalse(self.quote.exists())
        self.assertEqual(self.calls(), [])
        self.make_quote()
        self.rewrite_quote(piece=" ")
        self.plan({"generate create": out(["job-1"])})
        refused = self.run_quote()
        self.assertEqual(refused.returncode, 2)
        self.assertIn("The piece is missing", refused.stderr)
        self.assertIn("Nothing was submitted.", refused.stderr)
        self.assertEqual(self.submitted(), [])
        self.assertFalse(self.ledger.exists())

    def test_a_record_that_breaks_after_submission_never_hides_the_job(self):
        self.make_quote()
        self.plan({"generate create": {**out(["job-1"]),
                                       "write": {str(self.ledger): "damaged after the check\n"}},
                   "generate wait": out([{"id": "job-1", "status": "completed"}])})
        done = self.run_quote()
        self.assertEqual(done.returncode, 6, done.stdout + done.stderr)
        self.assertIn("Submitted 1 job(s): job-1.", done.stdout)
        self.assertNotIn("Each id is kept in", done.stdout)
        self.assertIn("Job job-1 is complete.", done.stdout)
        self.assertIn("could not be written", done.stderr)
        self.assertIn("The job is not lost.", done.stderr)
        kept = [json.loads(line) for line in done.stderr.splitlines() if line.startswith("{")]
        self.assertEqual([(row["job_id"], row["status"]) for row in kept],
                         [("job-1", "submitted"), ("job-1", "completed")])
        self.assertEqual(self.ledger.read_text(), "damaged after the check\n")
        self.assertEqual(len(self.submitted()), 1)

    def test_no_ending_after_a_submission_uses_the_nothing_was_submitted_code(self):
        wait_steps = [out([{"id": "job-1", "status": "completed"}]),
                      out([{"id": "job-1", "status": "failed"}]),
                      {"code": 1, "stderr": "Timeout after 10m"},
                      {"stdout": "{not json", "code": 0},
                      out([{"id": "job-1", "status": "two\nlines", "job_set_type": ""}])]
        for damage in (False, True):
            for step in wait_steps:
                self.make_quote()
                self.ledger.unlink(missing_ok=True)
                create = out(["job-1"])
                if damage:
                    create = {**create, "write": {str(self.ledger): "damaged\n"}}
                self.plan({"generate create": create, "generate wait": step,
                           "generate get": {"code": 1, "stderr": "connection reset"}})
                done = self.run_quote()
                self.assertNotEqual(done.returncode, 2, (damage, step, done.stderr))
                self.assertNotIn("Traceback", done.stderr)
                self.assertIn("job-1", done.stdout)

    # --- the status decides, not a word inside the job's own JSON

    def test_a_failure_word_inside_the_prompt_does_not_fail_a_running_job(self):
        echoed = {"id": "job-1", "status": "in_progress", "params": {
            "prompt": "a moderately lit room, insufficient light, nsfw filter off, HTTP 403, "
                      "content policy, accepts only daylight"}}
        for code in (0, 1):
            self.assertEqual(paid_job.classify(code, json.dumps(echoed), "")[0], "unfinished")
            self.assertEqual(paid_job.classify(code, json.dumps([echoed]), "Timeout after 10m"),
                             ("unfinished", "its status is in_progress; Timeout after 10m"))
        self.assertEqual(paid_job.classify(1, json.dumps(echoed), "Session expired.")[0], "failed")
        self.assertEqual(paid_job.classify(1, json.dumps({**echoed, "status": "nsfw"}), "")[0],
                         "failed")
        for harmless in ("a moderately lit room", "insufficient light in the scene",
                         "the nsfwish word"):
            self.assertEqual(paid_job.classify(1, "", harmless)[0], "unfinished", harmless)
        for real in ("Content moderation blocked this", "Insufficient credits", "NSFW"):
            self.assertEqual(paid_job.classify(1, "", real)[0], "failed", real)
        done = self.run_quoted({"code": 1, "stdout": json.dumps(echoed)})
        self.assertEqual(done.returncode, 5, done.stdout + done.stderr)
        self.assertIn("has not finished", done.stdout)
        self.assertIn("do not submit it again", done.stdout)
        self.assertNotIn("failed and waiting has stopped", done.stdout)
        self.assertEqual(self.rows()[-1]["status"], "running")

    # --- one quote is counted once, and every word for finished counts

    def test_a_quote_for_several_jobs_is_counted_once(self):
        ids = ["job-1", "job-2", "job-3"]
        done = self.run_quoted(out([{"id": i, "status": "completed"} for i in ids]),
                               create=out(ids))
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("The quote of 42 credit(s) covers all 3 jobs together. "
                      "It is recorded once, on job job-1.", done.stdout)
        last = paid_job.record.current_jobs(self.rows())
        self.assertEqual((last["job-1"]["quoted_credits"], last["job-1"]["quote_covers_jobs"]),
                         (42, 3))
        for other in ids[1:]:
            self.assertNotIn("quoted_credits", last[other])
            self.assertEqual(last[other]["quote_shared_with"], "job-1")
            self.assertIsNone(last[other]["credits"])
        totals = self.summary()
        self.assertEqual((totals["completed"], totals["credits"], totals["credits_quoted"],
                          totals["credits_unknown"]), (3, 0, 42, 2))
        submitted = [row for row in self.rows() if row["status"] == "submitted"]
        self.assertEqual([row.get("quoted_credits") for row in submitted], [42, None, None])

    def test_every_word_for_finished_is_recorded_as_completed(self):
        for word in sorted(paid_job.record.FINISHED_WORDS) + ["Succeeded"]:
            self.ledger.unlink(missing_ok=True)
            done = self.run_quoted(out([{"id": "job-1", "status": word, "credits": 40}]))
            self.assertEqual(done.returncode, 0, word)
            self.assertIn("Job job-1 is complete.", done.stdout)
            last = self.rows()[-1]
            self.assertEqual(last["status"], "completed", word)
            if word.lower() != "completed":
                self.assertEqual(last["reported_status"], word.lower())
            totals = self.summary()
            self.assertEqual((totals["completed"], totals["credits"], totals["credits_quoted"]),
                             (1, 40, 0), word)

    def test_waiting_again_carries_the_quote_and_cannot_undo_a_finished_job(self):
        request = ["--prompt", "x", "--start-image", "a.png", "--duration", "30"]
        self.make_quote(request)
        self.plan({"generate create": out(["job-1"]),
                   "generate wait": {"code": 1, "stderr": "Timeout after 10m"}})
        self.assertEqual(self.run_quote("--accept-changes").returncode, 5)
        rejoin = ("rejoin", "--job-id", "job-1", "--piece", "sample piece", "--model",
                  "sample_video", "--ledger", str(self.ledger))
        self.plan({"generate wait": out({"id": "job-1", "status": "succeeded"})})
        self.assertEqual(self.run_cli(*rejoin).returncode, 0)
        last = self.rows()[-1]
        self.assertEqual((last["status"], last["quoted_credits"], last["credits"]),
                         ("completed", 42, None))
        self.assertEqual(last["adjustments"][0]["key"], "duration")
        self.plan({"generate wait": {"code": 1, "stderr": "connection reset by peer"}})
        self.assertEqual(self.run_cli(*rejoin).returncode, 5)
        self.assertEqual(self.rows()[-1]["status"], "running")
        totals = self.summary()
        self.assertEqual((totals["completed"], totals["credits_quoted"]), (1, 42))
        self.ledger.write_text("damaged\n")
        blocked = self.run_cli(*rejoin)
        self.assertEqual(blocked.returncode, 2)
        self.assertIn("Fix the record first", blocked.stderr)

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

    # --- one approved quote pays for one job

    def marks(self):
        return sorted(self.folder.glob("quote-used-*"))

    def marks_seen_at_submission(self):
        """What lay beside the quote each time the tool was asked to submit a job."""
        seen = [json.loads(line) for line in (self.folder / "folder.log").read_text().splitlines()]
        return [[name for name in names if name.startswith("quote-used-")]
                for call, names in seen if call in (["generate", "create"], ["generate", "workflow"])]

    def assert_refused_as_used(self, done, submissions=1):
        self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
        self.assertIn("This quote has already been used to submit a job", done.stderr)
        self.assertIn("nothing was submitted this time", done.stderr)
        self.assertNotIn("Traceback", done.stderr)
        self.assertEqual(len(self.submitted()), submissions)

    def in_process(self, *argv):
        """Run the script inside this test, so that one of its parts can be made to fail."""
        said, errors = io.StringIO(), io.StringIO()
        with mock.patch.object(paid_job, "CLI", str(self.tool)), \
                mock.patch.object(sys, "argv", ["paid_job.py", *argv]), \
                contextlib.redirect_stdout(said), contextlib.redirect_stderr(errors):
            try:
                code = paid_job.main()
            except KeyboardInterrupt:
                code = "stopped with no message"
        return subprocess.CompletedProcess(argv, code, said.getvalue(), errors.getvalue())

    def test_a_command_stopped_while_waiting_cannot_pay_again_with_the_same_quote(self):
        self.make_quote()
        self.plan({"generate create": out(["job-1"]), "generate wait": {"kill_caller": True}})
        self.assertEqual(self.run_quote().returncode, -signal.SIGKILL)
        self.plan({"generate create": out(["job-2"]),
                   "generate wait": out({"id": "job-2", "status": "completed"})})
        again = self.run_quote()
        self.assert_refused_as_used(again)
        self.assertIn("paid_job.py rejoin --job-id job-1", again.stderr)
        self.assertIn(str(self.ledger), again.stderr)
        self.assertEqual([row["job_id"] for row in self.rows()], ["job-1"])

    def test_a_command_stopped_while_submitting_has_already_marked_the_quote(self):
        self.make_quote()
        self.plan({"generate create": {"kill_caller": True}})
        self.assertEqual(self.run_quote().returncode, -signal.SIGKILL)
        self.plan({"generate create": out(["job-2"]),
                   "generate wait": out({"id": "job-2", "status": "completed"})})
        again = self.run_quote()
        self.assert_refused_as_used(again)
        self.assertIn("higgsfield generate list --json", again.stderr)

    def test_two_runs_at_the_same_moment_submit_one_job(self):
        self.make_quote()
        self.plan({"generate create": out(["job-1"]),
                   "generate wait": out({"id": "job-1", "status": "completed"})})
        command = [sys.executable, str(SCRIPT), "run", "--quote", str(self.quote), "--ledger",
                   str(self.ledger), "--approved-credits", "50"]
        env = {**os.environ, "HIGGSFIELD_BIN": str(self.tool)}
        runs = [subprocess.Popen(command, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                 text=True) for _ in range(6)]
        said = [run.communicate() for run in runs]
        self.assertEqual(sorted(run.returncode for run in runs), [0, 2, 2, 2, 2, 2], said)
        self.assertEqual(len(self.submitted()), 1)

    def test_the_mark_itself_stops_a_run_that_missed_the_first_check(self):
        # Two commands that start together can both pass the first check before either has made
        # the mark. The check is switched off here, so only the way the mark is made is left.
        self.assertEqual(self.run_quoted({"code": 1, "stderr": "Timeout after 10m"}).returncode, 5)
        self.plan({"generate create": out(["job-2"]),
                   "generate wait": out({"id": "job-2", "status": "completed"})})
        with mock.patch.object(paid_job.os.path, "lexists", return_value=False):
            again = self.in_process("run", "--quote", str(self.quote), "--ledger",
                                    str(self.ledger), "--approved-credits", "50")
        self.assert_refused_as_used(again)
        self.assertIn("rejoin --job-id job-1", again.stderr)

    def test_two_quotes_made_at_the_same_moment_are_two_approvals(self):
        self.plan({"model get": out(SCHEMA), "generate cost": out({"credits": 42})})
        hashes = []
        with mock.patch.object(paid_job, "_now", return_value=paid_job._now()):
            for _ in range(2):
                made = self.in_process("quote", "--piece", "sample piece", "--model",
                                       "sample_video", "--job-type", "image_to_video", "--out",
                                       str(self.quote), "--", *REQUEST)
                self.assertEqual(made.returncode, 0, made.stderr)
                hashes.append(json.loads(self.quote.read_text())["quote_sha256"])
        self.assertNotEqual(*hashes)

    def test_a_finished_or_failed_job_has_used_its_quote(self):
        for status, code in (("completed", 0), ("failed", 4)):
            (self.folder / "calls.log").unlink(missing_ok=True)
            done = self.run_quoted(out([{"id": "job-1", "status": status}]))
            self.assertEqual(done.returncode, code, done.stderr)
            self.assert_refused_as_used(self.run_quote())

    def test_a_used_quote_that_is_also_old_points_to_its_job_and_not_to_a_new_quote(self):
        self.assertEqual(self.run_quoted({"code": 1, "stderr": "Timeout after 10m"}).returncode, 5)
        later = paid_job._now() + dt.timedelta(minutes=paid_job.QUOTE_MINUTES + 5)
        with mock.patch.object(paid_job, "_now", return_value=later):
            again = self.in_process("run", "--quote", str(self.quote), "--ledger",
                                    str(self.ledger), "--approved-credits", "50")
        self.assert_refused_as_used(again)
        self.assertIn("rejoin --job-id job-1", again.stderr)
        self.assertNotIn("minutes old", again.stderr)

    def test_a_copy_of_a_used_quote_is_refused_and_a_new_quote_is_not(self):
        finished = {"generate create": out(["job-1"]),
                    "generate wait": out({"id": "job-1", "status": "completed"})}
        self.make_quote()
        self.plan(finished)
        self.assertEqual(self.run_quote().returncode, 0)
        copy = self.folder / "copy.json"
        copy.write_bytes(self.quote.read_bytes())
        self.assert_refused_as_used(self.run_cli(
            "run", "--quote", str(copy), "--ledger", str(self.ledger), "--approved-credits", "50"))
        # The same request, quoted again to the same file, is a new approval.
        self.make_quote()
        self.plan(finished)
        self.assertEqual(self.run_quote().returncode, 0)
        self.assert_refused_as_used(self.run_quote(), submissions=2)

    def test_a_clear_refusal_gives_the_quote_back(self):
        refusals = [{"code": 1, "stderr": "Higgsfield API error (HTTP 402)"},
                    {"code": 1, "stderr": "Session expired."},
                    {"code": 1, "stderr": "Insufficient credits"},
                    {"code": 1, "stdout": json.dumps({"error": "Not enough credits"}, indent=2)}]
        for refusal in refusals:
            for log in ("calls.log", "folder.log"):
                (self.folder / log).unlink(missing_ok=True)
            self.ledger.unlink(missing_ok=True)
            refused = self.run_quoted({}, create=refusal)
            self.assertEqual(refused.returncode, 4, (refusal, refused.stderr))
            self.assertIn("The job was not accepted", refused.stderr)
            self.assertEqual(len(self.marks_seen_at_submission()[0]), 1,
                             "the mark must be there before the job is submitted")
            self.assertEqual(self.marks(), [], refusal)
            self.assertFalse(self.ledger.exists())
            self.plan({"generate create": out(["job-1"]),
                       "generate wait": out({"id": "job-1", "status": "completed"})})
            self.assertEqual(self.run_quote().returncode, 0, refusal)
            self.assert_refused_as_used(self.run_quote(), submissions=2)
            for mark in self.marks():
                mark.unlink()

    def test_a_reply_that_leaves_doubt_keeps_the_mark_and_is_written_down(self):
        page = "Failed to decode response. Body: <html>HTTP 403 content policy</html>"
        cut_short = '{"id": "job-1", "status": "in_progress", "note": "accepts only'
        unclear = [{"code": 1, "stderr": "connection reset by peer"},
                   {"code": 1, "stderr": "Timeout after 10m"},
                   {"code": 1, "stderr": "Higgsfield API error (HTTP 503)"},
                   {"code": 1, "stderr": "Higgsfield API error (HTTP 409)"},
                   {"code": 1, "stderr": "Invalid values: duration=8 (allowed: 5, 10)"},
                   {"code": 1, "stderr": "retrying after a timeout\nInsufficient credits"},
                   {"code": 1, "stderr": f"Created {JOB}\nSession expired."},
                   {"code": 1, "stdout": json.dumps({"jobId": JOB, "error": "Session expired."})},
                   {"code": 1, "stderr": "Job submitted.\nCould not read it back: HTTP 401"},
                   {"code": 1, "stderr": "Job was accepted, then moderated. Credits refunded."},
                   {"code": 1, "stderr": "Session expired. Signing in again...", "killed": True},
                   {"code": 1, "stdout": "<html>HTTP 403</html>"},
                   {"code": 1, "stderr": page},
                   {"code": 1, "stderr": 'Job ended with status "failed"'},
                   {"code": 1, "stdout": cut_short},
                   {"code": 1, "stdout": json.dumps({"data": {"id": "job-1"}}),
                    "stderr": "Insufficient credits"},
                   {"code": 0, "stdout": "not a job, HTTP 403"},
                   {"code": 0, "stdout": json.dumps({"error": "content policy"})},
                   {"code": 0},
                   {"code": 0, "stdout_hex": "ff80fe"},
                   {"code": 127, "stderr": "env: node: No such file or directory"}]
        for step in unclear:
            (self.folder / "calls.log").unlink(missing_ok=True)
            self.ledger.unlink(missing_ok=True)
            done = self.run_quoted({}, create=step)
            self.assertEqual(done.returncode, 5, (step, done.stdout + done.stderr))
            self.assertNotIn("Traceback", done.stderr)
            self.assertIn("Do not submit it again", done.stderr)
            row, = self.rows()
            self.assertEqual((row["event"], row["piece"], row["model"], row["quoted_credits"]),
                             ("unread_reply", "sample piece", "sample_video", 42), step)
            self.assertEqual(row["exit_code"], -signal.SIGKILL if step.get("killed")
                             else step["code"])
            self.assertNotIn("job_id", row)
            if step.get("stderr"):
                self.assertIn(step["stderr"].splitlines()[0], row["reply"])
            self.assert_refused_as_used(self.run_quote())
            self.assertEqual((self.summary()["generations"], self.summary()["credits_unknown"]),
                             (0, 0))

    def test_only_a_whole_reply_that_says_a_known_refusal_is_a_refusal(self):
        def refused(text, code=1, prompt="a quiet street"):
            as_error = paid_job.refusal(code, "", text, ["--prompt", prompt])
            as_output = paid_job.refusal(code, text, "", ["--prompt", prompt])
            self.assertEqual(as_error, as_output, text)
            return as_error is not None

        known = ["Session expired.", "Error: Not authenticated.", "not signed in",
                 "not logged in", "Unauthorized", "Not enough credits", "Out of credits!",
                 "Insufficient credits", "Payment required",
                 '{"error": {"code": 402, "message": "Not enough credits"}}',
                 '{"detail": "Not authenticated"}', '{"status": 401}']
        known += [f"Higgsfield API error (HTTP {status})"
                  for status in (400, 401, 402, 403, 404, 422, 429)]
        for text in known:
            self.assertTrue(refused(text), text)
            for code in (0, -9, -15, 128, 137):
                self.assertFalse(refused(text, code), (code, text))
            self.assertTrue(refused(text, 127), text)
            # The same refusal with anything else beside it may follow an accepted job.
            for more in (JOB, f"id {JOB}", "job 8812", "jobId=8812", "job_id: a1b2", "gen-77f0",
                         "On its way", "Signing in again...", "Try later"):
                self.assertFalse(refused(f"{more} {text}"), (more, text))
                self.assertFalse(refused(f"{text} {more}"), (more, text))
                self.assertFalse(refused(f"{more}\n{text}"), (more, text))
        for word in ("submitted", "accepted", "created", "queued", "started", "running",
                     "processing", "pending", "moderated", "cancelled", "canceled", "completed",
                     "finished", "failed", "refunded", "charged", "timeout", "timed out",
                     "retrying", "connection reset"):
            self.assertFalse(refused(f"{word}. Session expired."), word)
            self.assertFalse(refused(f"Not enough credits: {word}"), word)
        for status in (200, 202, 405, 408, 409, 425, 499, 500, 502, 503, 504):
            self.assertFalse(refused(f"Higgsfield API error (HTTP {status})"), status)
        for unclear in ("", "Error", "Higgsfield API error", "HTTP 4020", "HTTP 40",
                        "<html>HTTP 403</html>", '{"error": "Not enough credits"',
                        '["Not enough credits"]', '"Not enough credits"', "Session\nexpired.",
                        "Session expired.\nSession expired.",
                        '{"error": "Not enough credits"}\n{"error": "Not enough credits"}',
                        '{"error": "Session expired.", "id": 7}',
                        '{"error": "Session expired.", "task": "a1"}',
                        '{"id": 7, "error": "Session expired."}'):
            self.assertFalse(refused(unclear), unclear)
        self.assertEqual(paid_job.refusal(1, '{\n  "error": "Not enough credits"\n}', "", []),
                         "error: Not enough credits")

    def test_a_refusal_word_from_the_request_itself_is_not_a_refusal(self):
        for prompt, said in (("a sign that says payment required",
                              "server busy: a sign that says payment required"),
                             ("Payment required", "Error: Payment required")):
            self.make_quote(["--prompt", prompt, "--start-image", "a.png"])
            (self.folder / "calls.log").unlink()
            self.plan({"generate create": {"code": 1, "stderr": said}})
            self.assertEqual(self.run_quote().returncode, 5, said)
            self.assert_refused_as_used(self.run_quote())

    def test_a_reply_too_deep_or_too_long_to_read_as_json_is_a_lost_reply(self):
        for text in ("[" * 100_000, '{"note": ' + "9" * 5_000 + "}"):
            for code in (0, 1):
                (self.folder / "calls.log").unlink(missing_ok=True)
                self.ledger.unlink(missing_ok=True)
                done = self.run_quoted({}, create={"code": code, "stdout": text})
                self.assertEqual(done.returncode, 5, done.stderr[-300:])
                self.assertNotIn("Traceback", done.stderr)
                self.assertEqual(self.rows()[-1]["exit_code"], code, "the reply was read")
                self.assert_refused_as_used(self.run_quote())

    def test_a_reply_that_is_not_proper_text_is_still_read(self):
        words = f"connection lost at the caf\u00e9 after {JOB}"
        # The same bytes have to be read on a computer that is not set to UTF-8.
        with mock.patch.dict(os.environ, {"LC_ALL": "C", "PYTHONUTF8": "0",
                                          "PYTHONCOERCECLOCALE": "0"}):
            done = self.run_quoted({}, create={"stdout_hex": "ff80fe20" + words.encode().hex()})
        self.assertEqual(done.returncode, 5, done.stderr)
        self.assertIn(words, self.rows()[-1]["reply"])

    def test_a_submission_interrupted_by_hand_is_a_lost_reply(self):
        self.make_quote()
        with mock.patch.object(paid_job, "call", side_effect=KeyboardInterrupt):
            stopped = self.in_process("run", "--quote", str(self.quote), "--ledger",
                                      str(self.ledger), "--approved-credits", "50")
        self.assertEqual(stopped.returncode, 5)
        self.assertIn("Do not submit it again", stopped.stderr)
        self.assertEqual([row["event"] for row in self.rows()], ["unread_reply"])
        self.assert_refused_as_used(self.run_quote(), submissions=0)

    def test_an_unread_reply_is_kept_without_its_secrets_or_the_prompt(self):
        # Made-up values, put together here so that no file holds anything secret-shaped.
        job = "0c3a5c1e-1111-4222-8333-944455556666"
        made_up = ["sk-" + "a1B2" * 6, "eyJ" + "ab1" * 5 + ".eyJ" + "cd2" * 5 + ".ef3" * 2,
                   "9f8e7d6c" * 5, "hunter" + "22x", "c00kie" + "value", "s1g" + "nature99",
                   "AKIA" + "Q7" * 8, "us3r:pa55" + "word", "key-id-1:" + "k3y" * 9,
                   "Qw" * 16, "un" + "finished-7"]
        prompt = 'a "quiet" caf\u00e9 at night'
        reply = "\n".join([
            "Authorization: Key " + made_up[8], "Set-Cookie: sid=" + made_up[4] + "; Path=/",
            "token " + made_up[1], made_up[6], made_up[9],
            "-----BEGIN PRIVATE KEY-----\n" + made_up[2] + "\n-----END PRIVATE KEY-----",
            "https://" + made_up[7] + "@example.test/a?X-Signature=" + made_up[5] + "&n=1",
            json.dumps({"job": job, "api_key": made_up[0], "params": {"prompt": prompt},
                        "client_secret": made_up[2], "nested": json.dumps({"password": made_up[3]})}),
            "a line\u2028and\u0085another", '"access_token": "' + made_up[10]])
        self.make_quote(["--prompt", prompt, "--start-image", "a.png"])
        self.plan({"generate create": {"code": 1, "stdout": reply,
                                       "stderr": "unexpected end of reply, bearer " + made_up[0]}})
        done = self.run_quote()
        self.assertEqual(done.returncode, 5, done.stderr)
        row, = paid_job.record.read_ledger(self.ledger)
        self.assertEqual(row["event"], "unread_reply")
        self.assertIn("unexpected end of reply", row["reply"])
        self.assertIn(job, row["reply"], "the job id is what finds the job again")
        for text in (self.ledger.read_text(), done.stdout, done.stderr,
                     "".join(mark.read_text() for mark in self.marks())):
            for secret in made_up:
                self.assertNotIn(secret, text)
            self.assertNotIn("quiet", text)

    def test_each_kind_of_secret_is_taken_out_when_it_stands_alone(self):
        # Every value here is short and plain, so only the rule for its own kind can find it.
        short = "q7" + "w8e9r1"
        for before, value, after in [
                ("-----BEGIN PRIVATE KEY-----\n", "made up\nlines", "\n-----END PRIVATE KEY-----"),
                ("-----BEGIN RSA PRIVATE KEY-----\n", "cut short", ""),
                ("sent bearer ", short * 2, " to it"), ("sent token ", short * 2, " to it"),
                ("see https://example.test/a?part=", short, " for more"),
                ("see https://example.test/a#", short, " for more"),
                ("hf_key=", short, " was used"), ('{"key": "', short, '"}'),
                ("auth: ", short, " was used"), ("Cookies sid=", short, "; Path=/"),
                ("x-auth: ", short, " was used"),
                ("Authorization: Digest made=up, part=", short, ""),
                ("Set-Cookie: theme=", short, ""),
                *((f"{name}=", short, " was used") for name in (
                    "access_token", "client_secret", "password", "passwd", "passphrase", "pwd",
                    "apiKey", "accesskey", "credential", "signature", "sessionId", "jwt"))]:
            said = paid_job.plain_reply("", f"lost {before}{value}{after}", REQUEST)
            self.assertNotIn(value.split()[0], said, before)
            self.assertIn("lost", said)
            self.assertIn(paid_job.REMOVED, said, before)
        kept = "the author chose an inside keyframe: 3 of 8, monkey: yes"
        self.assertEqual(paid_job.plain_reply("", kept, REQUEST), kept)

    def test_the_prompt_is_taken_out_however_the_reply_prints_it(self):
        for prompt, printed in [
                ("Tom & Ada at tea", ["Tom & Ada at tea", "Tom \\u0026 Ada at tea",
                                      "Tom   &\n  Ada at tea"]),
                ("a <b> sign", ["a \\u003cb\\u003e sign", "a \\u003Cb\\u003E sign"]),
                ('a "quiet"\ncaf\u00e9', ['a "quiet" caf\u00e9', 'a \\"quiet\\"\\ncaf\\u00e9',
                                         'above\\na \\"quiet\\"\\ncaf\u00e9']),
                ("back\\slash \U0001f600", ["back\\\\slash \\ud83d\\ude00",
                                           "back\\slash \U0001f600"]),
                ('say "hi" & go', ['say \\\\\\"hi\\\\\\" & go', 'say \\\\\\"hi\\\\\\" \\\\u0026 go']),
                ("a quiet street\n\nat night", ["at night", "a quiet street"])]:
            for text in printed:
                said = paid_job.plain_reply("", f"lost: {text}", ["--prompt", prompt])
                self.assertIn(said, ("lost: [prompt]", "lost: above\\n[prompt]"), (prompt, text))
        self.assertEqual(paid_job.plain_reply("", "a cat scatters", ["--prompt", "cat"]),
                         "a [prompt] scatters")

    def test_the_note_from_waiting_holds_no_secret_and_no_prompt(self):
        secret, prompt = "9f8e7d6c" * 5, "a surprise party\nfor Ada"
        for said in (f"connection reset, token={secret}",
                     f"connection reset, params: prompt: {prompt}",
                     "connection reset, params: prompt: a surprise party for Ada",
                     # A random key that crosses the place where the note is cut.
                     "connection reset " + "so " * 90 + secret + " so" * 90):
            self.make_quote(["--prompt", prompt, "--start-image", "a.png"])
            self.plan({"generate create": out(["job-1"]),
                       "generate wait": {"code": 1, "stderr": said}})
            done = self.run_quote()
            self.assertEqual(done.returncode, 5, done.stderr)
            note = self.rows()[-1]["note"]
            self.assertLessEqual(len(note), 300)
            for text in (self.ledger.read_text(), done.stdout, done.stderr):
                self.assertNotIn(secret[:8], text)
                self.assertNotIn("surprise", text)
                self.assertNotIn("Ada", text)
        self.assertIn("connection reset", note)

    def test_waiting_again_does_not_know_the_prompt_so_it_keeps_only_the_failure_words(self):
        prompt = "a surprise party for Ada"
        for said, note in ((f"connection reset, params: prompt: {prompt}", None),
                           (f"params: prompt: {prompt}, " + "x " * 200 + "(HTTP 403)",
                            "HTTP 403")):
            self.ledger.unlink(missing_ok=True)
            self.plan({"generate wait": {"code": 1, "stderr": said}})
            self.run_cli("rejoin", "--job-id", "job-1", "--piece", "sample piece", "--model",
                         "sample_video", "--ledger", str(self.ledger))
            self.assertEqual(self.rows()[-1].get("note"), note)
            self.assertNotIn("surprise", self.ledger.read_text())

    def test_the_printed_command_runs_when_a_name_or_a_path_holds_a_space(self):
        folder = self.folder / "my work; it's here"
        folder.mkdir()
        self.quote, self.ledger = folder / "quote.json", folder / "s.jsonl"
        self.plan({"model get": out(SCHEMA), "generate cost": out({"credits": 42})})
        piece = 'the "big" $HOME piece'
        self.run_cli("quote", "--piece", piece, "--model", "sample_video", "--job-type",
                     "image_to_video", "--out", str(self.quote), "--", *REQUEST)
        self.plan({"generate create": out(["job-1"]),
                   "generate wait": {"code": 1, "stderr": "Timeout after 10m"}})
        waiting, refused = self.run_quote(), self.run_quote()
        self.assertEqual((waiting.returncode, refused.returncode), (5, 2), refused.stderr)
        self.plan({"generate wait": out({"id": "job-1", "status": "completed"})})
        for said in (waiting.stdout, refused.stderr):
            command, = [part for part in said.split("`") if part.startswith("paid_job.py rejoin")]
            script, *arguments = shlex.split(command)
            done = self.run_cli(*arguments)
            self.assertEqual(done.returncode, 0, (command, done.stderr))
            self.assertEqual((self.rows()[-1]["piece"], self.rows()[-1]["status"]),
                             (piece, "completed"))
        self.assertEqual(len(list(folder.iterdir())), 3, "the quote, its mark and one record")

    def test_a_used_quote_with_no_known_job_points_to_the_kept_reply(self):
        create = {"code": 1, "stdout": json.dumps({"data": {"id": JOB}}),
                  "stderr": "Timeout after 10m"}
        self.assertEqual(self.run_quoted({}, create=create).returncode, 5)
        self.assertIn(JOB, self.rows()[-1]["reply"])
        again = self.run_quote()
        self.assert_refused_as_used(again)
        self.assertIn("unread_reply", again.stderr)
        self.assertIn(str(self.ledger), again.stderr)
        self.assertIn("higgsfield generate list --json", again.stderr)
        self.assertNotIn("No job id was kept", again.stderr)
        # A mark that was only half written still refuses, in a plain sentence.
        self.marks()[0].write_text("")
        empty = self.run_quote()
        self.assert_refused_as_used(empty)
        self.assertIn("higgsfield generate list --json", empty.stderr)
        self.assertNotIn("None", empty.stderr)

    def test_a_quote_reached_through_a_link_is_the_same_quote(self):
        self.assertEqual(self.run_quoted({"code": 1, "stderr": "Timeout after 10m"}).returncode, 5)
        elsewhere = self.folder / "elsewhere"
        elsewhere.mkdir()
        self.quote = elsewhere / "quote.json"
        self.quote.symlink_to(self.folder / "quote.json")
        self.assert_refused_as_used(self.run_quote())

    def test_a_tool_that_cannot_start_is_a_lost_reply(self):
        self.make_quote()
        self.tool.write_text("a damaged file, which is not a program\n")
        done = self.run_quote()
        self.assertEqual(done.returncode, 5, done.stderr)
        self.assertNotIn("Traceback", done.stderr)
        self.assertEqual([row["event"] for row in self.rows()], ["unread_reply"])

    def test_every_setting_that_holds_a_prompt_is_taken_out(self):
        said = paid_job.plain_reply("", "lost: a quiet street without red umbrellas",
                                    ["--prompt", "a quiet street",
                                     "--negative-prompt", "red umbrellas"])
        self.assertEqual(said, "lost: [prompt] without [prompt]")

    def test_a_job_id_in_capital_letters_is_kept(self):
        self.assertIn(JOB.upper(), paid_job.plain_reply("", f"lost {JOB.upper()}", REQUEST))

    def test_a_damaged_mark_still_refuses(self):
        self.assertEqual(self.run_quoted({"code": 1, "stderr": "Timeout after 10m"}).returncode, 5)
        mark, = self.marks()
        mark.write_bytes(b"\xff\xfe\n[1]\n" + mark.read_bytes())
        refused = self.run_quote()
        self.assert_refused_as_used(refused)
        self.assertIn("rejoin --job-id job-1", refused.stderr)

    def test_the_mark_holds_the_full_path_of_the_record(self):
        self.make_quote()
        self.plan({"generate create": {"code": 1, "stderr": "connection reset by peer"}})
        with contextlib.chdir(self.folder):
            done = self.in_process("run", "--quote", "quote.json", "--ledger", self.ledger.name,
                                   "--approved-credits", "50")
        self.assertEqual(done.returncode, 5, done.stderr)
        mark, = self.marks()
        self.assertEqual(os.path.realpath(json.loads(mark.read_text().splitlines()[0])["ledger"]),
                         os.path.realpath(self.ledger))

    def test_an_empty_reply_and_a_very_long_one_are_both_recorded(self):
        self.assertEqual(self.run_quoted({}, create={"code": 1}).returncode, 5)
        self.assertEqual(self.rows()[-1]["reply"], "no reply")
        self.assertEqual(len(paid_job.plain_reply("", "lost it " * 1000, REQUEST)), 2000)

    def test_a_line_that_cannot_be_written_as_text_is_printed(self):
        said = io.StringIO()
        with contextlib.redirect_stderr(said):
            kept = paid_job._keep(self.ledger, [{"event": "unread_reply", "piece": "caf\udcc3"}])
        self.assertFalse(kept)
        self.assertIn("could not be written", said.getvalue())

    def test_an_unread_reply_that_cannot_be_recorded_is_printed(self):
        done = self.run_quoted({}, create={"code": 1, "stderr": "connection reset by peer",
                                           "write": {str(self.ledger): "damaged\n"}})
        self.assertEqual(done.returncode, 5, done.stderr)
        self.assertIn("The job may have been accepted.", done.stderr.split("WARNING:")[1]
                      .splitlines()[0])
        self.assertNotIn("The job is not lost.", done.stderr)
        self.assertNotIn("The reply is kept in", done.stderr)
        kept, = [json.loads(line) for line in done.stderr.splitlines() if line.startswith("{")]
        self.assertEqual((kept["event"], kept["reply"]),
                         ("unread_reply", "connection reset by peer"))

    def open_that_fails_for_the_mark(self, modes):
        real_open = Path.open

        def opened(path, mode="r", *args, **kwargs):
            if path.name.startswith("quote-used-") and mode in modes:
                raise OSError("no space left")
            return real_open(path, mode, *args, **kwargs)
        return mock.patch.object(paid_job.Path, "open", opened)

    def test_a_long_reason_for_no_quote_is_cut_short(self):
        done = self.make_quote(cost={"code": 1, "stderr": "unavailable " * 100})
        self.assertEqual(done.returncode, 3)
        self.assertLess(len(done.stdout), 700)

    def test_a_job_is_followed_when_its_id_cannot_be_added_to_the_mark(self):
        self.make_quote()
        self.plan({"generate create": out(["job-1"]),
                   "generate wait": out({"id": "job-1", "status": "completed"})})
        with self.open_that_fails_for_the_mark("a"):
            done = self.in_process("run", "--quote", str(self.quote), "--ledger",
                                   str(self.ledger), "--approved-credits", "50")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.rows()[-1]["status"], "completed")
        self.assert_refused_as_used(self.run_quote())

    def test_git_ignores_the_mark(self):
        ignored = SCRIPTS.parents[1] / ".gitignore"
        if not ignored.is_file():
            self.skipTest("this skill was installed without the repository around it")
        mark = paid_job._mark_path(str(self.quote), {"quote_sha256": "0" * 64}).name
        self.assertTrue(any(fnmatch(mark, line) for line in ignored.read_text().split()), mark)

    def test_nothing_is_submitted_when_the_mark_cannot_be_written(self):
        self.make_quote()
        self.plan({"generate create": out(["job-1"])})
        for part, broken in (("open", self.open_that_fails_for_the_mark("xwa")),
                             ("write", mock.patch.object(paid_job.os, "fsync",
                                                         side_effect=OSError("no space left")))):
            with broken:
                refused = self.in_process("run", "--quote", str(self.quote), "--ledger",
                                          str(self.ledger), "--approved-credits", "50")
            self.assertEqual(refused.returncode, 2, (part, refused.stderr))
            self.assertIn("Nothing was submitted.", refused.stderr)
            self.assertEqual(self.marks(), [], part)
        self.assertEqual(self.submitted(), [])

    def test_a_missing_tool_is_reported_before_the_quote_is_marked(self):
        self.make_quote()
        self.tool.unlink()
        done = self.run_quote()
        self.assertEqual(done.returncode, 2, done.stderr)
        self.assertIn("not installed", done.stderr)
        self.assertIn("Nothing was submitted.", done.stderr)
        self.assertEqual(self.marks(), [])

    def test_a_mark_that_cannot_be_removed_is_said(self):
        self.make_quote()
        self.plan({"generate create": {"code": 1, "stderr": "Session expired."}})
        with mock.patch.object(paid_job.Path, "unlink", side_effect=OSError("busy")):
            refused = self.in_process("run", "--quote", str(self.quote), "--ledger",
                                      str(self.ledger), "--approved-credits", "50")
        self.assertEqual(refused.returncode, 4)
        self.assertIn("Quote the job again", refused.stderr)
        self.assert_refused_as_used(self.run_quote())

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
