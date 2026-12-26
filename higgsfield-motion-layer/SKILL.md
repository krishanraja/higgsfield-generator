---
version: 0.14.0
name: higgsfield-motion-layer
description: |
  Lay exact graphics over a finished video: titles, lower thirds, bar and line charts, a big counted number, maps with pins and routes, and transitions between blocks. Each graphic is drawn in code as a transparent layer, rendered on this machine with the HyperFrames tool pinned to one exact version, and placed with FFmpeg on the exact frame asked for. Words and figures appear exactly as written, which generated video cannot promise. Use when: "add a title to the faceless video", "put a lower third on this", "show this chart over the video", "add a map of the route", "add transitions between the scenes", "the numbers in the video must be exact". NOT for: generating scenes or footage (use higgsfield-generate), making the narrated video itself (use higgsfield-faceless-video), burned subtitles of the narration (the faceless-video captions step), thumbnails, or anything that needs a HyperFrames account, upload or publish.
argument-hint: "[finished video] [what to show and when]"
allowed-tools: Bash
---

# Motion layer

Add exact graphics to a video that already exists. A generated clip cannot be trusted to spell a name or show a figure correctly. A layer drawn in code can: its words and numbers are the ones written in the plan, on the frame the plan names.

This skill spends no Higgsfield credits and calls no paid service. Everything runs on this machine.

## What it does

1. You write a **layer plan**: a JSON file that lists each graphic, its exact words or figures, and when it appears.
2. `check` reads the plan and prints every word and figure it will draw. Nothing is rendered.
3. `build` draws each layer as a small web page with a transparent background.
4. `render` turns each page into a transparent video with the pinned HyperFrames tool.
5. `stills` makes one picture of each layer over the video, for a person to approve.
6. `overlay` lays the layers over the video with FFmpeg. The sound is copied untouched and the length does not change.

Find this skill's installed folder and keep its absolute path as `SKILL_DIR`. Keep all work in the piece's own working folder, never in the skill folder.

## Before you start

Run `python3 "$SKILL_DIR/scripts/motion_layer.py" doctor`. It says what the machine has and lacks, and contacts nothing. Rendering needs `ffmpeg`, `ffprobe`, Node.js 22.19 or newer, a Chrome or Chrome Headless Shell already on the machine, and the pinned HyperFrames. When HyperFrames is missing, read `references/hyperframes.md` and install it with the `install` command, into a folder outside this skill. Never install it any other way and never run it directly: this skill's script is the only thing that may start it.

`check` and `build` need only Python, so a plan can be written and checked on any machine.

## Decide what to draw

| The video needs | Layer kind |
|---|---|
| A heading or chapter name on screen | `title` |
| A person's name and role | `lower_third` |
| Two to eight amounts compared | `bar_chart` |
| A value changing over steps or years | `line_chart` |
| One figure that must be read | `stat` |
| Where something is, or a route between places | `map` |
| A join between two blocks that should not be a hard cut | `transition` |

Use a layer only where it carries something the footage cannot: a name, a figure, a place, a change of chapter. A layer that decorates and says nothing is left out.

Read `references/layer-plan.md` for the plan format and how timing works, and `references/layer-kinds.md` for every setting of every kind.

## Rules that hold on every turn

1. **Exact words come from the user or the script.** Never invent a name, a role, a figure or a place. Copy them from what the user gave or from the approved script.
2. **Every figure names its source.** A chart, number or map must carry `"source"`, the place its figures came from, and the layer prints it. Figures made up for a test carry `"example_data": true` instead, and the layer then prints `EXAMPLE DATA` on screen. A video that holds example data is a test and is never delivered as fact.
3. **Check, then show the list to the user.** `check` prints one line for every word and figure. The user confirms those lines before anything is rendered.
4. **Stills before the video.** After `render`, make the stills and show them. The look is the user's to approve. Overlay only after a yes.
5. **Never write over the video you were given.** `overlay` writes a new file and refuses to replace an existing one unless told to.
6. **Only this skill's script starts HyperFrames, and only to render.** Never call its publish, share, cloud, auto, sign-in or any other command, and never give it a key. The script switches usage reports off and, where the machine allows it, switches the network off for the render. `references/hyperframes.md` lists what is refused and why.
7. **Fonts are local.** Use `sans-serif`, `serif` or `monospace`, or give a font file. A font named any other way would be fetched from the internet, so the plan check refuses it.

## With a faceless video

Lay the layers over the assembled video **before** captions are burned, and set `"captions": true` in the plan so layers keep clear of the caption band. The order is: assemble the blocks, add the layers here, then burn captions onto the layered file.

The faceless-video skill leaves a receipt, `<video>.assembly.json`, beside each video it assembles, and this skill reads it by itself. When the receipt says where the blocks start, a layer can be placed by block (`"at": {"block": 3, "offset": 1.5}`) and a transition can sit on a join (`"cut": 2`). Not every assembler's receipt does; `references/layer-plan.md` says which. A plan that gives every time in seconds works with any receipt and with none. When `<video>.generations.jsonl` sits beside the video, its lines are added to the new file's record, so the piece keeps its generation record. Lines are only added there, never replaced.

## One run

```bash
python3 "$SKILL_DIR/scripts/motion_layer.py" check --plan layers.json --video final.mp4
python3 "$SKILL_DIR/scripts/motion_layer.py" run --plan layers.json --video final.mp4 \
  --out final_layered.mp4 --stills
```

`run` does build, render, stills and overlay in order. To stop for approval between the stills and the overlay, run the steps one at a time as `references/overlay.md` shows. It writes `final_layered.mp4.layers.json`, a receipt that lists every layer, every word drawn, each source and the fingerprint of every file. Report the receipt's path with the video.

When something fails, the message says what stopped and what to do. `references/troubleshooting.md` covers the cases that need more than the message.

`examples/example-plan.json` shows one layer of every kind. Every name, figure and place in it is example data.
