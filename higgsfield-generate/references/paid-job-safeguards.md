# Paid-job safeguards

A generation spends credits the moment it is submitted. These four safeguards run before and during every paid job. They apply to every model and workflow in this skill.

1. Each job type names the media it needs, with an exact message when one is missing.
2. Any setting the model would change is shown before spending.
3. The cost is quoted first with `higgsfield generate cost`.
4. Waiting stops at once on a real failure, and the job id is always kept.

The script `scripts/paid_job.py`, in this skill's installed folder (`$SKILL_DIR` below), carries all four. It needs Python 3 and the `higgsfield` command-line tool. Its `check` and `quote` commands spend nothing. Its `run` command submits the job, and refuses to start without a fresh quote for exactly the same request. Before it submits, `run` also checks that the job can be recorded. After it submits, it prints the job ids before it does anything else. One approved quote pays for one job: `run` refuses a quote that was already used.

## The whole route

```bash
# 1 to 3: check the media, show changed settings, quote the cost. Nothing is spent.
python3 "$SKILL_DIR/scripts/paid_job.py" quote \
  --piece "<piece name>" --model seedance_2_5 --job-type image_to_video --out quote.json \
  -- --prompt "camera dollies in" --mode omni_reference --start-image ./first.png \
     --duration 12 --resolution 1080p

# Tell the person the cost and every changed setting. Go on only when they agree.

# 4: submit, keep the job id, wait, record.
python3 "$SKILL_DIR/scripts/paid_job.py" run \
  --quote quote.json --approved-credits <credits they agreed to> \
  --ledger work/session.generations.jsonl
```

Everything after `--` is what you would pass to `higgsfield generate create <model>`. Leave out `--wait` and `--json`; the script adds what it needs. For a workflow, add `--workflow` and give the workflow name as `--model`.

`run` writes each job to the generation record as it goes. See `generation-record.md` for that file.

| The script ends with | It means |
|---|---|
| 0 | The step worked. |
| 2 | Something is missing or was refused, or the quote was already used. This command submitted nothing. |
| 3 | There is no cost quote for this job. Nothing was submitted. |
| 4 | The job really failed, or Higgsfield clearly refused it. Waiting has stopped. |
| 5 | The job has not finished and may still be running, or the reply to the submission gave the script no job id and was not a clear refusal, so the job may have been accepted. |
| 6 | The job was submitted, but its record could not be written. The job id is printed, with the lines to add to the record by hand. |

`run` ends with 2 or 3 only before it submits. Once a job is submitted it ends with 0, 4, 5 or 6. The job id is always printed when the script could read one.

## 1. The media each job type needs

Pick the job type by what the person asked for, then give the media it needs. When a piece is missing, say the exact message to the person and stop. Do not submit the job to find out.

To check the media alone:

```bash
python3 "$SKILL_DIR/scripts/paid_job.py" check --job-type first_last_frame \
  -- --prompt "the door opens" --start-image ./closed.png
```

| Job type | It needs | Exact message when it is missing |
|---|---|---|
| `text_to_image` | a prompt | None beyond the prompt message. |
| `image_edit` | a prompt, the picture to change | This image edit needs the picture to change. Pass it with --image <path-or-id>. |
| `text_to_video` | a prompt | None beyond the prompt message. |
| `image_to_video` | a prompt, a start frame | This image-to-video job needs a start frame. Pass it with --start-image <path-or-id>. |
| `first_last_frame` | a prompt, a start frame, an end frame | This first-and-last-frame job needs a start frame. Pass it with --start-image <path-or-id>.<br>This first-and-last-frame job needs an end frame. Pass it with --end-image <path-or-id>. |
| `reference_to_video` | a prompt, a reference picture or video | This reference-to-video job needs at least one reference picture or video. Pass it with --image-references <path-or-id> or --video-references <path-or-id>. |
| `video_edit` | a prompt, the video to edit | This video edit needs the video to change. Pass it with --video-references <path-or-id>. |
| `video_extension` | a prompt, the video to extend | This video extension needs the video to continue. Pass it with --video-references <path-or-id>. |
| `lip_sync` | a picture or video of the face, the voice recording | This lip-sync job needs the face to move: a picture or a video. Pass it with --start-image <path-or-id> or --video <path-or-id>.<br>This lip-sync job needs the voice recording. Pass it with --audio <path-or-id>. |
| `video_analysis` | the finished video | This video analysis needs the finished video. Pass exactly one with --video <path-or-id>. |
| `image_to_3d` | one to four pictures of the object | This 3D job needs one to four pictures of the object. Pass each with --image <path-or-id>. |
| `text_to_audio` | a prompt | None beyond the prompt message. |
| `audio_from_reference` | a prompt, a reference recording or picture | This audio job needs a reference recording or picture. Pass it with --audio-references <path-or-id> or --image-references <path-or-id>. |

| Job type | Exact message when there is too much |
|---|---|
| `text_to_video` | A text-to-video job takes no pictures, video or sound. Remove the media, or use the image_to_video or reference_to_video job type. |
| `first_last_frame` | This first-and-last-frame job takes one start frame. Pass only one. |
| `first_last_frame` | This first-and-last-frame job takes one end frame. Pass only one. |
| `video_edit` | This video edit takes one video. Pass only one. |
| `video_extension` | This video extension takes one video. Pass only one. |
| `lip_sync` | This lip-sync job takes one voice recording. Pass only one. |
| `video_analysis` | This video analysis scores one video at a time. Pass exactly one with --video. |
| `image_to_3d` | This 3D job takes at most four pictures. Remove the extra ones. |

Two messages apply to several job types:

- When the prompt is missing: "This job needs a prompt. Pass the words with --prompt."
- When SVG output is asked for with pictures: "SVG output takes no reference pictures. Remove the pictures, or choose another output format."

`--image` counts as a start frame when the job type needs one. `--image-references`, `--video-references` and `--audio-references` count the same as `--image`, `--video` and `--audio`. The job type says what the request needs. The model still decides which flags it accepts, so read `media-inputs.md` for the flags of the chosen model.

## 2. Show any setting the model changed

A model can change what was asked for. It can shorten a clip, pick the nearest shape, or lower the size. The command-line tool calls these adjustments and carries on. A person who asked for a 30-second vertical clip and received 15 seconds has paid for something they did not ask for.

`quote` finds these changes before any credits are spent, in two ways:

- It reads the model's own description with `higgsfield model get <model> --json` and compares each setting asked for with what the model accepts.
- It reads any `adjustments` that the cost command reports.

It prints one sentence for each change, for example: "You asked for duration 30. The model will use 15 instead." When the model has no nearest value, it prints the values the model accepts.

Show every one of these sentences to the person. Then do one of two things:

- Quote the job again with settings the model accepts. This is the better choice.
- Run it with `--accept-changes`, only after the person has agreed to the changed settings.

`run` refuses a job with changed settings until one of these is done. When the job finishes, the changes are kept in the generation record. When the model's description cannot be read, `quote` says so, and the check rests on what the cost command reports.

Never change a requested length, shape or size quietly to make a job pass.

## 3. Quote the cost first

`quote` runs `higgsfield generate cost <model> ...` with the same settings as the job. For a workflow it runs `higgsfield generate cost workflow <name> ...`. It prints the credits and saves the quote to a file.

Tell the person the figure and ask before spending. `run` needs `--approved-credits` with the amount they agreed to, and refuses when the quote is higher. It also refuses when:

- there is no quote file, or the file is not a whole quote;
- the quote is more than 30 minutes old, or is dated in the future;
- anything in the quote file was changed after it was made: the piece, the job type, the model, the settings, the credits, the changed settings or the time;
- the quote was already used to submit a job.

The check for a changed file catches a quote that was edited by hand or by mistake. Anyone who can run the script can make a new quote, so the person's agreement to the credits is still what allows the spending.

### One quote pays for one job

Just before it submits, `run` writes a small file beside the quote, named `quote-used-` and the start of the quote's hash. The file is made in one step that fails when it already exists, so of two commands that start together with one quote only one submits. A command that is stopped while it submits or waits leaves the file behind. Running the same command again then ends with 2, submits nothing, and gives the `rejoin` command for the job the quote already paid for. When it does not know the job id, it says to look for the job first, and names the record where the reply was kept.

The file is taken away only after a clear refusal. The same quote can then be run again while it is still fresh. A refusal is clear when all of this is true:

- The command-line tool ended by itself with an error, which is an exit code from 1 to 127.
- Its whole reply is one line, or one JSON object, that says one of three things and nothing else, apart from words that frame an error such as `Higgsfield API error`: the person is not signed in (such as `Session expired.` or `Not authenticated.`), there are not enough credits, or Higgsfield answered with HTTP 400, 401, 402, 403, 404, 422 or 429.
- The request itself does not hold such words, because the reply may only be repeating them.

After any other reply the file stays, because the job may have been accepted. Examples are a timeout, a lost connection, any other HTTP status, a second line, a job id, a word such as "submitted" or "refunded", a content policy message, a web page, and JSON that was cut short. A message about a setting that is not allowed keeps the file too: that request has to be changed and quoted again anyway. The most this costs is a look for the job and a new quote, which is free.

Never delete the file to run a quote again. For one more job, quote it again, which is free, and ask the person again. The file guards the folder it is in: a copy of the quote in the same folder is refused too, but a copy in another folder is not, so do not copy quotes.

Some jobs have no cost estimate. `quote` then ends with 3 and says so. Tell the person that the cost is unknown. Run the job only when they agree, with `--accept-unquoted`.

A quote is an estimate. The generation record keeps the quote in its own field and never writes it as the credits used. When the finished job reports its own figure, that figure is recorded as the credits used. The record's `summary` shows the two apart.

A quote covers the whole submission. When one submission returns several jobs, the quote is recorded once, on the first job, and each other job's line points to it. The quote is then counted once, not once for each job.

## 4. Stop on a real failure and keep the job id

Before it submits, `run` checks everything the record needs: the piece and the model are one plain line each, the record file can be read, and it can be written. If any of these fails, `run` stops with 2 and nothing is submitted. A record file that holds a line that is not JSON is one such case: fix or remove that line first.

`run` then submits without `--wait`, so the job id comes back straight away. It prints the id first, then writes it to the generation record, then starts waiting. A paid job can therefore always be found again. If the record cannot be written after the job was submitted, the script does not stop: it prints the job id and the exact lines to add by hand, waits for the job as usual, and ends with 6.

It then waits with `higgsfield generate wait <job_id> --json` and sorts what comes back. When the wait ends without naming a status, it reads the job once with `higgsfield generate get <job_id> --json`.

When the reply names a status for the job, the status decides. The job's own JSON repeats the prompt, so the failure words in the table below are then looked for only in the error text, never in that JSON. A prompt such as "a moderately lit room" cannot turn a running job into a failed one.

| What came back | What it is | What to do |
|---|---|---|
| Status `completed`, `succeeded`, `success`, `done` or `finished` | Done. It is recorded as `completed`. | Deliver the result. |
| Status `failed`, `nsfw`, `ip_detected`, `canceled` or `rejected` | A real failure. | Stop. Tell the person. Change the request before trying again. |
| `Session expired`, `Not authenticated` | A real failure. | Stop. Ask the person to run `higgsfield auth login`. |
| `Missing required params`, `Invalid values`, `Unknown params`, `unknown model` | A real failure. | Stop. Fix the request and quote it again. |
| Not enough credits, a content moderation or content policy message, or any HTTP 4xx other than 408 and 429 | A real failure. | Stop. Tell the person. |
| `Timeout after ...`, HTTP 408, 429 or 5xx, a lost connection, an unreadable reply | Not finished. The job may still be running. | Keep the id. Wait again. Never submit again. |

The table is about waiting for a job that was accepted. What counts as a clear refusal of a submission is stricter, and section 3 says what it is.

On a real failure the script ends with 4 at once. It does not retry and does not wait for a time limit. On an unfinished job it ends with 5 and prints the command that waits again:

```bash
python3 "$SKILL_DIR/scripts/paid_job.py" rejoin --job-id <job_id> \
  --piece "<piece name>" --model <model> --ledger work/session.generations.jsonl
```

`rejoin` reads the quote and the changed settings for that job from the record, so they are carried onto the final line. Waiting again on a job that has already finished cannot undo it: the record never replaces a finished line with an unfinished one.

When the reply to the submission itself gives no job id and is not a clear refusal, the job may have been accepted. Do not submit it again. Look for it first with `higgsfield generate list --json`. When it is there, wait for it with `rejoin` and add `--quoted-credits` with the quoted figure. The reply is written to the generation record as an `unread_reply` line. The prompt and anything that looks like a key, a token, a password or a signed link are taken out first. A job id in the usual form (a UUID) is kept, because it finds the job again.

The prompt is found when the reply repeats it, or one whole line of it, as it was given or as JSON escapes it, whatever the spacing. A prompt that the tool shortened or reworded is not found, so part of it can stay. The note that `run` leaves in the record when a job fails or does not finish is cleaned in the same way. `rejoin` is not given the prompt, so its note holds only the words of the failure, such as `HTTP 403`, and nothing else the tool said.

Submitting the same request twice pays twice. Only submit again after a real failure, and only after changing what caused it. A job that was accepted and then failed has used its quote, so quote the changed request again.

## What is not yet confirmed

These safeguards were written on 26 December 2026 and tested against a stand-in for the command-line tool, because a real job costs credits. The exact JSON that `higgsfield generate cost`, `higgsfield model get` and `higgsfield generate wait` print was not available to check. The script therefore accepts several shapes for the credit figure, the allowed values and the job id. The word the tool uses for a finished job was not confirmed either, so every likely word is accepted and written as `completed`. The names under which a finished job reports its own credits are also a guess; when none of them is present, the record holds the quote only and says so. The words of a refusal come from the messages in `troubleshooting.md` and from the meaning of each HTTP status; a refusal the script does not recognise only means that the person looks for the job first and then needs a new quote. The first paid run should confirm each one. If `quote` cannot read a credit figure that the cost command did print, treat the job as unquoted, report it, and correct the script.
