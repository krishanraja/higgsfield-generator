#!/usr/bin/env python3
"""ml_compose: draw each checked layer as one small web page with a transparent background.

Every layer becomes a folder holding one index.html. The page is laid out here,
in Python, in exact pixels, and its motion is a list of "tracks": this element,
this property, from this value to that value, between these two moments. A
short script in the page sets every track for whatever moment it is asked for,
so a frame depends on its time alone and two renders of one page match.

The page loads nothing from the internet: no font service, no script library,
no picture. HyperFrames asks it for each frame through the "hf-seek" event.
"""
import hashlib
import html
import json
import math
import shutil
from pathlib import Path

import ml_geo
from ml_plan import CAPTION_BAND, EXAMPLE_TAG, PlanError, footer_text, format_value, shown_texts

IN_S = 0.5      # seconds a layer takes to arrive
OUT_S = 0.4     # seconds a layer takes to leave
SERIES_COLORS = ("accent", "ink", "muted")

RUNTIME_JS = r"""
(function () {
  var EASE = {
    linear: function (x) { return x; },
    out: function (x) { return 1 - Math.pow(1 - x, 3); },
    "in": function (x) { return x * x * x; },
    inout: function (x) { return x < 0.5 ? 4 * x * x * x : 1 - Math.pow(-2 * x + 2, 3) / 2; }
  };
  function valueAt(list, t) {
    var v = list[0].a;
    for (var i = 0; i < list.length; i++) {
      var k = list[i];
      if (t >= k.t1) { v = k.b; continue; }
      if (t > k.t0) { v = k.a + (k.b - k.a) * EASE[k.e]((t - k.t0) / (k.t1 - k.t0)); }
      break;
    }
    return v;
  }
  function numberText(v, f) {
    var s = Math.abs(v).toFixed(f.decimals), parts = s.split(".");
    if (f.thousands) { parts[0] = parts[0].replace(/\B(?=(\d{3})+(?!\d))/g, ","); }
    s = parts.join(".");
    if (v < 0 && parseFloat(s.replace(/,/g, "")) !== 0) { s = "-" + s; }
    return f.prefix + s + f.suffix;
  }
  var items = [];
  Object.keys(TRACKS).forEach(function (id) {
    var el = document.getElementById(id);
    if (el) { items.push({ el: el, props: TRACKS[id] }); }
  });
  function renderAt(t) {
    for (var i = 0; i < items.length; i++) {
      var el = items[i].el, p = items[i].props, tf = "";
      if (p.o) { el.style.opacity = valueAt(p.o, t).toFixed(4); }
      if (p.tx || p.ty) {
        tf += "translate(" + (p.tx ? valueAt(p.tx, t) : 0).toFixed(3) + "px," + (p.ty ? valueAt(p.ty, t) : 0).toFixed(3) + "px) ";
      }
      if (p.s || p.sx || p.sy) {
        var s = p.s ? valueAt(p.s, t) : 1;
        tf += "scale(" + ((p.sx ? valueAt(p.sx, t) : 1) * s).toFixed(5) + "," + ((p.sy ? valueAt(p.sy, t) : 1) * s).toFixed(5) + ")";
      }
      if (tf) { el.style.transform = tf; }
      if (p.dash) { el.style.strokeDashoffset = valueAt(p.dash, t).toFixed(5); }
      if (p.clipr) { el.style.clipPath = "inset(0 " + valueAt(p.clipr, t).toFixed(3) + "% 0 0)"; }
      if (p.clipl) { el.style.clipPath = "inset(0 0 0 " + valueAt(p.clipl, t).toFixed(3) + "%)"; }
      if (p.hole) {
        var d = valueAt(p.hole, t);
        el.style.width = d.toFixed(2) + "px"; el.style.height = d.toFixed(2) + "px";
        el.style.marginLeft = (-d / 2).toFixed(2) + "px"; el.style.marginTop = (-d / 2).toFixed(2) + "px";
      }
      if (p.num) {
        var k = p.num[0];
        el.textContent = t >= k.t1 ? k.final : numberText(valueAt(p.num, t), k.fmt);
      }
    }
  }
  // Words that are too wide for their space are made smaller until they fit, so nothing is cut off. Only a line
  // still too wide at 55% of its size is shortened with three dots, and the stills show that.
  function fit() {
    var list = document.querySelectorAll(".fit");
    for (var i = 0; i < list.length; i++) {
      var el = list[i], full = parseFloat(el.getAttribute("data-size")), size = full;
      // A figure that counts up is measured at the words it lands on, which are its widest.
      var landing = el.getAttribute("data-final"), now = el.textContent;
      if (landing !== null) { el.textContent = landing; }
      el.style.fontSize = full + "px";
      while (el.scrollWidth > el.clientWidth + 1 && size > full * 0.55) {
        size = Math.max(full * 0.55, size - full * 0.03);
        el.style.fontSize = size.toFixed(2) + "px";
      }
      if (landing !== null) { el.textContent = now; }
    }
  }
  if (document.querySelectorAll) {
    fit();
    if (document.fonts && document.fonts.ready) { document.fonts.ready.then(fit); }
  }
  window.addEventListener("hf-seek", function (e) { renderAt(e.detail.time); });
  window.__motionLayerRenderAt = renderAt;
  renderAt(0);
})();
"""

EASES = {
    "linear": lambda x: x,
    "out": lambda x: 1 - (1 - x) ** 3,
    "in": lambda x: x ** 3,
    "inout": lambda x: 4 * x ** 3 if x < 0.5 else 1 - (-2 * x + 2) ** 3 / 2,
}


def value_at(tracks, t):
    """The value of one property at time t. The page's script does the same sum; tests hold them together."""
    value = tracks[0]["a"]
    for track in tracks:
        if t >= track["t1"]:
            value = track["b"]
            continue
        if t > track["t0"]:
            value = track["a"] + (track["b"] - track["a"]) * EASES[track["e"]]((t - track["t0"]) / (track["t1"] - track["t0"]))
        break
    return value


def esc(text):
    return html.escape(str(text), quote=True)


class Page:
    """Collects one layer's markup, styles and tracks."""

    def __init__(self, plan, layer):
        self.plan, self.layer = plan, layer
        self.w, self.h = plan["width"], plan["height"]
        self.u = min(self.w, self.h) / 1080.0
        self.frame = float(1 / plan["fps"])
        self.seconds = layer["seconds"]
        self.end = self.seconds - self.frame          # the last frame drawn; the layer is gone by then
        self.style = plan["style"]
        self.portrait = self.h > self.w
        self.mx = round(self.w * 0.06)
        band = CAPTION_BAND if plan["captions"] else 0.07
        self.safe_bottom = round(self.h * (1 - band))
        self.tracks = {}
        self.body = []
        self.css = []
        self._n = 0

    def px(self, units):
        return round(units * self.u, 2)

    def new_id(self):
        self._n += 1
        return f"e{self._n}"

    def track(self, ident, prop, t0, t1, a, b, ease="out", **extra):
        t0 = max(0.0, min(t0, self.end))
        t1 = max(t0 + self.frame / 2, min(t1, self.end))
        entry = {"t0": round(t0, 5), "t1": round(t1, 5), "a": a, "b": b, "e": ease}
        entry.update(extra)
        self.tracks.setdefault(ident, {}).setdefault(prop, []).append(entry)

    def leave(self, ident="all"):
        """Fade the whole layer in over its first frames and out before its last, so both ends are clear."""
        self.track(ident, "o", 0.0, min(0.2, self.seconds / 4), 0.0, 1.0, "out")
        self.track(ident, "o", self.end - OUT_S, self.end, 1.0, 0.0, "in")

    def color(self, name):
        return self.style[name]


def _font_css(style, assets):
    """The page's font rules. A supplied font file is copied beside the page; nothing is fetched."""
    if not style["font_file"]:
        return "", style["font"]
    rules = []
    for key, weight in (("font_file", "400"), ("font_file_bold", "700")):
        if style[key]:
            src = Path(style[key])
            name = f"font-{weight}{src.suffix.lower()}"
            assets.append((src, name))
            rules.append(f'@font-face{{font-family:"MotionLayerFont";src:url("assets/{name}");font-weight:{weight};'
                         f'font-style:normal;font-display:block}}')
    return "".join(rules), f'"MotionLayerFont",{style["font"]}'


# ---------------------------------------------------------------- the layer kinds

def _title(page):
    spec, u = page.layer["spec"], page.px
    zones = {"center": (0.16, None), "top": (0.06, 0.40), "bottom": (0.52, None)}
    top_share, bottom_share = zones[spec["position"]]
    top = round(page.h * top_share)
    bottom = page.safe_bottom if bottom_share is None else round(page.h * bottom_share)
    size = u(76 if page.portrait else 88)
    shadow = "" if spec["backing"] else f"text-shadow:0 {u(2)}px {u(20)}px rgba(0,0,0,0.6);"
    box = (f"background:{page.color('panel')};padding:{u(36)}px {u(56)}px;border-radius:{u(22)}px;"
           if spec["backing"] else "")
    page.css.append(
        f".zone{{position:absolute;left:{page.mx}px;width:{page.w - 2 * page.mx}px;top:{top}px;height:{bottom - top}px;"
        f"display:flex;flex-direction:column;align-items:center;justify-content:center;text-align:center}}"
        f".tbox{{display:flex;flex-direction:column;align-items:center;max-width:100%;{box}}}"
        f".ttl{{font-size:{size}px;font-weight:700;line-height:1.1;letter-spacing:-0.01em;text-wrap:balance;{shadow}}}"
        f".ttl span{{display:inline-block;white-space:pre}}"
        f".rule{{width:{u(140)}px;height:{u(8)}px;border-radius:{u(4)}px;background:{page.color('accent')};"
        f"margin-top:{u(26)}px;transform-origin:50% 50%}}"
        f".sub{{font-size:{u(40)}px;font-weight:400;line-height:1.25;margin-top:{u(22)}px;opacity:0;text-wrap:balance;{shadow}}}")
    anim = spec["animation"]
    if anim == "words":
        words = spec["text"].split(" ")
        spans = []
        step = min(0.09, 0.9 / max(1, len(words)))
        for i, word in enumerate(words):
            ident = page.new_id()
            spans.append(f'<span id="{ident}">{esc(word)}</span>')
            page.track(ident, "o", 0.05 + i * step, 0.05 + i * step + 0.3, 0.0, 1.0)
            page.track(ident, "ty", 0.05 + i * step, 0.05 + i * step + 0.3, u(24), 0.0)
        title = f'<div class="ttl">{" ".join(spans)}</div>'
        settled = 0.05 + len(words) * step + 0.3
    else:
        title = f'<div class="ttl" id="ttl">{esc(spec["text"])}</div>'
        page.track("ttl", "o", 0.05, 0.05 + IN_S, 0.0, 1.0)
        if anim == "rise":
            page.track("ttl", "ty", 0.05, 0.05 + IN_S, u(36), 0.0)
        settled = 0.05 + IN_S
    page.track("rule", "sx", settled - 0.25, settled + 0.25, 0.0, 1.0)
    sub = ""
    if spec["sub"]:
        sub = f'<div class="sub" id="sub">{esc(spec["sub"])}</div>'
        page.track("sub", "o", settled - 0.1, settled + 0.35, 0.0, 1.0)
        if anim != "fade":
            page.track("sub", "ty", settled - 0.1, settled + 0.35, u(18), 0.0)
    page.body.append(f'<div class="zone"><div class="tbox">{title}<div class="rule" id="rule"></div>{sub}</div></div>')
    page.leave()
    return settled + (0.35 if spec["sub"] else 0.25)


def _lower_third(page):
    spec, u = page.layer["spec"], page.px
    bottom = page.h - (round(page.h * (1 - (CAPTION_BAND + 0.04))) if page.plan["captions"] else round(page.h * 0.88))
    right = spec["side"] == "right"
    side = f"right:{page.mx}px;flex-direction:row-reverse" if right else f"left:{page.mx}px"
    page.css.append(
        f".lt{{position:absolute;{side};bottom:{bottom}px;display:flex;align-items:stretch;max-width:{page.w - 2 * page.mx}px}}"
        f".bar{{width:{u(10)}px;background:{page.color('accent')};transform-origin:50% 100%;flex:none}}"
        f".pan{{background:{page.color('panel')};padding:{u(18)}px {u(30)}px {u(20)}px;min-width:0;"
        f"text-align:{'right' if right else 'left'}}}"
        f".nm{{font-size:{u(52)}px;font-weight:700;line-height:1.15;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}}"
        f".rl{{font-size:{u(32)}px;font-weight:400;line-height:1.25;margin-top:{u(4)}px;opacity:0.86;white-space:nowrap;"
        f"overflow:hidden;text-overflow:ellipsis}}")
    role = f'<div class="rl fit" data-size="{u(32)}" id="rl">{esc(spec["role"])}</div>' if spec["role"] else ""
    page.body.append(f'<div class="lt"><div class="bar" id="bar"></div><div class="pan" id="pan">'
                     f'<div class="nm fit" data-size="{u(52)}" id="nm">{esc(spec["name"])}</div>{role}</div></div>')
    clip = "clipl" if right else "clipr"
    shift = u(24) if right else -u(24)
    page.track("bar", "sy", 0.0, 0.3, 0.0, 1.0)
    page.track("pan", clip, 0.18, 0.68, 100.0, 0.0)
    page.track("pan", clip, page.end - OUT_S, page.end - 0.05, 0.0, 100.0, "in")
    page.track("nm", "o", 0.32, 0.72, 0.0, 1.0)
    page.track("nm", "tx", 0.32, 0.72, shift, 0.0)
    if role:
        page.track("rl", "o", 0.46, 0.9, 0.0, 0.86)
    page.track("bar", "sy", page.end - 0.25, page.end, 1.0, 0.0, "in")
    page.leave()
    return 0.9 if role else 0.72


def _card(page, title, footer, example, wide=0.76, tall=None):
    """The dark panel a chart, number or map sits on. Returns the inner box (x, y, width, height) for the drawing."""
    u = page.px
    card_w = round(page.w * (0.88 if page.portrait else wide))
    top_limit = round(page.h * (0.14 if page.portrait else 0.09))
    room = page.safe_bottom - round(page.h * 0.02) - top_limit
    card_h = min(room, round(page.h * (tall if tall else (0.46 if page.portrait else 0.74))))
    left = (page.w - card_w) // 2
    top = top_limit + (room - card_h) // 2
    pad = u(44)
    title_h = u(76) if title else 0
    foot_h = u(52)
    tag = (f'<span class="tag">{esc(EXAMPLE_TAG)}</span>' if example else f'<span class="src">{esc(footer)}</span>')
    page.css.append(
        f".card{{position:absolute;left:{left}px;top:{top}px;width:{card_w}px;height:{card_h}px;box-sizing:border-box;"
        f"background:{page.color('panel')};border-radius:{u(26)}px;padding:{pad}px;transform-origin:50% 50%}}"
        f".ct{{height:{title_h}px;font-size:{u(44)}px;font-weight:700;line-height:1.1;white-space:nowrap;overflow:hidden;"
        f"text-overflow:ellipsis}}"
        f".foot{{position:absolute;left:{pad}px;right:{pad}px;bottom:{u(26)}px;height:{u(34)}px;display:flex;align-items:center;"
        f"font-size:{u(24)}px;line-height:1}}"
        f".src{{color:{page.color('muted')};white-space:nowrap;overflow:hidden;text-overflow:ellipsis}}"
        f".tag{{background:{page.color('accent')};color:#111111;font-weight:700;letter-spacing:0.08em;"
        f"padding:{u(6)}px {u(12)}px;border-radius:{u(6)}px}}"
        f".plot{{position:absolute;left:{pad}px;top:{pad + title_h}px}}")
    head = f'<div class="ct fit" data-size="{u(44)}">{esc(title)}</div>' if title else ""
    page.track("card", "o", 0.0, 0.35, 0.0, 1.0)
    page.track("card", "s", 0.0, 0.4, 0.96, 1.0)
    page.track("card", "o", page.end - OUT_S, page.end, 1.0, 0.0, "in")
    inner_w = card_w - 2 * pad
    inner_h = card_h - 2 * pad - title_h - foot_h
    return head, f'<div class="foot">{tag}</div>', inner_w, inner_h


def _bar_chart(page):
    spec, u = page.layer["spec"], page.px
    head, foot, cw, ch = _card(page, spec["title"], footer_text(spec), spec["example_data"])
    bars = spec["bars"]
    row = min(u(92), ch / len(bars))
    thick = round(row * 0.52, 2)
    label_w = round(cw * (0.30 if not page.portrait else 0.34))
    value_w = round(cw * 0.22)
    gap = u(18)
    track_w = cw - label_w - value_w - gap
    top_off = (ch - row * len(bars)) / 2
    biggest = max(bar["value"] for bar in bars)
    fs = min(u(34), round(row * 0.42, 2))
    page.css.append(
        f".row{{position:absolute;left:0;width:{cw}px;height:{row}px}}"
        f".lab{{position:absolute;left:0;top:0;width:{label_w}px;height:{row}px;font-size:{fs}px;display:flex;"
        f"align-items:center}}"
        f".lab span{{line-height:1.12;display:-webkit-box;-webkit-box-orient:vertical;-webkit-line-clamp:2;overflow:hidden}}"
        f".bar{{position:absolute;left:{label_w + gap}px;top:{(row - thick) / 2}px;height:{thick}px;border-radius:{u(6)}px;"
        f"transform-origin:0 50%}}"
        f".val{{position:absolute;top:0;height:{row}px;line-height:{row}px;font-size:{fs}px;font-weight:700;"
        f"font-variant-numeric:tabular-nums;white-space:nowrap;opacity:0}}")
    rows, landed = [], 0.0
    for i, bar in enumerate(bars):
        width = max(2.0, round(track_w * bar["value"] / biggest, 2))
        hot = not spec["highlight"] or bar["label"] == spec["highlight"]
        color = page.color("accent") if hot else page.color("muted")
        bid, vid = page.new_id(), page.new_id()
        t0 = 0.4 + i * 0.12
        t1 = t0 + 0.8
        page.track(bid, "sx", t0, t1, 0.0, 1.0)
        if bar["display"] == format_value(bar["value"], **spec["format"]):
            # The figure counts up beside its bar and lands on the exact words the plan gave.
            page.track(vid, "o", t0, t0 + 0.25, 0.0, 1.0)
            page.track(vid, "num", t0, t1, 0.0, bar["value"], fmt=spec["format"], final=bar["display"])
        else:
            # Words written by hand, such as "$1.2bn", cannot be counted to, so they arrive whole.
            page.track(vid, "o", t1 - 0.3, t1, 0.0, 1.0)
        landed = max(landed, t1)
        rows.append(
            f'<div class="row" style="top:{round(top_off + i * row, 2)}px"><div class="lab"><span>{esc(bar["label"])}</span></div>'
            f'<div class="bar" id="{bid}" style="width:{width}px;background:{color}"></div>'
            f'<div class="val" id="{vid}" style="left:{round(label_w + gap + width + u(14), 2)}px">{esc(bar["display"])}</div></div>')
    page.body.append(f'<div class="card" id="card">{head}<div class="plot" style="width:{cw}px;height:{ch}px">'
                     f'{"".join(rows)}</div>{foot}</div>')
    return landed


def _line_chart(page):
    spec, u = page.layer["spec"], page.px
    head, foot, cw, ch = _card(page, spec["title"], footer_text(spec), spec["example_data"])
    fs = u(26)
    legend_h = u(44) if len(spec["series"]) > 1 else 0
    longest = max(len(t["display"]) for t in spec["ticks"])
    left = round(longest * fs * 0.62 + u(18), 2)
    right, top, bottom = u(40), u(16) + legend_h, round(fs * 2.0, 2)
    pw, ph = cw - left - right, ch - top - bottom
    low, high = spec["y_min"], spec["y_max"]
    n = len(spec["x"])

    def xy(index, value):
        return (round(left + pw * index / (n - 1), 2), round(top + ph * (1 - (value - low) / (high - low)), 2))

    parts = []
    for tick in spec["ticks"]:
        _, y = xy(0, tick["value"])
        parts.append(f'<line x1="{left}" y1="{y}" x2="{left + pw}" y2="{y}" stroke="{page.color("muted")}" '
                     f'stroke-width="{max(1, u(1.5))}" opacity="0.5"/>'
                     f'<text x="{left - u(14)}" y="{y + fs * 0.35}" text-anchor="end" font-size="{fs}" '
                     f'fill="{page.color("ink")}" opacity="0.8">{esc(tick["display"])}</text>')
    every = max(1, math.ceil(n / 8))
    for i, label in enumerate(spec["x"]):
        if i % every == 0 or i == n - 1 and (n - 1) % every > every / 2:
            x, _ = xy(i, low)
            parts.append(f'<text x="{x}" y="{top + ph + fs * 1.5}" text-anchor="middle" font-size="{fs}" '
                         f'fill="{page.color("ink")}" opacity="0.8">{esc(label)}</text>')
    draw0, draw_len = 0.5, min(1.6, max(0.8, page.seconds * 0.3))
    landed = draw0 + draw_len
    legend = []
    for s, series in enumerate(spec["series"]):
        color = page.color(SERIES_COLORS[s])
        points = [xy(i, v) for i, v in enumerate(series["values"])]
        lengths = [0.0]
        for a, b in zip(points, points[1:]):
            lengths.append(lengths[-1] + math.hypot(b[0] - a[0], b[1] - a[1]))
        total = lengths[-1] or 1.0
        lid = page.new_id()
        d = "M" + "L".join(f"{x},{y}" for x, y in points)
        parts.append(f'<path id="{lid}" d="{d}" pathLength="1" fill="none" stroke="{color}" stroke-width="{u(6)}" '
                     f'stroke-linecap="round" stroke-linejoin="round" stroke-dasharray="1 1" stroke-dashoffset="1"/>')
        page.track(lid, "dash", draw0, draw0 + draw_len, 1.0, 0.0, "linear")
        for (x, y), run in zip(points, lengths):
            did = page.new_id()
            parts.append(f'<circle id="{did}" class="dot" cx="{x}" cy="{y}" r="{u(8)}" fill="{color}"/>')
            when = draw0 + draw_len * run / total
            page.track(did, "s", when - 0.02, when + 0.2, 0.0, 1.0)
        if series["name"]:
            legend.append(f'<span class="lg"><i style="background:{color}"></i>{esc(series["name"])}</span>')
    if spec["callout"]:
        call = spec["callout"]
        x, y = xy(call["point"], spec["series"][call["line"]]["values"][call["point"]])
        text = call["text"]
        box_w, box_h = round(len(text) * fs * 0.68 + u(36), 2), round(fs * 1.9, 2)
        bx = min(max(left, x - box_w / 2), left + pw - box_w)
        by = y - box_h - u(26) if y - box_h - u(26) > top - u(10) else y + u(26)
        cid = page.new_id()
        parts.append(
            f'<g id="{cid}" opacity="0"><circle cx="{x}" cy="{y}" r="{u(18)}" fill="none" stroke="{page.color("accent")}" '
            f'stroke-width="{u(4)}"/><rect x="{round(bx, 2)}" y="{round(by, 2)}" width="{box_w}" height="{box_h}" rx="{u(8)}" '
            f'fill="{page.color("accent")}"/><text x="{round(bx + box_w / 2, 2)}" y="{round(by + box_h / 2 + fs * 0.36, 2)}" '
            f'text-anchor="middle" font-size="{fs}" font-weight="700" fill="#111111">{esc(text)}</text></g>')
        page.track(cid, "o", landed, landed + 0.35, 0.0, 1.0)
        landed += 0.35
    page.css.append(
        f".dot{{transform-box:fill-box;transform-origin:50% 50%}}"
        f".legend{{position:absolute;right:0;top:0;height:{legend_h}px;display:flex;gap:{u(28)}px;font-size:{u(26)}px;align-items:center}}"
        f".lg i{{display:inline-block;width:{u(22)}px;height:{u(6)}px;border-radius:{u(3)}px;margin-right:{u(10)}px;vertical-align:middle}}"
        f"svg text{{font-family:inherit;font-variant-numeric:tabular-nums}}")
    legend_html = f'<div class="legend">{"".join(legend)}</div>' if legend_h else ""
    page.body.append(
        f'<div class="card" id="card">{head}<div class="plot" style="width:{cw}px;height:{ch}px">{legend_html}'
        f'<svg width="{cw}" height="{ch}" viewBox="0 0 {cw} {ch}" xmlns="http://www.w3.org/2000/svg">{"".join(parts)}</svg>'
        f'</div>{foot}</div>')
    return landed


def _stat(page):
    spec, u = page.layer["spec"], page.px
    size = u(190 if not page.portrait else 170)
    width = page.w - 2 * page.mx
    top = round(page.h * 0.12)
    height = page.safe_bottom - top
    panel = (f"background:{page.color('panel')};border-radius:{u(26)}px;padding:{u(40)}px {u(72)}px {u(34)}px;"
             if spec["panel"] else f"text-shadow:0 {u(2)}px {u(20)}px rgba(0,0,0,0.6);")
    tag = (f'<span class="tag">{esc(EXAMPLE_TAG)}</span>' if spec["example_data"]
           else f'<span class="src">{esc(footer_text(spec))}</span>')
    page.css.append(
        f".zone{{position:absolute;left:{page.mx}px;top:{top}px;width:{width}px;height:{height}px;display:flex;"
        f"align-items:center;justify-content:center}}"
        f".sbox{{display:flex;flex-direction:column;align-items:center;text-align:center;max-width:100%;{panel}transform-origin:50% 50%}}"
        f".big{{font-size:{size}px;font-weight:700;line-height:1.05;font-variant-numeric:tabular-nums;white-space:nowrap;"
        f"max-width:100%;overflow:hidden;text-overflow:ellipsis;"
        f"letter-spacing:-0.02em;color:{page.color('accent')}}}"
        f".lbl{{font-size:{u(44)}px;line-height:1.2;margin-top:{u(10)}px;text-wrap:balance;opacity:0}}"
        f".sfoot{{margin-top:{u(26)}px;font-size:{u(24)}px;line-height:1;min-height:{u(34)}px;display:flex;align-items:center}}"
        f".src{{color:{page.color('muted')}}}"
        f".tag{{background:{page.color('accent')};color:#111111;font-weight:700;letter-spacing:0.08em;"
        f"padding:{u(6)}px {u(12)}px;border-radius:{u(6)}px;text-shadow:none}}")
    label = f'<div class="lbl" id="lbl">{esc(spec["label"])}</div>' if spec["label"] else ""
    page.body.append(f'<div class="zone"><div class="sbox" id="card"><div class="big fit" data-size="{size}" data-final="{esc(spec["display"])}" id="big">{esc(spec["display"])}</div>'
                     f'{label}<div class="sfoot">{tag}</div></div></div>')
    page.track("card", "o", 0.0, 0.35, 0.0, 1.0)
    page.track("card", "s", 0.0, 0.4, 0.94, 1.0)
    page.track("card", "o", page.end - OUT_S, page.end, 1.0, 0.0, "in")
    t0, t1 = 0.25, 0.25 + min(1.6, max(0.6, page.seconds * 0.35))
    if spec["display"] == format_value(spec["value"], **spec["format"]):
        page.track("big", "num", t0, t1, spec["from"], spec["value"], fmt=spec["format"], final=spec["display"])
    else:
        t1 = t0 + 0.5
        page.track("big", "o", t0, t1, 0.0, 1.0)
        page.track("big", "s", t0, t1, 0.9, 1.0)
    if label:
        page.track("lbl", "o", t1 - 0.2, t1 + 0.3, 0.0, 1.0)
        t1 += 0.3
    return t1


def _map(page):
    spec, u = page.layer["spec"], page.px
    where = f"Layer {page.layer['n']} ({page.layer['id']})"
    try:
        regions = ml_geo.load_regions(spec["outline"])
    except ml_geo.GeoError as exc:
        raise PlanError(f"{where}: {exc}") from None
    missing = ml_geo.missing_names(regions, spec["highlight"])
    if missing:
        raise PlanError(f"{where}: the outline has no region called {', '.join(repr(m) for m in missing)}. "
                        f"Names must match the outline exactly, for example \"United States of America\".")
    head, foot, cw, ch = _card(page, spec["title"], footer_text(spec), spec["example_data"])
    if not spec["backdrop"]:
        page.css.append(".card{background:transparent !important}")
    bounds = ml_geo.view_bounds(regions, spec["bounds"], spec["highlight"], spec["pins"])
    proj = ml_geo.Projection(bounds, cw, ch)
    parts, hot = [], []
    stroke = max(1, u(1.5))
    for name, d in ml_geo.region_paths(regions, proj):
        if name in spec["highlight"]:
            hid = page.new_id()
            hot.append(f'<path id="{hid}" d="{d}" fill="{page.color("accent")}" stroke="{page.color("ink")}" '
                       f'stroke-width="{stroke}" stroke-linejoin="round" opacity="0"/>')
            page.track(hid, "o", 0.5, 1.1, 0.0, 1.0)
        parts.append(f'<path d="{d}" fill="{page.color("land")}" stroke="{page.color("muted")}" stroke-width="{stroke}" '
                     f'stroke-linejoin="round"/>')
    parts += hot
    landed = 1.1 if hot else 0.5
    points = [proj.point(pin["lon"], pin["lat"]) for pin in spec["pins"]]
    for (x, y), pin in zip(points, spec["pins"]):
        if not (0 <= x <= cw and 0 <= y <= ch):
            raise PlanError(f"{where}: the pin \"{pin['label']}\" at lon {pin['lon']}, lat {pin['lat']} is outside the "
                            f"map's view. Widen \"bounds\" or correct the place.")
    pin0, step = landed + 0.1, 0.28
    if spec["route"]:
        rid = page.new_id()
        d = "M" + "L".join(f"{round(x, 1)},{round(y, 1)}" for x, y in points)
        parts.append(f'<path id="{rid}" d="{d}" pathLength="1" fill="none" stroke="{page.color("ink")}" '
                     f'stroke-width="{u(4)}" stroke-linecap="round" stroke-linejoin="round" stroke-dasharray="1 1" '
                     f'stroke-dashoffset="1"/>')
        page.track(rid, "dash", pin0, pin0 + step * (len(points) - 1) + 0.2, 1.0, 0.0, "inout")
    fs = u(28)
    for i, ((x, y), pin) in enumerate(zip(points, spec["pins"])):
        pid, tid = page.new_id(), page.new_id()
        flip = x > cw * 0.72
        tx = x - u(20) if flip else x + u(20)
        parts.append(
            f'<circle id="{pid}" class="dot" cx="{round(x, 1)}" cy="{round(y, 1)}" r="{u(11)}" fill="{page.color("accent")}" '
            f'stroke="#111111" stroke-width="{u(3)}"/>'
            f'<text id="{tid}" x="{round(tx, 1)}" y="{round(y + fs * 0.35, 1)}" text-anchor="{"end" if flip else "start"}" '
            f'font-size="{fs}" font-weight="700" fill="{page.color("ink")}" stroke="#111111" stroke-width="{u(6)}" '
            f'paint-order="stroke" stroke-linejoin="round" opacity="0">{esc(pin["label"])}</text>')
        t0 = pin0 + i * step
        page.track(pid, "s", t0, t0 + 0.3, 0.0, 1.0)
        page.track(tid, "o", t0 + 0.1, t0 + 0.4, 0.0, 1.0)
        landed = max(landed, t0 + 0.4)
    page.css.append(".dot{transform-box:fill-box;transform-origin:50% 50%}svg text{font-family:inherit}")
    page.body.append(
        f'<div class="card" id="card">{head}<div class="plot" style="width:{cw}px;height:{ch}px;overflow:hidden">'
        f'<svg width="{cw}" height="{ch}" viewBox="0 0 {cw} {ch}" xmlns="http://www.w3.org/2000/svg">{"".join(parts)}</svg>'
        f'</div>{foot}</div>')
    return landed


def _transition(page):
    spec = page.layer["spec"]
    w, h, f = page.w, page.h, page.frame
    mid = page.seconds / 2.0
    cover, clear = mid - f, mid + f      # the frame is fully covered between these two moments
    color, kind, direction = spec["color"], spec["style"], spec["direction"]
    across = direction in ("left", "right")
    sign = 1 if direction in ("right", "down") else -1
    prop, span = ("tx", w) if across else ("ty", h)
    full = f"position:absolute;left:0;top:0;width:{w}px;height:{h}px;background:{color}"
    if kind == "wipe":
        page.body.append(f'<div id="p" style="{full}"></div>')
        page.track("p", prop, 0.0, cover, -sign * span, 0.0, "inout")
        page.track("p", prop, clear, page.end, 0.0, sign * span, "inout")
    elif kind in ("dip", "flash"):
        peak = 1.0 if kind == "dip" else 0.92
        page.body.append(f'<div id="p" style="{full};opacity:0"></div>')
        page.track("p", "o", 0.0, cover, 0.0, peak, "in" if kind == "flash" else "inout")
        page.track("p", "o", clear, page.end, peak, 0.0, "out" if kind == "flash" else "inout")
    elif kind == "bars":
        count = 6
        lead = cover * 0.4 / (count - 1)
        tail = (page.end - clear) * 0.4 / (count - 1)
        for i in range(count):
            ident = page.new_id()
            if across:   # upright strips that drop in turn
                size = math.ceil(w / count) + 1
                box = f"left:{i * math.ceil(w / count)}px;top:0;width:{size}px;height:{h}px"
                move, far = "ty", h
            else:        # level strips that slide in turn
                size = math.ceil(h / count) + 1
                box = f"left:0;top:{i * math.ceil(h / count)}px;width:{w}px;height:{size}px"
                move, far = "tx", w
            order = i if sign > 0 else count - 1 - i
            page.body.append(f'<div id="{ident}" style="position:absolute;{box};background:{color}"></div>')
            page.track(ident, move, order * lead, order * lead + cover * 0.6, -far, 0.0, "inout")
            page.track(ident, move, clear + order * tail, clear + order * tail + (page.end - clear) * 0.6, 0.0, far, "inout")
    else:  # iris: a round window that closes on the middle of the frame and opens again
        wide = math.hypot(w, h) * 1.06
        page.body.append(
            f'<div id="p" style="position:absolute;left:{w / 2}px;top:{h / 2}px;border-radius:50%;'
            f'box-shadow:0 0 0 {math.ceil(wide)}px {color}"></div>')
        page.track("p", "hole", 0.0, cover, wide, 0.0, "inout")
        page.track("p", "hole", clear, page.end, 0.0, wide, "inout")
    return mid


DRAW = {"title": _title, "lower_third": _lower_third, "bar_chart": _bar_chart, "line_chart": _line_chart,
        "stat": _stat, "map": _map, "transition": _transition}


def compose_layer(plan, layer):
    """One layer as (index.html text, [(font file, name inside assets/)], the second its content has landed)."""
    page = Page(plan, layer)
    assets = []
    font_rules, family = _font_css(plan["style"], assets)
    landed = DRAW[layer["kind"]](page)
    landed = round(min(max(0.0, landed), page.end - OUT_S if layer["kind"] != "transition" else page.end), 4)
    tracks = json.dumps(page.tracks, ensure_ascii=True, separators=(",", ":")).replace("</", "<\\/")
    seconds = f"{layer['seconds']:.6f}".rstrip("0").rstrip(".")
    doc = (
        "<!doctype html>\n<html lang=\"en\"><head><meta charset=\"utf-8\">"
        f"<title>{esc(layer['id'])}</title><style>"
        f"{font_rules}"
        "html,body{margin:0;padding:0;background:transparent}"
        f"#stage{{position:absolute;left:0;top:0;width:{page.w}px;height:{page.h}px;overflow:hidden;background:transparent;"
        f"font-family:{family};color:{page.color('ink')};-webkit-font-smoothing:antialiased}}"
        f"#all{{position:absolute;left:0;top:0;width:{page.w}px;height:{page.h}px}}"
        f"{''.join(page.css)}</style></head><body>\n"
        f"<div id=\"stage\" data-composition-id=\"{esc(layer['id'])}\" data-start=\"0\" data-duration=\"{seconds}\" "
        f"data-width=\"{page.w}\" data-height=\"{page.h}\"><div id=\"all\">{''.join(page.body)}</div></div>\n"
        f"<script>var TRACKS={tracks};{RUNTIME_JS}</script>\n</body></html>\n")
    return doc, assets, landed, page.tracks


def build(plan, work):
    """Write every layer's page under <work>/layers/<id>/ and the list of them to <work>/build.json."""
    work = Path(work)
    root = work / "layers"
    entries = []
    for layer in plan["layers"]:
        doc, assets, landed, _ = compose_layer(plan, layer)
        folder = root / layer["id"]
        if folder.exists():
            shutil.rmtree(folder)
        folder.mkdir(parents=True)
        (folder / "index.html").write_text(doc, encoding="utf-8")
        digest = hashlib.sha256(doc.encode("utf-8"))
        if assets:
            (folder / "assets").mkdir()
            for src, name in assets:
                shutil.copyfile(src, folder / "assets" / name)
                digest.update(Path(src).read_bytes())
        spec = layer["spec"]
        entries.append({
            "id": layer["id"], "kind": layer["kind"], "start_frame": layer["start_frame"], "frames": layer["frames"],
            "start_s": round(layer["start_s"], 6), "end_s": round(layer["end_s"], 6), "landed_s": landed,
            "texts": shown_texts(layer), "example_data": bool(spec.get("example_data", False)),
            "source": spec.get("source", ""), "page": str(Path("layers") / layer["id"] / "index.html"),
            "page_sha256": digest.hexdigest()})
    manifest = {"piece": plan["piece"], "width": plan["width"], "height": plan["height"], "fps": plan["fps_text"],
                "captions": plan["captions"], "layers": entries}
    work.mkdir(parents=True, exist_ok=True)
    (work / "build.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest
