#!/usr/bin/env python3
"""Check that the assembly scripts write the generation record beside their receipt.

Local fixtures made with FFmpeg and made-up job files; no account and no paid call.
"""
import json
import shutil
import subprocess
import tempfile
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1]


def run(*args, check=True):
    return subprocess.run([str(a) for a in args], check=check, capture_output=True, text=True)


def lines(path):
    return [json.loads(line) for line in Path(path).read_text().splitlines()]


def main():
    for tool in ("ffmpeg", "ffprobe", "bash"):
        if not shutil.which(tool):
            raise RuntimeError(f"missing {tool}")
    with tempfile.TemporaryDirectory(prefix="record-wiring-") as temp:
        folder = Path(temp)
        run("ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
            "testsrc2=size=320x180:rate=24:duration=10", "-c:v", "libx264",
            "-pix_fmt", "yuv420p", folder / "clip01.mp4")
        run("ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
            "sine=frequency=220:duration=8.8", "-ar", "24000", folder / "voice01.wav")
        jobs = folder / "jobs.json"
        jobs.write_text(json.dumps([
            {"id": "clip-job", "job_set_type": "sample_video", "status": "completed",
             "credits": 30, "result_url": "https://example.test/clip.mp4"},
            {"id": "voice-job", "job_set_type": "sample_audio", "status": "completed"}]))
        blocks = SCRIPTS / "assemble_blocks.sh"
        pair = (folder / "clip01.mp4", folder / "voice01.wav")

        out = folder / "final.mp4"
        done = run("bash", blocks, "--out", out, "--piece", "sample piece", "--jobs", jobs, *pair)
        ledger = Path(str(out) + ".generations.jsonl")
        assert Path(str(out) + ".assembly.json").exists()
        assert f"GENERATION-RECORD: {ledger}" in done.stderr
        rows = lines(ledger)
        assert [(r["piece"], r["job_id"], r["model"]) for r in rows] == [
            ("sample piece", "clip-job", "sample_video"),
            ("sample piece", "voice-job", "sample_audio")]
        assert rows[0]["credits"] == 30 and rows[0]["recorded_at"].endswith("Z")

        plain = folder / "plain.mp4"
        done = run("bash", blocks, "--out", plain, *pair)
        assert plain.exists() and "no generation record was written" in done.stderr
        assert not Path(str(plain) + ".generations.jsonl").exists()

        missing = run("bash", blocks, "--out", folder / "never.mp4", "--jobs",
                      folder / "absent.json", *pair, check=False)
        assert missing.returncode == 2 and "--jobs file not found" in missing.stderr
        assert not (folder / "never.mp4").exists(), "a bad --jobs path stops before any work"

        unreadable = folder / "unreadable.json"
        unreadable.write_text("{}")
        kept = folder / "kept.mp4"
        done = run("bash", blocks, "--out", kept, "--jobs", unreadable, *pair)
        assert kept.exists() and "is incomplete" in done.stderr, "a finished video is never lost"

        frames = folder / "frames"
        frames.mkdir()
        colours = ["red", "green", "blue", "yellow"]
        for number, colour in enumerate(colours, start=1):
            run("ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
                f"color=c={colour}:size=320x180", "-frames:v", "1",
                frames / f"frame{number:03d}.png")
        run("ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
            "sine=frequency=330:duration=4", "-ar", "24000", folder / "narration.wav")
        timeline = {"manifest_version": 2, "frames": []}
        for number in range(1, 5):
            frame = {"n": number, "beat_n": number, "start": number - 1.0, "end": float(number),
                     "duration": 1.0, "output_slot": f"frame-{number:03d}",
                     "frame_job_id": f"frame-job-{number}",
                     "frame_url": f"https://example.test/frame{number}.png"}
            timeline["frames"].append(frame)
        bound = folder / "bound.json"
        bound.write_text(json.dumps(timeline))
        story = folder / "story.mp4"
        done = run("bash", SCRIPTS / "assemble_slides.sh", "--audio", folder / "narration.wav",
                   "--timeline", bound, "--frames-dir", frames, "--blocks", 4,
                   "--piece", "sample story", "--out", story)
        rows = lines(str(story) + ".generations.jsonl")
        assert [r["job_id"] for r in rows] == [f"frame-job-{n}" for n in range(1, 5)], done.stderr
        assert all(r["piece"] == "sample story" and r["kind"] == "image" for r in rows)
        assert Path(str(story) + ".assembly.json").exists()
    print("generation record: written beside the receipt by blocks and picture-story assembly")


if __name__ == "__main__":
    main()
