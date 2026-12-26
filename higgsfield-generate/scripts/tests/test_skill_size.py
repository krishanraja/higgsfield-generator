#!/usr/bin/env python3
"""Hold the generate skill's entry file to the size it had before this copy's additions.

CLAUDE.md asks every SKILL.md to aim for under 300 lines. The generate skill arrived from
upstream at 324. New guidance belongs in references/, so this file may shrink but not grow.
"""
from pathlib import Path

LIMIT = 324
SKILL = Path(__file__).resolve().parents[2] / "SKILL.md"


def main():
    count = len(SKILL.read_text(encoding="utf-8").splitlines())
    assert count <= LIMIT, (
        f"{SKILL} has {count} lines; the limit is {LIMIT}. Move detail into references/."
    )
    for name in ("paid-job-safeguards.md", "generation-record.md"):
        assert name in SKILL.read_text(encoding="utf-8"), f"SKILL.md no longer points to {name}"
    print(f"generate skill: {count} lines, within {LIMIT}")


if __name__ == "__main__":
    main()
