# The layer plan

A layer plan is one JSON file. It lists the graphics to lay over a finished video, the exact words and figures each one shows, and when each appears. This page describes the file as a whole and how timing works. The settings of each kind of layer are in `layer-kinds.md`.

Every name, figure and place in the examples on this page is example data, made up to show the format.

## A small plan

```json
{
  "piece": "example-piece",
  "captions": true,
  "layers": [
    {"id": "opening", "kind": "title", "at": 0.5, "duration": 4, "text": "Example title", "sub": "Example subtitle"},
    {"id": "speaker", "kind": "lower_third", "at": {"block": 2, "offset": 1}, "duration": 5,
     "name": "Example Name", "role": "Example role"},
    {"id": "join-1", "kind": "transition", "cut": 1}
  ]
}
```

## Settings for the whole plan

| Setting | What it is |
|---|---|
| `layers` | The list of layers. Required. Up to 40. |
| `piece` | The name of the piece. It is written into the receipt. |
| `captions` | `true` when captions will be burned onto the video afterwards. Layers then keep out of the bottom fifth of the frame, where the captions go. The default is `false`. |
| `style` | Colours and font for every layer. See below. |
| `canvas` | The size and frame rate, as `{"width": 1920, "height": 1080, "fps": 24}`. Needed only when no video is given to `check` or `build`. With a video, its own size and frame rate are used. |
| `note` | Any words for a person reading the file. The scripts ignore it. |

A setting the scripts do not know is refused by name, so a typing slip is never silently ignored.

## Settings every layer has

| Setting | What it is |
|---|---|
| `kind` | One of `title`, `lower_third`, `bar_chart`, `line_chart`, `stat`, `map`, `transition`. |
| `id` | A short name in lower-case letters, digits, hyphens or underscores. It names the layer's files and its line in the receipt. When left out, one is made from the kind and the layer's place in the list. |
| `at` | When the layer starts. See "Timing". |
| `cut` | For a transition only, in place of `at`: the number of the join to sit on. See "Timing". |
| `duration` | How long it stays, in seconds, from 1 to 60. A transition may be as short as 0.3 and defaults to 0.8. |

## Timing

A layer's start is given in one of three ways.

1. **Seconds from the start of the video**: `"at": 12.5`.
2. **A block and an offset**: `"at": {"block": 3, "offset": 1.5}` starts one and a half seconds into the third block. Blocks are numbered from 1. This needs the assembly receipt that the faceless-video skill writes beside its video, `<video>.assembly.json`. The scripts find it by themselves when it sits beside the video; otherwise pass `--assembly`.
3. **A join, for a transition only**: `"cut": 2` centres the transition on the join after the second block, so the picture changes while the frame is fully covered. This also needs the assembly receipt.

The faceless-video skill has four assembly scripts, and their receipts do not all say where blocks start:

| The video came from | What a block is | Placing by block or join |
|---|---|---|
| `assemble_blocks.sh` | One clip with its narration. The last block can be shorter. | Works. |
| `assemble_final.sh` | One clip with its narration. Every block is the same length. | Works. |
| `assemble_slides.sh`, with one narration take for each beat | One beat. Beats differ in length, and each starts where the receipt says. | Works. Block 3 is the third beat. |
| `assemble_slides.sh`, frame by frame over one narration | The receipt lists frames, not blocks. | Give seconds with `"at"`. |
| `assemble_partial_edit.sh` | The receipt lists the patched stretches, not blocks. | Give seconds with `"at"`. |

A receipt that gives no blocks never stops a plan that uses only seconds. A layer that names a block in such a video is refused, and the message names the script the receipt came from. To leave a receipt unread, pass `--no-assembly`.

Every start and length is moved to the nearest whole frame of the video. The `check` command prints the times it will use.

A layer is fully clear on its first and last frame. It arrives over about half a second and leaves over a little less, so give a layer that must be read at least three seconds.

The plan check refuses:

- a layer that would end after the video does;
- two layers on screen at once in the same part of the frame. A title at `"position": "top"` and a lower third can share the screen; two charts cannot. A transition may cross anything.

## Style

```json
{"style": {"accent": "#35D0A5", "panel": "rgba(12,14,18,0.86)", "font_file": "fonts/Example-Regular.ttf",
           "font_file_bold": "fonts/Example-Bold.ttf"}}
```

| Setting | What it is | Default |
|---|---|---|
| `ink` | The colour of words. | `#FFFFFF` |
| `accent` | The colour of the highlighted bar, the first line, the big number, pins and the title's rule. | `#FFD23F` |
| `muted` | The colour of bars that are not highlighted, grid lines and source lines. | `rgba(255,255,255,0.45)` |
| `panel` | The dark panel behind charts, numbers, maps and lower thirds. | `rgba(12,14,18,0.86)` |
| `land` | The colour of land on a map. | `rgba(255,255,255,0.20)` |
| `font` | `sans-serif`, `serif` or `monospace`: a font already on the machine. | `sans-serif` |
| `font_file` | A `.ttf`, `.otf`, `.woff` or `.woff2` file to use instead. A path is read from the plan's own folder. | none |
| `font_file_bold` | The bold face of the same font. Without it the browser thickens the regular face. | none |

A colour is written as `#RGB`, `#RRGGBB`, `#RRGGBBAA`, `rgb(r,g,b)` or `rgba(r,g,b,a)`. Nothing else is accepted.

A font is never named by its family, such as "Inter". The renderer would fetch a named font from Google's font service, and this skill reaches no service. To use a brand font, give its file. Check the font's licence allows it to be used in video.

The size of words follows the size of the video. There is no font-size setting: the layouts are fixed so that words stay readable on a phone.

## Checking a plan

```bash
python3 "$SKILL_DIR/scripts/motion_layer.py" check --plan layers.json --video final.mp4
```

`check` needs only Python, and FFmpeg when a video is given. It prints every layer with its times, then one line starting `shows:` for each word and figure that layer will draw. Read those lines against the script. They are the exact text that will appear.

It ends with "The plan is good" or with one message that names the layer and the fault.

## The receipt

`overlay` writes `<out>.layers.json` beside the new video. It holds, for the whole video: the fingerprints of the video it was given and the video it made, the frame count, the length, and whether the sound was copied. For each layer it holds the times, every word drawn, the source or the example-data mark, and the fingerprint of the layer's page and of its rendered file.

When any layer is marked as example data, the receipt says `"contains_example_data": true` and lists those layers. That video is a test.
