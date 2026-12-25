# higgsfield-generator: where it is right now

## Where it is right now (as of 2026-12-25)

<!-- north-star-state {"week_of":"2026-12-21","week_target":1,"current":null,"current_as_of":null,"current_source":null,"urgency":4,"urgency_reason":"not measured yet"} --> **North Star number: U4, not measured.** Published pieces a week made with these tools: 10 by 29 March 2027. Nothing links a published piece to the tool that made it yet, so that link comes first.

- Version 0.14.0. Holds every commit on upstream's `main` (`2700040`, read 2026-12-22), plus Marketing Studio V2 and workflow discovery guidance in `higgsfield-generate/references/workflows.md`, and this repository's own notes and workflows.
- Every skill check passes: `validate-skills.yml` (names, versions, references, video helpers) and `video-assembly.yml` (the two tests that need FFmpeg).
- `evals/scenarios.md` has not been run: each scenario generates media on a paid account.
- The install commands in README.md fetch upstream, not this copy. To use this copy, clone it and run `./setup`.

## What is next and what is waiting on Krish

- Next: any session runs the drift check in [README.md](README.md) and, if it prints commits, opens one pull request that merges them. Done when it prints nothing and both workflows pass.
- North Star check (2026-12-25): holds.
