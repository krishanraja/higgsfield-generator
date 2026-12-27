#!/usr/bin/env python3
"""Four safeguards for a paid Higgsfield job, in one place.

1. Each job type says which media it needs, with the exact message when one is missing.
2. Any setting the model would change (length, shape, size) is shown before spending.
3. The cost is quoted first with `higgsfield generate cost`; nothing is submitted without a quote.
4. Waiting stops at once on a real failure, and the job id is always kept.

`check` and `quote` spend nothing. `run` submits the job, so it refuses to start
without a fresh quote for exactly the same request and the credits the person agreed to.
Before it submits, `run` checks that the job can be recorded: the piece, the model and
the record file. After it submits, it prints the job ids before anything else, and it
never ends with the code that means "nothing was submitted".
One quote pays for one job: `run` marks the quote as used just before it submits, and
refuses a quote that is already marked.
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
import contextlib
import datetime as dt
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import uuid
from pathlib import Path
from typing import Any, NoReturn

sys.path.insert(0, str(Path(__file__).resolve().parent))
import record_generation as record  # noqa: E402

CLI = os.environ.get("HIGGSFIELD_BIN", "higgsfield")
QUOTE_MINUTES = 30
CLOCK_SLACK_MINUTES = 2
EXIT_USAGE, EXIT_UNQUOTED, EXIT_FAILED, EXIT_UNFINISHED, EXIT_UNRECORDED = 2, 3, 4, 5, 6

MEDIA_FLAGS = {
    "image": "image", "image_references": "image", "start_image": "start_image",
    "end_image": "end_image", "video": "video", "video_references": "video",
    "audio": "audio", "audio_references": "audio",
}
# Settings that belong to this script, not to the request: it adds or replaces them.
SCRIPT_FLAGS = frozenset({"wait", "json", "wait_timeout", "wait_interval"})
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

# Words the tool prints for a real failure. Each one is a whole phrase, so an ordinary
# word in a prompt ("a moderately lit room", "insufficient light") does not match.
REAL_FAILURE = re.compile(
    r"session expired|not authenticated|missing required params|invalid values|unknown params|"
    r"unknown model|unknown media role|does not accept media|accepts only|"
    r"insufficient (?:credits?|balance|funds)|not enough credits|out of credits|"
    r"payment required|ended with status|\bnsfw\b|\bip_detected\b|content policy|"
    r"\bmoderat(?:ed|ion)\b|HTTP 4(?!08|29)\d\d", re.IGNORECASE)
# The few replies to a submission that clearly refuse it: the person is not signed in, there are
# not enough credits, or Higgsfield answered with one of these HTTP statuses.
_REFUSED = (r"session expired|not (?:authenticated|signed in|logged in)|unauthori[sz]ed|"
            r"(?:not enough|insufficient|out of) credits|payment required|"
            r"(?:HTTP|status|code)[ :]*(?:40[0-4]|422|429)")
REFUSED = re.compile(_REFUSED, re.IGNORECASE)
# A whole reply that says a refusal and nothing else, but for the few words that frame one.
ONLY_REFUSED = re.compile(
    rf"(?:(?:{_REFUSED}|errors?|higgsfield|api|status|code|message|detail)[ .,:;!()]*)+",
    re.IGNORECASE)
UUID = r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}"
FAILED_STATUSES = {"failed", "error", "nsfw", "ip_detected", "canceled", "cancelled",
                   "rejected", "moderated", "blocked", "refunded"}


def call(arguments: list[str], timeout: float | None = None) -> tuple[int, str, str]:
    """Run the Higgsfield tool. A missing tool or a timeout is reported, not raised."""
    try:
        # A reply that is not proper text must still be read: the job may already be paid for.
        done = subprocess.run([CLI, *arguments], capture_output=True, encoding="utf-8",
                              errors="replace", timeout=timeout)
        return done.returncode, done.stdout, done.stderr
    except FileNotFoundError:
        return 127, "", f"{CLI}: command not found"
    except subprocess.TimeoutExpired:
        return 124, "", "local wait limit reached"


def parse_json(text: str) -> Any:
    try:
        return json.loads(text)
    except (ValueError, TypeError, RecursionError):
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
    """Sort an outcome into completed, failed (stop now) or unfinished (the job may still run).

    When the reply names a status for the job, the status decides. The job's own JSON
    repeats the prompt and the settings, so the failure words are then looked for only in
    the error text, never in that JSON: a prompt that holds such a word must not turn a
    running job into a failed one, because a person told to try again would pay twice.
    The detail is a whole line of the reply. The caller cleans it first and cuts it after.
    """
    payload = parse_json(stdout)
    statuses = [record.normal_status(job.get("status")) for job in record.job_records(payload)
                if isinstance(job.get("status"), str) and job["status"].strip()]
    if any(status in FAILED_STATUSES for status in statuses):
        return "failed", next(s for s in statuses if s in FAILED_STATUSES)
    if code == 0 and statuses and all(s == record.COUNTED_STATUS for s in statuses):
        return "completed", "completed"
    if code == 127:
        return "failed", "The higgsfield command-line tool is not installed."
    text = (stderr if statuses else f"{stdout}\n{stderr}").strip()
    match = REAL_FAILURE.search(text)
    if match:
        return "failed", next((l.strip() for l in text.splitlines() if match.group(0) in l), text)
    if statuses:
        waiting = next((s for s in statuses if s != record.COUNTED_STATUS), statuses[0])
        said = stderr.strip().splitlines()[-1].strip() if stderr.strip() else ""
        return "unfinished", f"its status is {waiting}" + (f"; {said}" if said else "")
    return "unfinished", (text.splitlines()[-1].strip() if text else "no reply")


def refusal(code: int, stdout: str, stderr: str, flags: list[str]) -> str | None:
    """Return the words in which Higgsfield clearly refused a submission, or None.

    A refusal gives the quote back, and a wrong one would let it pay twice, so any doubt means
    None. The tool must have ended by itself with a failure. Its whole reply must be one line or
    one JSON object that says a known refusal and nothing else: a job id, a word such as
    "accepted" or a second line leaves doubt. So does a request that holds a refusal's words,
    because the reply may only be repeating it.
    """
    text = f"{stderr}\n{stdout}".strip()
    if isinstance(parse_json(text), dict):
        text = " ".join(re.sub(r'[{}\[\]"]', "", text).split())
    clear = (1 <= code <= 127 and ONLY_REFUSED.fullmatch(text) and REFUSED.search(text)
             and not REFUSED.search(" ".join(flags)))
    return text if clear else None


REMOVED = "[removed]"
# A value: in escaped quotes, in quotes (the closing one may be cut off), or up to `end`.
_VALUE = r"""(?:\\+"[^"]*(?:"|\Z)|"(?:[^"\\]|\\.)*(?:"|\Z)|'[^']*(?:'|\Z)|{end})"""
SECRETS = [(re.compile(pattern, re.IGNORECASE | re.DOTALL), kept + REMOVED + after)
           for pattern, kept, after in (
    (r"-----BEGIN [^-]*PRIVATE KEY-----.*?(?:-----END [^-]*-----|\Z)", "", ""),
    (r"""((?:authorization|cookie)\\*["']?\s*[:=]\s*)""" + _VALUE.replace("{end}", r"[^\r\n]*"),
     r"\1", ""),
    (r"((?:(?:token|secret|passw(?:or)?d|passphrase|pwd|(?:api|access|private)[_-]?key|credential|"
     r"""signature|session[_-]?id|jwt)[\w-]{0,40}|(?<![^\W_])(?:key|auth|sid))\\*["']?\s*[:=]\s*)"""
     + _VALUE.replace("{end}", r"[^\s,;&}\]]+"), r"\1", ""),
    (r"(\b(?:bearer|basic|token|key)\s+)[\w.~+/=:-]{16,}", r"\1", ""),
    (r"""(://)[^\s/@"'<>]+@""", r"\1", "@"),
    (r"""(://[^\s"'<>?#\\]+[?#])(?:[^\s"'<>\\]|\\(?!["']))+""", r"\1", ""),
)]
# The first letters of common kinds of key, for a key too short to be hidden as random.
KNOWN_KEY = re.compile(
    r"\b(?:sk|pk|rk|hf|gh[opusr]|github_pat|glpat|xox[abeoprs]|AKIA|ASIA|AIza|ya29)"
    r"[-_.]?[\w-]{12,}")


def _hide_random(match: re.Match[str]) -> str:
    """Hide a long run of characters that looks random, as a key does."""
    word = match.group(0)
    mixed = (any(c.isdigit() for c in word) and any(c.isalpha() for c in word)) or (
        word != word.lower() and word != word.upper())
    return REMOVED if mixed else word


def _printed(words: str) -> str:
    """Return a pattern that finds these words as given or as JSON escapes them, however spaced."""
    forms = [words, json.dumps(words)[1:-1], json.dumps(words, ensure_ascii=False)[1:-1]]
    forms += [re.sub("[&<>]", lambda char: f"\\u{ord(char.group()):04x}", form) for form in forms]
    # JSON inside JSON escapes the words a second time.
    forms += [json.dumps(form)[1:-1] for form in forms]
    space = r"(?:\s|\\[nrt])+"
    found = "|".join(space.join(map(re.escape, re.split(space, form.strip()))) for form in forms)
    return rf"(?:(?<!\w)|(?<=\\[nrt]))(?:{found})(?!\w)"


def plain_reply(stdout: str, stderr: str, flags: list[str]) -> str:
    """Return the tool's reply as one line, without the prompt and anything secret-shaped.

    The prompt, or any whole line of it, is found as it was given or as JSON escapes it, however
    it is spaced. A prompt that the tool shortened or reworded is not found. A job id has the
    shape of a UUID. It is kept, because it is what finds the job again, unless the reply gives
    it as the value of a key, a token or the like.
    """
    text = f"{stderr}\n{stdout}"
    prompts = [v for name, values in parse_flags(flags).items() if "prompt" in name for v in values]
    for words in (part for prompt in prompts for part in (prompt, *prompt.splitlines())):
        if words.strip():
            text = re.sub(_printed(words), "[prompt]", text, flags=re.IGNORECASE)
    for pattern, kept in SECRETS:
        text = pattern.sub(kept, text)
    text = "".join(part if re.fullmatch(UUID, part, re.IGNORECASE)
                   else re.sub(r"[A-Za-z0-9+/_=.-]{24,}", _hide_random, part)
                   for part in re.split(f"({UUID})", text, flags=re.IGNORECASE))
    # One line, because the record holds one JSON object on each line.
    return " ".join(KNOWN_KEY.sub(REMOVED, text).split())[:2000]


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


QUOTE_FIELDS = ("piece", "job_type", "model", "workflow", "flags", "credits", "changes",
                "schema_read", "quoted_at", "quote_id")


def quote_hash(quote: dict[str, Any]) -> str:
    """Hash every field of a quote, so a change to any of them is noticed.

    This catches a quote file that was edited by hand or by mistake. It does not stop
    anyone who can run this script from making a new quote. Each quote has its own
    `quote_id`, so two quotes for the same request never share a hash.
    """
    body = json.dumps({field: quote.get(field) for field in QUOTE_FIELDS}, sort_keys=True)
    return hashlib.sha256(body.encode()).hexdigest()


def _is_credits(value: Any) -> bool:
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
            and value == value and 0 <= value < float("inf"))


def check_names(piece: Any, model: Any) -> None:
    """Refuse a piece or model that the generation record would refuse later."""
    try:
        record.generation_row(piece=piece, job_id="not-submitted", model=model)
    except record.RecordError as error:
        raise JobError(f"{error} Nothing was submitted.") from None


def check_ledger(ledger: Path) -> None:
    """Make sure the record can be read and written before any credits are spent."""
    unwritable = JobError(f"The record {ledger} cannot be written. Choose a file in a folder "
                          "you can write to. Nothing was submitted.")
    if ledger.exists() and not ledger.is_file():
        raise unwritable
    try:
        record.read_ledger(ledger)
    except record.RecordError as error:
        raise JobError(f"{str(error).replace(' nothing was written.', '').rstrip()} "
                       "The job cannot be recorded there, so nothing was submitted.") from None
    except (OSError, UnicodeDecodeError) as error:
        raise JobError(f"The record {ledger} cannot be read ({error}). "
                       "Nothing was submitted.") from None
    if ledger.exists():
        usable = ledger.is_file() and os.access(ledger, os.W_OK)
    else:
        folder = ledger.parent
        while not folder.exists() and folder != folder.parent:
            folder = folder.parent
        usable = folder.is_dir() and os.access(folder, os.W_OK | os.X_OK)
    if not usable:
        raise unwritable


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
    check_names(args.piece, args.model)
    own = sorted(name for name in flags if name in SCRIPT_FLAGS)
    if own:
        raise JobError(f"Leave out {', '.join('--' + name.replace('_', '-') for name in own)}. "
                       "The script waits and reads the reply by itself. Nothing was quoted "
                       "and nothing was spent.")
    problems = check_media(args.job_type, flags)
    if problems:
        for problem in problems:
            print(problem)
        print("Nothing was quoted and nothing was spent.")
        return EXIT_USAGE
    if args.schema_json:
        try:
            schema = parse_json(Path(args.schema_json).read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError):
            raise JobError(f"The file {args.schema_json} cannot be read. "
                           "Nothing was quoted and nothing was spent.") from None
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
        "piece": args.piece.strip(), "job_type": args.job_type, "model": args.model.strip(),
        "workflow": args.workflow, "flags": args.flags,
        "credits": credits, "changes": changes, "schema_read": schema is not None,
        "quoted_at": _now().strftime("%Y-%m-%dT%H:%M:%SZ"), "quote_id": uuid.uuid4().hex,
    }
    quote["quote_sha256"] = quote_hash(quote)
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
        reason = classify(code, out, err)[1][:300]
        print(f"No cost quote is available for this job ({reason}). Tell the person that "
              "before any credits are spent.")
        print(f"The quote was saved to {args.out}. Nothing was spent.")
        return EXIT_UNQUOTED
    print(f"This job is quoted at {credits:g} credit(s).")
    print(f"The quote was saved to {args.out}. Nothing was spent. Ask before running it.")
    return 0


def _mark_path(path: str, quote: dict[str, Any]) -> Path:
    """Name the file that marks a quote as used.

    It sits beside the quote and is named after the quote's hash, so a new quote has its own
    mark and a copy of a used quote in the same folder has the same one.
    """
    return Path(path).resolve().parent / f"quote-used-{quote['quote_sha256'][:16]}.jsonl"


def _rejoin_command(job_id: str, piece: Any, model: Any, ledger: Any) -> str:
    """Return the command that waits again, safe to run when a name or a path holds a space."""
    return "`" + shlex.join(["paid_job.py", "rejoin", "--job-id", job_id, "--piece", str(piece),
                             "--model", str(model), "--ledger", str(ledger)]) + "`"


def _used(mark: Path) -> JobError:
    """Say that a quote was already used, and how to find the job it paid for."""
    known: dict[str, Any] = {}
    with contextlib.suppress(OSError):
        for line in mark.read_text(encoding="utf-8", errors="replace").splitlines():
            row = parse_json(line)
            known.update(row if isinstance(row, dict) else {})
    if known.get("job_ids"):
        found = "To wait for the job it paid for, run: " + " and ".join(
            _rejoin_command(job_id, known.get("piece"), known.get("model"), known.get("ledger"))
            for job_id in known["job_ids"]) + "."
    else:
        ledger = known.get("ledger") or "that the first command was given"
        found = ("This script cannot tell which job that was, and it may be running. Look for it "
                 f"first: in the record {ledger}, where an `unread_reply` line, if there is one, "
                 "holds what Higgsfield said, and with `higgsfield generate list --json`.")
    return JobError("This quote has already been used to submit a job, so nothing was submitted "
                    f"this time. One quote pays for one job. {found} When the person wants one "
                    "more job, quote it again and ask them again.")


def _mark_used(mark: Path, quote: dict[str, Any], ledger: Path) -> None:
    """Mark a quote as used, just before its job is submitted.

    The file is made only if it does not exist yet, in one step, so of two commands that
    start together with one quote only one goes on. It stays when this command is stopped.
    """
    unwritable = "The mark that this quote has been used cannot be written to {} ({}). {}"
    advice = "Save the quote in a folder you can write to. Nothing was submitted."
    try:
        handle = mark.open("x", encoding="utf-8")
    except FileExistsError:
        raise _used(mark) from None
    except OSError as error:
        raise JobError(unwritable.format(mark, error, advice)) from None
    try:
        with handle:
            handle.write(json.dumps({
                "quote_sha256": quote["quote_sha256"], "piece": quote["piece"],
                "model": quote["model"], "ledger": os.path.abspath(ledger),
                "marked_at": record.now_utc()}) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
    except OSError as error:
        with contextlib.suppress(OSError):
            mark.unlink()
        raise JobError(unwritable.format(mark, error, advice)) from None


def _load_quote(path: str) -> dict[str, Any]:
    again = "Quote the job again; nothing was submitted."
    try:
        quote = parse_json(Path(path).read_text(encoding="utf-8")) if Path(path).is_file() else None
    except (OSError, UnicodeDecodeError):
        quote = None
    if not isinstance(quote, dict) or "quote_sha256" not in quote:
        raise JobError(f"There is no quote at {path}. Run the quote command first; "
                       "nothing was submitted.")
    if quote["quote_sha256"] != quote_hash(quote):
        raise JobError(f"The quote was changed after it was made. {again}")
    whole = (
        isinstance(quote.get("piece"), str) and isinstance(quote.get("model"), str)
        and quote.get("job_type") in JOB_TYPES and isinstance(quote.get("workflow"), bool)
        and isinstance(quote.get("flags"), list)
        and all(isinstance(flag, str) for flag in quote["flags"])
        and (quote.get("credits") is None or _is_credits(quote["credits"]))
        and isinstance(quote.get("changes"), list)
        and all(isinstance(c, dict) and isinstance(c.get("key"), str) and "from" in c
                for c in quote["changes"])
        and isinstance(quote.get("quoted_at"), str))
    try:
        made = dt.datetime.strptime(quote["quoted_at"] if whole else "", "%Y-%m-%dT%H:%M:%SZ"
                                    ).replace(tzinfo=dt.timezone.utc)
    except ValueError:
        raise JobError(f"The quote at {path} is not complete. {again}") from None
    # This comes before the age, or an old quote that was used would be answered with
    # "quote the job again", and the person would pay for a second job.
    mark = _mark_path(path, quote)
    if os.path.lexists(mark):
        raise _used(mark)
    if made - _now() > dt.timedelta(minutes=CLOCK_SLACK_MINUTES):
        raise JobError(f"The quote is dated in the future. {again}")
    if _now() - made > dt.timedelta(minutes=QUOTE_MINUTES):
        raise JobError(f"The quote is more than {QUOTE_MINUTES} minutes old. {again}")
    return quote


def _keep(ledger: Path, rows: list[dict[str, Any]], lost: str = "The job is not lost.") -> bool:
    """Write lines to the record. A failure is reported with the lines, never raised.

    This runs after a job was submitted, so a record that cannot be written must not hide
    the job: the lines are printed for the person to keep.
    """
    try:
        record.append_rows(ledger, rows)
        return True
    except (record.RecordError, OSError, UnicodeError) as error:
        print(f"WARNING: The record {ledger} could not be written ({error}). {lost} "
              "Keep the line(s) below and add them to the record by hand.",
              file=sys.stderr)
        for row in rows:
            print(json.dumps(row, ensure_ascii=False, sort_keys=True), file=sys.stderr)
        sys.stderr.flush()
        return False


def _plain_row(job_id: str, *, piece: str, model: str, status: str, quoted: float | None,
               changes: list[dict[str, Any]], extra: dict[str, Any],
               note: str | None = None) -> dict[str, Any]:
    """Build the line for a job from what this script knows, without the job's own JSON."""
    row = record.generation_row(
        piece=piece, job_id=job_id, model=model, status=status, quoted_credits=quoted,
        adjustments=changes or None, source="paid-job", note=note[:2000] if note else None)
    row.update(extra)
    return row


def _wait_and_record(job_id: str, *, piece: str, model: str, ledger: Path, limit: float,
                     quoted: float | None, changes: list[dict[str, Any]],
                     extra: dict[str, Any] | None = None,
                     flags: list[str] | None = None) -> tuple[str, str, bool]:
    """Wait for one job and write what happened. Return the outcome, a detail and whether
    the record was written. `flags` is the request, when it is known."""
    extra = extra or {}
    code, out, err = call(["generate", "wait", job_id, "--json"], timeout=limit)
    outcome, detail = classify(code, out, err)
    if outcome == "unfinished" and code == 0:
        # The wait ended cleanly but named no final status, so read the job itself once.
        code, out, err = call(["generate", "get", job_id, "--json"], timeout=120)
        outcome, detail = classify(code, out, err)
    failure = REAL_FAILURE.search(detail)
    detail = note = plain_reply("", detail, flags or [])[:300]
    if flags is None:
        # The prompt is not known here, so it cannot be taken out of what the tool said. Only
        # the failure's own words go into the record.
        note = failure.group(0) if failure else None
    jobs = [job for job in record.job_records(parse_json(out))
            if job.get("id", job.get("job_id")) == job_id] if outcome != "unfinished" else []
    rows: list[dict[str, Any]] = []
    if jobs:
        try:
            rows = record.rows_from_jobs(jobs, piece=piece, model=model)
        except record.RecordError:
            rows = []
        for row in rows:
            # The quote stays in `quoted_credits`. It is never copied into `credits`,
            # which holds only a figure the job itself reported.
            if quoted is not None:
                row["quoted_credits"] = quoted
            if changes:
                row["adjustments"] = changes
            row.update(extra)
    if not rows:
        status = {"completed": "completed", "failed": "failed"}.get(outcome, "running")
        rows = [_plain_row(job_id, piece=piece, model=model, status=status, quoted=quoted,
                           changes=changes, extra=extra,
                           note=note if outcome != "completed" else None)]
    recorded = _keep(ledger, rows)
    kept = (f"The job id is kept in {ledger}." if recorded
            else f"The job id is {job_id}; the record could not be written.")
    if outcome == "completed":
        url = next((row.get("result_url") for row in rows if row.get("result_url")), None)
        print(f"Job {job_id} is complete." + (f" Result: {url}" if url else ""))
    elif outcome == "failed":
        print(f"Job {job_id} failed and waiting has stopped: {detail}. {kept} "
              "Do not submit it again without changing the request.")
    else:
        print(f"Job {job_id} has not finished ({detail}). It may still be running, so do not "
              f"submit it again. {kept} To wait for it again, run: "
              f"{_rejoin_command(job_id, piece, model, ledger)}")
    sys.stdout.flush()
    return outcome, detail, recorded


def _stop_without_a_job(code: int, out: str, err: str, *, quote: dict[str, Any], ledger: Path,
                        mark: Path) -> NoReturn:
    """End a submission that gave no job id.

    Only a clear refusal takes the mark off the quote. After anything else the job may have
    been accepted, so the mark stays and the reply is written to the record.
    """
    refused = refusal(code, out, err, quote["flags"])
    if refused:
        try:
            mark.unlink(missing_ok=True)
            quote_left = "The quote has not been used."
        except OSError as error:
            quote_left = (f"The mark {mark} could not be removed ({error}), so this quote cannot "
                          "be used. Quote the job again.")
        raise JobError(f"The job was not accepted: {refused.rstrip(' .')}. Nothing is running. "
                       f"{quote_left}", EXIT_FAILED)
    reply = plain_reply(out, err, quote["flags"]) or "no reply"
    row = {"schema": record.SCHEMA, "event": "unread_reply", "piece": quote["piece"],
           "model": quote["model"], "quoted_credits": quote["credits"],
           "quote_sha256": quote["quote_sha256"], "exit_code": code, "reply": reply,
           "recorded_at": record.now_utc(), "source": "paid-job"}
    kept = _keep(ledger, [row], lost="The job may have been accepted.")
    raise JobError(
        "The script got no job id from the reply to the submission, and the reply is not a clear "
        f"refusal ({reply[:300]}). The job may have been accepted. Do not submit it again: look "
        "for it first with `higgsfield generate list --json`, and quote it again only when it is "
        "not there."
        + (f" The reply is kept in {ledger}." if kept else ""), EXIT_UNFINISHED)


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
    # Everything the record needs is checked here, before any credits are spent.
    ledger = Path(args.ledger)
    piece, model = quote["piece"], quote["model"]
    check_names(piece, model)
    check_ledger(ledger)
    if shutil.which(CLI) is None:
        raise JobError("The higgsfield command-line tool is not installed. Nothing was submitted.")
    mark = _mark_path(args.quote, quote)
    _mark_used(mark, quote, ledger)
    code, out, err, ids = 124, "", "", []
    try:
        code, out, err = call(["generate", *(["workflow"] if quote["workflow"] else ["create"]),
                               model, *quote["flags"], "--json"])
        ids = [i for i in (job_ids(parse_json(out)) if code == 0 else [])
               if isinstance(i, str) and i.strip()]
    except (Exception, KeyboardInterrupt) as error:  # noqa: BLE001 - the job may be paid for
        code, err = 124, f"{err}\nThis command stopped before the reply was read " \
                         f"({type(error).__name__})"
    if not ids:
        _stop_without_a_job(code, out, err, quote=quote, ledger=ledger, mark=mark)
    # From here on a job is running and paid for. The ids are printed first, and nothing
    # below may end with EXIT_USAGE, which means "nothing was submitted".
    print(f"Submitted {len(ids)} job(s): {', '.join(ids)}.", flush=True)
    try:
        # The mark alone stops a second run. The ids only let that run name the job, and they
        # are already printed, so a failure to add them here is passed over.
        with contextlib.suppress(OSError), mark.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps({"job_ids": ids}) + "\n")
        return _follow(ids, quote=quote, ledger=ledger, limit=args.wait_minutes * 60)
    except (Exception, KeyboardInterrupt) as error:  # noqa: BLE001 - the ids must survive
        print(f"ERROR: This command stopped early ({type(error).__name__}: {error}). "
              f"The job(s) {', '.join(ids)} were submitted and may still be running. Do not "
              "submit again. Wait for each one with the rejoin command.", file=sys.stderr)
        return EXIT_UNFINISHED


def _quote_parts(ids: list[str], credits: float | None) -> list[tuple[float | None, dict[str, Any]]]:
    """Say what each job's line holds about the quote.

    A quote covers the whole submission. When one submission returns several jobs, the
    quote is recorded once, on the first job, and every other job points to it. Writing
    the whole quote on each job would count it once for each job.
    """
    if credits is None or len(ids) == 1:
        return [(credits, {}) for _ in ids]
    return [(credits, {"quote_covers_jobs": len(ids)}) if index == 0
            else (None, {"quote_shared_with": ids[0]}) for index in range(len(ids))]


def _follow(ids: list[str], *, quote: dict[str, Any], ledger: Path, limit: float) -> int:
    """Record each submitted job, wait for it and record how it ended."""
    piece, model, credits, changes = (quote["piece"], quote["model"], quote["credits"],
                                      quote["changes"])
    parts = _quote_parts(ids, credits)
    recorded = _keep(ledger, [
        _plain_row(job_id, piece=piece, model=model, status="submitted", quoted=quoted,
                   changes=changes, extra=extra)
        for job_id, (quoted, extra) in zip(ids, parts)])
    if recorded:
        print(f"Each id is kept in {ledger}.")
    if credits is not None and len(ids) > 1:
        print(f"The quote of {credits:g} credit(s) covers all {len(ids)} jobs together. "
              f"It is recorded once, on job {ids[0]}.")
    sys.stdout.flush()
    worst = 0
    for job_id, (quoted, extra) in zip(ids, parts):
        outcome, _, kept = _wait_and_record(
            job_id, piece=piece, model=model, ledger=ledger, limit=limit, quoted=quoted,
            changes=changes, extra=extra, flags=quote["flags"])
        recorded = recorded and kept
        worst = max(worst, {"completed": 0, "failed": EXIT_FAILED}.get(outcome, EXIT_UNFINISHED))
        if outcome == "failed":
            break
    return worst if recorded else EXIT_UNRECORDED


def cmd_rejoin(args: argparse.Namespace) -> int:
    ledger = Path(args.ledger)
    check_names(args.piece, args.model)
    try:
        known = record.current_jobs(record.read_ledger(ledger)).get(args.job_id, {})
    except record.RecordError as error:
        raise JobError(f"{error} Fix the record first, then wait for the job again; "
                       "the job itself is not affected.") from None
    # What the record already holds about this job's quote is carried forward.
    quoted = args.quoted_credits if args.quoted_credits is not None else known.get("quoted_credits")
    changes = known.get("adjustments") if isinstance(known.get("adjustments"), list) else []
    extra = {key: known[key] for key in ("quote_covers_jobs", "quote_shared_with") if key in known}
    outcome, _, recorded = _wait_and_record(
        args.job_id, piece=args.piece, model=args.model, ledger=ledger,
        limit=args.wait_minutes * 60, quoted=quoted if _is_credits(quoted) else None,
        changes=changes, extra=extra)
    code = {"completed": 0, "failed": EXIT_FAILED}.get(outcome, EXIT_UNFINISHED)
    return code if recorded else EXIT_UNRECORDED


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
    rejoin.add_argument("--quoted-credits", type=float,
                        help="The cost quote, when the record does not already hold it.")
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
