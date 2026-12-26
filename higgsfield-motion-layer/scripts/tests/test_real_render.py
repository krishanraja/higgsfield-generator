#!/usr/bin/env python3
"""One real render with the pinned HyperFrames, then the overlay, on a synthetic clip.

This test runs only where the pinned tool is installed and a browser is on the machine:

    python3 scripts/motion_layer.py install --to /some/folder/outside/the/repository
    MOTION_LAYER_HYPERFRAMES=/some/folder/outside/the/repository python3 scripts/tests/test_real_render.py

Anywhere else it says it was skipped and passes. It never installs, signs in or reaches the internet by itself.
Set MOTION_LAYER_REQUIRE_REAL=1 to make a skip count as a failure.
"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

import helpers
import ml_hyperframes
import ml_overlay

INSTALL = os.environ.get(ml_hyperframes.INSTALL_ENV)
READY = bool(INSTALL and ml_hyperframes.installed_version(INSTALL) == ml_hyperframes.PIN_VERSION
             and ml_hyperframes.find_browser() and helpers.have_ffmpeg())
WHY = ("the pinned HyperFrames, a browser and FFmpeg are not all on this machine "
       f"(set {ml_hyperframes.INSTALL_ENV} to the folder HyperFrames was installed into)")
# Every name and figure below is example data, made up for this test.
PLAN = {"style": {"muted": "#00FF00"}, "layers": [
    {"id": "figure", "kind": "stat", "at": 0.5, "duration": 3, "value": 1234.5, "decimals": 1, "suffix": " km",
     "label": "Example distance, made up", "example_data": True},
    {"id": "sales", "kind": "bar_chart", "at": 4, "duration": 3, "title": "Example chart of made-up units",
     "bars": [{"label": "Example A", "value": 40}, {"label": "Example B", "value": 10}], "highlight": "Example A",
     "example_data": True},
    {"id": "join", "kind": "transition", "at": 7.25, "duration": 0.5, "style": "wipe", "color": "#0000FF"},
]}


def pixels(png):
    from PIL import Image
    import numpy
    return numpy.array(Image.open(png).convert("RGB")).astype(int)


def close(pixel, want, by=6):
    return all(abs(int(a) - b) <= by for a, b in zip(pixel, want))


@unittest.skipUnless(READY, WHY)
class RealRender(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(prefix="motion-layer-real-")
        cls.root = Path(cls.temp.name)
        cls.base = helpers.make_base(cls.root / "base.mp4", seconds=8, size="1280x720", color="0x808080")
        cls.plan = cls.root / "plan.json"
        cls.plan.write_text(json.dumps(PLAN))
        cls.out = cls.root / "layered.mp4"
        helpers.cli("run", "--plan", cls.plan, "--video", cls.base, "--out", cls.out, "--stills")
        cls.work = cls.root / "layered.layers-work"

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def test_the_layers_are_transparent_video(self):
        for name, frames in (("figure", 72), ("sales", 72), ("join", 12)):
            info = ml_overlay.probe(self.work / "rendered" / f"{name}.mov")
            self.assertEqual((info["codec"], info["pix_fmt"], info["frames"]), ("prores", "yuva444p12le", frames))
            levels = ml_overlay.alpha_levels(self.work / "rendered" / f"{name}.mov")
            self.assertEqual((levels[0], levels[-1], max(levels)), (0, 0, 255))

    def test_colours_and_transparency_survive_the_overlay(self):
        still = pixels(self.work / "stills" / "figure.png")
        self.assertTrue(close(still[20, 20], (128, 128, 128), 2))            # outside the layer the video shows through
        accent = (abs(still[:, :, 0] - 255) <= 6) & (abs(still[:, :, 1] - 210) <= 6) & (abs(still[:, :, 2] - 63) <= 8)
        self.assertGreater(int(accent.sum()), 3000)                          # the figure and the EXAMPLE DATA tag, in #FFD23F
        rows, cols = accent.nonzero()
        panel = still[int(rows.min()) - 6, int(cols.mean())]
        want = tuple(round(0.86 * c + 0.14 * 128) for c in (12, 14, 18))     # the panel is 86% solid over mid grey
        self.assertTrue(close(panel, want, 4), f"{panel} is not {want}")

    def test_bars_come_out_in_proportion(self):
        still = pixels(self.work / "stills" / "sales.png")
        accent = (abs(still[:, :, 0] - 255) <= 8) & (abs(still[:, :, 1] - 210) <= 8) & (abs(still[:, :, 2] - 63) <= 10)
        widest = max(int(row.sum()) for row in accent)
        # The plan above draws the bar that is not highlighted in pure green, so it can be measured by itself.
        green = (still[:, :, 0] <= 10) & (abs(still[:, :, 1] - 255) <= 8) & (still[:, :, 2] <= 10)
        second = max(int(row.sum()) for row in green)
        self.assertGreater(second, 40, "the second bar was not found")
        self.assertAlmostEqual(second / widest, 0.25, delta=0.02)

    def test_the_wipe_covers_the_frame_on_its_middle_frame(self):
        middle = 174 + 6      # the layer starts on frame 174 and is 12 frames long
        png = self.root / "middle.png"
        helpers.run("ffmpeg", "-v", "error", "-y", "-i", self.out, "-vf",
                    f"select=eq(n\\,{middle}),scale=in_color_matrix=bt709,format=rgb24", "-frames:v", "1", png)
        frame = pixels(png)
        for y, x in ((10, 10), (360, 640), (700, 1270)):
            self.assertTrue(close(frame[y, x], (0, 0, 255), 8), f"{frame[y, x]} at {x},{y}")

    def test_two_renders_of_one_page_match_frame_for_frame(self):
        again = self.root / "again.mov"
        ml_hyperframes.render(self.work / "layers" / "figure", again, "24")
        self.assertEqual(helpers.frame_hashes(self.work / "rendered" / "figure.mov"), helpers.frame_hashes(again))

    def test_the_render_ran_with_the_network_off_where_that_is_possible(self):
        receipt = json.loads(Path(str(self.out) + ".layers.json").read_text())
        possible = bool(ml_hyperframes.network_off_prefix())
        self.assertEqual([layer["rendered_with_network_off"] for layer in receipt["layers"]], [possible] * 3)

    def test_the_video_keeps_its_sound_and_length(self):
        self.assertEqual(helpers.audio_hash(self.base), helpers.audio_hash(self.out))
        self.assertEqual(ml_overlay.probe(self.out)["frames"], ml_overlay.probe(self.base)["frames"])


if __name__ == "__main__":
    if not READY:
        print(f"real render: SKIPPED, because {WHY}.")
        sys.exit(1 if os.environ.get("MOTION_LAYER_REQUIRE_REAL") == "1" else 0)
    unittest.main(verbosity=1)
