#!/usr/bin/env python3
"""ml_plan: read and check a layer plan, and place every layer on the frame grid.

A layer plan is one JSON file that lists the graphics to lay over a finished
video: titles, lower thirds, charts, a big number, maps and transitions. This
module refuses a plan that could draw something wrong, and it works out when
each layer starts and ends in whole frames. It never draws and never calls a
tool. The plan format is described in references/layer-plan.md.
"""
import json
import math
import re
from decimal import ROUND_HALF_UP, Decimal
from fractions import Fraction
from pathlib import Path

KINDS = ("title", "lower_third", "bar_chart", "line_chart", "stat", "map", "transition")
DATA_KINDS = ("bar_chart", "line_chart", "stat", "map")
TRANSITION_STYLES = ("wipe", "dip", "bars", "iris", "flash")
DIRECTIONS = ("left", "right", "up", "down")
TITLE_POSITIONS = ("center", "top", "bottom")
TITLE_ANIMATIONS = ("rise", "fade", "words")
ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,39}$")
# A colour is a hex code or an rgb()/rgba() of plain numbers. Nothing else is
# accepted, so a plan can never put its own CSS or markup on the page.
COLOR_RE = re.compile(
    r"^(#[0-9a-fA-F]{3}|#[0-9a-fA-F]{6}|#[0-9a-fA-F]{8}"
    r"|rgba?\(\s*\d{1,3}\s*,\s*\d{1,3}\s*,\s*\d{1,3}\s*(,\s*(0|1|0?\.\d+)\s*)?\))$")
GENERIC_FONTS = ("sans-serif", "serif", "monospace")
FONT_FILE_TYPES = (".ttf", ".otf", ".woff", ".woff2")
DEFAULT_STYLE = {
    "font": "sans-serif",
    "font_file": None,
    "font_file_bold": None,
    "ink": "#FFFFFF",
    "accent": "#FFD23F",
    "muted": "rgba(255,255,255,0.45)",
    "panel": "rgba(12,14,18,0.86)",
    "land": "rgba(255,255,255,0.20)",
}
MIN_SECONDS = {"transition": 0.3}
MAX_SECONDS = 60.0
MAX_TEXT = 120
MAX_BARS = 8
MAX_SERIES = 3
MAX_POINTS = 24
MAX_PINS = 12
# The share of the frame, from the bottom, that burned captions use in the
# faceless-video skill. A plan that says "captions": true keeps layers out of it.
CAPTION_BAND = 0.20


class PlanError(ValueError):
    """The plan cannot be drawn as written. The message says which layer and why."""


def parse_fps(value):
    """A frame rate as a Fraction. Accepts 24, 29.97, "30000/1001" or "24/1"."""
    try:
        if isinstance(value, str) and "/" in value:
            num, den = value.split("/", 1)
            fps = Fraction(int(num), int(den))
        else:
            fps = Fraction(str(value)).limit_denominator(1001)
    except (ValueError, ZeroDivisionError):
        raise PlanError(f"The frame rate {value!r} is not a number.") from None
    if not 1 <= fps <= 120:
        raise PlanError(f"The frame rate {value!r} is outside 1 to 120 frames a second.")
    return fps


def fps_text(fps):
    """The frame rate as the command-line tools take it: "24" or "30000/1001"."""
    return str(fps.numerator) if fps.denominator == 1 else f"{fps.numerator}/{fps.denominator}"


def _need(cond, message):
    if not cond:
        raise PlanError(message)


def _text(layer, key, where, required=True, limit=MAX_TEXT, strip=True):
    value = layer.get(key)
    if value is None or value == "":
        _need(not required, f"{where}: \"{key}\" is missing. Write the exact words to show.")
        return ""
    _need(isinstance(value, str), f"{where}: \"{key}\" must be text in quotes.")
    value = value.strip() if strip else value
    _need(len(value) <= limit, f"{where}: \"{key}\" is {len(value)} characters long and the limit is {limit}.")
    _need(all(ch == " " or ch.isprintable() for ch in value),
          f"{where}: \"{key}\" holds a line break or a control character. Write it on one line.")
    return value


def _number(layer, key, where, required=True, default=None, low=None, high=None):
    value = layer.get(key, default)
    if value is None:
        _need(not required, f"{where}: \"{key}\" is missing. It must be a number.")
        return None
    _need(isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value),
          f"{where}: \"{key}\" must be a number, and {value!r} is not one.")
    _need(low is None or value >= low, f"{where}: \"{key}\" is {value} and must be at least {low}.")
    _need(high is None or value <= high, f"{where}: \"{key}\" is {value} and must be at most {high}.")
    return value


def _choice(layer, key, where, choices, default):
    value = layer.get(key, default)
    _need(value in choices, f"{where}: \"{key}\" is {value!r}. Use one of: {', '.join(choices)}.")
    return value


def _color(value, where, key):
    _need(isinstance(value, str) and COLOR_RE.match(value.strip()),
          f"{where}: \"{key}\" is {value!r}. Write a colour as #RRGGBB or as rgba(r,g,b,a).")
    return value.strip()


def format_value(value, decimals=0, prefix="", suffix="", thousands=True):
    """The exact words a number is shown as. Every figure on screen comes from here.

    The number is rounded the way a person rounds the figure as it was written: 0.125 to two places is 0.13 and
    2.675 is 2.68, where a computer's own arithmetic would give 0.12 and 2.67.
    """
    exact = Decimal(repr(float(value))).quantize(Decimal(1).scaleb(-decimals), rounding=ROUND_HALF_UP)
    if exact == 0:
        exact = abs(exact)
    body = f"{exact:,.{decimals}f}" if thousands else f"{exact:.{decimals}f}"
    return f"{prefix}{body}{suffix}"


def _number_format(layer, where):
    decimals = _number(layer, "decimals", where, required=False, default=0, low=0, high=4)
    _need(float(decimals).is_integer(), f"{where}: \"decimals\" must be a whole number.")
    return {
        "decimals": int(decimals),
        # A unit keeps its own spacing: " km" is shown with the gap and "%" without one.
        "prefix": _text(layer, "prefix", where, required=False, limit=8, strip=False),
        "suffix": _text(layer, "suffix", where, required=False, limit=12, strip=False),
        "thousands": bool(layer.get("thousands", True)),
    }


def _source(layer, where):
    """Every layer that shows data names where the data came from, or says it is example data."""
    example = layer.get("example_data", False)
    _need(isinstance(example, bool), f"{where}: \"example_data\" must be true or false.")
    source = _text(layer, "source", where, required=False, limit=90)
    _need(example or source,
          f"{where}: this layer shows data, so it must name its source. Add \"source\": \"where the figures came "
          f"from\". If the figures are made up for a test, add \"example_data\": true and the layer will say so on screen.")
    _need(not (example and source),
          f"{where}: the layer has both a source and \"example_data\": true. Keep the one that is true.")
    return {"example_data": example, "source": source}


def _style(raw, base_dir, where="The plan's style"):
    _need(isinstance(raw, dict), f"{where} must be a group of settings in braces.")
    unknown = sorted(set(raw) - set(DEFAULT_STYLE))
    _need(not unknown, f"{where} has settings this skill does not know: {', '.join(unknown)}.")
    style = dict(DEFAULT_STYLE)
    for key in ("ink", "accent", "muted", "panel", "land"):
        if key in raw:
            style[key] = _color(raw[key], where, key)
    font = raw.get("font", style["font"])
    _need(font in GENERIC_FONTS,
          f"{where}: \"font\" is {font!r}. Use sans-serif, serif or monospace, or give a font file with "
          f"\"font_file\". A font named any other way would be fetched from the internet by the renderer.")
    style["font"] = font
    for key in ("font_file", "font_file_bold"):
        if raw.get(key):
            path = Path(raw[key])
            path = path if path.is_absolute() else Path(base_dir) / path
            _need(path.suffix.lower() in FONT_FILE_TYPES,
                  f"{where}: \"{key}\" must be a .ttf, .otf, .woff or .woff2 file.")
            _need(path.is_file(), f"{where}: the font file {path} was not found.")
            style[key] = str(path.resolve())
    _need(not (style["font_file_bold"] and not style["font_file"]),
          f"{where}: \"font_file_bold\" needs \"font_file\" as well.")
    return style


def _title(layer, where):
    return {
        "text": _text(layer, "text", where),
        "sub": _text(layer, "sub", where, required=False),
        "position": _choice(layer, "position", where, TITLE_POSITIONS, "center"),
        "animation": _choice(layer, "animation", where, TITLE_ANIMATIONS, "rise"),
        "backing": bool(layer.get("backing", False)),
    }


def _lower_third(layer, where):
    return {
        "name": _text(layer, "name", where, limit=60),
        "role": _text(layer, "role", where, required=False, limit=80),
        "side": _choice(layer, "side", where, ("left", "right"), "left"),
    }


def _bar_chart(layer, where):
    bars_raw = layer.get("bars")
    _need(isinstance(bars_raw, list) and 1 <= len(bars_raw) <= MAX_BARS,
          f"{where}: \"bars\" must list between 1 and {MAX_BARS} bars.")
    fmt = _number_format(layer, where)
    bars, labels = [], set()
    for n, bar in enumerate(bars_raw, 1):
        spot = f"{where}, bar {n}"
        _need(isinstance(bar, dict), f"{spot} must be a group in braces with a label and a value.")
        label = _text(bar, "label", spot, limit=40)
        _need(label not in labels, f"{spot}: the label \"{label}\" is used twice.")
        labels.add(label)
        value = _number(bar, "value", spot, low=0)
        shown = _text(bar, "display", spot, required=False, limit=24) or format_value(value, **fmt)
        bars.append({"label": label, "value": value, "display": shown})
    _need(max(b["value"] for b in bars) > 0, f"{where}: every bar is zero, so there is nothing to draw.")
    highlight = _text(layer, "highlight", where, required=False, limit=40)
    _need(not highlight or highlight in labels,
          f"{where}: \"highlight\" is \"{highlight}\", and no bar has that label.")
    return {"title": _text(layer, "title", where, required=False), "bars": bars, "highlight": highlight,
            "format": fmt, **_source(layer, where)}


def nice_ticks(low, high, count=4):
    """Round axis values that cover low to high. Returns (ticks, decimals to show them with)."""
    if high <= low:
        high = low + 1.0
    raw = (high - low) / max(1, count)
    power = 10 ** math.floor(math.log10(raw))
    step = next(m * power for m in (1, 2, 2.5, 5, 10) if m * power >= raw - 1e-12)
    first = math.floor(low / step + 1e-9) * step
    ticks, value = [], first
    while value < high - 1e-9 * step:
        ticks.append(round(value, 10))
        value += step
    ticks.append(round(value, 10))
    decimals = 0
    while decimals < 4 and abs(step * 10 ** decimals - round(step * 10 ** decimals)) > 1e-9:
        decimals += 1
    return ticks, decimals


def _line_chart(layer, where):
    series_raw = layer.get("series")
    _need(isinstance(series_raw, list) and 1 <= len(series_raw) <= MAX_SERIES,
          f"{where}: \"series\" must list between 1 and {MAX_SERIES} lines.")
    x_labels = layer.get("x")
    _need(isinstance(x_labels, list) and 2 <= len(x_labels) <= MAX_POINTS,
          f"{where}: \"x\" must list between 2 and {MAX_POINTS} labels, one for each point along the bottom.")
    x_labels = [_text({"x": str(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else v}, "x",
                      f"{where}, x label {n}", limit=16) for n, v in enumerate(x_labels, 1)]
    fmt = _number_format(layer, where)
    series, names = [], set()
    for n, one in enumerate(series_raw, 1):
        spot = f"{where}, line {n}"
        _need(isinstance(one, dict), f"{spot} must be a group in braces with a name and its values.")
        name = _text(one, "name", spot, required=len(series_raw) > 1, limit=40)
        _need(name not in names or not name, f"{spot}: the name \"{name}\" is used twice.")
        names.add(name)
        values = one.get("values")
        _need(isinstance(values, list) and len(values) == len(x_labels),
              f"{spot}: \"values\" must hold {len(x_labels)} numbers, one for each label in \"x\".")
        values = [_number({"v": v}, "v", f"{spot}, value {k}") for k, v in enumerate(values, 1)]
        series.append({"name": name, "values": values})
    flat = [v for s in series for v in s["values"]]
    low = _number(layer, "y_min", where, required=False, default=min(0.0, min(flat)))
    high = _number(layer, "y_max", where, required=False, default=max(flat))
    _need(low <= min(flat) and high >= max(flat),
          f"{where}: \"y_min\" and \"y_max\" must cover every value, which run from {min(flat)} to {max(flat)}.")
    ticks, tick_decimals = nice_ticks(low, high)
    tick_fmt = dict(fmt, decimals=max(fmt["decimals"], tick_decimals))
    callout = None
    if layer.get("callout") is not None:
        raw = layer["callout"]
        spot = f"{where}, callout"
        _need(isinstance(raw, dict), f"{spot} must be a group in braces.")
        index = _number(raw, "point", spot, low=1, high=len(x_labels))
        line = _number(raw, "line", spot, required=False, default=1, low=1, high=len(series))
        _need(float(index).is_integer() and float(line).is_integer(), f"{spot}: \"point\" and \"line\" must be whole numbers.")
        value = series[int(line) - 1]["values"][int(index) - 1]
        callout = {"line": int(line) - 1, "point": int(index) - 1,
                   "text": _text(raw, "text", spot, required=False, limit=40) or format_value(value, **fmt)}
    return {"title": _text(layer, "title", where, required=False), "x": x_labels, "series": series,
            "ticks": [{"value": t, "display": format_value(t, **tick_fmt)} for t in ticks],
            "y_min": ticks[0], "y_max": ticks[-1], "callout": callout, "format": fmt, **_source(layer, where)}


def _stat(layer, where):
    fmt = _number_format(layer, where)
    value = _number(layer, "value", where)
    start = _number(layer, "from", where, required=False, default=0.0)
    return {"value": value, "from": start, "format": fmt,
            "display": _text(layer, "display", where, required=False, limit=24) or format_value(value, **fmt),
            "label": _text(layer, "label", where, required=False), "panel": bool(layer.get("panel", True)),
            **_source(layer, where)}


def _map(layer, where, base_dir):
    outline = layer.get("outline", "builtin:countries-110m")
    _need(isinstance(outline, str) and outline, f"{where}: \"outline\" must name an outline file.")
    if not outline.startswith("builtin:"):
        path = Path(outline)
        path = path if path.is_absolute() else Path(base_dir) / path
        _need(path.is_file(), f"{where}: the outline file {path} was not found.")
        outline = str(path.resolve())
    bounds = layer.get("bounds")
    if bounds is not None:
        _need(isinstance(bounds, list) and len(bounds) == 4 and all(
            isinstance(v, (int, float)) and not isinstance(v, bool) for v in bounds),
            f"{where}: \"bounds\" must be four numbers: west, south, east, north.")
        west, south, east, north = bounds
        _need(-180 <= west < east <= 190 and -90 <= south < north <= 90,
              f"{where}: \"bounds\" must run west to east within -180 to 190 and south to north within -90 to 90. "
              f"East may pass 180 by up to ten degrees, to show the far east of Russia in one piece.")
    highlight = layer.get("highlight", [])
    _need(isinstance(highlight, list) and len(highlight) <= 20,
          f"{where}: \"highlight\" must be a list of at most 20 region names.")
    highlight = [_text({"h": h}, "h", f"{where}, highlighted region {n}", limit=60) for n, h in enumerate(highlight, 1)]
    pins_raw = layer.get("pins", [])
    _need(isinstance(pins_raw, list) and len(pins_raw) <= MAX_PINS, f"{where}: \"pins\" must list at most {MAX_PINS} places.")
    pins = []
    for n, pin in enumerate(pins_raw, 1):
        spot = f"{where}, pin {n}"
        _need(isinstance(pin, dict), f"{spot} must be a group in braces with a label, lon and lat.")
        pins.append({"label": _text(pin, "label", spot, limit=40),
                     "lon": _number(pin, "lon", spot, low=-180, high=180),
                     "lat": _number(pin, "lat", spot, low=-90, high=90)})
    route = bool(layer.get("route", False))
    _need(not route or len(pins) >= 2, f"{where}: \"route\" joins the pins in order, so it needs at least two pins.")
    _need(bounds is not None or highlight or pins,
          f"{where}: the map has nothing to frame. Give \"bounds\", or \"highlight\" at least one region, or add pins.")
    return {"title": _text(layer, "title", where, required=False), "outline": outline, "bounds": bounds,
            "highlight": highlight, "pins": pins, "route": route, "backdrop": bool(layer.get("backdrop", True)),
            **_source(layer, where)}


def _transition(layer, where, style):
    kind = _choice(layer, "style", where, TRANSITION_STYLES, "wipe")
    default = "#FFFFFF" if kind == "flash" else "#000000"
    return {"style": kind, "direction": _choice(layer, "direction", where, DIRECTIONS, "right"),
            "color": _color(layer.get("color", default), where, "color")}


COMMON_KEYS = {"id", "kind", "at", "cut", "duration"}
KIND_KEYS = {
    "title": {"text", "sub", "position", "animation", "backing"},
    "lower_third": {"name", "role", "side"},
    "bar_chart": {"title", "bars", "highlight", "decimals", "prefix", "suffix", "thousands", "source", "example_data"},
    "line_chart": {"title", "x", "series", "y_min", "y_max", "callout", "decimals", "prefix", "suffix", "thousands",
                   "source", "example_data"},
    "stat": {"value", "from", "display", "label", "panel", "decimals", "prefix", "suffix", "thousands", "source",
             "example_data"},
    "map": {"title", "outline", "bounds", "highlight", "pins", "route", "backdrop", "source", "example_data"},
    "transition": {"style", "direction", "color"},
}


ASSEMBLERS = ("assemble_blocks.sh", "assemble_final.sh", "assemble_slides.sh", "assemble_partial_edit.sh")


def _no_blocks(why):
    """A receipt that was read but gives no block layout. Layers can still be placed in seconds."""
    return {"blocks": 0, "starts": [], "total": None, "layout": "none", "why": why}


def load_assembly(path, found_beside_video=False):
    """The block layout of a faceless video, read from its assembly receipt (<video>.assembly.json).

    The faceless-video skill has four assemblers and their receipts differ:

      - assemble_blocks.sh gives blocks, clip_seconds and last_seconds: equal blocks and a last one of its own length;
      - assemble_final.sh gives blocks and clip_seconds: every block is the same length;
      - assemble_slides.sh, one take for each beat, gives per_beat with each beat's start: a beat is a block;
      - assemble_slides.sh frame by frame, and assemble_partial_edit.sh, give no layout of blocks.

    A receipt with no layout is returned with "blocks" 0 and the reason in "why", so a plan that uses only seconds
    still works and a layer that names a block is told the reason. A file that is not a receipt at all raises
    PlanError, unless found_beside_video is true: a file the user did not name is never a reason to stop.
    """
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("it is not one group in braces")
    except (OSError, ValueError) as exc:
        if found_beside_video:
            return _no_blocks(f"the assembly receipt {path} could not be read ({exc})")
        raise PlanError(f"The assembly receipt {path} could not be read: {exc}") from None
    script = data.get("script")
    try:
        if "blocks" in data and "clip_seconds" in data:
            blocks, clip = int(data["blocks"]), float(data["clip_seconds"])
            last = float(data.get("last_seconds", clip))
            if blocks < 1 or clip <= 0 or last <= 0:
                raise ValueError
            return {"blocks": blocks, "clip_seconds": clip, "last_seconds": last, "layout": "blocks",
                    "starts": [i * clip for i in range(blocks)], "total": (blocks - 1) * clip + last}
        if isinstance(data.get("per_beat"), list) and data["per_beat"]:
            starts = [float(beat["start_s"]) for beat in data["per_beat"]]
            lengths = [float(beat["slide_s"]) for beat in data["per_beat"]]
            if starts != sorted(starts) or starts[0] < 0 or min(lengths) <= 0:
                raise ValueError
            return {"blocks": len(starts), "layout": "beats", "starts": starts, "total": starts[-1] + lengths[-1]}
    except (KeyError, TypeError, ValueError):
        pass
    else:
        if script in ASSEMBLERS:
            return _no_blocks(f"the assembly receipt {path} comes from {script}, which does not cut the video into "
                              f"blocks")
    if found_beside_video:
        return _no_blocks(f"the assembly receipt {path} does not say where the video's blocks start")
    raise PlanError(f"The assembly receipt {path} does not say how many blocks the video has or how long "
                    f"each one is. Receipts from assemble_blocks.sh, assemble_final.sh and assemble_slides.sh "
                    f"(one take for each beat) do. Give every time in seconds with \"at\" instead, and pass "
                    f"--no-assembly.") from None


def _need_blocks(assembly, where, what):
    _need(assembly is not None,
          f"{where}: {what}, so the assembly receipt is needed. Pass --assembly <video>.assembly.json, or give "
          f"\"at\" in seconds instead.")
    _need(assembly["blocks"] > 0,
          f"{where}: {what}, and {assembly.get('why', 'the assembly receipt gives no blocks')}. Give \"at\" in "
          f"seconds instead.")


def _start_seconds(layer, where, assembly, seconds):
    has_at, has_cut = "at" in layer, "cut" in layer
    if layer["kind"] == "transition" and has_cut:
        _need(not has_at, f"{where}: give \"cut\" or \"at\", not both.")
        _need_blocks(assembly, where, "\"cut\" places the transition on the join after a block")
        cut = layer["cut"]
        _need(isinstance(cut, int) and not isinstance(cut, bool) and 1 <= cut < assembly["blocks"],
              f"{where}: \"cut\" is {cut!r}. The video has {assembly['blocks']} blocks, so the joins are numbered "
              f"1 to {assembly['blocks'] - 1}.")
        return assembly["starts"][cut] - seconds / 2.0
    _need(not has_cut, f"{where}: only a transition can use \"cut\".")
    _need(has_at, f"{where}: \"at\" is missing. Give the second the layer starts at, or a block and an offset.")
    at = layer["at"]
    if isinstance(at, dict):
        _need(set(at) <= {"block", "offset"} and "block" in at,
              f"{where}: \"at\" as a group takes \"block\" and \"offset\" only.")
        _need_blocks(assembly, where, "\"at\" names a block")
        block = at["block"]
        _need(isinstance(block, int) and not isinstance(block, bool) and 1 <= block <= assembly["blocks"],
              f"{where}: block {block!r} does not exist. The video has blocks 1 to {assembly['blocks']}.")
        offset = _number(at, "offset", where, required=False, default=0.0, low=0)
        return assembly["starts"][block - 1] + offset
    return _number(layer, "at", where, low=0)


def load_plan(path, canvas=None, assembly=None, total_seconds=None):
    """Read a plan file and return it checked, with every layer placed in whole frames.

    canvas is {"width", "height", "fps"} from the video the layers go over. When it is
    None the plan's own "canvas" is used. assembly is load_assembly()'s result or None.
    total_seconds is the length of the video, when known, so no layer runs past its end.
    """
    path = Path(path)
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise PlanError(f"The plan {path} could not be read: {exc}") from None
    except ValueError as exc:
        raise PlanError(f"The plan {path} is not valid JSON: {exc}") from None
    return check_plan(raw, path.parent, canvas, assembly, total_seconds)


def check_plan(raw, base_dir=".", canvas=None, assembly=None, total_seconds=None):
    _need(isinstance(raw, dict), "The plan must be one group in braces.")
    unknown = sorted(set(raw) - {"piece", "canvas", "style", "captions", "layers", "note"})
    _need(not unknown, f"The plan has settings this skill does not know: {', '.join(unknown)}.")
    if canvas is None:
        canvas = raw.get("canvas")
        _need(isinstance(canvas, dict), "No video was given, so the plan must say the size itself: add "
              "\"canvas\": {\"width\": 1920, \"height\": 1080, \"fps\": 24}.")
    try:
        width, height = int(canvas["width"]), int(canvas["height"])
    except (KeyError, TypeError, ValueError):
        raise PlanError("The canvas needs a whole-number width and height.") from None
    _need(160 <= width <= 3840 and 160 <= height <= 3840 and width % 2 == 0 and height % 2 == 0,
          f"The canvas is {width}x{height}. Each side must be an even number between 160 and 3840.")
    fps = parse_fps(canvas.get("fps", 24))
    style = _style(raw.get("style", {}), base_dir)
    captions = raw.get("captions", False)
    _need(isinstance(captions, bool), "\"captions\" must be true or false.")
    layers_raw = raw.get("layers")
    _need(isinstance(layers_raw, list) and layers_raw, "The plan has no layers. Add at least one under \"layers\".")
    _need(len(layers_raw) <= 40, "The plan has more than 40 layers. Split it into two plans.")
    if total_seconds is None and assembly is not None:
        total_seconds = assembly["total"]
    layers, ids = [], set()
    for n, layer in enumerate(layers_raw, 1):
        _need(isinstance(layer, dict), f"Layer {n} must be a group in braces.")
        kind = layer.get("kind")
        _need(kind in KINDS, f"Layer {n}: \"kind\" is {kind!r}. Use one of: {', '.join(KINDS)}.")
        ident = layer.get("id", f"{kind.replace('_', '-')}-{n}")
        _need(isinstance(ident, str) and ID_RE.match(ident),
              f"Layer {n}: the id {ident!r} must be lower-case letters, digits, hyphens or underscores, 40 at most.")
        where = f"Layer {n} ({ident})"
        _need(ident not in ids, f"{where}: the id is used twice.")
        ids.add(ident)
        extra = sorted(set(layer) - COMMON_KEYS - KIND_KEYS[kind])
        _need(not extra, f"{where}: a {kind} layer does not take: {', '.join(extra)}.")
        low = MIN_SECONDS.get(kind, 1.0)
        seconds = _number(layer, "duration", where, required=kind != "transition",
                          default=0.8 if kind == "transition" else None, low=low, high=MAX_SECONDS)
        frames = int(round(seconds * fps))
        _need(frames >= 6, f"{where}: at {fps_text(fps)} frames a second the layer lasts {frames} frames. It needs 6.")
        start = _start_seconds(layer, where, assembly, seconds)
        _need(start >= -1e-9, f"{where}: the layer would start before the video does.")
        start_frame = int(round(max(0.0, start) * fps))
        start_s, end_s = float(start_frame / fps), float((start_frame + frames) / fps)
        if total_seconds is not None:
            _need(end_s <= total_seconds + float(1 / fps) + 1e-6,
                  f"{where}: the layer ends at {end_s:.2f} seconds and the video is {total_seconds:.2f} seconds long.")
        if kind == "title":
            spec = _title(layer, where)
        elif kind == "lower_third":
            spec = _lower_third(layer, where)
        elif kind == "bar_chart":
            spec = _bar_chart(layer, where)
        elif kind == "line_chart":
            spec = _line_chart(layer, where)
        elif kind == "stat":
            spec = _stat(layer, where)
        elif kind == "map":
            spec = _map(layer, where, base_dir)
        else:
            spec = _transition(layer, where, style)
        layers.append({"id": ident, "kind": kind, "n": n, "start_frame": start_frame, "frames": frames,
                       "start_s": start_s, "end_s": end_s, "seconds": float(frames / fps), "spec": spec})
    _check_overlaps(layers)
    return {"piece": _text(raw, "piece", "The plan", required=False, limit=80),
            "width": width, "height": height, "fps": fps, "fps_text": fps_text(fps), "style": style,
            "captions": captions, "layers": layers, "assembly": assembly, "total_seconds": total_seconds}


def _zone(layer):
    """The part of the frame a layer uses. Two layers in one zone must not be on screen together."""
    kind = layer["kind"]
    if kind == "title":
        return {"center": "middle", "top": "top", "bottom": "bottom"}[layer["spec"]["position"]]
    if kind == "lower_third":
        return "bottom"
    return "full"


def _check_overlaps(layers):
    """Refuse two layers that would draw on top of each other. A transition may cross anything."""
    placed = [l for l in layers if l["kind"] != "transition"]
    for i, a in enumerate(placed):
        for b in placed[i + 1:]:
            if a["start_frame"] < b["start_frame"] + b["frames"] and b["start_frame"] < a["start_frame"] + a["frames"]:
                za, zb = _zone(a), _zone(b)
                if za == zb or "full" in (za, zb):
                    raise PlanError(
                        f"Layers \"{a['id']}\" and \"{b['id']}\" are on screen at the same time in the same part "
                        f"of the frame ({a['start_s']:.2f}-{a['end_s']:.2f} s and {b['start_s']:.2f}-{b['end_s']:.2f} s). "
                        f"Move one of them in time, or give the title another position.")


def shown_texts(layer):
    """Every word and figure a layer draws, in reading order. A person checks these against the script."""
    spec, kind, out = layer["spec"], layer["kind"], []
    if kind == "title":
        out = [spec["text"], spec["sub"]]
    elif kind == "lower_third":
        out = [spec["name"], spec["role"]]
    elif kind == "bar_chart":
        out = [spec["title"]] + [t for bar in spec["bars"] for t in (bar["label"], bar["display"])]
    elif kind == "line_chart":
        out = [spec["title"]] + spec["x"] + [t["display"] for t in spec["ticks"]] + [s["name"] for s in spec["series"]]
        if spec["callout"]:
            out.append(spec["callout"]["text"])
    elif kind == "stat":
        out = [spec["display"], spec["label"]]
    elif kind == "map":
        out = [spec["title"]] + [pin["label"] for pin in spec["pins"]]
    if kind in DATA_KINDS:
        out.append(footer_text(spec))
    return [t for t in out if t]


EXAMPLE_TAG = "EXAMPLE DATA"


def footer_text(spec):
    """The line under a data layer: its source, or the words that mark made-up figures."""
    return EXAMPLE_TAG if spec["example_data"] else f"Source: {spec['source']}"
