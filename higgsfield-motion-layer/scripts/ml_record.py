#!/usr/bin/env python3
"""ml_record: carry a video's generation record to the layered copy of that video.

The generation record is a ledger with one JSON object on each line
(`<video>.generations.jsonl`). Lines are only ever added to it. This module
adds the base video's lines to the new video's ledger and never removes or
rewrites a line that is already there, so a public link recorded on the
layered video survives a later overlay of the same file.

The rules are the ones the generate skill's record follows:

  - a line the ledger already holds is not written twice;
  - for one job, an ending (completed, failed and the like) outranks a state
    in progress, and between two of the same sort the newer line wins;
  - a line that the ledger already outranks is left out;
  - a ledger line that is not valid JSON stops the copy and leaves the file
    as it was.

It needs Python and nothing else, and it never calls a service.
"""
import json
from pathlib import Path

# The same words the generate skill's record treats as "not ended yet". Any other status is an ending.
UNFINISHED = {"submitted", "queued", "pending", "waiting", "started", "running", "in_progress", "processing", "unknown"}
NOT_COMPARED = {"recorded_at", "source"}


class RecordError(RuntimeError):
    """The record was not carried. The message says what stopped it and what to do."""


def read_ledger(path, with_text=False):
    """Every line of a ledger as a list of records. A missing file is an empty ledger.

    With with_text, each item is (record, the line exactly as it is written in the file).
    """
    path = Path(path)
    if not path.exists():
        return []
    rows = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except ValueError:
            raise RecordError(f"Line {number} of {path} is not valid JSON. Fix or remove that line; nothing was "
                              f"written.") from None
        if not isinstance(row, dict):
            raise RecordError(f"Line {number} of {path} is not a record. Nothing was written.")
        rows.append((row, line) if with_text else row)
    return rows


def _same(a, b):
    return ({k: v for k, v in a.items() if k not in NOT_COMPARED}
            == {k: v for k, v in b.items() if k not in NOT_COMPARED})


def _rank(row):
    finished = str(row.get("status") or "").strip().lower() not in UNFINISHED
    return finished, str(row.get("recorded_at") or "")


def _job(row):
    job = row.get("job_id") if row.get("event") == "generation" else None
    return job if isinstance(job, str) else None


def carry(source, target):
    """Add source's lines to target. Returns {"added", "already_there", "older_left_out"}.

    Nothing already in target is changed or removed. The new lines are written exactly as they stand, with one write, after every line
    of both files has been read, so a bad line stops the copy before anything is written.
    """
    source, target = Path(source), Path(target)
    held, incoming = read_ledger(target), read_ledger(source, with_text=True)
    current = {}
    for row in held:
        job = _job(row)
        if job is not None and (job not in current or _rank(row) >= _rank(current[job])):
            current[job] = row
    fresh, lines, already, older = [], [], 0, 0
    for row, line in incoming:
        if any(_same(row, old) for old in held + fresh):
            already += 1
            continue
        job = _job(row)
        if job is not None:
            if job in current and _rank(row) < _rank(current[job]):
                older += 1
                continue
            current[job] = row
        fresh.append(row)
        lines.append(line)      # each line is carried exactly as it was written
    if lines:
        target.parent.mkdir(parents=True, exist_ok=True)
        text = target.read_text(encoding="utf-8") if target.exists() else ""
        joiner = "" if not text or text.endswith("\n") else "\n"
        with target.open("a", encoding="utf-8") as handle:
            handle.write(joiner + "".join(line + "\n" for line in lines))
    return {"added": len(lines), "already_there": already, "older_left_out": older}
