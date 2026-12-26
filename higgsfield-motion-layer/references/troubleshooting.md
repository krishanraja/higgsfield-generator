# When something goes wrong

Every failure ends with one message that names what stopped and what to do. This page covers the cases that need more than the message. Nothing here costs credits, so a step can be run again freely.

## The plan is refused

| The message says | What to do |
|---|---|
| "this layer shows data, so it must name its source" | Add `"source"` with where the figures came from. Only for a test with made-up figures, add `"example_data": true` instead. Never mark real figures as example data to get past the check, and never invent a source. |
| "the outline has no region called ..." | The name must match the outline exactly. The built-in outline uses Natural Earth's English names, such as `United States of America` and `Dem. Rep. Congo`. |
| "the pin ... is outside the map's view" | The pin's `lon` and `lat` are outside `bounds`. Check the signs: west and south are negative. Then widen `bounds`. |
| "are on screen at the same time in the same part of the frame" | Move one layer in time, or give a title `"position": "top"`. |
| "\"font\" is ... would be fetched from the internet" | Use `sans-serif`, `serif` or `monospace`, or give the font's file with `"font_file"`. |
| "the assembly receipt is needed" | The plan places a layer by block or by join. Keep `<video>.assembly.json` beside the video, pass `--assembly`, or give the time in seconds with `"at"`. |
| "which does not cut the video into blocks" | The receipt beside the video comes from an assembly script that records no blocks. Give that layer's time in seconds with `"at"`. `layer-plan.md` lists which scripts record blocks. |
| "does not say how many blocks the video has" | The file named with `--assembly` is not a receipt this skill can read blocks from. Give every time in seconds and pass `--no-assembly`. |
| "ends at ... and the video is ... seconds long" | Start the layer earlier or shorten it. |

## Rendering stops

| The message says | What to do |
|---|---|
| "HyperFrames is not installed in ..." | Run the `install` command the message gives. See `hyperframes.md`. |
| "is version X, and this skill is pinned to 0.10.75" | Another version is in that folder. Install the pinned one into a fresh folder. Do not edit the pin to match what happens to be installed. |
| "No browser was found" | Install Chrome or Chromium, or point `MOTION_LAYER_BROWSER` at one. The tool is never left to download a browser. |
| "Node.js is version ... needs 22.19 or newer" | Install a newer Node.js. |
| "HyperFrames could not be started from ..." | The program file is there and the machine could not run it. Read the words after the colon. The usual cause is a broken install: install the pinned version again into a fresh folder. The folder can be given relative to where you stand; the script makes it absolute. |
| "HyperFrames could not render ..." followed by the tool's own words | Read the lines that follow. A message about fonts on Linux means the machine has none: install a font package or give a font file. A message about the browser failing to start in a container usually means the container blocks the browser's sandbox; use a headless shell built for that container. |
| "The network could not be switched off for the render on this machine" | `--network off` was asked for and the machine cannot do it. Render on a Linux machine that allows it, or use `--network auto` and accept that the other rules are what holds. |
| "If the browser cannot start that way on this machine, pass --network on" | The render failed inside the network sandbox. Read the tool's own words first: the cause is usually something else, such as a missing font. Only when the browser itself could not start, run the step again with `--network on`. |
| "took longer than ... seconds and was stopped" | Pass a larger `--timeout`. A long map on a slow machine can need it. |
| "is empty: every frame is fully clear" | The page drew nothing. Open `work/layers/<id>/index.html` in a browser to see why. This points at a fault in the skill, not in the plan. |

## The stills look wrong

- **Words are small, or cut off with three dots.** A name, role, panel heading or big figure that is too wide for its space is made smaller until it fits, down to about half its usual size. Only a line still too wide at that size is cut with three dots, and a bar label is cut after two lines. Shorten the words in the plan; they are never reworded for you.
- **A layer is hard to read.** Set `"backing": true` on a title, keep `"panel"` on for a number, or choose a `style` colour with more contrast against the footage.
- **A layer covers a face or something that matters.** Move it in time, move a title with `"position"`, or put a lower third on the other `"side"`.
- **A colour is slightly off.** The still and the video both restate colours the way the video stores them. If the video carries a wrong colour label of its own, the layers follow it. Fix the video's label first.

## The overlay is refused

| The message says | What to do |
|---|---|
| "were built for ... and the video is ..." | The layers were built for another size or frame rate. Run `build` and `render` again with this video. |
| "has not been rendered" | Run `render` first. |
| "was rendered before its page last changed" | The plan was changed and built again after the layer was rendered, so the rendered file shows the old words. Run `render` again; it renders only the layers that changed. Then make the stills again before the overlay. The same message appears for a rendered file whose note of what it was made from is missing. |
| "the generation record was not carried" | A line in one of the two record files is not valid JSON. The video is finished. Fix or remove the line the message names, then add the record with the generate skill's `record_generation.py merge`. |
| "already exists" | Choose another output name, or pass `--force`. |
| "never writes over the video it was given" | Give the output a different name from the input. |
| "The new video has ... frames ... It was not kept." | The video's frame timing is irregular. Re-encode it to a constant frame rate first, then build the layers for the re-encoded file. |

## Starting clean

Delete the working folder and run the steps again. The plan file is the only thing that cannot be remade, so keep it with the piece.
