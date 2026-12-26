#!/usr/bin/env python3
"""Laying layers over a video, start to finish, on synthetic clips.

Needs FFmpeg. A stand-in takes the place of the HyperFrames tool, so no browser and no internet are used.
"""
import json
import tempfile
import unittest
from pathlib import Path

import helpers
import ml_overlay

# Every name and figure below is example data, made up for these tests.
PLAN = {
    "piece": "example-piece",
    "layers": [
        {"id": "name", "kind": "lower_third", "at": 1.0, "duration": 2.0, "name": "Example Name", "role": "Example role"},
        {"id": "figure", "kind": "stat", "at": 3.5, "duration": 1.5, "value": 42, "label": "Example figure", "example_data": True},
        {"id": "join", "kind": "transition", "at": 5.0, "duration": 0.5},
    ],
}


@unittest.skipUnless(helpers.have_ffmpeg(), "FFmpeg is not on this machine")
class Overlay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(prefix="motion-layer-overlay-")
        cls.root = Path(cls.temp.name)
        cls.base = helpers.make_base(cls.root / "base.mp4", seconds=6)
        cls.plan = cls.root / "plan.json"
        cls.plan.write_text(json.dumps(PLAN))
        cls.stub = helpers.make_stub(cls.root / "hf")
        cls.browser = helpers.fake_browser(cls.root)
        cls.out = cls.root / "layered.mp4"
        cls.result = helpers.cli("run", "--plan", cls.plan, "--video", cls.base, "--out", cls.out, "--stills",
                                 "--hyperframes", cls.stub, "--browser", cls.browser, env=helpers.clean_env())
        cls.work = cls.root / "layered.layers-work"

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def test_each_layer_sits_on_its_exact_frames(self):
        before, after = helpers.frame_hashes(self.base), helpers.frame_hashes(self.out)
        self.assertEqual(len(before), len(after))
        self.assertEqual(len(after), 144)
        changed = self.changed_frames()
        # The stand-in layer is clear on its first and last frame and solid between them, so each layer must change
        # exactly the frames after its first and before its last, and no frame outside them.
        expected = set(range(24 + 1, 72 - 1)) | set(range(84 + 1, 120 - 1)) | set(range(120 + 1, 132 - 1))
        self.assertEqual(changed, expected)

    def test_placement_is_exact_at_a_frame_rate_that_is_not_a_whole_number(self):
        for rate in ("30000/1001", "24000/1001", "25", "60"):
            folder = Path(tempfile.mkdtemp(dir=self.root))
            base = helpers.make_base(folder / "base.mp4", seconds=5, fps=rate)
            plan = folder / "plan.json"
            plan.write_text(json.dumps({"layers": [
                {"id": "a", "kind": "title", "at": 0.0, "duration": 1.0, "text": "Example title"},
                {"id": "b", "kind": "title", "at": 1.7, "duration": 1.3, "text": "Example title"},
                {"id": "c", "kind": "transition", "at": 3.9, "duration": 0.4}]}))
            helpers.cli("run", "--plan", plan, "--video", base, "--out", folder / "out.mp4", "--hyperframes",
                        helpers.make_stub(folder / "hf"), "--browser", self.browser)
            manifest = json.loads((folder / "out.layers-work" / "build.json").read_text())
            expected = set()
            for layer in manifest["layers"]:
                expected |= set(range(layer["start_frame"] + 1, layer["start_frame"] + layer["frames"] - 1))
            self.assertEqual(self.changed_frames(base, folder / "out.mp4"), expected, rate)
            self.assertEqual(len(helpers.frame_hashes(base)), len(helpers.frame_hashes(folder / "out.mp4")), rate)

    def changed_frames(self, base=None, out=None):
        """The frames whose picture differs from the original by more than encoding noise."""
        out = helpers.run("ffmpeg", "-v", "error", "-i", base or self.base, "-i", out or self.out, "-filter_complex",
                          "[0:v][1:v]psnr=stats_file=-", "-f", "null", "-").stdout
        changed = set()
        for line in out.splitlines():
            fields = dict(part.split(":", 1) for part in line.split() if ":" in part)
            if fields.get("psnr_avg") != "inf" and float(fields["psnr_avg"]) < 30:
                changed.add(int(fields["n"]) - 1)
        return changed

    def test_the_sound_is_copied_untouched_and_the_length_is_kept(self):
        self.assertEqual(helpers.audio_hash(self.base), helpers.audio_hash(self.out))
        base, made = ml_overlay.probe(self.base), ml_overlay.probe(self.out)
        self.assertEqual((made["frames"], made["width"], made["height"], made["fps"]),
                         (base["frames"], base["width"], base["height"], base["fps"]))
        self.assertAlmostEqual(made["duration"], base["duration"], delta=0.05)
        self.assertEqual(made["pix_fmt"], "yuv420p")

    def test_the_receipt_lists_every_word_drawn(self):
        receipt = json.loads(Path(str(self.out) + ".layers.json").read_text())
        self.assertEqual(receipt["piece"], "example-piece")
        self.assertEqual(receipt["hyperframes"], "0.10.75")
        self.assertEqual(receipt["audio"], "copied unchanged")
        self.assertEqual(receipt["base_sha256"], ml_overlay.sha256(self.base))
        self.assertEqual(receipt["out_sha256"], ml_overlay.sha256(self.out))
        self.assertEqual([l["id"] for l in receipt["layers"]], ["name", "figure", "join"])
        self.assertEqual(receipt["layers"][0]["texts"], ["Example Name", "Example role"])
        self.assertEqual(receipt["layers"][1]["texts"], ["42", "Example figure", "EXAMPLE DATA"])
        self.assertEqual((receipt["contains_example_data"], receipt["example_data_layers"]), (True, ["figure"]))
        self.assertIn("holds example data in: figure", self.result.stderr)
        self.assertIn("shows: Example Name", self.result.stderr)
        for layer in receipt["layers"]:
            self.assertEqual(layer["file_sha256"], ml_overlay.sha256(self.work / "rendered" / layer["file"]))

    def test_a_still_shows_each_layer_over_the_video(self):
        for name in ("name", "figure", "join"):
            # The stand-in layer is a red box 120 by 60. Count the red it left in the still.
            out = helpers.run("ffmpeg", "-v", "error", "-i", self.work / "stills" / f"{name}.png", "-vf",
                              "crop=120:60:20:20,format=rgb24", "-f", "rawvideo", "-", text=False).stdout
            red = sum(1 for i in range(0, len(out), 3) if out[i] > 200 and out[i + 1] < 60 and out[i + 2] < 60)
            self.assertGreater(red, 120 * 60 * 0.95, name)

    def test_the_input_is_never_written_over(self):
        again = helpers.cli("overlay", "--work", self.work, "--video", self.base, "--out", self.out, check=False)
        self.assertEqual(again.returncode, 2)
        self.assertIn("already exists", again.stderr)
        same = helpers.cli("overlay", "--work", self.work, "--video", self.base, "--out", self.base, "--force", check=False)
        self.assertEqual(same.returncode, 2)
        self.assertIn("never writes over the video it was given", same.stderr)
        self.assertEqual(len(helpers.frame_hashes(self.base)), 144)

    def test_an_unchanged_layer_is_not_rendered_twice(self):
        calls = len(helpers.stub_calls(self.stub))
        self.assertEqual(calls, 3)
        result = helpers.cli("render", "--work", self.work, "--hyperframes", self.stub, "--browser", self.browser)
        self.assertEqual(len(helpers.stub_calls(self.stub)), calls)
        self.assertIn("already rendered from the same page, kept", result.stderr)

    def render_alone(self, mode, layer=None):
        """Build and render one small plan with the stand-in in the given mode. Returns the finished process."""
        folder = Path(tempfile.mkdtemp(prefix=f"{mode}-", dir=self.root))
        stub = helpers.make_stub(folder / "hf", mode=mode)
        plan = folder / "plan.json"
        plan.write_text(json.dumps({"layers": [layer or PLAN["layers"][0]]}))
        return helpers.cli("run", "--plan", plan, "--video", self.base, "--out", folder / "out.mp4", "--hyperframes",
                           stub, "--browser", self.browser, check=False, env=helpers.clean_env()), folder

    def test_a_layer_that_would_spoil_the_video_is_refused(self):
        for mode, words in (("opaque", "has no transparency"), ("short", "frames and the plan needs 48"),
                            ("empty", "is empty: every frame is fully clear"), ("popping", "would pop on or off"),
                            ("fail", "could not render name")):
            result, folder = self.render_alone(mode)
            self.assertEqual(result.returncode, 2, mode)
            self.assertIn(words, result.stderr, mode)
            self.assertFalse((folder / "out.mp4").exists(), mode)
            self.assertEqual(list(folder.glob("*.partial.*")), [], mode)

    def test_layers_built_for_another_video_are_refused(self):
        other = helpers.make_base(self.root / "other.mp4", seconds=6, size="640x360")
        result = helpers.cli("overlay", "--work", self.work, "--video", other, "--out", self.root / "x.mp4", check=False)
        self.assertIn("were built for 320x180 and the video is 640x360", result.stderr)
        faster = helpers.make_base(self.root / "faster.mp4", seconds=6, fps=30)
        result = helpers.cli("overlay", "--work", self.work, "--video", faster, "--out", self.root / "y.mp4", check=False)
        self.assertIn("frames a second and the video runs at 30", result.stderr)

    def test_check_spends_nothing_and_needs_no_tool(self):
        result = helpers.cli("check", "--plan", self.plan, "--video", self.base, env=helpers.clean_env())
        self.assertIn("The plan is good. Nothing was rendered and nothing was spent.", result.stderr)
        late = self.root / "late.json"
        late.write_text(json.dumps({"layers": [dict(PLAN["layers"][0], at=5.0)]}))
        result = helpers.cli("check", "--plan", late, "--video", self.base, check=False)
        self.assertEqual(result.returncode, 2)
        self.assertIn("the video is 6.", result.stderr)

    def test_blocks_come_from_the_receipt_beside_the_video(self):
        folder = Path(tempfile.mkdtemp(dir=self.root))
        video = helpers.make_base(folder / "final.mp4", seconds=6)
        Path(str(video) + ".assembly.json").write_text(json.dumps(
            {"script": "assemble_blocks.sh", "blocks": 2, "clip_seconds": 3, "last_seconds": 3, "total_s": 6}))
        plan = folder / "plan.json"
        plan.write_text(json.dumps({"layers": [
            {"id": "second", "kind": "title", "at": {"block": 2, "offset": 0.5}, "duration": 2, "text": "Example title"},
            {"id": "join", "kind": "transition", "cut": 1, "duration": 0.5}]}))
        helpers.cli("build", "--plan", plan, "--video", video, "--work", folder / "work")
        manifest = json.loads((folder / "work" / "build.json").read_text())
        self.assertEqual([(l["start_s"], l["end_s"]) for l in manifest["layers"]], [(3.5, 5.5), (2.75, 3.25)])

    def test_the_generation_record_follows_the_piece(self):
        folder = Path(tempfile.mkdtemp(dir=self.root))
        video = helpers.make_base(folder / "final.mp4", seconds=4)
        line = json.dumps({"piece": "example-piece", "job_id": "example-job-id", "model": "example-model"}) + "\n"
        Path(str(video) + ".generations.jsonl").write_text(line)
        plan = folder / "plan.json"
        plan.write_text(json.dumps({"layers": [PLAN["layers"][0]]}))
        result = helpers.cli("run", "--plan", plan, "--video", video, "--out", folder / "out.mp4", "--hyperframes",
                             helpers.make_stub(folder / "hf"), "--browser", self.browser)
        self.assertEqual((folder / "out.mp4.generations.jsonl").read_text(), line)
        self.assertIn("GENERATION-RECORD:", result.stderr)
        self.assertEqual(json.loads((folder / "out.mp4.layers.json").read_text())["generation_record"],
                         "out.mp4.generations.jsonl")
        self.assertEqual(json.loads(Path(str(self.out) + ".layers.json").read_text())["generation_record"], "")

    def test_a_video_without_sound_still_works(self):
        folder = Path(tempfile.mkdtemp(dir=self.root))
        silent = helpers.make_base(folder / "silent.mp4", seconds=4, audio=False)
        plan = folder / "plan.json"
        plan.write_text(json.dumps({"layers": [PLAN["layers"][0]]}))
        helpers.cli("run", "--plan", plan, "--video", silent, "--out", folder / "out.mp4", "--hyperframes",
                    helpers.make_stub(folder / "hf"), "--browser", self.browser)
        receipt = json.loads((folder / "out.mp4.layers.json").read_text())
        self.assertEqual((receipt["audio"], receipt["contains_example_data"]), ("none", False))


if __name__ == "__main__":
    unittest.main(verbosity=1)
