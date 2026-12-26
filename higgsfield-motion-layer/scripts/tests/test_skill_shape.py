#!/usr/bin/env python3
"""The skill's own shape: its size, its version, its links, and that every example is marked as example data.

Needs only Python. It reads files in this repository and runs nothing.
"""
import json
import re
import unittest

import helpers
import ml_hyperframes
import ml_plan

SKILL = helpers.SKILL
TEXT = (SKILL / "SKILL.md").read_text(encoding="utf-8")
DOCS = [SKILL / "SKILL.md", *sorted((SKILL / "references").glob("*.md"))]
ASSEMBLY = {"blocks": 9, "clip_seconds": 10.0, "last_seconds": 10.0, "starts": [i * 10.0 for i in range(9)], "total": 90.0}
CANVAS = {"width": 1920, "height": 1080, "fps": 24}
MADE_UP = re.compile(r"example|made[- ]up", re.IGNORECASE)


def front_matter():
    block = re.match(r"^---\n(.*?)\n---\n", TEXT, re.DOTALL).group(1)
    version = re.search(r"^version:\s*(\S+)", block, re.MULTILINE).group(1)
    name = re.search(r"^name:\s*(\S+)", block, re.MULTILINE).group(1)
    description = re.search(r"^description:\s*\|\n((?:  .*\n?)+)", block, re.MULTILINE).group(1)
    return version, name, " ".join(line.strip() for line in description.splitlines())


def json_blocks(path):
    return [json.loads(block) for block in re.findall(r"```json\n(.*?)```", path.read_text(encoding="utf-8"), re.DOTALL)]


def layers_in(block):
    if isinstance(block, dict) and "layers" in block:
        return block["layers"]
    return [block] if isinstance(block, dict) and "kind" in block else []


def words_in(value):
    """Every word a layer would put on screen, from any depth of its settings."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, inner in value.items():
            if key not in ("id", "kind", "style", "direction", "position", "animation", "side", "color", "outline",
                           "highlight", "prefix", "suffix", "x"):
                yield from words_in(inner)
    elif isinstance(value, list):
        for inner in value:
            yield from words_in(inner)


class Shape(unittest.TestCase):
    def test_the_skill_file_follows_the_repository_rules(self):
        version, name, description = front_matter()
        self.assertEqual(name, SKILL.name)
        self.assertEqual(version, (helpers.REPO / "VERSION").read_text().strip())
        self.assertLessEqual(len(description), 1024)
        self.assertIn("Use when", description)
        self.assertIn("NOT for", description)
        self.assertLess(len(TEXT.splitlines()), 300)
        self.assertIsNone(re.search(r"(^|[^./])\.\./", TEXT, re.MULTILINE), "the skill must not point outside its own folder")

    def test_every_reference_is_linked_and_every_link_resolves(self):
        linked = set(re.findall(r"references/([a-zA-Z0-9_.-]+\.md)", TEXT))
        on_disk = {path.name for path in (SKILL / "references").glob("*.md")}
        self.assertEqual(linked, on_disk)
        for path in DOCS:
            for target in re.findall(r"`((?:scripts|examples|data|hyperframes-pin)/[A-Za-z0-9_./-]+)`", path.read_text()):
                self.assertTrue((SKILL / target).exists(), f"{path.name} names {target}, which does not exist")

    def test_the_repository_lists_the_skill_everywhere_it_lists_skills(self):
        market = json.loads((helpers.REPO / ".claude-plugin" / "marketplace.json").read_text())
        self.assertIn(f"./{SKILL.name}", market["plugins"][0]["skills"])
        for name in ("README.md", "CLAUDE.md", "INSTALL.md", "setup"):
            self.assertIn(SKILL.name, (helpers.REPO / name).read_text(), name)
        workflow = (helpers.REPO / ".github" / "workflows" / "video-assembly.yml").read_text()
        for test in sorted((SKILL / "scripts" / "tests").glob("test_*.py")):
            self.assertIn(f"{SKILL.name}/scripts/tests/{test.name}", workflow, f"{test.name} is not run by the workflow")

    def test_the_documents_name_the_pinned_version_and_the_three_switches(self):
        text = (SKILL / "references" / "hyperframes.md").read_text()
        self.assertIn(ml_hyperframes.PIN_VERSION, text)
        self.assertNotRegex(text.replace(ml_hyperframes.PIN_VERSION, ""), r"\b0\.\d+\.\d+\b")
        for name in ml_hyperframes.FORCED_ENV:
            self.assertIn(name, text)
        for mode in ml_hyperframes.NETWORK_MODES:
            self.assertIn(f"| `{mode}` |", text)
        for verb in ("publish", "share", "cloud", "auto", "login"):
            self.assertIn(f"`{verb}`", text)
        self.assertIn("199c12c", text)
        self.assertIn("Apache", text)
        # The commit id is where the source was read. It is not offered as proof of what npm installs.
        self.assertIn("carries no commit id", text)
        self.assertIn("package-lock.json", text)

    def test_the_package_count_in_the_notes_is_the_lock_file_s(self):
        packages = json.loads((SKILL / "hyperframes-pin" / "package-lock.json").read_text())["packages"]
        named = {name: entry for name, entry in packages.items() if name}
        optional = sum(1 for entry in named.values() if entry.get("optional"))
        text = (SKILL / "references" / "hyperframes.md").read_text()
        self.assertIn(f"The lock file lists {len(named)} packages. {optional} of them are optional", text)
        tool = named["node_modules/hyperframes"]
        self.assertEqual(tool["version"], ml_hyperframes.PIN_VERSION)
        self.assertTrue(tool["integrity"].startswith("sha512-"))

    def test_every_example_is_marked_as_example_data(self):
        blocks = [(path.name, block) for path in DOCS for block in json_blocks(path)]
        blocks += [(path.name, json.loads(path.read_text())) for path in sorted((SKILL / "examples").glob("*.json"))]
        seen = 0
        for where, block in blocks:
            for layer in layers_in(block):
                seen += 1
                if layer["kind"] in ml_plan.DATA_KINDS:
                    self.assertIs(layer.get("example_data"), True, f"{where}: a {layer['kind']} example is not marked")
                    self.assertNotIn("source", layer, f"{where}: an example must not claim a source")
                for words in words_in(layer):
                    self.assertRegex(words, MADE_UP, f"{where}: \"{words}\" does not say it is an example")
        self.assertGreaterEqual(seen, 15)
        for path in DOCS[1:]:
            if json_blocks(path):
                self.assertRegex(path.read_text(), r"Every name, figure and place in the examples on this page is example data")
        self.assertIn("example data", json.loads((SKILL / "examples" / "example-plan.json").read_text())["note"])

    def test_every_documented_example_is_a_plan_the_scripts_accept(self):
        import ml_compose
        for path in [*DOCS, *sorted((SKILL / "examples").glob("*.json"))]:
            blocks = json_blocks(path) if path.suffix == ".md" else [json.loads(path.read_text())]
            for block in blocks:
                layers = layers_in(block)
                if not layers:
                    continue          # a style example, not a layer
                raw = block if "layers" in block else {"layers": [dict(layers[0])]}
                plan = ml_plan.check_plan(raw, str(SKILL / "examples"), CANVAS, ASSEMBLY)
                for layer in plan["layers"]:
                    ml_compose.compose_layer(plan, layer)

    def test_every_kind_and_setting_is_documented(self):
        kinds = (SKILL / "references" / "layer-kinds.md").read_text()
        plan = (SKILL / "references" / "layer-plan.md").read_text()
        for kind, keys in ml_plan.KIND_KEYS.items():
            self.assertIn(f"## {kind}", kinds)
            for key in keys:
                self.assertIn(f"`{key}`", kinds, f"{kind}.{key} is not documented")
        for key in (*ml_plan.DEFAULT_STYLE, "piece", "captions", "canvas", "layers", "at", "cut", "duration", "id", "kind"):
            self.assertIn(f"`{key}`", plan, f"{key} is not documented")
        for style in ml_plan.TRANSITION_STYLES:
            self.assertIn(f"`{style}`", kinds)

    def test_nothing_generated_is_committed(self):
        for pattern in ("*.mov", "*.mp4", "*.webm", "*.png", "*.jpg", "*.wav", "node_modules"):
            self.assertEqual(list(SKILL.rglob(pattern)), [], pattern)


if __name__ == "__main__":
    unittest.main(verbosity=1)
