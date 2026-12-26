#!/usr/bin/env python3
"""ml_geo: turn a map outline file into shapes on the frame.

Reads GeoJSON or TopoJSON, keeps the regions inside the wanted view, and
projects longitude and latitude to pixels. The projection is plain
equirectangular with the east-west scale corrected for the middle latitude of
the view, so a place given as lon and lat lands on its exact spot. Written for
this skill; it calls no service and needs only Python.
"""
import json
import math
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parents[1] / "data"
BUILTIN = {"countries-110m": DATA_DIR / "countries-110m.json"}


class GeoError(ValueError):
    """The outline file cannot be used. The message says why."""


def _decode_topology(topo):
    """TopoJSON to a list of (name, polygons). A polygon is a list of rings of (lon, lat)."""
    scale = translate = None
    if topo.get("transform"):
        scale, translate = topo["transform"]["scale"], topo["transform"]["translate"]
    arcs = []
    for arc in topo["arcs"]:
        points, x, y = [], 0, 0
        for point in arc:
            if scale:
                x, y = x + point[0], y + point[1]
                points.append((x * scale[0] + translate[0], y * scale[1] + translate[1]))
            else:
                points.append((point[0], point[1]))
        arcs.append(points)

    def ring(indexes):
        out = []
        for index in indexes:
            points = arcs[index] if index >= 0 else arcs[~index][::-1]
            out.extend(points[1:] if out else points)
        return out

    regions = []
    for obj in topo["objects"].values():
        geometries = obj.get("geometries", [obj]) if obj.get("type") == "GeometryCollection" else [obj]
        for geometry in geometries:
            kind = geometry.get("type")
            if kind == "Polygon":
                polygons = [[ring(r) for r in geometry["arcs"]]]
            elif kind == "MultiPolygon":
                polygons = [[ring(r) for r in polygon] for polygon in geometry["arcs"]]
            else:
                continue
            name = (geometry.get("properties") or {}).get("name") or str(geometry.get("id", ""))
            regions.append((name, polygons))
        # world-atlas files carry one object for countries and one for all land; the first is enough.
        if regions:
            break
    return regions


def _decode_geojson(data):
    features = data.get("features") if data.get("type") == "FeatureCollection" else [data]
    regions = []
    for feature in features or []:
        geometry = feature.get("geometry") if feature.get("type") == "Feature" else feature
        if not geometry:
            continue
        props = feature.get("properties") or {}
        name = props.get("name") or props.get("NAME") or props.get("ADMIN") or str(feature.get("id", ""))
        if geometry.get("type") == "Polygon":
            polygons = [geometry["coordinates"]]
        elif geometry.get("type") == "MultiPolygon":
            polygons = geometry["coordinates"]
        else:
            continue
        regions.append((name, [[[(p[0], p[1]) for p in ring] for ring in polygon] for polygon in polygons]))
    return regions


def _unwrap(ring):
    """A ring that crosses the line at 180 degrees, made continuous.

    Outline files store a place such as the far east of Russia with part of its edge at +179 and part at -179, which
    drawn as given would put a line right across the map. Here the far part is carried past 180 instead (to 181,
    182 and so on), so the shape is whole. A ring that circles a pole never returns to where it began when treated
    this way, so it is kept as given.
    """
    out, shift = [], 0.0
    for i, (lon, lat) in enumerate(ring):
        if i and abs(lon - ring[i - 1][0]) > 180:
            shift += -360.0 if lon > ring[i - 1][0] else 360.0
        out.append((lon + shift, lat))
    crossed = any(abs(a[0] - b[0]) > 180 for a, b in zip(ring, ring[1:]))
    return (out, True) if crossed and shift == 0.0 else (list(ring), False)


def _continuous(regions):
    """Every region with its rings made continuous, each polygon kept on the turn of the globe its middle is on."""
    out = []
    for name, polygons in regions:
        whole = []
        for polygon in polygons:
            rings = [_unwrap([(p[0], p[1]) for p in ring])[0] for ring in polygon]
            xs = [p[0] for p in rings[0]]
            middle = (min(xs) + max(xs)) / 2.0
            turn = 360.0 if middle < -180.0 else -360.0 if middle >= 180.0 else 0.0
            whole.append([[(lon + turn, lat) for lon, lat in ring] for ring in rings] if turn else rings)
        out.append((name, whole))
    return out


def load_regions(outline):
    """All regions of an outline as [(name, polygons)]. outline is a path or "builtin:<name>"."""
    if outline.startswith("builtin:"):
        key = outline.split(":", 1)[1]
        if key not in BUILTIN:
            raise GeoError(f"There is no built-in outline called \"{key}\". The built-in outlines are: "
                           f"{', '.join(sorted(BUILTIN))}.")
        path = BUILTIN[key]
    else:
        path = Path(outline)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise GeoError(f"The outline file {path} could not be read: {exc}") from None
    except ValueError as exc:
        raise GeoError(f"The outline file {path} is not valid JSON: {exc}") from None
    try:
        regions = _decode_topology(data) if data.get("type") == "Topology" else _decode_geojson(data)
    except (KeyError, IndexError, TypeError) as exc:
        raise GeoError(f"The outline file {path} is not GeoJSON or TopoJSON this skill can read: {exc!r}") from None
    if not regions:
        raise GeoError(f"The outline file {path} holds no polygon regions.")
    return _continuous(regions)


def _bbox(polygons):
    xs = [p[0] for polygon in polygons for p in polygon[0]]
    ys = [p[1] for polygon in polygons for p in polygon[0]]
    return min(xs), min(ys), max(xs), max(ys)


def _tight_bbox(polygons):
    """A region's box, with a part that lies just across the 180 degree line counted beside the rest when that fits."""
    plain = _bbox(polygons)
    moved = [[[(lon + 360.0, lat) for lon, lat in ring] for ring in polygon]
             if (min(p[0] for p in polygon[0]) + max(p[0] for p in polygon[0])) / 2.0 < 0 else polygon
             for polygon in polygons]
    other = _bbox(moved)
    return other if other[2] <= 190.5 and other[2] - other[0] < plain[2] - plain[0] else plain


def view_bounds(regions, bounds, highlight, pins):
    """The view as (west, south, east, north): the given bounds, else a fit around the highlights and pins."""
    if bounds:
        return tuple(float(v) for v in bounds)
    boxes = [_tight_bbox(polygons) for name, polygons in regions if name in highlight]
    boxes += [(pin["lon"], pin["lat"], pin["lon"], pin["lat"]) for pin in pins]
    west, south = min(b[0] for b in boxes), min(b[1] for b in boxes)
    east, north = max(b[2] for b in boxes), max(b[3] for b in boxes)
    pad_x, pad_y = max(1.5, (east - west) * 0.18), max(1.5, (north - south) * 0.18)
    return max(-180.0, west - pad_x), max(-89.0, south - pad_y), min(190.0, east + pad_x), min(89.0, north + pad_y)


class Projection:
    """Longitude and latitude to pixels inside a box, keeping the view's shape."""

    def __init__(self, bounds, box_width, box_height):
        west, south, east, north = bounds
        k = math.cos(math.radians((south + north) / 2.0))
        span_x, span_y = (east - west) * k, north - south
        self.scale = min(box_width / span_x, box_height / span_y)
        self.k = k
        self.west, self.north = west, north
        self.off_x = (box_width - span_x * self.scale) / 2.0
        self.off_y = (box_height - span_y * self.scale) / 2.0
        self.bounds = bounds

    def point(self, lon, lat):
        return ((lon - self.west) * self.k * self.scale + self.off_x, (self.north - lat) * self.scale + self.off_y)


def region_paths(regions, projection, margin=4.0):
    """SVG path data for every region that touches the view: [(name, "M..Z")]. Points are kept to 0.1 pixel."""
    west, south, east, north = projection.bounds
    grow_x, grow_y = (east - west) * 0.5, (north - south) * 0.5
    out = []
    for name, polygons in regions:
        parts = []
        for polygon in polygons:
            x0, y0, x1, y1 = _bbox([polygon])
            # A shape carried past 180 degrees is also drawn one turn of the globe to the west, where a view of the
            # other side of the line would look for it.
            for turn in ((0.0, -360.0) if x1 > 180.0 else (0.0, 360.0) if x0 < -180.0 else (0.0,)):
                if (x1 + turn < west - grow_x or x0 + turn > east + grow_x
                        or y1 < south - grow_y or y0 > north + grow_y):
                    continue
                for ring in polygon:
                    last, points = None, []
                    for lon, lat in ring:
                        x, y = projection.point(lon + turn, lat)
                        here = (round(x, 1), round(y, 1))
                        if here != last:
                            points.append(here)
                            last = here
                    if len(points) >= 3:
                        parts.append("M" + "L".join(f"{x:g},{y:g}" for x, y in points) + "Z")
        if parts:
            out.append((name, "".join(parts)))
    return out


def missing_names(regions, wanted):
    """The wanted region names the outline does not hold, so a typing slip is caught before drawing."""
    names = {name for name, _ in regions}
    return [name for name in wanted if name not in names]
