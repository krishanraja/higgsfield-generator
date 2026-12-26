#!/usr/bin/env python3
"""Four safeguards for a paid Higgsfield job, in one place.

1. Each job type says which media it needs, with the exact message when one is missing.
2. Any setting the model would change (length, shape, size) is shown before spending.
3. The cost is quoted first with `higgsfield generate cost`; nothing is submitted without a quote.
4. Waiting stops at once on a real failure, and the job id is always kept.

`check` and `quote` spend nothing. `run` submits the job, so it refuses to start
without a fresh quote for exactly the same request and the credits the person agreed to.
Every Higgsfield call goes through the `higgsfield` command-line tool.

Commands:
  job-types   list the job types and the media each one needs
  check       check the media for a job type; spends nothing
  quote       check media, show changed settings and quote the cost; spends nothing
  run         submit a quoted job, wait for it and record it
  rejoin      wait again for a job that is already running, and record it
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import record_generation as record  # noqa: E402

CLI = os.environ.get("HIGGSFIELD_BIN", "higgsfield")
QUOTE_MINUTES = 30
EXIT_USAGE, EXIT_UNQUOTED, EXIT_FAILED, EXIT_UNFINISHED = 2, 3, 4, 5

MEDIA_FLAGS = {
    "image": "image", "image_references": "image", "start_image": "start_image",
    "end_image": "end_image", "video": "video", "video_references": "video",
    "audio": "audio", "audio_references": "audio",
}
PROMPT_MESSAGE = "This job needs a prompt. Pass the words with --prompt."


def _slot(name: str, flags: tuple[str, ...], least: int, most: int | None,
          missing: str, too_many: str = "") -> dict[str, Any]:
    return {"name": name, "counts": flags, "min": least, "max": most,
            "missing": missing, "too_many": too_many}


# Each job type: whether it needs a prompt, and its media slots. A slot counts the media
# kinds in `counts`; `--image` counts as a start frame when no `--start-image` is given.
JOB_TYPES: dict[str, dict[str, Any]] = {
    "text_to_image": {"prompt": True, "slots": []},
    "image_edit": {"prompt": True, "slots": [_slot(
        "the picture to change", ("image",), 1, None,
        "This image edit needs the picture to change. Pass it with --image <path-or-id>.")]},
    "text_to_video": {"prompt": True, "slots": [_slot(
        "media", ("image", "start_image", "end_image", "video", "audio"), 0, 0, "",
        "A text-to-video job takes no pictures, video or sound. Remove the media, or use "
        "the image_to_video or reference_to_video job type.")]},
    "image_to_video": {"prompt": True, "slots": [_slot(
        "a start frame", ("start_image", "image"), 1, None,
        "This image-to-video job needs a start frame. Pass it with --start-image <path-or-id>.")]},
    "first_last_frame": {"prompt": True, "slots": [
        _slot("a start frame", ("start_image", "image"), 1, 1,
              "This first-and-last-frame job needs a start frame. "
              "Pass it with --start-image <path-or-id>.",
              "This first-and-last-frame job takes one start frame. Pass only one."),
        _slot("an end frame", ("end_image",), 1, 1,
              "This first-and-last-frame job needs an end frame. "
              "Pass it with --end-image <path-or-id>.",
              "This first-and-last-frame job takes one end frame. Pass only one.")]},
    "reference_to_video": {"prompt": True, "slots": [_slot(
        "a reference picture or video", ("image", "video"), 1, None,
        "This reference-to-video job needs at least one reference picture or video. "
        "Pass it with --image-references <path-or-id> or --video-references <path-or-id>.")]},
    "video_edit": {"prompt": True, "slots": [_slot(
        "the video to edit", ("video",), 1, 1,
        "This video edit needs the video to change. Pass it with --video-references <path-or-id>.",
        "This video edit takes one video. Pass only one.")]},
    "video_extension": {"prompt": True, "slots": [_slot(
        "the video to extend", ("video",), 1, 1,
        "This video extension needs the video to continue. "
        "Pass it with --video-references <path-or-id>.",
        "This video extension takes one video. Pass only one.")]},
    "lip_sync": {"prompt": False, "slots": [
        _slot("a picture or video of the face", ("start_image", "image", "video"), 1, None,
              "This lip-sync job needs the face to move: a picture or a video. "
              "Pass it with --start-image <path-or-id> or --video <path-or-id>."),
        _slot("the voice recording", ("audio",), 1, 1,
              "This lip-sync job needs the voice recording. Pass it with --audio <path-or-id>.",
              "This lip-sync job takes one voice recording. Pass only one.")]},
    "video_analysis": {"prompt": False, "slots": [_slot(
        "the finished video", ("video",), 1, 1,
        "This video analysis needs the finished video. Pass exactly one with --video <path-or-id>.",
        "This video analysis scores one video at a time. Pass exactly one with --video.")]},
    "image_to_3d": {"prompt": False, "slots": [_slot(
        "one to four pictures of the object", ("image",), 1, 4,
        "This 3D job needs one to four pictures of the object. "
        "Pass each with --image <path-or-id>.",
        "This 3D job takes at most four pictures. Remove the extra ones.")]},
    "text_to_audio": {"prompt": True, "slots": []},
    "audio_from_reference": {"prompt": True, "slots": [_slot(
        "a reference recording or picture", ("audio", "image"), 1, None,
        "This audio job needs a reference recording or picture. "
        "Pass it with --audio-references <path-or-id> or --image-references <path-or-id>.")]},
}
SVG_MESSAGE = ("SVG output takes no reference pictures. Remove the pictures, "
               "or choose another output format.")


class JobError(Exception):
    def __init__(self, message: str, code: int = EXIT_USAGE):
        super().__init__(message)
        self.code = code


# ---------------------------------------------------------------- request parsing

def parse_flags(tokens: list[str]) -> dict[str, list[str]]:
    """Read `--name value` pairs into a map from name to every value given."""
    flags: dict[str, list[str]] = {}
    index = 0
    while index < len(tokens):
        token = tokens[index]
        if not token.startswith("--") or len(token) < 3:
            raise JobError(f"'{token}' is not a setting. Write every setting as --name value.")
        name, _, inline = token[2:].partition("=")
        name = name.replace("-", "_")
        if "=" in token:
            value = inline
        elif index + 1 < len(tokens) and not tokens[index + 1].startswith("--"):
            index += 1
            value = tokens[index]
        else:
            value = "true"
        flags.setdefault(name, []).append(value)
        index += 1
    return flags


def media_counts(flags: dict[str, list[str]]) -> dict[str, int]:
    counts = {kind: 0 for kind in set(MEDIA_FLAGS.values())}
    for name, values in flags.items():
        if name in MEDIA_FLAGS:
            counts[MEDIA_FLAGS[name]] += len(values)
    return counts


def check_media(job_type: str, flags: dict[str, list[str]]) -> list[str]:
    """Return the exact message for every missing or surplus input. Empty means ready."""
    if job_type not in JOB_TYPES:
        raise JobError(f"'{job_type}' is not a job type. The job types are: "
                       f"{', '.join(sorted(JOB_TYPES))}.")
    spec = JOB_TYPES[job_type]
    counts = media_counts(flags)
    problems = []
    if spec["prompt"] and not any(v.strip() for v in flags.get("prompt", [])):
        problems.append(PROMPT_MESSAGE)
    for slot in spec["slots"]:
        have = sum(counts[kind] for kind in slot["counts"])
        if have < slot["min"]:
            problems.append(slot["missing"])
        elif slot["max"] is not None and have > slot["max"]:
            problems.append(slot["too_many"])
    if flags.get("output_format", [""])[-1].lower() == "svg" and counts["image"]:
        problems.append(SVG_MESSAGE)
    return problems


# ---------------------------------------------------------------- changed settings

def _number(value: Any) -> float | None:
    try:
        return float(str(value).rstrip("s"))
    except (TypeError, ValueError):
        return None


def _ratio(value: Any) -> float | None:
    match = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*[:x/]\s*(\d+(?:\.\d+)?)\s*", str(value))
    return float(match.group(1)) / float(match.group(2)) if match and float(match.group(2)) else None


def _allowed(spec: Any) -> tuple[list[Any] | None, float | None, float | None]:
    """Read a closed list or a range from one part of a model's description."""
    if isinstance(spec, list):
        values = [item.get("value", item.get("id")) if isinstance(item, dict) else item
                  for item in spec]
        return [v for v in values if v is not None] or None, None, None
    if isinstance(spec, dict):
        for key in ("enum", "options", "values", "allowed", "choices"):
            if isinstance(spec.get(key), list):
                return _allowed(spec[key])[0], None, None
        low = _number(spec.get("min", spec.get("minimum")))
        high = _number(spec.get("max", spec.get("maximum")))
        return None, low, high
    return None, None, None


def _settings(schema: Any) -> dict[str, Any]:
    if not isinstance(schema, dict):
        return {}
    found: dict[str, Any] = {}
    parameters = schema.get("parameters", schema.get("params"))
    if isinstance(parameters, dict):
        found.update(parameters)
    elif isinstance(parameters, list):
        for item in parameters:
            if isinstance(item, dict) and isinstance(item.get("name"), str):
                found[item["name"]] = item
    for key, name in (("aspect_ratios", "aspect_ratio"), ("durations", "duration"),
                      ("resolutions", "resolution")):
        if schema.get(key) not in (None, "open", "any"):
            found.setdefault(name, schema[key])
    return found


def predict_changes(flags: dict[str, list[str]], schema: Any) -> list[dict[str, Any]]:
    """Compare the requested settings with what the model's description allows."""
    changes = []
    for name, spec in _settings(schema).items():
        key = name.replace("-", "_")
        if key not in flags or key in MEDIA_FLAGS or key == "prompt":
            continue
        asked = flags[key][-1]
        values, low, high = _allowed(spec)
        if values is not None:
            if any(str(v).lower() == asked.lower() or
                   (_number(v) is not None and _number(v) == _number(asked)) for v in values):
                continue
            nearest = None
            if _number(asked) is not None and all(_number(v) is not None for v in values):
                nearest = min(values, key=lambda v: abs(_number(v) - _number(asked)))
            elif _ratio(asked) is not None and any(_ratio(v) for v in values):
                nearest = min((v for v in values if _ratio(v)),
                              key=lambda v: abs(_ratio(v) - _ratio(asked)))
            changes.append({"key": key, "from": asked, "to": nearest, "source": "model description",
                            "allowed": [str(v) for v in values]})
        elif _number(asked) is not None and (
                (low is not None and _number(asked) < low) or
                (high is not None and _number(asked) > high)):
            limit = low if low is not None and _number(asked) < low else high
            changes.append({"key": key, "from": asked, "to": f"{limit:g}",
                            "source": "model description",
                            "allowed": [f"{low:g} to {high:g}" if None not in (low, high)
                                        else f"{limit:g}"]})
    return changes


def reported_changes(payload: Any, flags: dict[str, list[str]]) -> list[dict[str, Any]]:
    """Read the changes Higgsfield itself reports in a cost or job reply."""
    found: list[dict[str, Any]] = []

    def visit(node: Any) -> None:
        if isinstance(node, list):
            for item in node:
                visit(item)
        elif isinstance(node, dict):
            for key, value in node.items():
                if key == "adjustments":
                    found.extend(_adjustments(value, flags))
                else:
                    visit(value)
    visit(payload)
    return found


def _adjustments(value: Any, flags: dict[str, list[str]]) -> list[dict[str, Any]]:
    rows = []
    items = value.items() if isinstance(value, dict) else [
        (item.get("key", item.get("param", item.get("name"))), item)
        for item in value or [] if isinstance(item, dict)]
    for key, detail in items:
        if not isinstance(key, str):
            continue
        name = key.replace("-", "_")
        if isinstance(detail, dict):
            before = detail.get("from", detail.get("requested", flags.get(name, [None])[-1]))
            after = detail.get("to", detail.get("applied", detail.get("value")))
        else:
            before, after = flags.get(name, [None])[-1], detail
        rows.append({"key": name, "from": before, "to": after, "source": "Higgsfield"})
    return rows


def describe_change(change: dict[str, Any]) -> str:
    asked = f"You asked for {change['key']} {change['from']}."
    if change.get("to") is None:
        allowed = ", ".join(change.get("allowed", []))
        return f"{asked} The model does not accept that value. It accepts: {allowed}."
    return f"{asked} The model will use {change['to']} instead."


# ---------------------------------------------------------------- the command-line tool

REAL_FAILURE = re.compile(
    r"session expired|not authenticated|missing required params|invalid values|unknown params|"
    r"unknown model|unknown media role|does not accept media|accepts only|insufficient|"
    r"not enough credits|out of credits|payment required|ended with status|nsfw|ip_detected|"
    r"content policy|moderat|HTTP 4(?!08|29)\d\d", re.IGNORECASE)
FAILED_STATUSES = {"failed", "error", "nsfw", "ip_detected", "canceled", "cancelled",
                   "rejected", "moderated", "blocked", "refunded"}
DONE_STATUSES = {"completed", "succeeded", "success", "done"}


def call(arguments: list[str], timeout: float | None = None) -> tuple[int, str, str]:
    """Run the Higgsfield tool. A missing tool or a timeout is reported, not raised."""
    try:
        done = subprocess.run([CLI, *arguments], capture_output=True, text=True, timeout=timeout)
        return done.returncode, done.stdout, done.stderr
    except FileNotFoundError:
        return 127, "", f"{CLI}: command not found"
    except subprocess.TimeoutExpired:
        return 124, "", "local wait limit reached"


def parse_json(text: str) -> Any:
    try:
        return json.loads(text)
    except (json.JSONDecodeError, TypeError):
        return None


def job_ids(payload: Any) -> list[str]:
    """Find the job ids in the reply to a submission."""
    if isinstance(payload, str):
        return [payload]
    if isinstance(payload, list):
        return [i for item in payload for i in job_ids(item)]
    if isinstance(payload, dict):
        for key in ("job_ids", "ids", "jobs", "results"):
            if isinstance(payload.get(key), list):
                return job_ids(payload[key])
        value = payload.get("id", payload.get("job_id"))
        return [value] if isinstance(value, str) else []
    return []


def classify(code: int, stdout: str, stderr: str) -> tuple[str, str]:
    """Sort an outcome into completed, failed (stop now) or unfinished (the job may still run)."""
    payload = parse_json(stdout)
    statuses = [str(job.get("status", "")).lower() for job in record.job_records(payload)]
    if statuses and any(status in FAILED_STATUSES for status in statuses):
        return "failed", next(s for s in statuses if s in FAILED_STATUSES)
    if code == 0 and statuses and all(status in DONE_STATUSES for status in statuses):
        return "completed", "completed"
    text = f"{stdout}\n{stderr}".strip()
    if code == 127:
        return "failed", "The higgsfield command-line tool is not installed."
    match = REAL_FAILURE.search(text)
    if match:
        line = next((l.strip() for l in text.splitlines() if match.group(0) in l), text[:300])
        return "failed", line[:300]
    return "unfinished", (text.splitlines()[-1].strip()[:300] if text else "no reply")


def quote_credits(payload: Any) -> float | None:
    """Read the credit figure from the reply to `higgsfield generate cost`."""
    if isinstance(payload, bool):
        return None
    if isinstance(payload, (int, float)):
        return float(payload) if payload >= 0 else None
    if isinstance(payload, list) and payload:
        parts = [quote_credits(item) for item in payload]
        return sum(parts) if all(p is not None for p in parts) else None
    if isinstance(payload, dict):
        for key in ("credits", "total_credits", "cost", "total", "price", "estimate", "amount"):
            if key in payload:
                return quote_credits(payload[key])
    return None


def request_hash(model: str, workflow: bool, tokens: list[str]) -> str:
    body = json.dumps({"model": model, "workflow": workflow, "flags": tokens}, sort_keys=True)
    return hashlib.sha256(body.encode()).hexdigest()


def _target(model: str, workflow: bool) -> list[str]:
    return ["workflow", model] if workflow else [model]


def _now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


# ---------------------------------------------------------------- commands

def cmd_job_types(_: argparse.Namespace) -> int:
    for name, spec in JOB_TYPES.items():
        needs = ["a prompt"] if spec["prompt"] else []
        needs += [slot["name"] for slot in spec["slots"] if slot["min"]]
        listed = ", ".join(needs[:-1]) + (" and " if len(needs) > 1 else "") + needs[-1] if needs else ""
        print(f"{name}: needs {listed or 'nothing but its settings'}.")
    return 0


def cmd_check(args: argparse.Namespace) -> int:
    problems = check_media(args.job_type, parse_flags(args.flags))
    for problem in problems:
        print(problem)
    if not problems:
        print(f"The {args.job_type} job has every input it needs.")
    return EXIT_USAGE if problems else 0


def cmd_quote(args: argparse.Namespace) -> int:
    flags = parse_flags(args.flags)
    problems = check_media(args.job_type, flags)
    if problems:
        for problem in problems:
            print(problem)
        print("Nothing was quoted and nothing was spent.")
        return EXIT_USAGE
    if args.schema_json:
        schema = parse_json(Path(args.schema_json).read_text(encoding="utf-8"))
    elif args.workflow:
        schema = parse_json(call(["workflow", "get", args.model, "--json"])[1])
    else:
        schema = parse_json(call(["model", "get", args.model, "--json"])[1])
    changes = predict_changes(flags, schema)
    cost_tokens = [t for t in args.flags]
    code, out, err = call(["generate", "cost", *_target(args.model, args.workflow),
                           *cost_tokens, "--json"])
    payload = parse_json(out)
    credits = quote_credits(payload) if code == 0 else None
    seen = {change["key"] for change in changes}
    changes += [c for c in reported_changes(payload, flags) if c["key"] not in seen]
    quote = {
        "piece": args.piece, "job_type": args.job_type, "model": args.model,
        "workflow": args.workflow, "flags": args.flags,
        "request_sha256": request_hash(args.model, args.workflow, args.flags),
        "credits": credits, "changes": changes, "schema_read": schema is not None,
        "quoted_at": _now().strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    Path(args.out).write_text(json.dumps(quote, indent=2) + "\n", encoding="utf-8")
    print(f"Piece: {args.piece}. Model: {args.model}. Job type: {args.job_type}.")
    if schema is None:
        print("The model's description could not be read, so changed settings could not be "
              "checked ahead of time.")
    for change in changes:
        print(describe_change(change))
    if not changes and schema is not None:
        print("The model accepts every setting as asked.")
    if credits is None:
        reason = classify(code, out, err)[1]
        print(f"No cost quote is available for this job ({reason}). Tell the person that "
              "before any credits are spent.")
        print(f"The quote was saved to {args.out}. Nothing was spent.")
        return EXIT_UNQUOTED
    print(f"This job is quoted at {credits:g} credit(s).")
    print(f"The quote was saved to {args.out}. Nothing was spent. Ask before running it.")
    return 0


def _load_quote(path: str) -> dict[str, Any]:
    quote = parse_json(Path(path).read_text(encoding="utf-8")) if Path(path).exists() else None
    if not isinstance(quote, dict) or "request_sha256" not in quote:
        raise JobError(f"There is no quote at {path}. Run the quote command first; "
                       "nothing was submitted.")
    if quote["request_sha256"] != request_hash(quote["model"], quote["workflow"], quote["flags"]):
        raise JobError("The quote was changed after it was made. Quote the job again; "
                       "nothing was submitted.")
    made = dt.datetime.strptime(quote["quoted_at"], "%Y-%m-%dT%H:%M:%SZ").replace(
        tzinfo=dt.timezone.utc)
    if _now() - made > dt.timedelta(minutes=QUOTE_MINUTES):
        raise JobError(f"The quote is more than {QUOTE_MINUTES} minutes old. Quote the job again; "
                       "nothing was submitted.")
    return quote


def _wait_and_record(job_id: str, *, piece: str, model: str, ledger: Path, limit: float,
                     quoted: float | None, changes: list[dict[str, Any]]) -> tuple[str, str]:
    code, out, err = call(["generate", "wait", job_id, "--json"], timeout=limit)
    outcome, detail = classify(code, out, err)
    if outcome == "unfinished" and code == 0:
        # The wait ended cleanly but named no status, so read the job itself once.
        code, out, err = call(["generate", "get", job_id, "--json"], timeout=120)
        outcome, detail = classify(code, out, err)
    jobs = [job for job in record.job_records(parse_json(out))
            if job.get("id", job.get("job_id")) == job_id] if outcome != "unfinished" else []
    if jobs:
        rows = record.rows_from_jobs(jobs, piece=piece, model=model)
        for row in rows:
            if quoted is not None:
                row["quoted_credits"] = quoted
                if row["credits"] is None and row["status"] == "completed":
                    row["credits"], row["credits_source"] = quoted, "quote"
            if changes:
                row["adjustments"] = changes
    else:
        status = {"completed": "completed", "failed": "failed"}.get(outcome, "running")
        rows = [record.generation_row(
            piece=piece, job_id=job_id, model=model, status=status,
            credits=quoted if outcome == "completed" else None, credits_source="quote",
            quoted_credits=quoted, adjustments=changes or None, source="paid-job",
            note=detail if outcome != "completed" else None)]
    record.append_rows(ledger, rows)
    if outcome == "completed":
        url = next((row.get("result_url") for row in rows if row.get("result_url")), None)
        print(f"Job {job_id} is complete." + (f" Result: {url}" if url else ""))
    elif outcome == "failed":
        print(f"Job {job_id} failed and waiting has stopped: {detail}. The job id is kept in "
              f"{ledger}. Do not submit it again without changing the request.")
    else:
        print(f"Job {job_id} has not finished ({detail}). It may still be running, so do not "
              f"submit it again. The job id is kept in {ledger}. To wait for it again, run: "
              f"paid_job.py rejoin --job-id {job_id} --piece \"{piece}\" --model {model} "
              f"--ledger {ledger}")
    return outcome, detail


def cmd_run(args: argparse.Namespace) -> int:
    quote = _load_quote(args.quote)
    credits, changes = quote["credits"], quote["changes"]
    if credits is None and not args.accept_unquoted:
        raise JobError("This job has no cost quote. Tell the person, and pass --accept-unquoted "
                       "only when they agree to run it without one. Nothing was submitted.",
                       EXIT_UNQUOTED)
    if credits is not None and (args.approved_credits is None or args.approved_credits < credits):
        raise JobError(f"This job is quoted at {credits:g} credit(s). Pass --approved-credits "
                       "with the amount the person agreed to. Nothing was submitted.")
    if changes and not args.accept_changes:
        lines = " ".join(describe_change(change) for change in changes)
        raise JobError(f"{lines} Show this to the person, then pass --accept-changes or quote "
                       "the job again with settings the model accepts. Nothing was submitted.")
    problems = check_media(quote["job_type"], parse_flags(quote["flags"]))
    if problems:
        raise JobError(" ".join(problems) + " Nothing was submitted.")
    ledger = Path(args.ledger)
    code, out, err = call(["generate", *(["workflow"] if quote["workflow"] else ["create"]),
                           quote["model"], *quote["flags"], "--json"])
    ids = job_ids(parse_json(out)) if code == 0 else []
    if not ids:
        outcome, detail = classify(code, out, err)
        if outcome == "failed":
            raise JobError(f"The job was not accepted: {detail}. Nothing is running.", EXIT_FAILED)
        raise JobError(
            f"The reply to the submission could not be read ({detail}). The job may have been "
            "accepted. Do not submit it again: look for it first with "
            "`higgsfield generate list --json`.", EXIT_UNFINISHED)
    for job_id in ids:
        record.append_rows(ledger, [record.generation_row(
            piece=quote["piece"], job_id=job_id, model=quote["model"], status="submitted",
            quoted_credits=credits, adjustments=changes or None, source="paid-job")])
    print(f"Submitted {len(ids)} job(s): {', '.join(ids)}. Each id is kept in {ledger}.")
    worst = 0
    for job_id in ids:
        outcome, _ = _wait_and_record(
            job_id, piece=quote["piece"], model=quote["model"], ledger=ledger,
            limit=args.wait_minutes * 60, quoted=credits, changes=changes)
        worst = max(worst, {"completed": 0, "failed": EXIT_FAILED}.get(outcome, EXIT_UNFINISHED))
        if outcome == "failed":
            break
    return worst


def cmd_rejoin(args: argparse.Namespace) -> int:
    outcome, _ = _wait_and_record(
        args.job_id, piece=args.piece, model=args.model, ledger=Path(args.ledger),
        limit=args.wait_minutes * 60, quoted=args.quoted_credits, changes=[])
    return {"completed": 0, "failed": EXIT_FAILED}.get(outcome, EXIT_UNFINISHED)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Four safeguards for a paid Higgsfield job.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("job-types", help="List the job types and the media each one needs.")

    def request(sub: argparse.ArgumentParser) -> None:
        sub.add_argument("--job-type", required=True, choices=sorted(JOB_TYPES))
        sub.add_argument("flags", nargs=argparse.REMAINDER,
                         help="After `--`, the settings you would pass to generate create.")

    check = commands.add_parser("check", help="Check the media for a job type. Spends nothing.")
    request(check)

    quote = commands.add_parser("quote", help="Show changed settings and the cost. Spends nothing.")
    quote.add_argument("--piece", required=True, help="The name of the piece this is for.")
    quote.add_argument("--model", required=True, help="The model id, or the workflow name.")
    quote.add_argument("--workflow", action="store_true", help="The name is a workflow.")
    quote.add_argument("--schema-json", help="A saved copy of `higgsfield model get <id> --json`.")
    quote.add_argument("--out", required=True, help="Where to save the quote.")
    request(quote)

    run_ = commands.add_parser("run", help="Submit a quoted job, wait for it and record it.")
    run_.add_argument("--quote", required=True)
    run_.add_argument("--ledger", required=True, help="The generation record to write.")
    run_.add_argument("--approved-credits", type=float,
                      help="The credits the person agreed to spend on this job.")
    run_.add_argument("--accept-changes", action="store_true",
                      help="The person has seen the changed settings and agreed.")
    run_.add_argument("--accept-unquoted", action="store_true",
                      help="The person agreed to run a job that has no cost quote.")
    run_.add_argument("--wait-minutes", type=float, default=30)

    rejoin = commands.add_parser("rejoin", help="Wait again for a running job and record it.")
    rejoin.add_argument("--job-id", required=True)
    rejoin.add_argument("--piece", required=True)
    rejoin.add_argument("--model", required=True)
    rejoin.add_argument("--ledger", required=True)
    rejoin.add_argument("--quoted-credits", type=float)
    rejoin.add_argument("--wait-minutes", type=float, default=30)
    return parser


def run(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if getattr(args, "flags", None) and args.flags[0] == "--":
        args.flags = args.flags[1:]
    handler = {"job-types": cmd_job_types, "check": cmd_check, "quote": cmd_quote,
               "run": cmd_run, "rejoin": cmd_rejoin}[args.command]
    return handler(args)


def main() -> int:
    try:
        return run()
    except (JobError, record.RecordError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return getattr(error, "code", EXIT_USAGE)


if __name__ == "__main__":
    sys.exit(main())
