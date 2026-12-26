#!/usr/bin/env python3
"""Keep a record of every generation: piece, job id, model, credits and time.

The record is a ledger file with one JSON object per line. It sits beside the
assembly receipt: a video written to `final.mp4` has its receipt in
`final.mp4.assembly.json` and its generations in `final.mp4.generations.jsonl`.
Lines are only ever added. When a job appears more than once, the newest line is
the current one, and a finished line is never replaced by an unfinished one.

This script never calls Higgsfield and never spends credits. It reads files
that are already on disk and writes the ledger.

Commands:
  path        print the ledger path that belongs to an output file
  add         record one generation from values you already hold
  from-job    record every job in JSON saved from `higgsfield generate ... --json`
  from-timeline  record the frame jobs named in a bound picture-story timeline
  merge       copy the lines of another ledger into this one
  publish     record the public link of a piece, once it is live
  summary     count generations, credits and published pieces by week
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path
from typing import Any

SCHEMA = 1
LEDGER_SUFFIX = ".generations.jsonl"
CREDIT_FIELDS = ("credits", "credits_used", "credits_spent", "credit_cost", "cost", "price")
MODEL_FIELDS = ("job_set_type", "model", "jst", "model_id")
URL_FIELDS = ("url", "result_url", "preview", "output_url")
LIST_FIELDS = ("results", "jobs", "items", "data", "generation_provenance")
COUNTED_STATUS = "completed"
# Words a job may use for "finished well". Each is written to the record as `completed`,
# so a finished job counts whichever word the tool used.
FINISHED_WORDS = frozenset(
    {"completed", "complete", "succeeded", "success", "successful", "done", "finished"})
# A job in one of these states has not ended. Any other status is an ending.
UNFINISHED_STATUSES = frozenset(
    {"submitted", "queued", "pending", "waiting", "started", "running", "in_progress",
     "processing", "unknown"})
ESTIMATE_SOURCE = "quote"


class RecordError(Exception):
    """A plain sentence that says what is wrong and how to put it right."""


def ledger_path_for(out: str | Path) -> Path:
    """Return the ledger that sits beside the assembly receipt of `out`."""
    return Path(str(out) + LEDGER_SUFFIX)


def now_utc() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _clean(name: str, value: Any, limit: int = 200) -> str:
    if not isinstance(value, str) or not value.strip():
        raise RecordError(f"The {name} is missing. Every generation record needs a {name}.")
    text = value.strip()
    if "\n" in text or "\r" in text or len(text) > limit:
        raise RecordError(f"The {name} must be one line of at most {limit} characters.")
    return text


def _credits(value: Any) -> float | None:
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        raise RecordError("Credits must be a number, such as 12 or 12.5.")
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise RecordError("Credits must be a number, such as 12 or 12.5.") from None
    if number != number or number < 0 or number == float("inf"):
        raise RecordError("Credits must be zero or more.")
    return number


def _time(value: str | None) -> str:
    if not value:
        return now_utc()
    try:
        parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise RecordError(
            "The time must look like 2026-12-28T09:30:00Z."
        ) from None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt.timezone.utc)
    return parsed.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def normal_status(value: Any) -> str:
    """Return the status in lower case, with every word for "finished well" as `completed`."""
    word = str(value or "").strip().lower()
    return COUNTED_STATUS if word in FINISHED_WORDS else word


def _rank(row: dict[str, Any]) -> tuple[bool, str]:
    """Order two lines for one job: an ending beats a state in progress, then the newer wins."""
    finished = normal_status(row.get("status")) not in UNFINISHED_STATUSES
    return finished, str(row.get("recorded_at") or "")


def current_jobs(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Return the line that counts for each job id.

    The newest line counts. A finished line is never replaced by an unfinished one, so an
    old `submitted` line that arrives late (from a merge, or from waiting again on a job
    that had already ended) cannot undo a result. Between equal lines the later one wins.
    """
    jobs: dict[str, dict[str, Any]] = {}
    for row in rows:
        if row.get("event") == "generation" and isinstance(row.get("job_id"), str):
            old = jobs.get(row["job_id"])
            if old is None or _rank(row) >= _rank(old):
                jobs[row["job_id"]] = row
    return jobs


def rows_to_merge(target: list[dict[str, Any]],
                  source: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], int]:
    """Choose the source lines worth copying. Return them and how many older ones were left out.

    A source line is left out when the target already holds a line for the same job that
    outranks it. A line the target already holds is passed on, so it is counted as
    already there.
    """
    current = current_jobs(target)
    keep: list[dict[str, Any]] = []
    older = 0
    for row in source:
        job_id = row.get("job_id") if row.get("event") == "generation" else None
        if isinstance(job_id, str):
            old = current.get(job_id)
            if old is not None and _rank(row) < _rank(old) and not any(
                    _same(row, line) for line in target):
                older += 1
                continue
            if old is None or _rank(row) >= _rank(old):
                current[job_id] = row
        keep.append(row)
    return keep, older


def read_ledger(path: str | Path) -> list[dict[str, Any]]:
    """Read every line of a ledger. A missing file is an empty ledger."""
    ledger = Path(path)
    if not ledger.exists():
        return []
    rows: list[dict[str, Any]] = []
    for number, line in enumerate(ledger.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            raise RecordError(
                f"Line {number} of {ledger} is not valid JSON. Fix or remove that line; "
                "nothing was written."
            ) from None
        if not isinstance(row, dict):
            raise RecordError(f"Line {number} of {ledger} is not a record. Nothing was written.")
        rows.append(row)
    return rows


def _same(a: dict[str, Any], b: dict[str, Any]) -> bool:
    ignore = {"recorded_at", "source"}
    return {k: v for k, v in a.items() if k not in ignore} == {
        k: v for k, v in b.items() if k not in ignore
    }


def append_rows(path: str | Path, rows: list[dict[str, Any]]) -> tuple[int, int]:
    """Add rows to the ledger. Return how many were added and how many were already there."""
    ledger = Path(path)
    existing = read_ledger(ledger)
    fresh: list[dict[str, Any]] = []
    skipped = 0
    for row in rows:
        if any(_same(row, old) for old in existing + fresh):
            skipped += 1
        else:
            fresh.append(row)
    if fresh:
        ledger.parent.mkdir(parents=True, exist_ok=True)
        with ledger.open("a", encoding="utf-8") as handle:
            for row in fresh:
                handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
    return len(fresh), skipped


def generation_row(
    *,
    piece: str,
    job_id: str,
    model: str,
    credits: Any = None,
    credits_source: str | None = None,
    status: str = COUNTED_STATUS,
    kind: str | None = None,
    slot: str | None = None,
    result_url: str | None = None,
    quoted_credits: Any = None,
    adjustments: list[dict[str, Any]] | None = None,
    note: str | None = None,
    source: str = "add",
    at: str | None = None,
) -> dict[str, Any]:
    """Build one checked generation record."""
    amount = _credits(credits)
    reported = _clean("status", status, 40).lower()
    row: dict[str, Any] = {
        "schema": SCHEMA,
        "event": "generation",
        "piece": _clean("piece", piece),
        "job_id": _clean("job id", job_id),
        "model": _clean("model", model),
        "credits": amount,
        "credits_source": (credits_source or "stated") if amount is not None else "unknown",
        "status": normal_status(reported),
        "recorded_at": _time(at),
        "source": source,
    }
    if row["status"] != reported:
        row["reported_status"] = reported
    quoted = _credits(quoted_credits)
    if quoted is not None:
        row["quoted_credits"] = quoted
    for key, value in (("kind", kind), ("slot", slot), ("result_url", result_url), ("note", note)):
        if value:
            row[key] = _clean(key.replace("_", " "), value, 2000)
    if adjustments:
        row["adjustments"] = adjustments
    return row


def _first(record: dict[str, Any], fields: tuple[str, ...]) -> Any:
    for field in fields:
        value = record.get(field)
        if value not in (None, "", [], {}):
            return value
    return None


def _job_credits(record: dict[str, Any]) -> float | None:
    value = _first(record, CREDIT_FIELDS)
    if isinstance(value, dict):
        value = _first(value, CREDIT_FIELDS + ("total", "amount"))
    try:
        return _credits(value)
    except RecordError:
        return None


def _job_url(record: Any) -> str | None:
    if not isinstance(record, dict):
        return None
    for field in URL_FIELDS:
        value = record.get(field)
        if isinstance(value, str) and value.startswith(("http://", "https://")):
            return value
    return _job_url(record.get("result"))


def job_records(payload: Any) -> list[dict[str, Any]]:
    """Find the job objects in JSON saved from the Higgsfield command-line tool."""
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)]
    if not isinstance(payload, dict):
        return []
    found: list[dict[str, Any]] = []
    for field in LIST_FIELDS:
        value = payload.get(field)
        if isinstance(value, list):
            found.extend(item for item in value if isinstance(item, dict))
    if found:
        return found
    return [payload] if _first(payload, ("id", "job_id")) else []


def rows_from_jobs(
    payload: Any,
    *,
    piece: str,
    model: str | None = None,
    slot: str | None = None,
    kind: str | None = None,
    at: str | None = None,
) -> list[dict[str, Any]]:
    """Turn saved job JSON into generation records."""
    records = job_records(payload)
    if not records:
        raise RecordError(
            "No job was found in that file. Save the output of "
            "`higgsfield generate get <job_id> --json` and pass that file."
        )
    rows = []
    for index, record in enumerate(records, start=1):
        job_id = _first(record, ("id", "job_id"))
        if not isinstance(job_id, str):
            raise RecordError(f"Job {index} in that file has no id, so it cannot be recorded.")
        job_model = _first(record, MODEL_FIELDS) or model
        if not isinstance(job_model, str):
            raise RecordError(
                f"Job {job_id} does not name its model. Pass the model with --model."
            )
        amount = _job_credits(record)
        rows.append(
            generation_row(
                piece=piece,
                job_id=job_id,
                model=job_model,
                credits=amount,
                credits_source="job" if amount is not None else None,
                status=str(record.get("status") or "unknown"),
                kind=kind,
                slot=record.get("output_slot") if isinstance(record.get("output_slot"), str) else slot,
                result_url=_job_url(record),
                source="job-json",
                at=at,
            )
        )
    return rows


def rows_from_timeline(
    timeline: Any,
    *,
    piece: str,
    model: str | None = None,
    results: Any = None,
    at: str | None = None,
) -> list[dict[str, Any]]:
    """Turn the frames of a bound picture-story timeline into generation records."""
    frames = timeline.get("frames") if isinstance(timeline, dict) else None
    if not isinstance(frames, list) or not frames:
        raise RecordError("That timeline has no frames, so there is nothing to record.")
    known: dict[str, dict[str, Any]] = {}
    for record in job_records(results) if results is not None else []:
        job_id = _first(record, ("id", "job_id"))
        if isinstance(job_id, str):
            known[job_id] = record
    rows = []
    for frame in frames:
        job_id = frame.get("frame_job_id") if isinstance(frame, dict) else None
        if not isinstance(job_id, str) or not job_id.strip():
            raise RecordError(
                "A frame in that timeline has no job id. Bind the timeline with "
                "bind_scene_frame_results.py first."
            )
        record = known.get(job_id, {})
        amount = _job_credits(record)
        rows.append(
            generation_row(
                piece=piece,
                job_id=job_id,
                model=_first(record, MODEL_FIELDS) or model or "not recorded",
                credits=amount,
                credits_source="job" if amount is not None else None,
                status=str(record.get("status") or COUNTED_STATUS),
                kind="image",
                slot=frame.get("output_slot") if isinstance(frame.get("output_slot"), str) else None,
                result_url=frame.get("frame_url") if isinstance(frame.get("frame_url"), str) else None,
                source="timeline",
                at=at,
            )
        )
    return rows


def published_row(*, piece: str, url: str, published_on: str | None = None,
                  at: str | None = None) -> dict[str, Any]:
    """Build the record that links a piece to where it went live."""
    link = _clean("link", url, 2000)
    if not link.startswith(("http://", "https://")):
        raise RecordError("The link must be a full public address that starts with https://.")
    day = published_on or now_utc()[:10]
    try:
        dt.date.fromisoformat(day)
    except ValueError:
        raise RecordError("The publishing day must look like 2026-12-28.") from None
    return {
        "schema": SCHEMA,
        "event": "published",
        "piece": _clean("piece", piece),
        "url": link,
        "published_on": day,
        "recorded_at": _time(at),
    }


def week_of(day: str) -> str:
    """Return the Monday that starts the week of `day`."""
    date = dt.date.fromisoformat(day)
    return (date - dt.timedelta(days=date.weekday())).isoformat()


def _split_credits(job: dict[str, Any]) -> tuple[str, float]:
    """Say which total a job's credits belong to: reported, quoted, quoted_unfinished or unknown.

    A figure the job reported or a person stated is known. A cost quote is an estimate:
    it is kept apart, and it is counted only while the job is finished or still running.
    """
    amount = job.get("credits")
    amount = amount if isinstance(amount, (int, float)) and not isinstance(amount, bool) else None
    if amount is not None and job.get("credits_source") != ESTIMATE_SOURCE:
        return "reported", float(amount)
    quote = job.get("quoted_credits")
    quote = quote if isinstance(quote, (int, float)) and not isinstance(quote, bool) else None
    estimate = amount if amount is not None else quote
    if estimate is None:
        return "unknown", 0.0
    status = normal_status(job.get("status"))
    if status == COUNTED_STATUS:
        return "quoted", float(estimate)
    if status in UNFINISHED_STATUSES:
        return "quoted_unfinished", float(estimate)
    return "unknown", 0.0


def _empty_piece() -> dict[str, Any]:
    return {"generations": 0, "completed": 0, "credits": 0.0, "credits_quoted": 0.0,
            "credits_unknown": 0, "models": []}


def summarise(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Count the ledger. `current_jobs` picks the line that counts for each job."""
    jobs = current_jobs(rows)
    first_published: dict[str, dict[str, Any]] = {}
    for row in rows:
        if row.get("event") == "published" and isinstance(row.get("piece"), str):
            old = first_published.get(row["piece"])
            if old is None or str(row.get("published_on")) < str(old.get("published_on")):
                first_published[row["piece"]] = row
    pieces: dict[str, dict[str, Any]] = {}
    totals = {"reported": 0.0, "quoted": 0.0, "quoted_unfinished": 0.0}
    counts = {"reported": 0, "quoted": 0, "quoted_unfinished": 0, "unknown": 0}
    completed = 0
    for job in jobs.values():
        piece = pieces.setdefault(str(job.get("piece")), _empty_piece())
        piece["generations"] += 1
        done = normal_status(job.get("status")) == COUNTED_STATUS
        piece["completed"] += done
        completed += done
        group, amount = _split_credits(job)
        counts[group] += 1
        if group == "reported":
            piece["credits"] += amount
        elif group == "quoted":
            piece["credits_quoted"] += amount
        elif group == "unknown":
            piece["credits_unknown"] += 1
        if group in totals:
            totals[group] += amount
        if job.get("model") not in piece["models"]:
            piece["models"].append(job.get("model"))
    weeks: dict[str, list[str]] = {}
    for name, row in first_published.items():
        made_here = pieces.get(name, {}).get("completed", 0) > 0
        pieces.setdefault(name, _empty_piece())
        pieces[name]["published_on"] = row.get("published_on")
        pieces[name]["published_url"] = row.get("url")
        if made_here:
            weeks.setdefault(week_of(str(row["published_on"])), []).append(name)
    return {
        "generations": len(jobs),
        "completed": completed,
        "credits": round(totals["reported"], 4),
        "credits_quoted": round(totals["quoted"], 4),
        "credits_quoted_generations": counts["quoted"],
        "credits_quoted_unfinished": round(totals["quoted_unfinished"], 4),
        "credits_quoted_unfinished_generations": counts["quoted_unfinished"],
        "credits_unknown": counts["unknown"],
        "pieces": pieces,
        "published_pieces_by_week": {week: sorted(names) for week, names in sorted(weeks.items())},
    }


def _load_json(path: str) -> Any:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise RecordError(f"The file {path} does not exist.") from None
    except json.JSONDecodeError:
        raise RecordError(f"The file {path} is not valid JSON.") from None


def _ledger(args: argparse.Namespace) -> Path:
    if getattr(args, "ledger", None):
        return Path(args.ledger)
    if getattr(args, "out", None):
        return ledger_path_for(args.out)
    raise RecordError(
        "Say where the record goes: pass --out with the finished file, or --ledger with a path."
    )


def _report(ledger: Path, added: int, skipped: int, older: int = 0) -> None:
    already = f" {skipped} were already there." if skipped else ""
    left_out = (f" {older} older line(s) were left out, because the record already holds a "
                "newer line for the same job.") if older else ""
    print(f"Recorded {added} line(s) in {ledger}.{already}{left_out}")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Keep a record of every generation: piece, job id, model, credits and time."
    )
    commands = parser.add_subparsers(dest="command", required=True)

    def target(sub: argparse.ArgumentParser) -> None:
        sub.add_argument("--out", help="The finished file. The record is written beside its receipt.")
        sub.add_argument("--ledger", help="The ledger file to write, when there is no finished file yet.")

    def piece(sub: argparse.ArgumentParser) -> None:
        sub.add_argument("--piece", required=True, help="The name of the piece this was made for.")
        sub.add_argument("--at", help="The time to record, such as 2026-12-28T09:30:00Z. The default is now.")

    path = commands.add_parser("path", help="Print the ledger path that belongs to an output file.")
    path.add_argument("--out", required=True)

    add = commands.add_parser("add", help="Record one generation.")
    target(add)
    piece(add)
    add.add_argument("--job-id", required=True)
    add.add_argument("--model", required=True)
    add.add_argument("--credits", help="Credits the job used. Leave it out when you do not know. "
                                       "A cost quote goes in --quoted-credits, not here.")
    add.add_argument("--credits-source", choices=("job", "quote", "stated"), default="stated",
                     help="Who gave the figure: the job, a person (stated), or a cost quote. "
                          "A figure marked quote is counted as an estimate.")
    add.add_argument("--quoted-credits", help="Credits the cost quote gave before the job ran.")
    add.add_argument("--status", default=COUNTED_STATUS)
    add.add_argument("--kind", help="What was made: image, video, audio or 3d.")
    add.add_argument("--slot", help="Where it is used, such as block-03-clip.")
    add.add_argument("--result-url")
    add.add_argument("--note")

    job = commands.add_parser("from-job", help="Record every job in saved job JSON.")
    target(job)
    piece(job)
    job.add_argument("--job-json", required=True, action="append",
                     help="A file saved from `higgsfield generate ... --json`. Repeat for more files.")
    job.add_argument("--model", help="The model, when the job JSON does not name it.")
    job.add_argument("--kind")
    job.add_argument("--slot")

    timeline = commands.add_parser("from-timeline", help="Record the frame jobs in a bound timeline.")
    target(timeline)
    piece(timeline)
    timeline.add_argument("--timeline", required=True)
    timeline.add_argument("--results", help="The results file with the completed job objects.")
    timeline.add_argument("--model", help="The image model, when the results do not name it.")

    merge = commands.add_parser("merge", help="Copy the lines of another ledger into this one.")
    target(merge)
    merge.add_argument("--from", dest="source", required=True, action="append")
    merge.add_argument("--piece", help="Keep only the lines of this piece.")

    publish = commands.add_parser("publish", help="Record the public link of a piece.")
    target(publish)
    piece(publish)
    publish.add_argument("--url", required=True)
    publish.add_argument("--published-on", help="The day it went live, such as 2026-12-28.")

    summary = commands.add_parser("summary", help="Count generations, credits and published pieces.")
    summary.add_argument("ledgers", nargs="+", help="One or more ledger files.")
    summary.add_argument("--json", action="store_true")
    return parser


def run(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.command == "path":
        print(ledger_path_for(args.out))
        return 0
    if args.command == "summary":
        rows = [row for ledger in args.ledgers for row in read_ledger(ledger)]
        result = summarise(rows)
        if args.json:
            print(json.dumps(result, indent=2, sort_keys=True))
            return 0
        print(f"{result['generations']} generation(s) are recorded, {result['completed']} completed.")
        print(f"{result['credits']:g} credit(s) are known to be used: a job reported them or "
              "a person stated them.")
        if result["credits_quoted_generations"]:
            print(f"{result['credits_quoted']:g} more credit(s) are cost quotes for "
                  f"{result['credits_quoted_generations']} completed generation(s) that reported "
                  "no figure. A quote is an estimate, not the bill.")
        if result["credits_quoted_unfinished_generations"]:
            print(f"{result['credits_quoted_unfinished']:g} credit(s) are quoted for "
                  f"{result['credits_quoted_unfinished_generations']} generation(s) that have "
                  "not finished.")
        print(f"{result['credits_unknown']} generation(s) have no credit figure and no quote "
              "that counts.")
        if not result["published_pieces_by_week"]:
            print("No published piece is recorded yet.")
        for week, names in result["published_pieces_by_week"].items():
            print(f"Week of {week}: {len(names)} published piece(s) made with these tools: "
                  f"{', '.join(names)}.")
        return 0
    ledger = _ledger(args)
    older = 0
    if args.command == "add":
        rows = [generation_row(
            piece=args.piece, job_id=args.job_id, model=args.model, credits=args.credits,
            credits_source=args.credits_source, status=args.status, kind=args.kind,
            slot=args.slot, result_url=args.result_url, quoted_credits=args.quoted_credits,
            note=args.note, at=args.at)]
    elif args.command == "from-job":
        rows = [row for path in args.job_json for row in rows_from_jobs(
            _load_json(path), piece=args.piece, model=args.model, slot=args.slot,
            kind=args.kind, at=args.at)]
    elif args.command == "from-timeline":
        rows = rows_from_timeline(
            _load_json(args.timeline), piece=args.piece, model=args.model,
            results=_load_json(args.results) if args.results else None, at=args.at)
    elif args.command == "merge":
        rows = []
        for source in args.source:
            if not Path(source).exists():
                raise RecordError(f"The ledger {source} does not exist.")
            rows.extend(row for row in read_ledger(source)
                        if not args.piece or row.get("piece") == args.piece)
        rows, older = rows_to_merge(read_ledger(ledger), rows)
    else:
        rows = [published_row(piece=args.piece, url=args.url,
                              published_on=args.published_on, at=args.at)]
    added, skipped = append_rows(ledger, rows)
    _report(ledger, added, skipped, older)
    return 0


def main() -> int:
    try:
        return run()
    except RecordError as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
