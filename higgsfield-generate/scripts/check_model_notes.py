#!/usr/bin/env python3
"""Compare the live model list with the model notes in this skill.

Save the live list first, then run this on the saved file:

    higgsfield model list --json > models.json
    python3 check_model_notes.py --models models.json

It reads files only. It never calls Higgsfield and never spends credits. It reports:
  - live ids that the notes do not name anywhere;
  - ids the notes mark as not yet confirmed that the live list now holds;
  - ids the notes mark as not yet confirmed that the live list does not hold;
  - ids the notes mark as not yet confirmed that the notes already route to: in the
    skill's entry file, or in the catalogue's preferred defaults or picking flow.

It ends with 0 when the notes need no change and with 1 when they do.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

SKILL = Path(__file__).resolve().parents[1]
CATALOG = SKILL / "references" / "model-catalog.md"
UNCONFIRMED = "not yet confirmed with the CLI"
ID_FIELDS = ("job_set_type", "id", "model", "model_id", "jst", "slug", "name")
LIST_FIELDS = ("models", "items", "data", "results")
ID_SHAPE = re.compile(r"^[a-z0-9]+(?:_[a-z0-9]+)*$")


def live_ids(payload: Any) -> list[str]:
    """Find the model ids in a saved copy of `higgsfield model list --json`."""
    if isinstance(payload, dict):
        for field in LIST_FIELDS:
            if isinstance(payload.get(field), list):
                return live_ids(payload[field])
        return sorted(key for key in payload if ID_SHAPE.match(key))
    ids = []
    for item in payload if isinstance(payload, list) else []:
        if isinstance(item, str):
            ids.append(item)
        elif isinstance(item, dict):
            value = next((item[f] for f in ID_FIELDS
                          if isinstance(item.get(f), str) and ID_SHAPE.match(item[f])), None)
            if value:
                ids.append(value)
    return sorted(set(ids))


def unconfirmed_ids(catalog_text: str) -> list[str]:
    """Read the ids from the table rows that carry the not-yet-confirmed label."""
    ids = []
    for line in catalog_text.splitlines():
        if line.startswith("|") and UNCONFIRMED in line:
            match = re.match(r"\|\s*`([a-z0-9_]+)`", line)
            if match:
                ids.append(match.group(1))
    return ids


def named_ids(folder: Path) -> set[str]:
    """Every id-shaped word in backticks in the skill's entry file and references."""
    text = (folder / "SKILL.md").read_text(encoding="utf-8")
    for path in sorted((folder / "references").glob("*.md")):
        text += path.read_text(encoding="utf-8")
    return set(re.findall(r"`([a-z0-9]+(?:_[a-z0-9]+)*)`", text))


def routing_text(skill_text: str, catalog_text: str) -> str:
    """Return the text that decides which model is used.

    That is the whole entry file, plus two parts of the catalogue: the "Preferred
    defaults" list near its top and the "Picking flow" section. The table of ids that
    are not yet confirmed is not part of it.
    """
    parts = [skill_text]
    lines = catalog_text.splitlines()
    for index, line in enumerate(lines):
        if line.lower().startswith("preferred defaults"):
            for item in lines[index + 1:]:
                if item.startswith(("#", "---")):
                    break
                parts.append(item)
        elif line.startswith("## ") and "picking flow" in line.lower():
            for item in lines[index + 1:]:
                if item.startswith("## "):
                    break
                parts.append(item)
    return "\n".join(parts)


def routed_ids(waiting: list[str], routing: str) -> list[str]:
    """Return the ids that are not yet confirmed but are already routed to."""
    named = set(re.findall(r"`([a-z0-9]+(?:_[a-z0-9]+)*)`", routing))
    return [model for model in waiting if model in named]


def compare(live: list[str], catalog_text: str, named: set[str],
            routing: str = "") -> dict[str, list[str]]:
    waiting = unconfirmed_ids(catalog_text)
    return {
        "not_named": [i for i in live if i not in named],
        "now_confirmed": [i for i in waiting if i in live],
        "not_in_live_list": [i for i in waiting if i not in live],
        "used_before_confirmed": routed_ids(waiting, routing),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--models", required=True,
                        help="A file saved from `higgsfield model list --json`.")
    parser.add_argument("--json", action="store_true", help="Print the result as JSON.")
    args = parser.parse_args()
    try:
        payload = json.loads(Path(args.models).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        print(f"ERROR: {args.models} could not be read as JSON. Save it again with "
              "`higgsfield model list --json`.", file=sys.stderr)
        return 2
    live = live_ids(payload)
    if not live:
        print(f"ERROR: no model id was found in {args.models}. The notes were not checked.",
              file=sys.stderr)
        return 2
    catalog = CATALOG.read_text(encoding="utf-8")
    routing = routing_text((SKILL / "SKILL.md").read_text(encoding="utf-8"), catalog)
    result = compare(live, catalog, named_ids(SKILL), routing)
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        print(f"The live list holds {len(live)} model id(s).")
        for key, sentence in (
            ("not_named", "live id(s) are not named in these notes"),
            ("now_confirmed", "id(s) marked as not yet confirmed are in the live list"),
            ("not_in_live_list", "id(s) marked as not yet confirmed are not in the live list"),
            ("used_before_confirmed",
             "id(s) marked as not yet confirmed are already used as a default or in a routing rule"),
        ):
            names = result[key]
            print(f"{len(names)} {sentence}" + (": " + ", ".join(names) + "." if names else "."))
    return 1 if any(result.values()) else 0


if __name__ == "__main__":
    sys.exit(main())
