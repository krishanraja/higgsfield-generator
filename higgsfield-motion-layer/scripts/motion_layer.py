#!/usr/bin/env python3
"""motion_layer: lay exact titles, lower thirds, charts, numbers, maps and transitions over a finished video.

    motion_layer.py doctor
    motion_layer.py install --to DIR
    motion_layer.py check   --plan PLAN [--video VIDEO] [--assembly RECEIPT | --no-assembly]
    motion_layer.py build   --plan PLAN --work DIR [--video VIDEO] [--assembly RECEIPT | --no-assembly]
    motion_layer.py render  --work DIR [--hyperframes DIR] [--browser FILE] [--format mov|webm] [--network auto|off|on]
    motion_layer.py stills  --work DIR --video VIDEO
    motion_layer.py overlay --work DIR --video VIDEO --out FILE [--force]
    motion_layer.py run     --plan PLAN --video VIDEO --out FILE [--work DIR] [--assembly RECEIPT] [--stills]

A plan is a JSON file; references/layer-plan.md describes it. "check" spends
nothing and needs no HyperFrames. "render" runs the pinned HyperFrames tool on
this machine with usage reporting off; references/hyperframes.md has the rules.
Nothing here signs in, uploads, publishes or spends credits.
"""
import argparse
import json
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import ml_compose      # noqa: E402
import ml_hyperframes  # noqa: E402
import ml_overlay      # noqa: E402
import ml_plan         # noqa: E402
import ml_record       # noqa: E402

PROBLEMS = (ml_plan.PlanError, ml_hyperframes.RenderError, ml_overlay.OverlayError)


def say(text):
    print(text, file=sys.stderr)


def _assembly_for(args):
    """The assembly receipt: the one named, else <video>.assembly.json when the faceless-video skill left it.

    A receipt the user named must be readable. One that was only found beside the video is never a reason to stop:
    when it holds no block layout the plan can still place every layer in seconds, and a layer that asks for a
    block is told why the receipt cannot give it one.
    """
    if getattr(args, "no_assembly", False):
        return None
    if getattr(args, "assembly", None):
        return ml_plan.load_assembly(args.assembly)
    video = getattr(args, "video", None)
    if video and Path(str(video) + ".assembly.json").is_file():
        return ml_plan.load_assembly(str(video) + ".assembly.json", found_beside_video=True)
    return None


def _load(args):
    canvas = total = None
    if getattr(args, "video", None):
        ml_overlay.need_tools()
        info = ml_overlay.probe(args.video)
        canvas = {"width": info["width"], "height": info["height"], "fps": ml_plan.fps_text(info["fps"])}
        total = info["duration"]
    return ml_plan.load_plan(args.plan, canvas, _assembly_for(args), total)


def _table(manifest):
    say(f"{len(manifest['layers'])} layers for a {manifest['width']}x{manifest['height']} video at "
        f"{manifest['fps']} frames a second:")
    for entry in manifest["layers"]:
        say(f"  {entry['id']:<18} {entry['kind']:<12} {entry['start_s']:8.3f} s to {entry['end_s']:8.3f} s")
        for text in entry["texts"]:
            say(f"      shows: {text}")
    example = [e["id"] for e in manifest["layers"] if e["example_data"]]
    if example:
        say(f"NOTE: these layers are marked as example data and say so on screen: {', '.join(example)}. "
            f"A video that holds them is a test, not something to publish as fact.")
    say("Read every line marked \"shows\" against the script. Those are the exact words and figures that will be drawn.")


def cmd_check(args):
    plan = _load(args)
    # Drawing the pages in memory catches what only drawing can: a region the outline lacks, a pin outside the view.
    for layer in plan["layers"]:
        ml_compose.compose_layer(plan, layer)
    work = Path(args.work) if args.work else None
    if work:
        _table(ml_compose.build(plan, work))
    else:
        import tempfile
        with tempfile.TemporaryDirectory(prefix="motion-layer-check-") as temp:
            _table(ml_compose.build(plan, temp))
    say("The plan is good. Nothing was rendered and nothing was spent.")
    return 0


def cmd_build(args):
    manifest = ml_compose.build(_load(args), args.work)
    _table(manifest)
    say(f"BUILT: {Path(args.work) / 'build.json'}")
    return 0


def _manifest(work):
    path = Path(work) / "build.json"
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise ml_plan.PlanError(f"{path} was not found or could not be read. Run the build step first.") from None


def _layer_file(work, entry, fmt="mov"):
    return Path(work) / "rendered" / f"{entry['id']}{ml_hyperframes.FORMATS[fmt]}"


def _stamp(entry, manifest):
    """What a rendered layer was made from. A layer is rendered again only when one of these changes."""
    return {"page_sha256": entry["page_sha256"], "fps": manifest["fps"], "hyperframes": ml_hyperframes.PIN_VERSION}


def _read_stamp(path):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return {}


def _is_current(path, entry, manifest):
    """True when the rendered file at path was made from the page the build step last wrote for this layer."""
    made, want = _read_stamp(str(path) + ".json"), _stamp(entry, manifest)
    return {key: made.get(key) for key in want} == want


def _rendered_files(work, manifest):
    """The rendered file of each layer. Refuses a file that was rendered from an earlier version of its page."""
    files = {}
    for entry in manifest["layers"]:
        found = [p for p in (_layer_file(work, entry, f) for f in ml_hyperframes.FORMATS) if p.is_file()]
        if not found:
            raise ml_overlay.OverlayError(f"Layer \"{entry['id']}\" has not been rendered. Run the render step first.")
        current = [p for p in found if _is_current(p, entry, manifest)]
        if not current:
            raise ml_overlay.OverlayError(
                f"Layer \"{entry['id']}\" was rendered before its page last changed, so the rendered file does not "
                f"show what the plan now says. Run the render step again; it renders only the layers that changed.")
        files[entry["id"]] = current[0]
    return files


def cmd_render(args):
    work, manifest = Path(args.work), _manifest(args.work)
    for entry in manifest["layers"]:
        out = _layer_file(work, entry, args.format)
        stamp = out.with_name(out.name + ".json")
        made = _read_stamp(stamp)
        fresh = out.is_file() and _is_current(out, entry, manifest)
        # A layer rendered with the network on is not good enough for a run that insists the network is off.
        if fresh and not args.again and not (args.network == "off" and not made.get("network_off")):
            say(f"  {entry['id']}: already rendered from the same page, kept")
            continue
        for other in ml_hyperframes.FORMATS:
            _layer_file(work, entry, other).unlink(missing_ok=True)
            Path(str(_layer_file(work, entry, other)) + ".json").unlink(missing_ok=True)
        report = {}
        ml_hyperframes.render(work / Path(entry["page"]).parent, out, manifest["fps"], args.hyperframes, args.browser,
                              args.format, args.timeout, network=args.network, report=report)
        ml_overlay.check_layer(out, entry, manifest)
        stamp.write_text(json.dumps({**_stamp(entry, manifest), "network_off": bool(report.get("network_off"))}) + "\n")
        say(f"  {entry['id']}: rendered, {entry['frames']} frames, transparent, "
            f"network {'switched off' if report.get('network_off') else 'not switched off'}")
    say(f"RENDERED: {work / 'rendered'}")
    return 0


def cmd_stills(args):
    work, manifest = Path(args.work), _manifest(args.work)
    files = _rendered_files(work, manifest)
    folder = work / "stills"
    folder.mkdir(parents=True, exist_ok=True)
    for entry in manifest["layers"]:
        png = ml_overlay.still(args.video, files[entry["id"]], entry, manifest["fps"], folder / f"{entry['id']}.png")
        say(f"  STILL: {png}")
    say("Show these stills to the person who approves the look before the layers go into a video.")
    return 0


def cmd_overlay(args):
    work, manifest = Path(args.work), _manifest(args.work)
    receipt = ml_overlay.overlay(args.video, manifest, _rendered_files(work, manifest), args.out, args.force, args.crf)
    receipt["hyperframes"] = ml_hyperframes.PIN_VERSION
    for layer in receipt["layers"]:
        made = _read_stamp(str(work / "rendered" / layer["file"]) + ".json")
        layer["rendered_with_network_off"] = bool(made.get("network_off"))
    # The record of which generations made this piece follows it to the new file, so the piece can still be counted.
    # Lines are only ever added: whatever the new file's record already holds, a public link included, stays.
    record, carried = Path(str(args.video) + ".generations.jsonl"), Path(str(args.out) + ".generations.jsonl")
    receipt["generation_record"] = carried.name if carried.is_file() else ""
    if record.is_file():
        try:
            counts = ml_record.carry(record, carried)
        except (ml_record.RecordError, OSError) as exc:
            receipt["generation_record_problem"] = str(exc)
            say(f"WARN: the generation record was not carried to {carried}. The video itself is finished. {exc}")
        else:
            receipt["generation_record"] = carried.name
            receipt["generation_record_lines"] = counts
            say(f"GENERATION-RECORD: {carried} ({counts['added']} lines added, {counts['already_there']} already "
                f"there, {counts['older_left_out']} older lines left out)")
            say(f"The same jobs are now in {record.name} and {carried.name}. Count credits from one of them, or give "
                f"both to one summary command, which counts each job once.")
    side = Path(str(args.out) + ".layers.json")
    side.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    if receipt["contains_example_data"]:
        say(f"WARN: this video holds example data in: {', '.join(receipt['example_data_layers'])}. It is a test. "
            f"Do not publish it as fact.")
    say(f"LAYERS-RECEIPT: {side}")
    say(f"DONE: {args.out} ({len(receipt['layers'])} layers, {receipt['duration_s']} s, sound {receipt['audio']})")
    return 0


def cmd_run(args):
    if Path(args.out).exists() and not args.force:
        raise ml_overlay.OverlayError(f"{args.out} already exists. Give another name, or pass --force to replace it.")
    if not args.work:
        args.work = str(Path(args.out).with_name(Path(args.out).stem + ".layers-work"))
    cmd_build(args)
    cmd_render(args)
    if args.stills:
        cmd_stills(args)
    return cmd_overlay(args)


def cmd_install(args):
    target = ml_hyperframes.install(args.to)
    say(f"INSTALLED: HyperFrames {ml_hyperframes.PIN_VERSION} in {target}")
    say(f"Pass --hyperframes {target} to the render step, or set {ml_hyperframes.INSTALL_ENV}={target}.")
    return 0


def cmd_doctor(args):
    """Say what this machine has and lacks. It reads only; it contacts nothing."""
    ok = True
    for tool in ("ffmpeg", "ffprobe"):
        found = shutil.which(tool)
        say(f"  {tool}: {found or 'MISSING. Install FFmpeg.'}")
        ok = ok and bool(found)
    node = ml_hyperframes.node_version()
    if node is None:
        say("  node: MISSING. Install Node.js 22.19 or newer.")
        ok = False
    else:
        good = node >= ml_hyperframes.MIN_NODE
        say(f"  node: {'.'.join(map(str, node))}{'' if good else ', which is too old. 22.19 or newer is needed.'}")
        ok = ok and good
    target = Path(args.hyperframes) if args.hyperframes else ml_hyperframes.default_install_dir()
    try:
        say(f"  hyperframes: {ml_hyperframes.PIN_VERSION} at {ml_hyperframes.binary(target)}")
    except ml_hyperframes.RenderError as exc:
        say(f"  hyperframes: MISSING. {exc}")
        ok = False
    browser = ml_hyperframes.find_browser(args.browser)
    say(f"  browser: {browser or 'MISSING. Set ' + ml_hyperframes.BROWSER_ENV + ' to Chrome or Chrome Headless Shell.'}")
    ok = ok and bool(browser)
    say("  network: " + ("can be switched off for the render" if ml_hyperframes.network_off_prefix() else
                         "cannot be switched off on this machine; the other rules still hold"))
    say("This machine can render and overlay layers." if ok else
        "This machine cannot render layers yet. \"check\" and \"build\" still work without HyperFrames.")
    return 0 if ok else 1


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)

    def add(name, func, text, plan=False, video=None, work=None, tool=False):
        p = sub.add_parser(name, help=text, description=text)
        p.set_defaults(func=func)
        if plan:
            p.add_argument("--plan", required=True, help="The layer plan, a JSON file.")
            p.add_argument("--assembly", help="The faceless video's assembly receipt. The default is <video>.assembly.json.")
            p.add_argument("--no-assembly", action="store_true",
                           help="Do not read an assembly receipt, even when one sits beside the video.")
        if video is not None:
            p.add_argument("--video", required=video, help="The finished video the layers go over.")
        if work is not None:
            p.add_argument("--work", required=work, help="A working folder for the layer pages and renders.")
        if tool:
            p.add_argument("--hyperframes", help="The folder the pinned HyperFrames was installed into.")
            p.add_argument("--browser", help="A Chrome or Chrome Headless Shell program file.")
        return p

    add("check", cmd_check, "Check a plan and list the exact words it will draw. Spends nothing.", plan=True, video=False, work=False)
    add("build", cmd_build, "Write each layer's page into the working folder.", plan=True, video=False, work=True)
    render = add("render", cmd_render, "Render each layer to a transparent video with the pinned HyperFrames.", work=True, tool=True)
    add("stills", cmd_stills, "Make one picture of each layer over the video, for approval.", video=True, work=True)
    over = add("overlay", cmd_overlay, "Lay the rendered layers over the video.", video=True, work=True)
    run = add("run", cmd_run, "Build, render and overlay in one go.", plan=True, video=True, work=False, tool=True)
    install = add("install", cmd_install, "Install the pinned HyperFrames with npm into a folder outside the skill.")
    install.add_argument("--to", required=True, help="The folder to install into.")
    add("doctor", cmd_doctor, "Say what this machine has and lacks for rendering.", tool=True)
    for p in (render, run):
        p.add_argument("--format", choices=sorted(ml_hyperframes.FORMATS), default="mov",
                       help="mov is ProRes 4444 and the default; webm is smaller and slower to make.")
        p.add_argument("--timeout", type=int, default=900, help="Seconds allowed for each layer.")
        p.add_argument("--again", action="store_true", help="Render every layer again, even one that has not changed.")
        p.add_argument("--network", choices=ml_hyperframes.NETWORK_MODES, default="auto",
                       help="auto switches the network off for the render where the machine allows it; off insists "
                            "on it and stops when it cannot; on never does.")
    for p in (over, run):
        p.add_argument("--out", required=True, help="The new video file. The input video is never changed.")
        p.add_argument("--force", action="store_true", help="Replace the output file if it exists.")
        p.add_argument("--crf", type=int, default=18, help="Picture quality for the new video; lower is better. Default 18.")
    run.add_argument("--stills", action="store_true", help="Also make the approval stills.")
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except PROBLEMS as exc:
        say(f"ERROR: {exc}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
