# higgsfield-generator: where it is right now

## Where it is right now (as of 2026-12-25)

<!-- north-star-state {"week_of":"2026-12-21","week_target":1,"current":null,"current_as_of":null,"current_source":null,"urgency":4,"urgency_reason":"not measured yet"} --> **North Star number: U4, not measured.** Published pieces a week made with these tools: 10 by 29 March 2027. From 26 December 2026 `record_generation.py` records every generation and a piece's public link (`generation-record.md` in the generate and faceless-video skills). No published piece is recorded yet, so the number is still not measured.

- Version 0.14.0. Holds every commit on upstream's `main` (`2700040`, read 2026-12-22), plus Marketing Studio V2 and workflow discovery guidance in `higgsfield-generate/references/workflows.md`, and this repository's own notes and workflows.
- Every skill check passes: `validate-skills.yml` (names, versions, references, video helpers) and `video-assembly.yml` (four jobs: the video helper tests, the generation record and paid-job tests, the motion-layer tests, and one real motion-layer render that is allowed to fail until it has been seen to pass on GitHub).
- This copy also adds three things upstream does not have (26 December 2026): a record of every generation, four safeguards on every paid job (`higgsfield-generate/references/paid-job-safeguards.md`), and the `higgsfield-motion-layer` skill, which lays exact titles, charts, maps and transitions over a finished video. None has been run against the real `higgsfield` tool or on real generated footage, because that spends credits. Since 27 December 2026 one approved cost quote pays for one job: the paid-job script refuses the same quote a second time. About 15 models seen in the live list are noted as unconfirmed, and no default model was changed.
- `evals/scenarios.md` has not been run: each scenario generates media on a paid account.
- The install commands in README.md fetch upstream, not this copy. To use this copy, clone it and run `./setup`.

## What is next and what is waiting on Krish

- Next: any session runs the drift check in [README.md](README.md) and, if it prints commits, opens one pull request that merges them. Done when it prints nothing and both workflows pass.
- Waiting on Krish: look at the stills of each kind of motion layer and say yes to the look or name what to change, before any layer enters a published video. Also his to decide: whether Higgsfield makes scenes at all, since on 18 November 2026 he wrote "Just get Codex to generate the scenes. Not Higgsfield."
- North Star check (2026-12-26): holds.
