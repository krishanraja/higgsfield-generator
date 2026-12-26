#!/usr/bin/env bash
# record_assembly.sh — write the generation record beside an assembly receipt.
#
# Usage: record_assembly.sh OUT [PIECE] [JOBS] [TIMELINE]
#
# The assembly scripts call this after they write <OUT>.assembly.json. It writes
# <OUT>.generations.jsonl: one line per generation with the piece, job id, model,
# credits and time. See references/generation-record.md.
#
#   PIECE     the name of the piece. The default is the output file's name.
#   JOBS      job JSON saved from `higgsfield generate ... --json`, or an earlier
#             ledger that ends in .jsonl.
#   TIMELINE  a bound picture-story timeline. Its frame job ids are recorded.
#
# This script never calls Higgsfield and never fails an assembly. When it cannot
# write the record it says why and how to write it by hand.
set -uo pipefail

OUT="${1:-}"; PIECE="${2:-}"; JOBS="${3:-}"; TIMELINE="${4:-}"
[[ -n "$OUT" ]] || { echo "Usage: record_assembly.sh OUT [PIECE] [JOBS] [TIMELINE]" >&2; exit 2; }
RECORDER="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/record_generation.py"
if [[ -z "$PIECE" ]]; then PIECE="$(basename "$OUT")"; PIECE="${PIECE%.*}"; fi

if [[ -z "$JOBS" && -z "$TIMELINE" ]]; then
  echo "NOTE: no generation record was written for $OUT, because no job file was given. Pass --jobs <file> to the assembly script, or record the jobs with record_generation.py." >&2
  exit 0
fi

failed=0
record() { python3 "$RECORDER" "$@" >&2 || failed=1; }
if [[ -n "$JOBS" ]]; then
  if [[ "$JOBS" == *.jsonl ]]; then
    record merge --out "$OUT" --from "$JOBS"
  else
    record from-job --out "$OUT" --piece "$PIECE" --job-json "$JOBS" --model "not recorded"
  fi
fi
if [[ -n "$TIMELINE" ]]; then
  if [[ -n "$JOBS" && "$JOBS" != *.jsonl ]]; then
    record from-timeline --out "$OUT" --piece "$PIECE" --timeline "$TIMELINE" --results "$JOBS"
  else
    record from-timeline --out "$OUT" --piece "$PIECE" --timeline "$TIMELINE"
  fi
fi

if [[ "$failed" -ne 0 ]]; then
  echo "WARN: the generation record for $OUT is incomplete. The video itself is finished. Read the message above, then write the record by hand with record_generation.py." >&2
  exit 1
fi
echo "GENERATION-RECORD: ${OUT}.generations.jsonl" >&2
