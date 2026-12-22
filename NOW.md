# higgsfield-generator: where it is right now

## Where it is right now (as of 2026-12-22)

- Version 0.14.0. Holds every commit on upstream's `main` (`2700040`, read 2026-12-22), plus Marketing Studio V2 and workflow discovery guidance in `higgsfield-generate/references/workflows.md`, and this repository's own notes and workflows.
- Every skill check passes: `validate-skills.yml` (names, versions, references, video helpers) and `video-assembly.yml` (the two tests that need FFmpeg).
- `evals/scenarios.md` has not been run: each scenario generates media on a paid account.
- The install commands in README.md fetch upstream, not this copy. To use this copy, clone it and run `./setup`.

## What is next and what is waiting on Krish

- Next: any session runs the drift check in [README.md](README.md) and, if it prints commits, opens one pull request that merges them. Done when it prints nothing and both workflows pass.
- Waiting on Krish: place this repository on the ai-harness map or mark it excluded, and set a North Star if it stays. Until then it has no number and no docs steward.
