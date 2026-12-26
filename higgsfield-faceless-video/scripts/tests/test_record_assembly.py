#!/usr/bin/env python3
"""Check the helper that writes the generation record beside an assembly receipt.

Made-up job files only. No FFmpeg, no account and no paid call.
"""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1]
HELPER = SCRIPTS / "record_assembly.sh"


def helper(*args):
    return subprocess.run(["bash", str(HELPER), *map(str, args)], capture_output=True, text=True)


def lines(path):
    return [json.loads(line) for line in Path(path).read_text().splitlines()]


def main():
    with tempfile.TemporaryDirectory(prefix="record-assembly-") as temp:
        folder = Path(temp)
        out = folder / "final.mp4"
        ledger = Path(str(out) + ".generations.jsonl")

        quiet = helper(out, "", "", "")
        assert quiet.returncode == 0 and "no generation record was written" in quiet.stderr
        assert not ledger.exists()

        jobs = folder / "jobs.json"
        jobs.write_text(json.dumps({"results": [
            {"id": "clip-1", "job_set_type": "sample_video", "status": "completed", "credits": 30},
            {"id": "voice-1", "status": "completed"}]}))
        done = helper(out, "", jobs, "")
        assert done.returncode == 0, done.stderr
        assert f"GENERATION-RECORD: {ledger}" in done.stderr
        rows = lines(ledger)
        assert [row["job_id"] for row in rows] == ["clip-1", "voice-1"]
        assert rows[0]["piece"] == "final", "the piece defaults to the output file's name"
        assert (rows[0]["model"], rows[0]["credits"]) == ("sample_video", 30)
        assert rows[1]["model"] == "not recorded" and rows[1]["credits"] is None
        again = helper(out, "", jobs, "")
        assert again.returncode == 0 and len(lines(ledger)) == 2, "a rerun adds nothing"

        story = folder / "story.mp4"
        story_ledger = Path(str(story) + ".generations.jsonl")
        timeline = folder / "bound.json"
        timeline.write_text(json.dumps({"frames": [
            {"n": n, "output_slot": f"frame-{n:03d}", "frame_job_id": f"frame-job-{n}",
             "frame_url": f"https://example.test/{n}.png"} for n in (1, 2)]}))
        results = folder / "results.json"
        results.write_text(json.dumps({"results": [
            {"id": f"frame-job-{n}", "job_set_type": "sample_image", "status": "completed",
             "output_slot": f"frame-{n:03d}"} for n in (1, 2)]}))
        done = helper(story, "sample story", results, timeline)
        assert done.returncode == 0, done.stderr
        rows = lines(story_ledger)
        assert {row["job_id"] for row in rows} == {"frame-job-1", "frame-job-2"}
        assert all(row["piece"] == "sample story" and row["model"] == "sample_image" for row in rows)
        assert rows[-1]["kind"] == "image" and rows[-1]["slot"] == "frame-002"

        alone = folder / "alone.mp4"
        done = helper(alone, "sample story", "", timeline)
        assert done.returncode == 0, done.stderr
        assert [row["model"] for row in lines(str(alone) + ".generations.jsonl")] == [
            "not recorded", "not recorded"]

        merged = folder / "merged.mp4"
        done = helper(merged, "ignored", story_ledger, "")
        assert done.returncode == 0, done.stderr
        assert len(lines(str(merged) + ".generations.jsonl")) == len(rows)

        broken = folder / "broken.json"
        broken.write_text("{}")
        failed = helper(folder / "broken.mp4", "p", broken, "")
        assert failed.returncode == 1
        assert "No job was found" in failed.stderr and "is incomplete" in failed.stderr

        assert helper().returncode == 2
    print("generation record: job files, timelines, merges and failures passed")


if __name__ == "__main__":
    sys.exit(main())
