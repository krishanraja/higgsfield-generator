#!/usr/bin/env python3
"""The pages: what they draw, that they load nothing from outside, and that their motion is exact.

Needs only Python. When Node.js is on the machine, the page's own script is also run and held to the Python sums.
"""
import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import helpers
import ml_compose
import ml_geo
import ml_plan
from ml_compose import value_at

ASSEMBLY = {"blocks": 7, "clip_seconds": 10.0, "last_seconds": 10.0, "starts": [i * 10.0 for i in range(7)], "total": 70.0}
EXAMPLE = helpers.SKILL / "examples" / "example-plan.json"


def example_plan(width=1280, height=720, fps=24):
    return ml_plan.load_plan(EXAMPLE, {"width": width, "height": height, "fps": fps}, ASSEMBLY)


def one(layer, width=640, height=360, **top):
    plan = ml_plan.check_plan({"layers": [layer], **top}, ".", {"width": width, "height": height, "fps": 24})
    doc, assets, landed, tracks = ml_compose.compose_layer(plan, plan["layers"][0])
    return plan, doc, tracks, landed


class Pages(unittest.TestCase):
    def test_every_kind_builds_at_wide_and_tall_sizes(self):
        for width, height in ((1280, 720), (1080, 1920), (1080, 1080)):
            plan = example_plan(width, height)
            with tempfile.TemporaryDirectory() as temp:
                manifest = ml_compose.build(plan, temp)
                self.assertEqual([e["kind"] for e in manifest["layers"]],
                                 ["title", "lower_third", "bar_chart", "line_chart", "stat", "map", "transition", "transition"])
                for entry in manifest["layers"]:
                    page = (Path(temp) / entry["page"]).read_text()
                    self.assertIn(f'data-width="{width}" data-height="{height}"', page)
                    self.assertIn('data-composition-id="' + entry["id"], page)
                    self.assertEqual(len(entry["page_sha256"]), 64)

    def test_a_page_loads_nothing_from_outside(self):
        plan = example_plan()
        for layer in plan["layers"]:
            doc = ml_compose.compose_layer(plan, layer)[0]
            links = set(re.findall(r"https?://[^\s\"'<>)]+", doc)) - {"http://www.w3.org/2000/svg"}
            self.assertEqual(links, set(), layer["id"])
            for word in ("<link", "<img", "<iframe", "@import", "url(", "fetch(", "XMLHttpRequest", "<script src"):
                self.assertNotIn(word, doc, layer["id"])
            self.assertIn("background:transparent", doc)

    def test_words_from_the_plan_cannot_become_markup(self):
        nasty = "<script>alert(1)</script> & \"quoted\" </style>"
        _, doc, _, _ = one({"kind": "title", "at": 0, "duration": 3, "text": nasty, "sub": nasty})
        self.assertNotIn("<script>alert", doc)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt; &amp; &quot;quoted&quot;", doc)
        self.assertEqual(doc.count("<script>"), 1)
        _, doc, _, _ = one({"kind": "stat", "at": 0, "duration": 3, "value": 5, "suffix": "</script>", "example_data": True})
        self.assertEqual(doc.count("</script>"), 1)       # the unit is held inside the page's data, safely escaped

    def test_both_ends_of_every_layer_are_clear(self):
        plan = example_plan()
        for layer in plan["layers"]:
            _, _, _, tracks = ml_compose.compose_layer(plan, layer)
            end = layer["seconds"] - 1 / 24
            if layer["kind"] == "transition":
                continue
            holder = "card" if "card" in tracks else "all"
            self.assertEqual(value_at(tracks[holder]["o"], 0.0), 0.0, layer["id"])
            self.assertEqual(value_at(tracks[holder]["o"], end), 0.0, layer["id"])
            self.assertEqual(value_at(tracks[holder]["o"], layer["seconds"] / 2), 1.0, layer["id"])

    def test_a_figure_counts_up_and_lands_on_the_exact_words(self):
        _, doc, tracks, landed = one({"kind": "stat", "at": 0, "duration": 5, "value": 1234.5, "decimals": 1,
                                      "suffix": " km", "label": "Example distance", "example_data": True})
        count = tracks["big"]["num"][0]
        self.assertEqual((count["a"], count["b"], count["final"]), (0.0, 1234.5, "1,234.5 km"))
        self.assertLess(value_at(tracks["big"]["num"], count["t0"] + 0.2), 1234.5)
        self.assertEqual(value_at(tracks["big"]["num"], count["t1"]), 1234.5)
        self.assertGreaterEqual(landed, count["t1"])
        self.assertIn(">1,234.5 km<", doc)                 # the page already holds the final words before any script runs
        self.assertIn("EXAMPLE DATA", doc)
        # Words written by hand cannot be counted to, so they arrive whole.
        _, doc, tracks, _ = one({"kind": "stat", "at": 0, "duration": 5, "value": 1.2e9, "display": "$1.2bn",
                                 "source": "Example source"})
        self.assertNotIn("num", tracks["big"])
        self.assertIn(">$1.2bn<", doc)
        self.assertIn("Source: Example source", doc)
        self.assertNotIn("EXAMPLE DATA", doc)

    def test_bars_are_drawn_in_proportion(self):
        _, doc, _, _ = one({"kind": "bar_chart", "at": 0, "duration": 5, "example_data": True,
                            "bars": [{"label": "Example A", "value": 40}, {"label": "Example B", "value": 10},
                                     {"label": "Example C", "value": 0}]}, 1280, 720)
        widths = [float(w) for w in re.findall(r'class="bar" id="e\d+" style="width:([0-9.]+)px', doc)]
        self.assertEqual(len(widths), 3)
        self.assertAlmostEqual(widths[1] / widths[0], 0.25, places=2)
        self.assertEqual(widths[2], 2.0)                   # a zero bar keeps a sliver so the row is not mistaken for missing

    def test_a_line_passes_through_its_exact_points(self):
        _, doc, tracks, _ = one({"kind": "line_chart", "at": 0, "duration": 6, "example_data": True,
                                 "x": ["Step 1", "Step 2", "Step 3"], "series": [{"values": [0, 20, 10]}], "y_max": 20}, 1280, 720)
        path = re.search(r'<path id="(e\d+)" d="M([^"]+)"', doc)
        points = [tuple(map(float, p.split(","))) for p in path.group(2).split("L")]
        circles = [(float(x), float(y)) for x, y in re.findall(r'<circle id="e\d+" class="dot" cx="([0-9.]+)" cy="([0-9.]+)"', doc)]
        self.assertEqual(points, circles)
        ys = [p[1] for p in points]
        self.assertAlmostEqual((ys[0] - ys[2]) / (ys[0] - ys[1]), 0.5, places=3)     # 10 sits halfway between 0 and 20
        self.assertAlmostEqual(points[1][0] - points[0][0], points[2][0] - points[1][0], places=1)
        draw = tracks[path.group(1)]["dash"]
        self.assertEqual((value_at(draw, 0.0), value_at(draw, 99.0)), (1.0, 0.0))

    def test_a_transition_covers_the_whole_frame_on_the_cut(self):
        for style in ml_plan.TRANSITION_STYLES:
            for direction in ml_plan.DIRECTIONS:
                plan, doc, tracks, landed = one({"kind": "transition", "at": 1, "duration": 1.0, "style": style,
                                                 "direction": direction})
                mid, frame = 0.5, 1 / 24
                self.assertAlmostEqual(landed, mid)
                for ident, props in tracks.items():
                    for prop, track in props.items():
                        covered = {"tx": 0.0, "ty": 0.0, "hole": 0.0, "o": 1.0 if style != "flash" else 0.92}[prop]
                        for moment in (mid - frame, mid, mid + frame):
                            self.assertAlmostEqual(value_at(track, moment), covered, places=6, msg=f"{style} {direction}")
                        clear = value_at(track, 0.0), value_at(track, 1.0 - frame)
                        if prop == "o":
                            self.assertEqual(clear, (0.0, 0.0))
                        elif prop == "hole":
                            self.assertTrue(min(clear) > (640 ** 2 + 360 ** 2) ** 0.5)
                        else:
                            far = 640 if prop == "tx" else 360
                            self.assertEqual({abs(v) for v in clear}, {far}, f"{style} {direction}")

    def test_a_supplied_font_is_copied_beside_the_page(self):
        with tempfile.TemporaryDirectory() as temp:
            font = Path(temp) / "example.ttf"
            font.write_bytes(b"stand-in font bytes")
            plan = ml_plan.check_plan({"style": {"font_file": str(font)}, "layers": [
                {"id": "t", "kind": "title", "at": 0, "duration": 3, "text": "Example title"}]}, temp,
                {"width": 640, "height": 360, "fps": 24})
            manifest = ml_compose.build(plan, Path(temp) / "work")
            folder = Path(temp) / "work" / "layers" / "t"
            self.assertEqual((folder / "assets" / "font-400.ttf").read_bytes(), b"stand-in font bytes")
            page = (folder / "index.html").read_text()
            self.assertIn('src:url("assets/font-400.ttf")', page)
            self.assertIn('font-family:"MotionLayerFont",sans-serif', page)
            plain = ml_plan.check_plan({"layers": [{"id": "t", "kind": "title", "at": 0, "duration": 3,
                                                    "text": "Example title"}]}, temp, {"width": 640, "height": 360, "fps": 24})
            self.assertNotEqual(manifest["layers"][0]["page_sha256"],
                                ml_compose.build(plain, Path(temp) / "work2")["layers"][0]["page_sha256"])


class Maps(unittest.TestCase):
    MAP = {"kind": "map", "at": 0, "duration": 6, "example_data": True, "bounds": [-12, 34, 32, 62]}

    def test_the_built_in_outline_reads_and_a_pin_lands_on_its_place(self):
        regions = ml_geo.load_regions("builtin:countries-110m")
        self.assertEqual(len(regions), 177)
        proj = ml_geo.Projection((-10.0, 40.0, 10.0, 50.0), 1000, 1000)
        x, y = proj.point(0.0, 45.0)
        self.assertAlmostEqual(x, 500.0)
        self.assertAlmostEqual(y, 500.0)
        north = proj.point(0.0, 50.0)[1]
        east = proj.point(10.0, 45.0)[0]
        # One degree north-south is drawn longer than one degree east-west, by the cosine of the middle latitude.
        self.assertAlmostEqual((east - x) / (y - north), 2 * 0.70710678, places=5)
        _, doc, _, _ = one(dict(self.MAP, highlight=["Germany"], route=True, pins=[
            {"label": "Example stop one", "lon": -3.7, "lat": 40.4}, {"label": "Example stop two", "lon": 13.4, "lat": 52.5}]), 1280, 720)
        self.assertIn("Example stop two", doc)
        self.assertEqual(doc.count('class="dot"'), 2)

    def test_a_shape_that_crosses_180_degrees_is_drawn_whole(self):
        # An example island that straddles the line: its east half is stored at -179, as outline files do.
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "example.geojson"
            ring = [[178, 0], [-179, 0], [-179, 2], [178, 2], [178, 0]]
            path.write_text(json.dumps({"type": "Feature", "properties": {"name": "Example Island"},
                                        "geometry": {"type": "Polygon", "coordinates": [ring]}}))
            regions = ml_geo.load_regions(str(path))
            self.assertEqual([p[0] for p in regions[0][1][0][0]], [178, 181, 181, 178, 178])
            for bounds, left, right in (((170.0, -5.0, 185.0, 7.0), 178, 181), ((-185.0, -5.0, -170.0, 7.0), -182, -179)):
                proj = ml_geo.Projection(bounds, 1500, 1200)
                paths = dict(ml_geo.region_paths(regions, proj))["Example Island"]
                xs = sorted({float(pair.split(",")[0]) for pair in re.findall(r"[-0-9.]+,[-0-9.]+", paths)})
                want = sorted({round(proj.point(left, 0)[0], 1), round(proj.point(right, 0)[0], 1)})
                self.assertTrue(set(want) <= set(xs), f"{want} not in {xs}")
                self.assertLess(max(want) - min(want), 400)       # three degrees wide, never a streak across the map
        built_in = dict(ml_geo.load_regions("builtin:countries-110m"))
        for name, polygons in built_in.items():
            for polygon in polygons:
                for ring in polygon:
                    jumps = [1 for a, b in zip(ring, ring[1:]) if abs(a[0] - b[0]) > 180]
                    self.assertTrue(not jumps or name == "Antarctica", name)
        self.assertGreater(ml_geo._bbox(built_in["Russia"])[2], 180)

    def test_a_wrong_region_name_or_a_pin_off_the_map_is_refused(self):
        with self.assertRaises(ml_plan.PlanError) as caught:
            one(dict(self.MAP, highlight=["Examplestan"]))
        self.assertIn("no region called 'Examplestan'", str(caught.exception))
        with self.assertRaises(ml_plan.PlanError) as caught:
            one(dict(self.MAP, pins=[{"label": "Example far stop", "lon": 120, "lat": 10}]))
        self.assertIn("outside the map's view", str(caught.exception))

    def test_geojson_and_topojson_files_both_read(self):
        square = [[0, 0], [4, 0], [4, 4], [0, 4], [0, 0]]
        with tempfile.TemporaryDirectory() as temp:
            geo = Path(temp) / "example.geojson"
            geo.write_text(json.dumps({"type": "FeatureCollection", "features": [
                {"type": "Feature", "properties": {"name": "Example Square"},
                 "geometry": {"type": "Polygon", "coordinates": [square]}}]}))
            topo = Path(temp) / "example.topo.json"
            topo.write_text(json.dumps({"type": "Topology", "transform": {"scale": [1, 1], "translate": [0, 0]},
                                        "arcs": [[[0, 0], [4, 0], [0, 4], [-4, 0], [0, -4]]],
                                        "objects": {"shapes": {"type": "GeometryCollection", "geometries": [
                                            {"type": "Polygon", "arcs": [[0]], "properties": {"name": "Example Square"}}]}}}))
            for path in (geo, topo):
                regions = ml_geo.load_regions(str(path))
                self.assertEqual(regions[0][0], "Example Square")
                self.assertEqual([tuple(p) for p in regions[0][1][0][0]], [tuple(p) for p in square])
                _, doc, _, _ = one({"kind": "map", "at": 0, "duration": 5, "example_data": True, "outline": str(path),
                                    "highlight": ["Example Square"]})
                self.assertIn('fill="#FFD23F"', doc)
            bad = Path(temp) / "bad.json"
            bad.write_text("{\"type\": \"FeatureCollection\", \"features\": []}")
            with self.assertRaises(ml_geo.GeoError):
                ml_geo.load_regions(str(bad))


NODE_HARNESS = r"""
const fs = require("fs");
const input = JSON.parse(fs.readFileSync(process.argv[2], "utf8"));
const els = {};
global.TRACKS = input.tracks;
global.document = { getElementById: (id) => (els[id] = els[id] || { style: {}, textContent: "" }) };
const listeners = {};
global.window = { addEventListener: (name, fn) => { listeners[name] = fn; } };
eval(input.runtime);
const out = input.times.map((t) => {
  listeners["hf-seek"]({ detail: { time: t } });
  const frame = {};
  Object.keys(els).forEach((id) => { frame[id] = Object.assign({ text: els[id].textContent }, els[id].style); });
  return frame;
});
process.stdout.write(JSON.stringify(out));
"""


class PageScript(unittest.TestCase):
    """The script inside the page and the Python sums must agree, or a test of one says nothing about the other."""

    @unittest.skipUnless(shutil.which("node"), "Node.js is not on this machine, so the page's script was not run")
    def test_the_page_script_matches_the_python_sums(self):
        plan = example_plan()
        for layer in plan["layers"]:
            _, _, _, tracks = ml_compose.compose_layer(plan, layer)
            times = [round(i * layer["seconds"] / 37, 5) for i in range(38)]
            with tempfile.TemporaryDirectory() as temp:
                (Path(temp) / "in.json").write_text(json.dumps({"tracks": tracks, "runtime": ml_compose.RUNTIME_JS, "times": times}))
                (Path(temp) / "run.js").write_text(NODE_HARNESS)
                frames = json.loads(subprocess.run(["node", "run.js", "in.json"], cwd=temp, check=True,
                                                   capture_output=True, text=True).stdout)
            for t, frame in zip(times, frames):
                for ident, props in tracks.items():
                    if "o" in props:
                        self.assertAlmostEqual(float(frame[ident]["opacity"]), value_at(props["o"], t), places=3)
                    if "dash" in props:
                        self.assertAlmostEqual(float(frame[ident]["strokeDashoffset"]), value_at(props["dash"], t), places=4)
                    if "num" in props:
                        count = props["num"][0]
                        if t >= count["t1"]:
                            self.assertEqual(frame[ident]["text"], count["final"])
                        else:
                            shown = float(re.sub(r"[^0-9.\-]", "", frame[ident]["text"].replace(count["fmt"]["suffix"], "")))
                            self.assertAlmostEqual(shown, value_at(props["num"], t), delta=0.051)
                    if "tx" in props or "ty" in props:
                        x, y = re.search(r"translate\(([-0-9.]+)px,([-0-9.]+)px\)", frame[ident]["transform"]).groups()
                        self.assertAlmostEqual(float(x), value_at(props["tx"], t) if "tx" in props else 0.0, places=2)
                        self.assertAlmostEqual(float(y), value_at(props["ty"], t) if "ty" in props else 0.0, places=2)


if __name__ == "__main__":
    unittest.main(verbosity=1)
