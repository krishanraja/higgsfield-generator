# The kinds of layer

Each kind below lists its own settings. Every layer also has `kind`, `id`, `at` or `cut`, and `duration`, which `layer-plan.md` describes.

Every name, figure and place in the examples on this page is example data, made up to show the format.

## Figures and their source

`bar_chart`, `line_chart`, `stat` and `map` show data, so each must carry one of these two settings:

| Setting | What it does |
|---|---|
| `source` | The place the figures came from, up to 90 characters. The layer prints it as "Source: ..." in small words at its foot. |
| `example_data` | `true` when the figures are made up for a test. The layer prints `EXAMPLE DATA` on screen in place of a source, and the receipt marks the video as a test. |

A data layer with neither is refused. A layer with both is refused.

A figure is shown with these settings, which the three chart kinds and `stat` share:

| Setting | What it does | Default |
|---|---|---|
| `decimals` | How many decimal places, 0 to 4. | 0 |
| `prefix` | Words or a sign before the figure, such as `"$"`. | none |
| `suffix` | A unit after it. Its spacing is kept: `" km"` shows a gap and `"%"` shows none. | none |
| `thousands` | `false` to drop the commas in large figures. | `true` |

A figure is rounded the way a person rounds the number as written: 0.125 to two places is 0.13. The `check` command prints the exact words each figure will be shown as.

## title

Large words, with an optional second line.

```json
{"kind": "title", "at": 0.5, "duration": 4, "text": "Example title", "sub": "Example subtitle",
 "position": "center", "animation": "words"}
```

| Setting | What it does | Default |
|---|---|---|
| `text` | The title, up to 120 characters. Required. Long titles wrap onto more lines. | |
| `sub` | A smaller second line. | none |
| `position` | `center`, `top` or `bottom`. | `center` |
| `animation` | `rise` moves the title up into place, `fade` only fades it, `words` brings the words in one after another. | `rise` |
| `backing` | `true` puts the dark panel behind the words, for footage too busy to read over. | `false` |

## lower_third

A name and a role near the bottom of the frame, above where captions go.

```json
{"kind": "lower_third", "at": {"block": 2, "offset": 1}, "duration": 5, "name": "Example Name",
 "role": "Example role, Example Organisation", "side": "left"}
```

| Setting | What it does | Default |
|---|---|---|
| `name` | The name, up to 60 characters. Required. | |
| `role` | The second line, up to 80 characters. | none |
| `side` | `left` or `right`. | `left` |

## bar_chart

Level bars, one for each amount, each drawn in proportion to its value.

```json
{"kind": "bar_chart", "at": 20.5, "duration": 7, "title": "Example chart of made-up units",
 "bars": [{"label": "Example A", "value": 42.5}, {"label": "Example B", "value": 31.0}],
 "highlight": "Example A", "decimals": 1, "suffix": " units", "example_data": true}
```

| Setting | What it does |
|---|---|
| `bars` | One to eight bars. Each has a `label` and a `value` of zero or more. Required. |
| `display` | Inside a bar: the exact words to show for its figure, such as `"$1.2bn"`, in place of the formatted number. The bar is still drawn from `value`. |
| `highlight` | The label of the one bar to draw in the accent colour. The others are drawn muted. Without it every bar is accent. |
| `title` | A heading on the panel. |

The figure beside each bar counts up as the bar grows and lands on its exact words. A figure written by hand with `display` cannot be counted to, so it arrives whole.

## line_chart

One to three lines over a shared set of steps along the bottom.

```json
{"kind": "line_chart", "at": 30.5, "duration": 7, "title": "Example trend of made-up values",
 "x": ["Step 1", "Step 2", "Step 3", "Step 4"],
 "series": [{"name": "Example line one", "values": [10, 14, 13, 19]}],
 "callout": {"line": 1, "point": 4}, "example_data": true}
```

| Setting | What it does |
|---|---|
| `x` | The labels along the bottom, 2 to 24. Numbers such as years are allowed. Required. |
| `series` | One to three lines. Each has `values`, one for each label in `x`, and a `name`. The name is required when there is more than one line. Required. |
| `y_min`, `y_max` | The range of the upright axis. They must cover every value. Without them the axis starts at zero, or at the lowest value when one is below zero, and ends at the highest. |
| `callout` | Marks one point with a ring and a label. `point` counts along `x` from 1. `line` counts the lines from 1 and defaults to 1. `text` is the label; without it the point's own figure is shown. |
| `title` | A heading on the panel. |

The axis is given round values that cover the data, and each is printed by `check`. Each point is drawn at its exact height. When there are more than eight labels, only some are printed along the bottom so they do not collide.

## stat

One large figure with a line of words under it.

```json
{"kind": "stat", "at": 41, "duration": 5, "value": 1234.5, "decimals": 1, "suffix": " km",
 "label": "Example distance, made up", "example_data": true}
```

| Setting | What it does | Default |
|---|---|---|
| `value` | The figure. Required. | |
| `from` | The figure the count starts at. | 0 |
| `display` | The exact words to show in place of the formatted number, such as `"$1.2bn"`. It then arrives whole, without counting. | none |
| `label` | The line of words under the figure. | none |
| `panel` | `false` drops the dark panel and puts the figure straight over the footage. | `true` |

The figure counts up and lands on its exact words. `check` prints them.

## map

Land outlines, with regions picked out, places pinned and a route drawn between them.

```json
{"kind": "map", "at": 50.5, "duration": 8, "title": "Example route between two made-up stops",
 "bounds": [-12, 34, 32, 62], "highlight": ["Germany"],
 "pins": [{"label": "Example stop one", "lon": -3.7, "lat": 40.4},
          {"label": "Example stop two", "lon": 13.4, "lat": 52.5}],
 "route": true, "example_data": true}
```

| Setting | What it does | Default |
|---|---|---|
| `bounds` | The view, as west, south, east, north in degrees. | A fit around the highlights and pins |
| `highlight` | Up to 20 region names to fill in the accent colour. A name must match the outline exactly. | none |
| `pins` | Up to 12 places. Each has a `label`, a `lon` and a `lat` in degrees. East and north are positive. | none |
| `route` | `true` draws a line through the pins in the order listed. | `false` |
| `outline` | The outline file: `builtin:countries-110m`, or the path of a GeoJSON or TopoJSON file of polygons. | `builtin:countries-110m` |
| `backdrop` | `false` drops the dark panel and draws the land straight over the footage. | `true` |
| `title` | A heading on the panel. | none |

A map needs at least one of `bounds`, `highlight` or `pins`, or it has nothing to frame.

A pin lands on its exact place. The map is drawn flat, with degrees east-west narrowed to suit the middle latitude of the view, which keeps shapes true for a country or a continent. It is not meant for a view that reaches a pole.

The built-in outline holds 177 countries, drawn for whole-continent and whole-world views. Its names are Natural Earth's, in English: for example `United States of America`, `United Kingdom`, `Czechia`, `Dem. Rep. Congo`. A name the outline does not hold is refused by `check`, which is how a wrong spelling is caught. `data/NOTICE.md` in this skill says where the outline comes from and how it treats disputed borders.

Give `bounds` yourself when:

- a country has land far from its main part, because the fit will include it. France includes French Guiana, so a fit around France spans the Atlantic;
- the view needs a closer look than whole countries. The built-in outline is too coarse for a city or a small region, so supply a finer outline file with `outline`.

East may pass 180, up to 190, so that the far east of Russia can be shown in one piece.

## transition

A cover that crosses the frame, so the picture changes behind it instead of on a hard cut.

```json
{"kind": "transition", "cut": 2, "style": "wipe", "direction": "right", "color": "#101418"}
```

| Setting | What it does | Default |
|---|---|---|
| `style` | `wipe` is one panel sliding across. `dip` fades to the colour and back. `bars` is six strips, one after another. `iris` is a round window that closes and opens. `flash` is a quick bright flash that never fully hides the picture. | `wipe` |
| `direction` | `left`, `right`, `up` or `down`. `dip`, `iris` and `flash` ignore it. | `right` |
| `color` | The colour of the cover. | black, or white for `flash` |
| `duration` | From 0.3 seconds. | 0.8 |

Place it with `"cut": N` to centre it on the join after block N, or with `"at"` in seconds. The frame is fully covered for the three frames around the middle of the transition, which is where the join falls when `cut` is used.

A transition does not change the video's cuts or its length. It only hides a join that is already there.
