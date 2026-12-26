#!/usr/bin/env python3
"""ml_overlay: check rendered layers and lay them over a finished video with FFmpeg.

The video's sound is copied through untouched and its length is not changed.
Each layer is placed on the exact frame its plan gave. Nothing here calls a
service; it needs only ffmpeg and ffprobe.
"""
import hashlib
import json
import shutil
import subprocess
from fractions import Fraction
from pathlib import Path


class OverlayError(RuntimeError):
    """The video was not made. The message says what stopped it and what to do."""


def need_tools():
    for tool in ("ffmpeg", "ffprobe"):
        if not shutil.which(tool):
            raise OverlayError(f"{tool} is not installed. Install FFmpeg, which brings both ffmpeg and ffprobe.")


def _run(args, what):
    result = subprocess.run(args, capture_output=True, text=True)
    if result.returncode:
        tail = "\n".join(result.stderr.strip().splitlines()[-8:])
        raise OverlayError(f"{what} failed:\n{tail}")
    return result


def probe(path):
    """What a video file holds: size, frame rate, length, frame count, pixel format and whether it has sound."""
    path = Path(path)
    if not path.is_file():
        raise OverlayError(f"The file {path} was not found.")
    result = _run(["ffprobe", "-v", "error", "-count_packets", "-show_entries",
                   "stream=index,codec_type,codec_name,width,height,pix_fmt,color_space,r_frame_rate,avg_frame_rate,nb_read_packets,duration"
                   ":format=duration", "-of", "json", str(path)], f"Reading {path.name}")
    data = json.loads(result.stdout)
    video = next((s for s in data.get("streams", []) if s.get("codec_type") == "video"), None)
    if video is None:
        raise OverlayError(f"The file {path} has no picture in it.")
    rate = video.get("r_frame_rate") or video.get("avg_frame_rate") or "0/1"
    num, den = (rate.split("/") + ["1"])[:2]
    fps = Fraction(int(num), int(den) or 1)
    duration = float(video.get("duration") or data.get("format", {}).get("duration") or 0)
    return {"width": int(video["width"]), "height": int(video["height"]), "fps": fps, "duration": duration,
            "frames": int(video.get("nb_read_packets") or 0), "pix_fmt": video.get("pix_fmt", ""),
            "codec": video.get("codec_name", ""), "matrix": _matrix(video),
            "audio": any(s.get("codec_type") == "audio" for s in data.get("streams", []))}


MATRICES = {"bt709": "bt709", "smpte170m": "bt601", "bt470bg": "bt601", "bt2020nc": "bt2020"}


def _matrix(stream):
    """How a video stores colour. An unlabelled video is read the way players read it: by its height."""
    named = MATRICES.get(stream.get("color_space") or "")
    return named or ("bt709" if int(stream.get("height") or 0) >= 720 else "bt601")


def _to_base_colour(layer_info, base_info):
    """The filter that restates a layer's colours the way the base video stores them, so no colour shifts."""
    return (f"scale=in_color_matrix={layer_info['matrix']}:out_color_matrix={base_info['matrix']}:flags=accurate_rnd,"
            f"format=yuva444p")


def sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _decoder(info):
    """FFmpeg's own VP9 decoder drops transparency, so a WebM layer is read with libvpx instead."""
    return ["-c:v", "libvpx-vp9"] if info["codec"] == "vp9" else []


def alpha_levels(path, info=None):
    """The strongest transparency value of each frame of a layer, from 0 (clear) to 255 (solid)."""
    info = info or probe(path)
    result = _run(["ffmpeg", "-v", "error", *_decoder(info), "-i", str(path), "-vf",
                   "alphaextract,format=gray,signalstats,metadata=print:key=lavfi.signalstats.YMAX:file=-",
                   "-f", "null", "-"], f"Measuring the transparency of {Path(path).name}")
    return [int(float(line.split("=", 1)[1])) for line in result.stdout.splitlines() if "YMAX=" in line]


def check_layer(path, entry, canvas):
    """Refuse a rendered layer that would spoil the video. Returns what was measured."""
    info = probe(path)
    name = entry["id"]
    if (info["width"], info["height"]) != (canvas["width"], canvas["height"]):
        raise OverlayError(f"Layer \"{name}\" is {info['width']}x{info['height']} and the video is "
                           f"{canvas['width']}x{canvas['height']}. Build and render the layers for this video again.")
    if "a" not in info["pix_fmt"].replace("gray", "") and info["codec"] != "vp9":
        raise OverlayError(f"Layer \"{name}\" has no transparency (its pixel format is {info['pix_fmt']}), so it "
                           f"would cover the whole picture. Render it again as mov or webm.")
    levels = alpha_levels(path, info)
    if len(levels) != entry["frames"]:
        raise OverlayError(f"Layer \"{name}\" has {len(levels)} frames and the plan needs {entry['frames']}. "
                           f"Render it again.")
    if max(levels) == 0:
        raise OverlayError(f"Layer \"{name}\" is empty: every frame is fully clear. The page drew nothing, so the "
                           f"render is not usable.")
    if levels[0] > 2 or levels[-1] > 2:
        raise OverlayError(f"Layer \"{name}\" is not clear on its first or last frame, so it would pop on or off. "
                           f"Build the layers again with this version of the skill.")
    return {"frames": len(levels), "pix_fmt": info["pix_fmt"], "codec": info["codec"], "peak_alpha": max(levels)}


def overlay_command(base, layers, out, base_info, crf=18, preset="veryfast"):
    """The FFmpeg command that lays every layer over the base video. layers is [(file, start seconds, end seconds, info)]."""
    fps = base_info["fps"]
    command = ["ffmpeg", "-v", "error", "-y", "-i", str(base)]
    for path, _, _, info in layers:
        command += [*_decoder(info), "-i", str(path)]
    steps, last = [], "0:v"
    for n, (_, start, end, info) in enumerate(layers, 1):
        # Each layer is moved to its start time and shown only between its first and last frame.
        steps.append(f"[{n}:v]{_to_base_colour(info, base_info)},setpts=PTS-STARTPTS+{start:.6f}/TB[l{n}]")
        steps.append(f"[{last}][l{n}]overlay=x=0:y=0:format=auto:eof_action=pass:repeatlast=0:"
                     f"enable='between(t,{start:.6f},{end - 0.5 / float(fps):.6f})'[v{n}]")
        last = f"v{n}"
    steps.append(f"[{last}]format=yuv420p[out]")
    command += ["-filter_complex", ";".join(steps), "-map", "[out]", "-map", "0:a?", "-c:v", "libx264", "-preset",
                preset, "-crf", str(crf), "-fps_mode", "passthrough", "-c:a", "copy", "-movflags", "+faststart", str(out)]
    return command


def overlay(base, manifest, layer_files, out, force=False, crf=18):
    """Lay the rendered layers over base and write out. Returns the receipt, which is also written beside out."""
    need_tools()
    base, out = Path(base), Path(out)
    if out.resolve() == base.resolve():
        raise OverlayError("The output file is the same as the input video. Give the output a different name; this "
                           "skill never writes over the video it was given.")
    if out.exists() and not force:
        raise OverlayError(f"{out} already exists. Give another name, or pass --force to replace it.")
    info = probe(base)
    canvas = {"width": manifest["width"], "height": manifest["height"]}
    if (info["width"], info["height"]) != (canvas["width"], canvas["height"]):
        raise OverlayError(f"The layers were built for {canvas['width']}x{canvas['height']} and the video is "
                           f"{info['width']}x{info['height']}. Build the layers again for this video.")
    if Fraction(manifest["fps"]) != info["fps"]:
        raise OverlayError(f"The layers were built for {manifest['fps']} frames a second and the video runs at "
                           f"{info['fps']}. Build the layers again for this video.")
    placed, records = [], []
    for entry in manifest["layers"]:
        path = Path(layer_files[entry["id"]])
        measured = check_layer(path, entry, canvas)
        if entry["end_s"] > info["duration"] + 1.0 / float(info["fps"]) + 1e-6:
            raise OverlayError(f"Layer \"{entry['id']}\" ends at {entry['end_s']:.2f} seconds and the video is "
                               f"{info['duration']:.2f} seconds long.")
        placed.append((path, entry["start_s"], entry["end_s"], probe(path)))
        records.append({**{k: entry[k] for k in ("id", "kind", "start_s", "end_s", "landed_s", "texts",
                                                 "example_data", "source", "page_sha256")},
                        "file": path.name, "file_sha256": sha256(path), **measured})
    out.parent.mkdir(parents=True, exist_ok=True)
    partial = out.with_name(out.stem + ".partial" + out.suffix)
    try:
        _run(overlay_command(base, placed, partial, info, crf), "Laying the layers over the video")
        made = probe(partial)
        frame = 1.0 / float(info["fps"])
        if made["frames"] != info["frames"] or abs(made["duration"] - info["duration"]) > frame + 0.02:
            raise OverlayError(f"The new video has {made['frames']} frames over {made['duration']:.3f} seconds and "
                               f"the original has {info['frames']} over {info['duration']:.3f}. It was not kept.")
        if made["audio"] != info["audio"]:
            raise OverlayError("The new video lost its sound. It was not kept.")
        partial.replace(out)
    finally:
        if partial.exists():
            partial.unlink()
    example = [r["id"] for r in records if r["example_data"]]
    receipt = {
        "script": "motion_layer.py", "out": out.name, "base": base.name, "base_sha256": sha256(base),
        "out_sha256": sha256(out), "piece": manifest.get("piece", ""), "width": info["width"], "height": info["height"],
        "fps": manifest["fps"], "frames": made["frames"], "duration_s": round(made["duration"], 3),
        "audio": "copied unchanged" if info["audio"] else "none", "layers": records,
        "contains_example_data": bool(example), "example_data_layers": example}
    return receipt


def still(base, layer_file, entry, fps, out_png, info=None, base_info=None):
    """One picture of a layer over the video at the moment its content has landed, for a person to approve."""
    need_tools()
    info = info or probe(layer_file)
    base_info = base_info or probe(base)
    # The frame rate arrives as the build wrote it, which is a fraction such as "30000/1001" for some videos.
    rate = float(Fraction(str(fps)))
    inside = min(entry["landed_s"] + 0.2, (entry["frames"] - 2) / rate)
    if entry["kind"] == "transition":
        inside = max(0.0, entry["landed_s"] - 3.0 / rate)    # just before the frame is fully covered
    at = entry["start_s"] + inside
    # The layer's frame is picked by its number, not by seeking, because seeking a transparent WebM is not exact.
    number = int(round(inside * rate))
    command = ["ffmpeg", "-v", "error", "-y", "-ss", f"{at:.6f}", "-i", str(base), *_decoder(info), "-i",
               str(layer_file), "-filter_complex",
               f"[1:v]select=eq(n\\,{number}),setpts=PTS-STARTPTS,{_to_base_colour(info, base_info)}[l];[0:v][l]overlay=format=auto,"
               f"scale=in_color_matrix={base_info['matrix']}:flags=accurate_rnd,format=rgb24", "-frames:v", "1",
               str(out_png)]
    _run(command, f"Making the still for layer \"{entry['id']}\"")
    return Path(out_png)
