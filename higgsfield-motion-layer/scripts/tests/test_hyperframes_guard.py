#!/usr/bin/env python3
"""The rules around the HyperFrames tool: the exact version, one command, no reporting, no keys passed on.

Uses a stand-in for the tool, so it needs no HyperFrames, no browser and no internet.
"""
import json
import re
import tempfile
import unittest
from pathlib import Path

import helpers
import ml_hyperframes as hf

PAGE = ('<!doctype html><html><body><div data-composition-id="x" data-duration="1" data-width="320" '
        'data-height="180"></div></body></html>')
# Settings a session might hold. None of them may reach the tool. The values are made up.
SECRETS = {"HEYGEN_API_KEY": "example-not-a-key", "HYPERFRAMES_API_KEY": "example-not-a-key",
           "ELEVENLABS_API_KEY": "example-not-a-key", "OPENROUTER_API_KEY": "example-not-a-key",
           "GEMINI_API_KEY": "example-not-a-key", "HIGGSFIELD_API_KEY": "example-not-a-key",
           "GITHUB_TOKEN": "example-not-a-token", "HTTPS_PROXY": "http://proxy.example.invalid:1",
           "HTTP_PROXY": "http://proxy.example.invalid:1", "NODE_OPTIONS": "--require ./example.js",
           "HYPERFRAMES_NO_TELEMETRY": "0", "DO_NOT_TRACK": "0", "HYPERFRAMES_NO_UPDATE_CHECK": "0"}


class Guard(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="motion-layer-guard-")
        self.root = Path(self.temp.name)
        self.project = self.root / "layer"
        self.project.mkdir()
        (self.project / "index.html").write_text(PAGE)
        self.browser = helpers.fake_browser(self.root)
        self.addCleanup(self.temp.cleanup)

    def environ(self, **extra):
        return {**helpers.clean_env(), **extra}

    @unittest.skipUnless(helpers.have_ffmpeg(), "FFmpeg is not on this machine")
    def test_the_tool_gets_one_command_and_no_secrets(self):
        stub = helpers.make_stub(self.root / "hf")
        (self.root / ".env").write_text("HEYGEN_API_KEY=example-not-a-key\n")
        out = hf.render(self.project, self.root / "out" / "x.mov", "24", stub, str(self.browser),
                        environ=self.environ(**SECRETS))
        self.assertTrue(out.is_file())
        call = helpers.stub_calls(stub)[0]
        self.assertEqual(call["args"][0], "render")       # whatever is put in front to switch the network off, the tool itself is given "render" first
        self.assertEqual(call["args"][1], str(self.project.resolve()))
        self.assertEqual(call["args"][2:], ["--format", "mov", "--output", str(out), "--fps", "24", "--workers", "1", "--quiet"])
        env = call["env"]
        for name in ("HYPERFRAMES_NO_TELEMETRY", "DO_NOT_TRACK", "HYPERFRAMES_NO_UPDATE_CHECK",
                     "HYPERFRAMES_NO_AUTO_INSTALL", "HYPERFRAMES_SKIP_SKILLS"):
            self.assertEqual(env[name], "1", name)        # forced on, even though the caller had set three of them to 0
        for name in SECRETS:
            if name not in hf.FORCED_ENV:
                self.assertNotIn(name, env, name)
        self.assertEqual(env["HYPERFRAMES_BROWSER_PATH"], str(self.browser))
        # It starts in an empty folder of its own, and its home and settings point at a private folder that is then removed.
        self.assertEqual(call["cwd_files"], [])
        self.assertNotEqual(Path(call["cwd"]).resolve(), self.root.resolve())
        for name in ("HOME", "HYPERFRAMES_CONFIG_DIR", "HYPERFRAMES_CACHE_DIR"):
            self.assertTrue(env[name].startswith(str(Path(call["cwd"]).parent)), name)
        self.assertFalse(Path(call["cwd"]).exists())

    @unittest.skipUnless(helpers.have_ffmpeg(), "FFmpeg is not on this machine")
    def test_the_network_is_switched_off_where_the_machine_allows_it(self):
        stub = helpers.make_stub(self.root / "hf")
        report = {}
        hf.render(self.project, self.root / "on.mov", "24", stub, str(self.browser), network="on", report=report)
        self.assertEqual(report, {"network_off": False})
        with self.assertRaises(hf.RenderError):
            hf.render(self.project, self.root / "x.mov", "24", stub, str(self.browser), network="sometimes")
        if not hf.network_off_prefix():
            with self.assertRaises(hf.RenderError) as caught:
                hf.render(self.project, self.root / "off.mov", "24", stub, str(self.browser), network="off")
            self.assertIn("could not be switched off", str(caught.exception))
            self.skipTest("this machine does not let an ordinary user make a network sandbox")
        for mode in ("auto", "off"):
            report = {}
            hf.render(self.project, self.root / f"{mode}.mov", "24", stub, str(self.browser), network=mode, report=report)
            self.assertEqual(report, {"network_off": True})
            # Inside the sandbox the tool sees one network device: the machine talking to itself.
            self.assertEqual(helpers.stub_calls(stub)[-1]["network_devices"], ["lo"], mode)
            self.assertTrue((self.root / f"{mode}.mov").is_file())
        self.assertNotEqual(helpers.stub_calls(stub)[0]["network_devices"], ["lo"])

    def test_the_sandbox_helper_refuses_a_place_that_is_not_empty(self):
        import subprocess
        import sys
        result = subprocess.run([sys.executable, str(hf.NETOFF), sys.executable, "-c", "print('ran')"],
                                capture_output=True, text=True)
        import socket
        if [name for _, name in socket.if_nameindex()] == ["lo"]:
            self.skipTest("this machine has no network device of its own, so the refusal cannot be shown")
        self.assertEqual(result.returncode, 97)
        self.assertIn("not an empty network sandbox", result.stderr)
        self.assertNotIn("ran", result.stdout)

    def test_only_render_can_be_built(self):
        command = hf.render_command("hyperframes", "layer", "x.mov", "24")
        self.assertEqual(command[1], "render")
        self.assertFalse(set(command) & set(hf.REFUSED_VERBS))
        for flag in ("--docker", "--background", "--skill", "--batch"):
            self.assertNotIn(flag, command)
        with self.assertRaises(hf.RenderError):
            hf.render_command("hyperframes", "layer", "x.mp4", "24", fmt="mp4")
        # No script in this skill names another HyperFrames command to run.
        for script in helpers.SCRIPTS.glob("*.py"):
            text = script.read_text()
            for verb in hf.REFUSED_VERBS:
                self.assertIsNone(re.search(rf"hyperframes[\"', ]+{verb}\b", text), f"{script.name} mentions {verb}")
            self.assertNotIn("npx", text, script.name)
        self.assertEqual(sum(s.read_text().count("ALLOWED_VERB,") for s in helpers.SCRIPTS.glob("*.py")), 1)

    def test_only_the_pinned_version_runs(self):
        with self.assertRaises(hf.RenderError) as caught:
            hf.render(self.project, self.root / "x.mov", "24", self.root / "nothing-here", str(self.browser))
        self.assertIn("is not installed", str(caught.exception))
        self.assertIn("motion_layer.py install --to", str(caught.exception))
        other = helpers.make_stub(self.root / "other", version="0.10.76")
        with self.assertRaises(hf.RenderError) as caught:
            hf.render(self.project, self.root / "x.mov", "24", other, str(self.browser))
        self.assertIn("is version 0.10.76, and this skill is pinned to 0.10.75", str(caught.exception))
        self.assertEqual(helpers.stub_calls(other), [])

    def test_an_old_node_is_named_before_the_tool_is_started(self):
        stub = helpers.make_stub(self.root / "hf")
        program = stub / "node_modules" / ".bin" / "hyperframes"
        program.write_text("#!/usr/bin/env node\n")           # shaped like the real tool, which Node starts
        real = hf.node_version
        try:
            for found, words in (((20, 11, 0), "Node.js is version 20.11.0"), (None, "Node.js is not installed")):
                hf.node_version = lambda found=found: found
                with self.assertRaises(hf.RenderError) as caught:
                    hf.render(self.project, self.root / "x.mov", "24", stub, str(self.browser))
                self.assertIn(words, str(caught.exception))
                self.assertIn("22.19 or newer", str(caught.exception))
        finally:
            hf.node_version = real

    def test_the_pin_files_name_one_exact_version(self):
        package = json.loads((hf.PIN_DIR / "package.json").read_text())
        self.assertEqual(package["dependencies"], {"hyperframes": hf.PIN_VERSION})
        self.assertRegex(hf.PIN_VERSION, r"^\d+\.\d+\.\d+$")
        lock = json.loads((hf.PIN_DIR / "package-lock.json").read_text())
        entry = lock["packages"]["node_modules/hyperframes"]
        self.assertEqual(entry["version"], hf.PIN_VERSION)
        self.assertTrue(entry["integrity"].startswith("sha512-"))
        for name, item in lock["packages"].items():
            if name:
                self.assertTrue(item["resolved"].startswith("https://registry.npmjs.org/"), name)
                self.assertTrue(item.get("integrity"), name)
        self.assertIn("ignore-scripts=true", (hf.PIN_DIR / ".npmrc").read_text())
        self.assertFalse((hf.PIN_DIR / "node_modules").exists(), "the tool itself is never committed")

    def test_no_browser_means_no_render_and_no_download(self):
        stub = helpers.make_stub(self.root / "hf")
        real = hf.find_browser
        hf.find_browser = lambda explicit=None, environ=None: None
        try:
            with self.assertRaises(hf.RenderError) as caught:
                hf.render(self.project, self.root / "x.mov", "24", stub)
        finally:
            hf.find_browser = real
        self.assertIn("never lets HyperFrames download a browser", str(caught.exception))
        self.assertEqual(helpers.stub_calls(stub), [])
        self.assertIsNone(hf.find_browser(str(self.root / "no-such-browser")))
        self.assertEqual(hf.find_browser(environ={hf.BROWSER_ENV: str(self.browser)}), str(self.browser))

    @unittest.skipUnless(helpers.have_ffmpeg(), "FFmpeg is not on this machine")
    def test_a_failed_render_says_why(self):
        stub = helpers.make_stub(self.root / "hf", mode="fail")
        with self.assertRaises(hf.RenderError) as caught:
            hf.render(self.project, self.root / "x.mov", "24", stub, str(self.browser))
        self.assertIn("exit code 3", str(caught.exception))
        self.assertIn("told to fail", str(caught.exception))
        with self.assertRaises(hf.RenderError) as caught:
            hf.render(self.root / "no-layer", self.root / "x.mov", "24", stub, str(self.browser))
        self.assertIn("has no index.html", str(caught.exception))

    def test_a_tool_that_cannot_be_started_is_named_in_one_plain_message(self):
        import subprocess
        import sys
        stub = helpers.make_stub(self.root / "hf")
        program = stub / "node_modules" / ".bin" / "hyperframes"
        program.write_text("#!/no/such/interpreter\n")
        for mode in ("on", "auto"):
            with self.assertRaises(hf.RenderError) as caught:
                hf.render(self.project, self.root / "x.mov", "24", stub, str(self.browser), network=mode)
            self.assertIn("HyperFrames could not be started from", str(caught.exception), mode)
            self.assertNotIn("Traceback", str(caught.exception), mode)
            self.assertNotIn("--network on", str(caught.exception), mode)
        # The sandbox helper itself says it in one line, with a code of its own, and shows no traceback.
        result = subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, sys.argv[1]); import ml_netoff, "
                                 "socket; socket.if_nameindex = lambda: [(1, 'lo')]; "
                                 "import fcntl; fcntl.ioctl = lambda *a: b'lo' + bytes(14) + bytes(2); "
                                 "sys.exit(ml_netoff.main(['ml_netoff', '/no/such/program']))", str(helpers.SCRIPTS)],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, hf.NOT_STARTED, result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        self.assertIn("/no/such/program", result.stderr)

    def test_a_folder_given_relative_to_here_is_made_absolute_before_the_tool_starts(self):
        import os
        if not helpers.have_ffmpeg():
            self.skipTest("FFmpeg is not on this machine")
        helpers.make_stub(self.root / "hf")
        here = os.getcwd()
        os.chdir(self.root)
        try:
            hf.render("layer", "out.mov", "24", "hf", "stand-in-browser", network="on")
            hf.render("layer", "out2.mov", "24", None, None, network="on",
                      environ={**helpers.clean_env(), hf.INSTALL_ENV: "hf", hf.BROWSER_ENV: "stand-in-browser"})
        finally:
            os.chdir(here)
        self.assertTrue((self.root / "out.mov").is_file() and (self.root / "out2.mov").is_file())
        for call in helpers.stub_calls(self.root / "hf"):
            self.assertTrue(Path(call["env"]["HYPERFRAMES_BROWSER_PATH"]).is_absolute())

    def test_install_refuses_the_skill_folder_and_uses_the_lock_file(self):
        with self.assertRaises(hf.RenderError) as caught:
            hf.install(helpers.SKILL / "hyperframes-pin" / "here")
        self.assertIn("inside the skill's own folder", str(caught.exception))
        # A stand-in for npm writes down how it was called and puts the pinned package in place.
        npm = self.root / "npm"
        npm.write_text("#!" + __import__("sys").executable + "\n"
                       "import json, os, sys\nfrom pathlib import Path\n"
                       "Path('npm-call.json').write_text(json.dumps({'args': sys.argv[1:], 'files': sorted(os.listdir('.')),"
                       " 'telemetry': os.environ.get('HYPERFRAMES_NO_TELEMETRY')}))\n"
                       "p = Path('node_modules/hyperframes'); p.mkdir(parents=True); b = Path('node_modules/.bin'); b.mkdir()\n"
                       f"(p / 'package.json').write_text(json.dumps({{'version': '{hf.PIN_VERSION}'}}))\n"
                       "(b / 'hyperframes').write_text(''); (b / 'hyperframes.cmd').write_text('')\n")
        npm.chmod(0o755)
        target = hf.install(self.root / "install", npm=str(npm))
        call = json.loads((target / "npm-call.json").read_text())
        self.assertEqual(call["args"], ["ci", "--ignore-scripts", "--no-audit", "--no-fund"])
        self.assertEqual(call["files"], [".npmrc", "package-lock.json", "package.json"])
        self.assertEqual(call["telemetry"], "1")
        self.assertEqual((target / "package-lock.json").read_bytes(), (hf.PIN_DIR / "package-lock.json").read_bytes())


if __name__ == "__main__":
    unittest.main(verbosity=1)
