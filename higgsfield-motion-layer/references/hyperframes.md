# HyperFrames: what it is here, and the rules around it

HyperFrames is a free tool from HeyGen that turns a web page into video, one frame at a time. Its code is public at `github.com/heygen-com/hyperframes` under the Apache-2.0 licence. This skill uses it for one job: turning a layer's page into a video with a transparent background, on this machine.

HyperFrames can do much more than that. It can upload a project to HeyGen, publish a video, render in HeyGen's cloud, and call paid voice and effect services. This skill uses none of it. The rules below keep it that way, and tests hold each rule.

## The rules

| Rule | How it is kept |
|---|---|
| One exact version | The skill is pinned to HyperFrames **0.10.75**. `hyperframes-pin/package.json` names that version with no range, and `hyperframes-pin/package-lock.json` records the fingerprint of it and of every package it needs. The render step reads the installed version first and refuses any other. |
| Only the render command | `scripts/ml_hyperframes.py` builds the command line in one place, and it always begins with `render`. No script in this skill names another HyperFrames command. |
| No usage reports | Every run sets `HYPERFRAMES_NO_TELEMETRY=1` and `DO_NOT_TRACK=1`, whatever the session had set. HyperFrames sends usage events by default. |
| No update check | Every run sets `HYPERFRAMES_NO_UPDATE_CHECK=1`. Without it, a normal command can start a background process that contacts npm and GitHub. `HYPERFRAMES_NO_AUTO_INSTALL=1` and `HYPERFRAMES_SKIP_SKILLS=1` are set too, so the tool installs nothing and writes no files of its own into a project. |
| No keys passed on | The tool is given a short list of harmless settings (the program path, the temporary folder, language, time zone, font settings and the FFmpeg paths) and nothing else. A key, token or proxy setting in the session does not reach it. |
| No settings file picked up | The tool reads a `.env` file from the folder it starts in. It is started in a new, empty folder. Its home, settings and cache folders point at a private temporary folder that is removed afterwards, so it finds no saved sign-in and leaves nothing behind. |
| No browser download | The tool is told which browser to use and is never left to fetch one. With no browser on the machine, rendering stops with a message. |
| The network switched off | On Linux, where the system allows it, the tool is started inside an empty network sandbox (`unshare -rn`). The only network device there is the one a machine uses to talk to itself, which the tool and the browser need. Nothing inside can reach another machine. The render step says for each layer whether the network was switched off, and the receipt records it. |
| Nothing fetched by a page | Every layer page is written by this skill and holds no link to anywhere: no font service, no script library, no picture. A font is a file you supply or one already on the machine. |

**Never run these HyperFrames commands, here or by hand:** `publish`, `share`, `cloud`, `auto`, `login` or any other sign-in, `upgrade`, `add`, `init`, `capture`, `reverse`, `tts`, `transcribe`, `preview`, `studio`, `lambda`, `cloudrun`. Several of them upload files to HeyGen or to another company, and `auto` uploads the video's sound. Never give HyperFrames a HeyGen key or any other key.

### The network setting

`render` and `run` take `--network`:

| Value | What it does |
|---|---|
| `auto` | Switches the network off for the render where the machine allows it, and renders without that where it does not. This is the default. |
| `off` | Insists. Where the network cannot be switched off, rendering stops with a message. Use this when a render must be provably unable to reach the internet. |
| `on` | Never uses the sandbox. Use it only when the browser cannot start inside the sandbox on a particular machine. |

The sandbox needs Linux, the `unshare` program, and a system that lets an ordinary user make a network sandbox. macOS and Windows do not have it, and some Linux systems forbid it. `doctor` says which case a machine is in.

One honest limit: where the network cannot be switched off, the other rules remove every reason the tool has to reach the internet and stop it reading a key, but they are not a firewall. A real render was run with the network switched off and it succeeded, which shows that rendering needs no internet.

## Installing the pinned version

Install once per machine, into a folder **outside** this skill and outside any repository:

```bash
python3 "$SKILL_DIR/scripts/motion_layer.py" install --to "$HOME/.cache/higgsfield-motion-layer/hyperframes-0.10.75"
```

That folder is where the render step looks by default. To use another folder, pass `--hyperframes <folder>` to `render` and `run`, or set `MOTION_LAYER_HYPERFRAMES`.

The command copies the three pin files into the folder and runs `npm ci --ignore-scripts` there. `npm ci` installs exactly what the lock file lists and checks every package against its recorded fingerprint. `--ignore-scripts` stops any package from running a program of its own while it installs. This is the only step in the skill that uses the internet, and it reaches the npm registry only. The lock file lists 129 packages. 58 of them are optional, and most of those are builds for one kind of machine each. npm skips the builds that do not fit the machine it runs on, so fewer than 129 are installed in any one place.

Never install HyperFrames with `npx`, with `npm install -g`, or from a version range. Each of those can bring a different version than the one this skill was tested with.

## What the machine needs

- **Node.js 22.19 or newer.** HyperFrames 0.10.75 does not run on older versions.
- **A browser already installed**: Chrome, Chromium or Chrome Headless Shell. The render step looks, in order, at `--browser`, at `MOTION_LAYER_BROWSER`, at `HYPERFRAMES_BROWSER_PATH`, at a headless shell under `/opt/pw-browsers`, then at the usual places Chrome is installed.
- **FFmpeg**, with `ffmpeg` and `ffprobe` on the path.
- **At least one font.** On a Linux machine with no fonts at all, HyperFrames stops and says so. Install a font package, or give a font file in the plan's `style`.

`python3 "$SKILL_DIR/scripts/motion_layer.py" doctor` reports all of these and contacts nothing.

## What a render produces

By default each layer becomes a `.mov` file in ProRes 4444, which carries transparency and is quick to make and read. `--format webm` makes a smaller file that takes longer. Both are checked after rendering: the right number of frames, the right size, real transparency, a clear first and last frame, and something drawn in between. A layer that fails a check is not used.

A layer is rendered again only when its page changes. Two renders of the same page with the same version give the same frames.

## Moving to a newer version

A newer HyperFrames is a decision, not a routine update, because a change in how it draws would change every layer.

1. Change the version in `hyperframes-pin/package.json` and `PIN_VERSION` in `scripts/ml_hyperframes.py` to the same number.
2. In a scratch copy of `hyperframes-pin`, run `npm install --package-lock-only --ignore-scripts` and copy the new `package-lock.json` back.
3. Read the new version's release notes for the settings named in the rules above. A renamed or removed setting means a rule no longer holds.
4. Install it and run `scripts/tests/test_real_render.py` with `MOTION_LAYER_HYPERFRAMES` set. It must pass, and the stills must look the same as before.

## Licence

HyperFrames is licensed under the Apache License, Version 2.0. This skill installs it unchanged from npm and runs it as a separate program. None of its source code is copied into this repository. Its repository was read at commit `199c12c`, where the command-line package states version 0.10.75, the version pinned here. The package on npm carries no commit id, so nothing proves that it was built from that exact commit. What fixes the code that gets installed is the fingerprint of each package in `hyperframes-pin/package-lock.json`, which `npm ci` checks. The commit id is a place to start reading the source and no more than that.
