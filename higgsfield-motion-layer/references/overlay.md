# From plan to finished video, step by step

`run` does everything in one go. Use the separate steps below when a person must approve the stills before the layers go into the video, or when one step needs doing again.

`$SKILL_DIR` is this skill's installed folder. `work/` is a folder you choose inside the piece's working folder.

## 1. Check

```bash
python3 "$SKILL_DIR/scripts/motion_layer.py" check --plan layers.json --video final.mp4
```

Prints each layer's times and every word and figure it will draw. Show that list to the user and correct the plan until they agree it. Nothing is rendered.

## 2. Build

```bash
python3 "$SKILL_DIR/scripts/motion_layer.py" build --plan layers.json --video final.mp4 --work work
```

Writes one page for each layer under `work/layers/<id>/` and the list of them to `work/build.json`. The pages are sized and timed for this video. A plan built for one video cannot be laid over another of a different size or frame rate; build it again.

## 3. Render

```bash
python3 "$SKILL_DIR/scripts/motion_layer.py" render --work work
```

Renders each page to `work/rendered/<id>.mov` with the pinned HyperFrames and checks each result. Each line it prints ends by saying whether the network was switched off for that render; `hyperframes.md` explains the `--network` setting. A layer whose page has not changed since its last render is kept, so changing one layer in the plan renders one layer. Add `--again` to render everything.

A layer takes roughly as long to render as it lasts on screen, and often less. A map takes the longest.

## 4. Stills

```bash
python3 "$SKILL_DIR/scripts/motion_layer.py" stills --work work --video final.mp4
```

Writes `work/stills/<id>.png`: each layer over the video at the moment its content has arrived. Show these to the user. Check each one for words that run off a panel, a label that covers something important in the footage, and a layer that is hard to read over a busy picture. For a title over busy footage, set `"backing": true`.

Go on only when the user approves the look.

## 5. Overlay

```bash
python3 "$SKILL_DIR/scripts/motion_layer.py" overlay --work work --video final.mp4 --out final_layered.mp4
```

Lays every layer over the video and writes the new file with its receipt, `final_layered.mp4.layers.json`.

What the step promises, and checks before it keeps the file:

- the new video has the same number of frames and the same length as the one it was given;
- the sound is copied across untouched, not encoded again;
- each layer is on screen for exactly its frames and for no others;
- the video it was given is not changed. The step refuses to write over it, and refuses to replace an existing output file unless `--force` is given.

When a check fails, no output file is left behind.

The picture is encoded again once, at a quality set by `--crf` (default 18, where a lower number is better and larger). Keep the overlay to one pass: put every layer in one plan, so the picture is not encoded again for each layer.

A layer's colours are restated the way the video stores colour before it is laid on, so a brand colour in the plan comes out as the same colour in the video.

## Where this sits when making a faceless video

1. Assemble the blocks with the faceless-video skill. It writes `final.mp4`, `final.mp4.assembly.json` and, when job files were given, `final.mp4.generations.jsonl`.
2. Add the layers here, with `"captions": true` in the plan when captions will follow. This writes `final_layered.mp4`, its receipt, and the generation record as `final_layered.mp4.generations.jsonl`.
3. Burn captions onto `final_layered.mp4` with the faceless-video skill's caption step. Captions go on last so they sit above every layer.

Transitions are placed on the joins between blocks, and the join numbers come from the assembly receipt: `"cut": 1` is the join between the first and second blocks. `layer-plan.md` lists which of the faceless-video skill's assembly scripts write a receipt that says where the blocks start; for the others, give seconds.

### The generation record

The base video's record lines are added to `final_layered.mp4.generations.jsonl`. Nothing already in that file is changed or removed, so a public link recorded on the layered video is still there after the overlay is run again with `--force`. A line the file already holds is not written twice, and an older line for a job the file already shows as ended is left out. The step says how many lines it added. If a line of either file is not valid JSON, the record is left as it was, the step says so, and the video is still made; fix that line and add the record with the generate skill's `record_generation.py merge`.

After the overlay the same jobs are in two files: the base video's record and the layered video's. Count credits from one of them. The generate skill's `summary` command counts each job once when it is given both files together, and twice when it is run on each file and the totals are added by hand.

A layer does not know what the narration says. To make a figure appear as it is spoken, take the time from the caption timings or the assembly receipt's speech times and give it as `"at"`, with the layer starting about half a second before the word, because a layer takes that long to arrive.

## With any other video

The steps are the same. Without an assembly receipt, give every start in seconds with `"at"`, and place transitions with `"at"` at the cut's time minus half the transition's length.
