#!/usr/bin/env python3
"""The plan checks: what is refused, and where each layer lands. Needs only Python."""
import copy
import json
import tempfile
import unittest
from fractions import Fraction
from pathlib import Path

import helpers  # noqa: F401  (puts the scripts folder on the path)
import ml_plan
from ml_plan import PlanError

CANVAS = {"width": 1280, "height": 720, "fps": 24}
ASSEMBLY = {"blocks": 3, "clip_seconds": 10.0, "last_seconds": 5.0, "starts": [0.0, 10.0, 20.0], "total": 25.0}
# Every name and figure below is example data, made up for these tests.
TITLE = {"id": "t", "kind": "title", "at": 1, "duration": 3, "text": "Example title"}
BARS = {"id": "b", "kind": "bar_chart", "at": 5, "duration": 4, "example_data": True,
        "bars": [{"label": "Example A", "value": 3}, {"label": "Example B", "value": 1.5}]}


def check(layers, **kwargs):
    return ml_plan.check_plan({"layers": copy.deepcopy(layers)}, ".", kwargs.pop("canvas", CANVAS), **kwargs)


class PlanChecks(unittest.TestCase):
    def refused(self, layers, words, **kwargs):
        with self.assertRaises(PlanError) as caught:
            check(layers, **kwargs)
        self.assertIn(words, str(caught.exception))

    def test_layers_land_on_whole_frames(self):
        plan = check([dict(TITLE, at=1.01, duration=2.99)])
        layer = plan["layers"][0]
        self.assertEqual((layer["start_frame"], layer["frames"]), (24, 72))
        self.assertEqual((layer["start_s"], layer["end_s"]), (1.0, 4.0))

    def test_a_rational_frame_rate_is_kept_exact(self):
        plan = check([TITLE], canvas={"width": 1920, "height": 1080, "fps": "30000/1001"})
        self.assertEqual(plan["fps"], Fraction(30000, 1001))
        self.assertEqual(plan["fps_text"], "30000/1001")
        self.assertEqual(plan["layers"][0]["frames"], 90)

    def test_a_block_and_offset_use_the_assembly_receipt(self):
        plan = check([dict(TITLE, at={"block": 2, "offset": 1.5})], assembly=ASSEMBLY)
        self.assertEqual(plan["layers"][0]["start_s"], 11.5)
        self.refused([dict(TITLE, at={"block": 2})], "assembly receipt is needed")
        self.refused([dict(TITLE, at={"block": 4})], "blocks 1 to 3", assembly=ASSEMBLY)

    def test_a_transition_is_centred_on_its_cut(self):
        plan = check([{"kind": "transition", "cut": 2, "duration": 1.0}], assembly=ASSEMBLY)
        layer = plan["layers"][0]
        self.assertEqual((layer["start_s"], layer["end_s"]), (19.5, 20.5))
        self.refused([{"kind": "transition", "cut": 3}], "joins are numbered 1 to 2", assembly=ASSEMBLY)
        self.refused([dict(TITLE, cut=1)], "only a transition")

    def test_a_layer_cannot_run_past_the_end(self):
        self.refused([dict(TITLE, at=23, duration=4)], "the video is 25.00 seconds long", assembly=ASSEMBLY)
        check([dict(TITLE, at=22, duration=3)], assembly=ASSEMBLY)

    def test_data_must_name_its_source_or_say_it_is_example_data(self):
        bars = {k: v for k, v in BARS.items() if k != "example_data"}
        self.refused([bars], "must name its source")
        self.refused([dict(bars, source="Example source", example_data=True)], "Keep the one that is true")
        plan = check([dict(bars, source="Example source, 2026")])
        self.assertEqual(ml_plan.shown_texts(plan["layers"][0])[-1], "Source: Example source, 2026")
        self.assertEqual(ml_plan.shown_texts(check([BARS])["layers"][0])[-1], "EXAMPLE DATA")
        for kind, extra in (("stat", {"value": 5}), ("map", {"bounds": [0, 0, 10, 10]}),
                            ("line_chart", {"x": ["a", "b"], "series": [{"values": [1, 2]}]})):
            self.refused([{"kind": kind, "at": 0, "duration": 3, **extra}], "must name its source")

    def test_figures_are_shown_exactly_as_given(self):
        self.assertEqual(ml_plan.format_value(1234.5, 1, "$", "m"), "$1,234.5m")
        self.assertEqual(ml_plan.format_value(0.125, 2), "0.13")       # rounded as a person rounds the written figure
        self.assertEqual(ml_plan.format_value(2.675, 2), "2.68")
        self.assertEqual(ml_plan.format_value(-1234.5, 0), "-1,235")
        self.assertEqual(ml_plan.format_value(-0.04, 1), "0.0")
        self.assertEqual(ml_plan.format_value(1234567, 0, thousands=False), "1234567")
        plan = check([dict(BARS, decimals=1, suffix=" units",
                           bars=[{"label": "Example A", "value": 3}, {"label": "Example B", "value": 1.26, "display": "about 1.3"}])])
        self.assertEqual([b["display"] for b in plan["layers"][0]["spec"]["bars"]], ["3.0 units", "about 1.3"])

    def test_two_layers_cannot_share_one_part_of_the_frame(self):
        self.refused([TITLE, dict(TITLE, id="t2", at=2)], "same part of the frame")
        self.refused([TITLE, dict(BARS, at=2)], "same part of the frame")
        check([TITLE, dict(TITLE, id="t2", at=2, position="top")])
        check([TITLE, {"kind": "lower_third", "at": 1, "duration": 3, "name": "Example Name"}])
        check([TITLE, {"kind": "transition", "at": 1.5}])

    def test_nothing_but_a_plain_colour_reaches_the_page(self):
        for bad in ("red;background:url(http://example.invalid/x)", "#12", "var(--x)", "rgba(1,2,3,4)}body{", 7):
            with self.assertRaises(PlanError):
                ml_plan.check_plan({"style": {"accent": bad}, "layers": [TITLE]}, ".", CANVAS)
            self.refused([{"kind": "transition", "at": 1, "color": bad}], "Write a colour as")
        ml_plan.check_plan({"style": {"accent": "#abc", "panel": "rgba(1, 2, 3, 0.5)"}, "layers": [TITLE]}, ".", CANVAS)

    def test_a_named_font_is_refused_because_it_would_be_fetched(self):
        with self.assertRaises(PlanError) as caught:
            ml_plan.check_plan({"style": {"font": "Inter"}, "layers": [TITLE]}, ".", CANVAS)
        self.assertIn("fetched from the internet", str(caught.exception))
        with tempfile.TemporaryDirectory() as temp:
            font = Path(temp) / "example.ttf"
            font.write_bytes(b"not a real font; the plan check only looks for the file")
            plan = ml_plan.check_plan({"style": {"font_file": "example.ttf"}, "layers": [TITLE]}, temp, CANVAS)
            self.assertEqual(plan["style"]["font_file"], str(font.resolve()))
            with self.assertRaises(PlanError):
                ml_plan.check_plan({"style": {"font_file": "missing.ttf"}, "layers": [TITLE]}, temp, CANVAS)
            with self.assertRaises(PlanError):
                ml_plan.check_plan({"style": {"font_file": "example.exe"}, "layers": [TITLE]}, temp, CANVAS)

    def test_unknown_settings_and_bad_values_are_named(self):
        self.refused([dict(TITLE, colour="#fff")], "does not take: colour")
        self.refused([dict(TITLE, kind="sticker")], "Use one of")
        self.refused([dict(TITLE, text="")], "\"text\" is missing")
        self.refused([dict(TITLE, text="two\nlines")], "line break")
        self.refused([dict(TITLE, text="x" * 121)], "limit is 120")
        self.refused([dict(TITLE, duration=0.5)], "at least 1")
        self.refused([dict(TITLE, id="Bad Id")], "lower-case")
        self.refused([TITLE, dict(TITLE, at=9)], "used twice")
        self.refused([dict(BARS, bars=[])], "between 1 and 8")
        self.refused([dict(BARS, highlight="Example Z")], "no bar has that label")
        self.refused([dict(BARS, bars=[{"label": "Example A", "value": -1}])], "at least 0")
        self.refused([dict(BARS, bars=[{"label": "Example A", "value": float("nan")}])], "must be a number")
        with self.assertRaises(PlanError):
            ml_plan.check_plan({"layers": [TITLE], "extra": 1}, ".", CANVAS)
        with self.assertRaises(PlanError):
            ml_plan.check_plan({"layers": []}, ".", CANVAS)
        with self.assertRaises(PlanError):
            ml_plan.check_plan({"layers": [TITLE]}, ".", {"width": 1281, "height": 720, "fps": 24})

    def test_a_line_chart_gets_round_axis_values_that_cover_the_data(self):
        layer = {"kind": "line_chart", "at": 0, "duration": 5, "example_data": True, "x": ["Step 1", "Step 2", "Step 3"],
                 "series": [{"values": [10, 37, 24]}], "callout": {"point": 2}}
        spec = check([layer])["layers"][0]["spec"]
        self.assertEqual([t["display"] for t in spec["ticks"]], ["0", "10", "20", "30", "40"])
        self.assertEqual(spec["callout"]["text"], "37")
        self.assertEqual(ml_plan.nice_ticks(2.1, 2.9), ([2.0, 2.2, 2.4, 2.6, 2.8, 3.0], 1))
        self.refused([dict(layer, series=[{"values": [1, 2]}])], "must hold 3 numbers")
        self.refused([dict(layer, y_max=30)], "must cover every value")
        self.refused([dict(layer, callout={"point": 4})], "at most 3")

    def test_a_map_needs_something_to_frame_and_real_coordinates(self):
        base = {"kind": "map", "at": 0, "duration": 5, "example_data": True}
        self.refused([base], "nothing to frame")
        self.refused([dict(base, bounds=[10, 0, 5, 10])], "west to east")
        self.refused([dict(base, pins=[{"label": "Example stop", "lon": 200, "lat": 0}])], "at most 180")
        self.refused([dict(base, pins=[{"label": "Example stop", "lon": 0, "lat": 0}], route=True)], "at least two pins")
        self.refused([dict(base, bounds=[0, 0, 10, 10], outline="missing.geojson")], "was not found")

    def test_the_assembly_receipt_is_read_as_the_faceless_skill_writes_it(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "final.mp4.assembly.json"
            path.write_text(json.dumps({"script": "assemble_blocks.sh", "blocks": 2, "clip_seconds": 10,
                                        "last_seconds": 5, "total_s": 15}))
            self.assertEqual(ml_plan.load_assembly(path)["starts"], [0.0, 10.0])
            self.assertEqual(ml_plan.load_assembly(path)["total"], 15.0)
            path.write_text("{}")
            with self.assertRaises(PlanError):
                ml_plan.load_assembly(path)

    def test_each_assembler_s_receipt_is_read_for_what_it_holds(self):
        with tempfile.TemporaryDirectory() as temp:
            def load(shape, **kwargs):
                path = Path(temp) / f"{shape}.mp4.assembly.json"
                path.write_text(json.dumps(helpers.RECEIPTS[shape]))
                return ml_plan.load_assembly(path, **kwargs)
            self.assertEqual((load("blocks")["starts"], load("blocks")["total"]), ([0.0, 3.0], 6.0))
            # assemble_final.sh writes no last_seconds: every block is the same length.
            final = load("final")
            self.assertEqual((final["blocks"], final["starts"], final["total"]), (2, [0.0, 3.0], 6.0))
            # assemble_slides.sh with one take for each beat: a beat is a block, and its own "blocks" figure, which
            # counts something else, is not used.
            beats = load("slides_beats")
            self.assertEqual((beats["blocks"], beats["starts"], beats["total"]), (3, [0.0, 1.5, 4.0], 6.0))
            plan = check([dict(TITLE, at={"block": 3, "offset": 0.5}, duration=1),
                          {"kind": "transition", "cut": 1, "duration": 1.0}], assembly=beats)
            self.assertEqual([l["start_s"] for l in plan["layers"]], [4.5, 1.0])
            # The other two give no blocks. They are read without complaint, and a plan in seconds works with them.
            for shape, script in (("slides_frames", "assemble_slides.sh"), ("partial_edit", "assemble_partial_edit.sh")):
                none = load(shape)
                self.assertEqual((none["blocks"], none["total"]), (0, None), shape)
                check([TITLE], assembly=none)
                self.refused([dict(TITLE, at={"block": 1})], f"comes from {script}, which does not cut the video "
                             f"into blocks. Give \"at\" in seconds instead.", assembly=none)
                self.refused([{"kind": "transition", "cut": 1}], "does not cut the video into blocks", assembly=none)

    def test_a_receipt_found_beside_the_video_never_stops_a_plan_in_seconds(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "final.mp4.assembly.json"
            for text in ("{}", "not json", "[1, 2]", json.dumps({"script": "assemble_blocks.sh", "blocks": "many",
                                                                  "clip_seconds": 3})):
                path.write_text(text)
                with self.assertRaises(PlanError, msg=text):
                    ml_plan.load_assembly(path)                 # a receipt the user named must be readable
                found = ml_plan.load_assembly(path, found_beside_video=True)
                self.assertEqual(found["blocks"], 0, text)
                check([TITLE], assembly=found)
                self.refused([dict(TITLE, at={"block": 1})], "Give \"at\" in seconds instead.", assembly=found)
            self.assertIn("pass --no-assembly", self.message(lambda: ml_plan.load_assembly(path)))

    def message(self, call):
        with self.assertRaises(PlanError) as caught:
            call()
        return str(caught.exception)


if __name__ == "__main__":
    unittest.main(verbosity=1)
