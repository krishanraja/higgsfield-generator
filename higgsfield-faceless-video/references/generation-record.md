# The generation record

Every generation is written down: the piece it was for, its job id, its model, the credits it used and the time. The record is what lets a published piece be traced back to the tool that made it. Without it, nobody can count how many published pieces were made with these tools.

The record is a ledger file with one JSON object on each line. It sits beside the assembly receipt. A video written to `final.mp4` has its receipt in `final.mp4.assembly.json` and its record in `final.mp4.generations.jsonl`. Lines are only ever added. When a job appears more than once, the newest line is the current one, and a finished line is never replaced by an unfinished one.

The script is `scripts/record_generation.py` in this skill's installed folder, called `$SKILL_DIR` below. It needs Python 3 and nothing else. It never calls Higgsfield and never spends credits. Keep the ledger in the working folder of the piece, never in the skill folder, and never commit it.

## When to write a line

1. **As soon as a job id comes back.** Save the job's JSON and record it before doing anything else, so a job that was paid for is never lost.
2. **When the job finishes.** Record it again with its final status and its credits.
3. **When the piece goes live.** Record the public link once. This is the line that makes the piece count.

Use one name for the piece in every line. A short plain name is enough.

## Commands

Record a job from the JSON the command-line tool printed:

```bash
higgsfield generate get <job_id> --json > job.json
python3 "$SKILL_DIR/scripts/record_generation.py" from-job \
  --out final.mp4 --piece "<piece name>" --job-json job.json --kind video --slot block-01-clip
```

`--job-json` can be repeated. A file may hold one job, a list of jobs, or a `results` list. The model is read from the job. When the job does not name it, pass `--model <id>`.

Record a job from values you already hold:

```bash
python3 "$SKILL_DIR/scripts/record_generation.py" add \
  --out final.mp4 --piece "<piece name>" --job-id <job_id> --model <model_id> \
  --credits 12 --credits-source job --kind image
```

`--credits` is for a figure the job reported (`--credits-source job`) or a person gave (`stated`, the default). A cost quote goes in `--quoted-credits`, with `--credits` left out.

Before the finished file exists, write to a session ledger with `--ledger work/session.generations.jsonl` in place of `--out`. Copy it beside the receipt after assembly:

```bash
python3 "$SKILL_DIR/scripts/record_generation.py" merge \
  --out final.mp4 --from work/session.generations.jsonl --piece "<piece name>"
```

`merge` never puts an older line over a newer one. When the record already holds a newer line for a job, an older line for that job is left out, and the command says how many were left out. A job that is recorded as completed therefore stays completed when the session ledger that still holds its `submitted` line is merged in.

Record where the piece went live, and count what the ledgers hold:

```bash
python3 "$SKILL_DIR/scripts/record_generation.py" publish \
  --out final.mp4 --piece "<piece name>" --url https://example.com/the-post --published-on 2026-12-28
python3 "$SKILL_DIR/scripts/record_generation.py" summary final.mp4.generations.jsonl
```

`summary` takes any number of ledgers. It reports the generations, the credits, and the published pieces for each week. Credits are counted in separate figures, so an estimate is never shown as spending: the credits known to be used (a job reported them or a person stated them), the cost quotes of completed generations that reported no figure, and the cost quotes of generations that have not finished. A generation that has neither a figure nor a quote that counts is reported as having no credit figure; a failed job that holds only a quote is one of these. A week starts on Monday. A piece counts once, in the week it first went live, and only when the ledger holds at least one completed generation for it. Add `--json` for output a program can read.

## What a line holds

| Field | Meaning |
|---|---|
| `event` | `generation` for a job, `published` for a public link, `unread_reply` when a job was submitted and the reply gave the script no job id and was not a clear refusal. |
| `piece` | The name of the piece. |
| `job_id` | The Higgsfield job id. |
| `model` | The model id or workflow name. |
| `credits` | The credits used. It is `null` when nobody knows. It is never guessed, and a cost quote is never written here. |
| `credits_source` | `job` when the job reported it, `stated` when a person gave it, `unknown` otherwise. A line marked `quote` holds an estimate and is counted as one. |
| `quoted_credits` | The cost quote taken before the job ran, when there was one. It is an estimate. |
| `quote_covers_jobs`, `quote_shared_with` | Optional, when one submission returned several jobs. The quote covers them all, so it is written once: the first job's line says how many jobs it covers, and each other job's line names that first job. |
| `status` | `submitted`, `running`, `completed`, `failed`, or the status the job reported. Every word a job uses for finishing well (`succeeded`, `success`, `done`, `finished`, `complete`) is written as `completed`, so the job counts. |
| `reported_status` | Optional: the job's own word, when it was written as `completed`. |
| `recorded_at` | The time the line was written, in UTC. |
| `kind`, `slot`, `result_url`, `note` | Optional: what was made, where it is used, where the result is, and anything worth saying. |
| `adjustments` | Optional: each setting the model changed, with the value asked for and the value used. |
| `url`, `published_on` | On a `published` line: the public link and the day it went live. |
| `reply`, `exit_code`, `quote_sha256` | On an `unread_reply` line: what the tool said, with the prompt and anything secret-shaped taken out, the code it ended with, and the hash of the quote that was used. |

No field holds the prompt, and it is taken out of a `reply` or a `note` that `paid_job.py` writes. Part of it can stay there when the tool shortened or reworded it.

An `unread_reply` line has no `job_id` field, because the script could not read one, but its `reply` may still name the job. `summary` does not count it, although the job may have been accepted and paid for. Look for the job with `higgsfield generate list --json` and record it when it is there.

## Rules

- A job with an unknown cost is recorded with `credits` empty. Do not write zero and do not write an estimate as if it were the bill. The quote has its own field, and `summary` keeps it apart.
- The newest line for a job counts, and an ending (`completed`, `failed` and the like) is never replaced by `submitted` or `running`. Lines can therefore arrive in any order.
- The same line is never written twice. Running a command again is safe.
- A ledger line that is not valid JSON stops the command and leaves the file as it was. Fix or remove that line by hand.
- A failed job is recorded too. It still shows what was tried and what it cost.
- Recording a public link is not publishing. Publishing stays the person's decision.
