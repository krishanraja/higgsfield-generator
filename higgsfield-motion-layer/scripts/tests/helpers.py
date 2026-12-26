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


def cli(*args, env=None, check=True):
    """Run motion_layer.py. Returns the finished process; the words it says are in .stderr."""
    result = subprocess.run([sys.executable, str(CLI), *[str(a) for a in args]], capture_output=True, text=True, env=env)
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
