#!/usr/bin/env python3
"""Shared by the motion-layer tests: synthetic clips and a stand-in for the HyperFrames tool.

Nothing here needs an account, a browser or the internet. Every clip is a test
pattern made by FFmpeg, and every name and figure in a test plan is made up.
"""
import json
import os
import stat
import subprocess
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1]
SKILL = SCRIPTS.parent
REPO = SKILL.parent
sys.path.insert(0, str(SCRIPTS))

import ml_hyperframes  # noqa: E402

CLI = SCRIPTS / "motion_layer.py"

# A stand-in for the pinned tool. It writes down how it was called, then makes a layer the same shape the real
# tool would: clear on the first and last frame, with a solid red box in between.
STUB = r'''#!/usr/bin/env python3
import json, os, re, subprocess, sys
from pathlib import Path
here = Path(__file__).resolve().parent
args = sys.argv[1:]
with open(here / "calls.jsonl", "a") as log:
    import socket
    log.write(json.dumps({"args": args, "env": dict(os.environ), "cwd": os.getcwd(),
                          "cwd_files": sorted(os.listdir(".")),
                          "network_devices": [name for _, name in socket.if_nameindex()]}) + "\n")
mode = (here / "mode.txt").read_text().strip() if (here / "mode.txt").exists() else "good"
if mode == "fail":
    sys.stderr.write("stand-in: the render was told to fail\n"); sys.exit(3)
project, out, fps = Path(args[1]), args[args.index("--output") + 1], args[args.index("--fps") + 1]
page = (project / "index.html").read_text()
width, height = int(re.search(r'data-width="(\d+)"', page).group(1)), int(re.search(r'data-height="(\d+)"', page).group(1))
seconds = float(re.search(r'data-duration="([0-9.]+)"', page).group(1))
num, den = (fps.split("/") + ["1"])[:2]
frames = round(seconds * int(num) / int(den))
if mode == "short":
    frames -= 2
last = frames - 2
show = {"good": f"between(n,1,{last})", "short": f"between(n,1,{last})", "empty": "0", "popping": "1"}.get(mode, f"between(n,1,{last})")
pix = "yuv444p10le" if mode == "opaque" else "yuva444p10le"
subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
                f"color=c=black@0.0:s={width}x{height}:r={fps},format=rgba,"
                f"drawbox=x=20:y=20:w=120:h=60:color=red@1.0:t=fill:replace=1:enable='{show}'",
                "-frames:v", str(frames), "-c:v", "prores_ks", "-profile:v", "4444", "-pix_fmt", pix, out], check=True)
'''


def run(*args, text=True, **kwargs):
    return subprocess.run([str(a) for a in args], check=True, capture_output=True, text=text, **kwargs)


def cli(*args, env=None, check=True, cwd=None):
    """Run motion_layer.py. Returns the finished process; the words it says are in .stderr."""
    result = subprocess.run([sys.executable, str(CLI), *[str(a) for a in args]], capture_output=True, text=True, env=env,
                            cwd=cwd)
    if check and result.returncode:
        raise AssertionError(f"motion_layer.py {' '.join(map(str, args))} failed:\n{result.stderr}")
    return result


def make_stub(folder, version=ml_hyperframes.PIN_VERSION, mode="good"):
    """A folder that looks like an installed HyperFrames, holding the stand-in program."""
    folder = Path(folder)
    package = folder / "node_modules" / "hyperframes"
    bin_dir = folder / "node_modules" / ".bin"
    package.mkdir(parents=True)
    bin_dir.mkdir(parents=True)
    (package / "package.json").write_text(json.dumps({"name": "hyperframes", "version": version}))
    program = bin_dir / "hyperframes"
    program.write_text(STUB.replace("#!/usr/bin/env python3", "#!" + sys.executable, 1))
    program.chmod(program.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    (bin_dir / "mode.txt").write_text(mode)
    return folder


def stub_calls(folder):
    log = Path(folder) / "node_modules" / ".bin" / "calls.jsonl"
    return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []


def set_mode(folder, mode):
    (Path(folder) / "node_modules" / ".bin" / "mode.txt").write_text(mode)


def fake_browser(folder):
    """An empty file that stands for a browser. The stand-in tool never starts it."""
    path = Path(folder) / "stand-in-browser"
    path.write_text("")
    return path


def make_base(path, seconds=6, size="320x180", fps=24, audio=True, color=None):
    """A synthetic video: a moving test pattern, or one flat colour, with a test tone."""
    source = f"color=c={color}:s={size}:r={fps}:d={seconds}" if color else f"testsrc2=size={size}:rate={fps}:duration={seconds}"
    command = ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", source]
    if audio:
        command += ["-f", "lavfi", "-i", f"sine=frequency=330:duration={seconds}", "-c:a", "aac", "-shortest"]
    run(*command, "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p", path)
    return Path(path)


def frame_hashes(path):
    """One fingerprint for each frame of a video's picture."""
    out = run("ffmpeg", "-v", "error", "-i", path, "-map", "0:v", "-f", "framemd5", "-").stdout
    return [line.split(",")[-1].strip() for line in out.splitlines() if line and not line.startswith("#")]


def audio_hash(path):
    """A fingerprint of a video's sound as stored, without decoding it."""
    return run("ffmpeg", "-v", "error", "-i", path, "-map", "0:a", "-c", "copy", "-f", "md5", "-").stdout.strip()


def have_ffmpeg():
    import shutil
    return bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))


def clean_env(**extra):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("MOTION_LAYER_", "HYPERFRAMES_"))}
    env.update(extra)
    return env


# Receipts in the shape each of the faceless-video skill's assemblers writes. Every value is made up.
RECEIPTS = {
    "blocks": {"script": "assemble_blocks.sh", "out": "final.mp4", "blocks": 2, "clip_seconds": 3, "last_seconds": 3,
               "total_s": 6, "width": 320, "height": 180, "fps": "24", "music": False, "per_block": []},
    "final": {"script": "assemble_final.sh", "manifest_version": 2, "assembly_attempts": 1, "out": "final.mp4",
              "blocks": 2, "clip_seconds": 3, "total_s": 6, "actual_s": 6.0, "width": 320, "height": 180, "fps": "24",
              "per_block": [{"n": 1, "clip": "a.mp4", "clip_s": 3.0}, {"n": 2, "clip": "b.mp4", "clip_s": 3.0}]},
    "slides_beats": {"script": "assemble_slides.sh", "out": "final.mp4", "beats": 3, "total_s": 6.0, "actual_s": 6.0,
                     "requested_s": 6, "blocks": 1, "width": 320, "height": 180, "fps": "24", "per_beat": [
                         {"n": 1, "images": "a.png", "voice": "a.mp3", "take_s": 1.2, "slide_s": 1.5, "start_s": 0, "x2": False},
                         {"n": 2, "images": "b.png", "voice": "b.mp3", "take_s": 2.2, "slide_s": 2.5, "start_s": 1.5, "x2": False},
                         {"n": 3, "images": "c.png", "voice": "c.mp3", "take_s": 1.7, "slide_s": 2.0, "start_s": 4.0, "x2": False}]},
    "slides_frames": {"manifest_version": 2, "timeline_version": 2, "assembly_attempts": 1, "script": "assemble_slides.sh",
                      "mode": "frame-by-frame", "out": "final.mp4", "frames": 2, "narration_s": 6.0, "actual_s": 6.0,
                      "requested_s": 6, "blocks": 1, "width": 320, "height": 180, "fps": "30", "per_frame": [
                          {"n": 1, "beat_n": 1, "start": 0, "end": 3, "image": "a.png", "dur": 3},
                          {"n": 2, "beat_n": 2, "start": 3, "end": 6, "image": "b.png", "dur": 3}]},
    "partial_edit": {"manifest_version": 2, "script": "assemble_partial_edit.sh", "assembly_attempts": 1,
                     "source_s": 6.0, "requested_s": 6.0, "actual_s": 6.0, "segments": 1, "patch_count": 1,
                     "per_segment": [{"start_s": 1.0, "end_s": 2.0}]},
}


def write_receipt(video, shape):
    """Put a receipt of the given shape beside a video, where the scripts look for it."""
    path = Path(str(video) + ".assembly.json")
    path.write_text(json.dumps(RECEIPTS[shape]))
    return path
