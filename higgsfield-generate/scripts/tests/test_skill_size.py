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
    text = SKILL.read_text(encoding="utf-8")
    for name in ("paid-job-safeguards.md", "generation-record.md"):
        assert name in text, f"SKILL.md no longer points to {name}"
    # The entry file must send every paid job through the safeguards, in its rules and in
    # its numbered steps, and must not tell the reader to submit one directly.
    step = next((line for line in text.splitlines() if line.startswith("4. **Quote")), "")
    assert "paid_job.py\" quote" in step and "paid_job.py run" in step, (
        "Quick-start step 4 must quote with paid_job.py and submit with paid_job.py run")
    assert "Never submit one with `higgsfield generate create`" in text, (
        "the rule against submitting a paid job directly is gone from SKILL.md")
    for phrase in ("Submit and wait in one shot", "When you call the CLI directly"):
        assert phrase not in text, f"SKILL.md again tells the reader to submit directly: {phrase}"
    examples = [line for line in text.splitlines()
                if line.startswith("higgsfield generate create ")]
    note = "Do not run one as written: quote and run it with `scripts/paid_job.py`"
    assert not examples or note in text, (
        "SKILL.md shows generate create commands without saying they go through paid_job.py")
    print(f"generate skill: {count} lines, within {LIMIT}")


if __name__ == "__main__":
    main()
