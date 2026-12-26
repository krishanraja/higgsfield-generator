#!/usr/bin/env python3
"""ml_hyperframes: the one place this skill runs the HyperFrames command-line tool.

HyperFrames (github.com/heygen-com/hyperframes, Apache-2.0) turns a web page
into video frame by frame. This skill uses it for one job only: rendering a
layer's page to a video with a transparent background. This module holds the
rules that keep that job local and repeatable:

  - the tool must be the exact pinned version, or nothing runs;
  - only the "render" command is ever built, with a fixed set of options;
  - usage reporting and the update check are switched off on every run;
  - the tool gets a short list of harmless settings from the caller and
    nothing else, so no key or token in the session can reach it;
  - it starts in an empty folder, so it cannot pick up a settings file;
  - it uses a browser already on the machine and never downloads one;
  - where the machine allows it, it runs with the network switched off.

No HyperFrames code is copied here. The tool is installed unchanged from npm.
"""
import glob
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

PIN_VERSION = "0.10.75"          # the same number is in hyperframes-pin/package.json; a test holds them together
PIN_DIR = Path(__file__).resolve().parents[1] / "hyperframes-pin"
MIN_NODE = (22, 19, 0)           # HyperFrames 0.10.75 needs Node 22.19 or newer
INSTALL_ENV = "MOTION_LAYER_HYPERFRAMES"   # the folder the pinned tool was installed into
BROWSER_ENV = "MOTION_LAYER_BROWSER"       # a Chrome or Chrome Headless Shell to use
# Always set, whatever the caller's settings say.
FORCED_ENV = {
    "HYPERFRAMES_NO_TELEMETRY": "1",       # no usage reports
    "DO_NOT_TRACK": "1",                   # the common switch for the same thing
    "HYPERFRAMES_NO_UPDATE_CHECK": "1",    # no background process that contacts npm and GitHub
    "HYPERFRAMES_NO_AUTO_INSTALL": "1",    # never install anything by itself
    "HYPERFRAMES_SKIP_SKILLS": "1",        # never write its own skill files into a project
}
# The only settings the tool inherits. Keys, tokens and proxy settings are not on this list.
PASS_ENV = ("PATH", "PATHEXT", "SYSTEMROOT", "WINDIR", "COMSPEC", "TEMP", "TMP", "TMPDIR", "LANG", "LC_ALL", "TZ",
            "FONTCONFIG_PATH", "FONTCONFIG_FILE", "HYPERFRAMES_FFMPEG_PATH", "HYPERFRAMES_FFPROBE_PATH")
# The one command this skill may run. The others upload, publish, sign in or spend, and are never built.
ALLOWED_VERB = "render"
REFUSED_VERBS = ("publish", "share", "cloud", "auto", "login", "logout", "auth", "upgrade", "add", "init", "capture",
                 "reverse", "tts", "transcribe", "preview", "studio", "lambda", "cloudrun", "remove-background")
FORMATS = {"mov": ".mov", "webm": ".webm"}
HEADLESS_SHELLS = "/opt/pw-browsers/chromium_headless_shell-*/chrome-headless-shell-*/chrome-headless-shell"
COMMON_BROWSERS = ("/usr/bin/google-chrome", "/usr/bin/google-chrome-stable", "/usr/bin/chromium",
                   "/usr/bin/chromium-browser", "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")


NETOFF = Path(__file__).resolve().parent / "ml_netoff.py"
# "auto" switches the network off for the render wherever the machine allows it. "off" insists on it. "on" never does.
NETWORK_MODES = ("auto", "off", "on")
NOT_STARTED = 96                 # ml_netoff's exit code when the program it was given could not be started at all
_network_probe = {}


class RenderError(RuntimeError):
    """The layer was not rendered. The message says what stopped it and what to do."""


def default_install_dir(environ=None):
    env = os.environ if environ is None else environ
    if env.get(INSTALL_ENV):
        return Path(env[INSTALL_ENV])
    cache = env.get("XDG_CACHE_HOME") or str(Path(env.get("HOME", "~")).expanduser() / ".cache")
    return Path(cache) / "higgsfield-motion-layer" / f"hyperframes-{PIN_VERSION}"


def install_command(target):
    return f"python3 scripts/motion_layer.py install --to {target}"


def installed_version(install_dir):
    """The version of HyperFrames in install_dir, or None when it is not installed there."""
    manifest = Path(install_dir) / "node_modules" / "hyperframes" / "package.json"
    try:
        return json.loads(manifest.read_text(encoding="utf-8")).get("version")
    except (OSError, ValueError):
        return None


def binary(install_dir):
    """The pinned tool's program file. Raises RenderError unless the exact pinned version is installed."""
    install_dir = Path(install_dir)
    found = installed_version(install_dir)
    if found is None:
        raise RenderError(f"HyperFrames is not installed in {install_dir}. Install the pinned version with: "
                          f"{install_command(install_dir)}")
    if found != PIN_VERSION:
        raise RenderError(f"The HyperFrames in {install_dir} is version {found}, and this skill is pinned to "
                          f"{PIN_VERSION}. Install the pinned version with: {install_command(install_dir)}")
    name = "hyperframes.cmd" if os.name == "nt" else "hyperframes"
    path = install_dir / "node_modules" / ".bin" / name
    if not path.exists():
        raise RenderError(f"The HyperFrames program file is missing from {path.parent}. Install it again with: "
                          f"{install_command(install_dir)}")
    return path


def node_version():
    """Node's version as a tuple, or None when Node is not on the machine."""
    node = shutil.which("node")
    if not node:
        return None
    try:
        text = subprocess.run([node, "--version"], capture_output=True, text=True, timeout=20).stdout.strip()
        return tuple(int(part) for part in text.lstrip("v").split(".")[:3])
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def _runs_on_node(program):
    """True when the program file is started by Node, as the real tool is. A test stand-in written in Python is not."""
    try:
        with open(Path(program).resolve(), "rb") as handle:
            first = handle.readline(200)
    except OSError:
        return True
    return not first.startswith(b"#!") or b"node" in first


def find_browser(explicit=None, environ=None):
    """A browser already on this machine, or None. The tool is never allowed to download one."""
    env = os.environ if environ is None else environ
    for want in (explicit, env.get(BROWSER_ENV), env.get("HYPERFRAMES_BROWSER_PATH")):
        if want:
            return want if Path(want).is_file() else None
    shells = sorted(glob.glob(HEADLESS_SHELLS))
    if shells:
        return shells[-1]
    for path in COMMON_BROWSERS:
        if Path(path).is_file():
            return path
    return None


def tool_env(browser, private_dir, environ=None):
    """The complete set of settings the tool runs with."""
    src = os.environ if environ is None else environ
    env = {key: src[key] for key in PASS_ENV if key in src}
    private_dir = str(private_dir)
    # Its home, settings and cache all point at a private folder, so it reads no saved sign-in and leaves nothing behind.
    env.update({"HOME": private_dir, "USERPROFILE": private_dir, "XDG_CACHE_HOME": os.path.join(private_dir, "cache"),
                "XDG_CONFIG_HOME": os.path.join(private_dir, "config"),
                "HYPERFRAMES_CONFIG_DIR": os.path.join(private_dir, "config"),
                "HYPERFRAMES_CACHE_DIR": os.path.join(private_dir, "cache"),
                "HYPERFRAMES_BROWSER_PATH": str(browser)})
    env.update(FORCED_ENV)
    return env


def render_command(program, project, out_file, fps, fmt="mov", workers=1):
    """The exact command line. It is built here and nowhere else, and it always starts with "render"."""
    if fmt not in FORMATS:
        raise RenderError(f"The format {fmt!r} cannot carry transparency. Use mov or webm.")
    command = [str(program), ALLOWED_VERB, str(project), "--format", fmt, "--output", str(out_file),
               "--fps", str(fps), "--workers", str(int(workers)), "--quiet"]
    assert command[1] == ALLOWED_VERB and not set(command) & {"--docker", "--background", *REFUSED_VERBS}
    return command


def network_off_prefix():
    """The words to put before a command so it runs with no network but the machine talking to itself.

    Returns an empty list where that is not possible: not Linux, no `unshare`, or a system that does not let an
    ordinary user make a network sandbox.
    """
    if "prefix" not in _network_probe:
        prefix = []
        tool = shutil.which("unshare") if sys.platform.startswith("linux") else None
        if tool:
            candidate = [tool, "-rn", sys.executable, str(NETOFF)]
            try:
                works = subprocess.run(candidate, capture_output=True, timeout=20).returncode == 0
            except (OSError, subprocess.SubprocessError):
                works = False
            prefix = candidate if works else []
        _network_probe["prefix"] = prefix
    return list(_network_probe["prefix"])


def _kill_tree(proc):
    if os.name == "nt":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True)
    else:
        try:
            os.killpg(proc.pid, 9)
        except (ProcessLookupError, PermissionError):
            proc.kill()
    proc.communicate()


def render(project, out_file, fps, install_dir=None, browser=None, fmt="mov", timeout=900, environ=None, workers=1,
           network="auto", report=None):
    """Render one layer folder to a transparent video file with the pinned tool. Raises RenderError on any failure.

    network is "auto", "off" or "on" (see NETWORK_MODES). When report is a dict, report["network_off"] says
    whether the render ran with the network switched off.
    """
    if network not in NETWORK_MODES:
        raise RenderError(f"The network setting {network!r} is not one of: {', '.join(NETWORK_MODES)}.")
    # The tool is started in another, empty folder, so the install folder is made absolute first: a folder given
    # relative to where the user stands would not be found from there.
    install_dir = Path(os.path.abspath((Path(install_dir) if install_dir else default_install_dir(environ)).expanduser()))
    program = binary(install_dir)
    if _runs_on_node(program):
        found = node_version()
        if found is None:
            raise RenderError("Node.js is not installed. HyperFrames needs Node 22.19 or newer.")
        if found < MIN_NODE:
            raise RenderError(f"Node.js is version {'.'.join(map(str, found))}, and HyperFrames {PIN_VERSION} needs "
                              f"22.19 or newer.")
    chosen = find_browser(browser, environ)
    if not chosen:
        raise RenderError(
            f"No browser was found to draw the frames. Set {BROWSER_ENV} to the path of Chrome or Chrome Headless "
            f"Shell, or pass --browser. This skill never lets HyperFrames download a browser by itself.")
    chosen = os.path.abspath(chosen)             # for the same reason: the tool starts in another folder
    project, out_file = Path(project).resolve(), Path(out_file).resolve()
    if not (project / "index.html").is_file():
        raise RenderError(f"The layer folder {project} has no index.html. Run the build step first.")
    out_file.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="motion-layer-hf-") as private:
        start_dir = Path(private) / "start"      # an empty folder: no .env file here for the tool to load
        start_dir.mkdir()
        prefix = [] if network == "on" else network_off_prefix()
        if network == "off" and not prefix:
            raise RenderError("The network could not be switched off for the render on this machine. That needs Linux "
                              "with `unshare` and permission to make a network sandbox. Pass --network auto to render "
                              "without it; the other rules still hold.")
        if report is not None:
            report["network_off"] = bool(prefix)
        hint = (" The render ran with the network switched off. If the browser cannot start that way on this "
                "machine, pass --network on.") if prefix else ""
        command = prefix + render_command(program, project, out_file, fps, fmt, workers)
        group = ({"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt"
                 else {"start_new_session": True})
        try:
            proc = subprocess.Popen(command, env=tool_env(chosen, private, environ), cwd=str(start_dir),
                                    stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                    text=True, **group)
        except OSError as exc:
            raise RenderError(f"HyperFrames could not be started from {program}: {exc}") from None
        try:
            out, err = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            _kill_tree(proc)
            raise RenderError(f"HyperFrames took longer than {timeout} seconds on {project.name} and was stopped.") from None
        if proc.returncode == NOT_STARTED:
            raise RenderError(f"HyperFrames could not be started from {program}: {(err or '').strip()}")
        if proc.returncode:
            tail = "\n".join((err or out or "").strip().splitlines()[-10:])
            raise RenderError(f"HyperFrames could not render {project.name} (exit code {proc.returncode}):\n{tail}"
                              f"{chr(10) + hint.strip() if hint else ''}")
    if not out_file.is_file() or out_file.stat().st_size == 0:
        raise RenderError(f"HyperFrames finished and wrote no file at {out_file}.")
    return out_file


def install(target, npm=None):
    """Install the pinned version into target with npm, from the lock file kept in this skill. Returns the folder."""
    target = Path(target).resolve()
    skill_root = PIN_DIR.parent.resolve()
    if skill_root in (target, *target.parents):
        raise RenderError(f"{target} is inside the skill's own folder. Install HyperFrames somewhere outside it.")
    npm = npm or shutil.which("npm")
    if not npm:
        raise RenderError("npm is not installed. Install Node.js 22.19 or newer, which brings npm with it.")
    target.mkdir(parents=True, exist_ok=True)
    for name in ("package.json", "package-lock.json", ".npmrc"):
        shutil.copyfile(PIN_DIR / name, target / name)
    env = dict(os.environ)
    env.update(FORCED_ENV)
    # "npm ci" installs exactly what the lock file lists and checks each package against its recorded fingerprint.
    # "--ignore-scripts" stops any package running its own program while it installs.
    result = subprocess.run([npm, "ci", "--ignore-scripts", "--no-audit", "--no-fund"], cwd=str(target), env=env,
                            capture_output=True, text=True)
    if result.returncode:
        tail = "\n".join((result.stderr or result.stdout).strip().splitlines()[-10:])
        raise RenderError(f"npm could not install HyperFrames {PIN_VERSION} into {target}:\n{tail}")
    binary(target)
    return target
